import asyncio
import inspect
import os
import queue
import random
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import List, Dict, Any, Optional

import edge_tts
from pydub import AudioSegment
from backend.pipeline.gemini_transcriber import strip_srt_timestamps_from_text
from backend.pipeline.voice_effects import (
    apply_voice_effect,
    extract_effect_tag,
    normalize_voice_effect,
)

SAMPLE_RATE = 24000  # Edge TTS native sample rate
MALE_VOICE = "km-KH-PisethNeural"
FEMALE_VOICE = "km-KH-SreyMomNeural"

MAX_TTS_RETRIES = 10
RETRY_DELAY_SEC = 1.0  # base delay, doubles each attempt (with jitter)
MAX_RETRY_DELAY_SEC = 8.0
REQUEST_TIMEOUT_SEC = 30.0  # a hung websocket must not stall the whole batch
DEFAULT_CONCURRENCY = 15
RETRY_PASS_CONCURRENCY = 3  # gentler pass for entries that failed (throttling)

_FFMPEG_BIN: Optional[str] = None
_FFMPEG_LOCK = threading.Lock()


class TTSGenerationError(Exception):
    """Raised when Edge-TTS fails after all retries and silent fallback is disabled."""


def find_ffmpeg() -> str:
    """Locate ffmpeg on PATH, falling back to imageio-ffmpeg if available."""
    global _FFMPEG_BIN
    with _FFMPEG_LOCK:
        if _FFMPEG_BIN:
            return _FFMPEG_BIN
        exe = shutil.which("ffmpeg")
        if not exe:
            try:
                import imageio_ffmpeg
                exe = imageio_ffmpeg.get_ffmpeg_exe()
            except (ImportError, RuntimeError) as exc:
                raise RuntimeError("ffmpeg not found on PATH or via imageio-ffmpeg") from exc
        _FFMPEG_BIN = exe
        return _FFMPEG_BIN


def decode_to_pcm(ffmpeg: str, source: str, target: str, speed: float = 1.0) -> None:
    """Decode audio to mono 16-bit 24kHz raw PCM (s16le), optionally changing tempo (pitch kept)."""
    os.makedirs(os.path.dirname(target), exist_ok=True)
    cmd = [ffmpeg, "-v", "error", "-y", "-i", str(source)]
    if speed > 1.01:
        if speed <= 2.0:
            cmd += ["-filter:a", f"atempo={speed:.6f}"]
        else:
            cmd += ["-filter:a", f"atempo=2.0,atempo={speed / 2.0:.6f}"]
    cmd += ["-f", "s16le", "-ac", "1", "-ar", str(SAMPLE_RATE), str(target)]

    kwargs: Dict[str, Any] = {"capture_output": True}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.BELOW_NORMAL_PRIORITY_CLASS

    result = subprocess.run(cmd, **kwargs)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode(errors="replace").strip() or "ffmpeg decode failed")
    if not os.path.exists(target) or os.path.getsize(target) == 0:
        raise RuntimeError("decoded audio is empty")


def has_speakable_content(text: str) -> bool:
    """Checks if text contains letters or numbers in any language (including Khmer, Thai, etc.)."""
    return bool(re.search(r'[\w\u1780-\u17ff\u0e00-\u0e7f]', text))


def clean_text_for_tts(text: str) -> str:
    """
    Cleans SRT text before sending to TTS:
    - Removes invisible unicode characters Gemini sometimes injects
    - Strips [M], [F], and other bracket speaker labels
    - Collapses extra whitespace
    - Ensures non-empty fallback if brackets contained the dialogue
    """
    if not text:
        return ""

    invisible_chars = [
        '\u200b',  # zero-width space
        '\u200c',  # zero-width non-joiner
        '\u200d',  # zero-width joiner
        '\ufeff',  # BOM
        '\u00ad',  # soft hyphen
    ]
    for char in invisible_chars:
        text = text.replace(char, '')

    # Strip ALL [M]/[F] tags anywhere in the text
    text = re.sub(r'\[\s*(M|F|Male|Female|MY|FY|MM|FM|MO|FO|MB|FB)\s*\]\s*', '', text, flags=re.IGNORECASE)
    # Strip any stray SRT timestamps from text
    text = strip_srt_timestamps_from_text(text)
    # Strip any other bracketed speech or music labels
    cleaned = re.sub(r'\[.*?\]', '', text)
    cleaned = re.sub(r'\(.*?\)', '', cleaned)
    cleaned = ' '.join(cleaned.split()).strip()

    # If removing brackets emptied the text (e.g. text was "[Hello]"), fallback to text without brackets
    if not cleaned:
        fallback = text.replace('[', '').replace(']', '').replace('(', '').replace(')', '').strip()
        cleaned = ' '.join(fallback.split()).strip()

    return cleaned


def get_voice_for_profile(voice_profile: str, custom_male: str = None, custom_female: str = None) -> str:
    profile = (voice_profile or "").strip().lower()
    if profile == "female" or profile == "f":
        return custom_female or FEMALE_VOICE
    return custom_male or MALE_VOICE


def get_entry_content_key(voice_profile: str, text: str, voice_effect: Optional[str] = None) -> str:
    """Creates a unique deterministic key for checking whether cached audio matches current text, voice, and effect."""
    cleaned = clean_text_for_tts(text)
    profile = (voice_profile or "").strip().lower()
    effect = normalize_voice_effect(voice_effect if voice_effect is not None else extract_effect_tag(text))
    if effect != "none":
        return f"{profile}::{effect}::{cleaned}"
    return f"{profile}::{cleaned}"


def save_entry_metadata(
    output_path: str,
    voice_profile: str,
    text: str,
    voice_effect: Optional[str] = None,
) -> None:
    """
    Saves a small .meta file alongside the mp3 storing voice profile, effect, and cleaned text.
    NOTE: always pass the ORIGINAL entry text here (the key function cleans it itself),
    otherwise the stored key can differ from the key computed at validation time.
    """
    meta_path = output_path + ".meta"
    key = get_entry_content_key(voice_profile, text, voice_effect=voice_effect)
    try:
        with open(meta_path, "w", encoding="utf-8") as f:
            f.write(key)
    except Exception:
        pass


def is_entry_audio_valid_and_current(
    output_path: str,
    voice_profile: str,
    text: str,
    voice_effect: Optional[str] = None,
) -> bool:
    """
    Validates whether an entry audio file exists, has valid audio size (>100 bytes),
    and matches the current text, voice profile, and voice effect.
    If the file exists and is valid but has no .meta file (legacy file), creates .meta
    so future edits will trigger regeneration.
    """
    if not os.path.exists(output_path) or os.path.getsize(output_path) <= 100:
        return False
    meta_path = output_path + ".meta"
    current_key = get_entry_content_key(voice_profile, text, voice_effect=voice_effect)
    if os.path.exists(meta_path):
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                saved_key = f.read().strip()
            return saved_key == current_key
        except Exception:
            return True
    else:
        # Legacy file exists and > 100 bytes; initialize .meta
        save_entry_metadata(output_path, voice_profile, text, voice_effect=voice_effect)
        return True


def _write_silence_sync(output_path: str, duration_ms: int) -> None:
    silent = AudioSegment.silent(duration=duration_ms, frame_rate=SAMPLE_RATE)
    silent.export(output_path, format="mp3")


async def _write_silence(output_path: str, duration_ms: int) -> None:
    await asyncio.to_thread(_write_silence_sync, output_path, duration_ms)


def _safe_remove(path: Optional[str]) -> None:
    if not path:
        return
    try:
        if os.path.exists(path):
            os.remove(path)
    except Exception:
        pass


def _move_into_place(tmp_path: str, output_path: str) -> None:
    """Atomically move tmp file to its final path, with a Windows file-lock fallback."""
    try:
        os.replace(tmp_path, output_path)
    except (PermissionError, OSError):
        try:
            with open(tmp_path, "rb") as src_f, open(output_path, "wb") as dst_f:
                shutil.copyfileobj(src_f, dst_f)
        finally:
            _safe_remove(tmp_path)


async def _request_edge_tts(text: str, voice: str, tmp_path: str) -> None:
    options: Dict[str, Any] = {}
    if "max_retries" in inspect.signature(edge_tts.Communicate).parameters:
        options["max_retries"] = 0
    communicate = edge_tts.Communicate(text, voice, **options)
    await asyncio.wait_for(communicate.save(tmp_path), timeout=REQUEST_TIMEOUT_SEC)


async def generate_tts_audio_async(
    text: str,
    output_path: str,
    voice_profile: str = "Male",
    custom_male: str = None,
    custom_female: str = None,
    max_retries: int = MAX_TTS_RETRIES,
    silent_on_fail: bool = True,
    pcm_path: Optional[str] = None,
    ffmpeg: Optional[str] = None,
    voice_effect: Optional[str] = None,
) -> str:
    """
    Generates one entry with Edge-TTS, optionally applying a voice effect filter and
    decoding to 24kHz mono PCM in the same step to validate and cache the audio.
    """
    output_dir = os.path.dirname(output_path)
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
    voice = get_voice_for_profile(voice_profile, custom_male, custom_female)
    resolved_effect = normalize_voice_effect(
        voice_effect if voice_effect is not None else extract_effect_tag(text)
    )

    clean_text = clean_text_for_tts(text)
    if not clean_text or not has_speakable_content(clean_text):
        await _write_silence(output_path, 500)
        if pcm_path:
            os.makedirs(os.path.dirname(pcm_path), exist_ok=True)
            # 500ms of 16-bit 24kHz mono silence
            Path(pcm_path).write_bytes(b"\x00" * (SAMPLE_RATE // 2 * 2))
        save_entry_metadata(output_path, voice_profile, text, voice_effect=resolved_effect)
        return output_path

    if os.path.exists(output_path) and os.path.getsize(output_path) <= 100:
        _safe_remove(output_path)

    tmp_path = output_path + f".tmp_{uuid.uuid4().hex[:10]}.mp3"
    tmp_fx_path = output_path + f".tmp_fx_{uuid.uuid4().hex[:10]}.mp3"
    tmp_pcm = (pcm_path + f".tmp_{uuid.uuid4().hex[:10]}.pcm") if pcm_path else None
    last_err: Optional[Exception] = None

    for attempt in range(1, max_retries + 1):
        try:
            _safe_remove(tmp_path)
            _safe_remove(tmp_fx_path)
            _safe_remove(tmp_pcm)

            await _request_edge_tts(clean_text, voice, tmp_path)

            if not os.path.exists(tmp_path) or os.path.getsize(tmp_path) <= 100:
                raise RuntimeError("Edge-TTS produced invalid or empty audio (<100 bytes).")

            if resolved_effect != "none":
                fx_ffmpeg = ffmpeg or find_ffmpeg()
                applied = await asyncio.to_thread(
                    apply_voice_effect, fx_ffmpeg, tmp_path, tmp_fx_path, resolved_effect, SAMPLE_RATE
                )
                if applied:
                    _move_into_place(tmp_fx_path, tmp_path)

            if tmp_pcm and ffmpeg:
                await asyncio.to_thread(decode_to_pcm, ffmpeg, tmp_path, tmp_pcm)
                _move_into_place(tmp_pcm, pcm_path)  # type: ignore[arg-type]

            _move_into_place(tmp_path, output_path)
            save_entry_metadata(output_path, voice_profile, text, voice_effect=resolved_effect)
            return output_path
        except Exception as e:
            last_err = e
            _safe_remove(tmp_path)
            _safe_remove(tmp_fx_path)
            _safe_remove(tmp_pcm)
            err_text = str(e) or type(e).__name__
            print(f"  [TTS Retry] Attempt {attempt}/{max_retries} failed for '{clean_text[:35]}...': {err_text}")
            if attempt < max_retries:
                delay = min(RETRY_DELAY_SEC * (2 ** (attempt - 1)), MAX_RETRY_DELAY_SEC)
                await asyncio.sleep(delay + random.uniform(0, 0.5))

    if not silent_on_fail:
        raise TTSGenerationError(f"{output_path}: {last_err}")

    print(f"[ERROR] Failed TTS after {max_retries} retries for: {clean_text[:40]} | Last error: {last_err}")
    await _write_silence(output_path, 1000)
    if pcm_path:
        os.makedirs(os.path.dirname(pcm_path), exist_ok=True)
        Path(pcm_path).write_bytes(b"\x00" * (SAMPLE_RATE * 2))
    save_entry_metadata(output_path, voice_profile, text, voice_effect=resolved_effect)
    return output_path


def _run_coro_blocking(coro_factory):
    """
    Runs an async function from sync code. Uses asyncio.run when no loop is running,
    otherwise runs it in a helper thread (e.g. when called from inside FastAPI/Litestar async code).
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro_factory())

    result: Dict[str, Any] = {}

    def _runner():
        try:
            result["value"] = asyncio.run(coro_factory())
        except BaseException as exc:  # noqa: BLE001
            result["error"] = exc

    t = threading.Thread(target=_runner, daemon=True)
    t.start()
    t.join()
    if "error" in result:
        raise result["error"]
    return result.get("value")


def generate_tts_audio(
    text: str,
    output_path: str,
    voice_profile: str = "Male",
    custom_male: str = None,
    custom_female: str = None,
    max_retries: int = MAX_TTS_RETRIES,
    pcm_path: Optional[str] = None,
    voice_effect: Optional[str] = None,
) -> str:
    """Synchronous wrapper for generating a single edge-tts audio file."""
    ffmpeg = find_ffmpeg() if pcm_path else None
    return _run_coro_blocking(
        lambda: generate_tts_audio_async(
            text=text,
            output_path=output_path,
            voice_profile=voice_profile,
            custom_male=custom_male,
            custom_female=custom_female,
            max_retries=max_retries,
            pcm_path=pcm_path,
            ffmpeg=ffmpeg,
            voice_effect=voice_effect,
        )
    )


def _run_threaded_pass(
    tasks: List[Dict[str, Any]],
    num_threads: int,
    silent_on_fail: bool,
    ffmpeg: Optional[str],
) -> List[Dict[str, Any]]:
    """
    Runs TTS tasks across a bounded thread pool (like srt-to-audio.py), where each
    thread owns its own asyncio event loop and decodes MP3 -> 24kHz PCM immediately.
    Returns the list of tasks that failed.
    """
    jobs: queue.Queue = queue.Queue()
    for task in tasks:
        jobs.put(task)

    failed: List[Dict[str, Any]] = []
    failed_lock = threading.Lock()

    def worker():
        while True:
            try:
                item = jobs.get_nowait()
            except queue.Empty:
                return
            try:
                asyncio.run(
                    generate_tts_audio_async(
                        text=item["text"],
                        output_path=item["output_path"],
                        voice_profile=item.get("voice_profile", "Male"),
                        custom_male=item.get("custom_male"),
                        custom_female=item.get("custom_female"),
                        max_retries=item.get("max_retries", MAX_TTS_RETRIES),
                        silent_on_fail=silent_on_fail,
                        pcm_path=item.get("pcm_path"),
                        ffmpeg=ffmpeg,
                        voice_effect=item.get("voice_effect"),
                    )
                )
            except Exception:
                with failed_lock:
                    failed.append(item)

    worker_count = max(1, min(num_threads, len(tasks)))
    threads = [threading.Thread(target=worker, daemon=True) for _ in range(worker_count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    return failed


def generate_batch_tts(
    tasks: List[Dict[str, Any]],
    max_workers: int = DEFAULT_CONCURRENCY,
    concurrency: Optional[int] = None,
) -> None:
    """
    Generates many TTS files concurrently using a thread pool where each worker runs
    Edge-TTS + immediate ffmpeg PCM decode.
    Pass 1: full concurrency, no silent fallback.
    Pass 2: only the failures at lower concurrency (helps when Edge throttles), silent fallback allowed.
    """
    if not tasks:
        return

    conc = max(1, min(concurrency if concurrency is not None else max_workers, len(tasks)))
    try:
        ffmpeg = find_ffmpeg()
    except RuntimeError:
        ffmpeg = None

    print(f"[TTS] Generating {len(tasks)} entries with {conc} worker threads...")
    t0 = time.perf_counter()
    failed = _run_threaded_pass(tasks, conc, silent_on_fail=False, ffmpeg=ffmpeg)
    print(f"[TTS] Pass 1: {len(tasks) - len(failed)}/{len(tasks)} ok in {time.perf_counter() - t0:.1f}s")

    if failed:
        retry_conc = min(RETRY_PASS_CONCURRENCY, len(failed))
        print(f"[TTS] Retrying {len(failed)} failed entries at concurrency {retry_conc}...")
        t1 = time.perf_counter()
        _run_threaded_pass(failed, retry_conc, silent_on_fail=True, ffmpeg=ffmpeg)
        print(f"[TTS] Pass 2 done in {time.perf_counter() - t1:.1f}s")


async def generate_batch_tts_async(
    tasks: List[Dict[str, Any]],
    concurrency: int = DEFAULT_CONCURRENCY,
) -> None:
    """Async wrapper around generate_batch_tts."""
    await asyncio.to_thread(generate_batch_tts, tasks, concurrency=concurrency)


# Backward-compatible alias for any old imports
generate_batch_tts_multithreaded = generate_batch_tts


def get_audio_duration_ms(file_path: str) -> int:
    """Returns the duration of an audio file in milliseconds."""
    try:
        audio = AudioSegment.from_file(file_path)
        return len(audio)
    except Exception as e:
        print(f"Error reading audio duration for {file_path}: {e}")
        return 0
