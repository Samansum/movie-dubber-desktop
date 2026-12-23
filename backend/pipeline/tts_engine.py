import asyncio
import edge_tts
import os
import random
import re
import shutil
import threading
import time
import uuid
from pydub import AudioSegment
from typing import List, Dict, Any, Optional
from backend.pipeline.gemini_transcriber import strip_srt_timestamps_from_text

MALE_VOICE = "km-KH-PisethNeural"
FEMALE_VOICE = "km-KH-SreyMomNeural"

MAX_TTS_RETRIES = 5
RETRY_DELAY_SEC = 1.0  # base delay, doubles each attempt (with jitter)
MAX_RETRY_DELAY_SEC = 8.0
REQUEST_TIMEOUT_SEC = 30.0  # a hung websocket must not stall the whole batch
DEFAULT_CONCURRENCY = 10  # same as the old pipeline
RETRY_PASS_CONCURRENCY = 3  # gentler pass for entries that failed (throttling)


class TTSGenerationError(Exception):
    """Raised when Edge-TTS fails after all retries and silent fallback is disabled."""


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


def get_entry_content_key(voice_profile: str, text: str) -> str:
    """Creates a unique deterministic key for checking whether cached audio matches current text and voice."""
    cleaned = clean_text_for_tts(text)
    profile = (voice_profile or "").strip().lower()
    return f"{profile}::{cleaned}"


def save_entry_metadata(output_path: str, voice_profile: str, text: str) -> None:
    """
    Saves a small .meta file alongside the mp3 storing voice profile and cleaned text.
    NOTE: always pass the ORIGINAL entry text here (the key function cleans it itself),
    otherwise the stored key can differ from the key computed at validation time.
    """
    meta_path = output_path + ".meta"
    key = get_entry_content_key(voice_profile, text)
    try:
        with open(meta_path, "w", encoding="utf-8") as f:
            f.write(key)
    except Exception:
        pass


def is_entry_audio_valid_and_current(output_path: str, voice_profile: str, text: str) -> bool:
    """
    Validates whether an entry audio file exists, has valid audio size (>100 bytes),
    and matches the current text and voice profile.
    If the file exists and is valid but has no .meta file (legacy file), creates .meta
    so future edits will trigger regeneration.
    """
    if not os.path.exists(output_path) or os.path.getsize(output_path) <= 100:
        return False
    meta_path = output_path + ".meta"
    current_key = get_entry_content_key(voice_profile, text)
    if os.path.exists(meta_path):
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                saved_key = f.read().strip()
            return saved_key == current_key
        except Exception:
            return True
    else:
        # Legacy file exists and > 100 bytes; initialize .meta
        save_entry_metadata(output_path, voice_profile, text)
        return True


def _write_silence_sync(output_path: str, duration_ms: int) -> None:
    silent = AudioSegment.silent(duration=duration_ms, frame_rate=44100)
    silent.export(output_path, format="mp3")


async def _write_silence(output_path: str, duration_ms: int) -> None:
    # pydub export spawns ffmpeg; keep it off the event loop so other requests keep flowing
    await asyncio.to_thread(_write_silence_sync, output_path, duration_ms)


def _safe_remove(path: str) -> None:
    try:
        if os.path.exists(path):
            os.remove(path)
    except Exception:
        pass


def _move_into_place(tmp_path: str, output_path: str) -> None:
    """Atomically move tmp mp3 to its final path, with a Windows file-lock fallback."""
    try:
        os.replace(tmp_path, output_path)
    except (PermissionError, OSError):
        try:
            with open(tmp_path, "rb") as src_f, open(output_path, "wb") as dst_f:
                shutil.copyfileobj(src_f, dst_f)
        finally:
            _safe_remove(tmp_path)


async def generate_tts_audio_async(
        text: str,
        output_path: str,
        voice_profile: str = "Male",
        custom_male: str = None,
        custom_female: str = None,
        max_retries: int = MAX_TTS_RETRIES,
        silent_on_fail: bool = True
) -> str:
    """
    Generates one entry with Edge-TTS.
    - Retries with exponential backoff + jitter and a per-request timeout.
    - If every attempt fails: writes a silent clip (silent_on_fail=True) or raises
      TTSGenerationError (silent_on_fail=False) so a batch can retry it in a gentler pass.
    """
    output_dir = os.path.dirname(output_path)
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
    voice = get_voice_for_profile(voice_profile, custom_male, custom_female)

    clean_text = clean_text_for_tts(text)
    if not clean_text or not has_speakable_content(clean_text):
        # Tiny silent audio for empty / punctuation-only text.
        # Metadata uses the ORIGINAL text so the validity check matches next time.
        await _write_silence(output_path, 500)
        save_entry_metadata(output_path, voice_profile, text)
        return output_path

    # Clean up any stale empty file at output_path before starting
    if os.path.exists(output_path) and os.path.getsize(output_path) <= 100:
        _safe_remove(output_path)

    tmp_path = output_path + f".tmp_{uuid.uuid4().hex[:10]}.mp3"
    last_err: Optional[Exception] = None

    for attempt in range(1, max_retries + 1):
        try:
            _safe_remove(tmp_path)

            communicate = edge_tts.Communicate(clean_text, voice)
            await asyncio.wait_for(communicate.save(tmp_path), timeout=REQUEST_TIMEOUT_SEC)

            if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 100:
                _move_into_place(tmp_path, output_path)
                save_entry_metadata(output_path, voice_profile, text)
                return output_path
            raise RuntimeError("Edge-TTS produced invalid or empty audio (<100 bytes).")
        except Exception as e:
            last_err = e
            _safe_remove(tmp_path)
            err_text = str(e) or type(e).__name__
            print(f"  [TTS Retry] Attempt {attempt}/{max_retries} failed for '{clean_text[:35]}...': {err_text}")
            if attempt < max_retries:
                delay = min(RETRY_DELAY_SEC * (2 ** (attempt - 1)), MAX_RETRY_DELAY_SEC)
                await asyncio.sleep(delay + random.uniform(0, 0.5))

    if not silent_on_fail:
        raise TTSGenerationError(f"{output_path}: {last_err}")

    # Final fallback: silent segment so the pipeline can still finish
    print(f"[ERROR] Failed TTS after {max_retries} retries for: {clean_text[:40]} | Last error: {last_err}")
    await _write_silence(output_path, 1000)
    save_entry_metadata(output_path, voice_profile, text)
    return output_path


def _run_coro_blocking(coro_factory):
    """
    Runs an async function from sync code. Uses asyncio.run when no loop is running,
    otherwise runs it in a helper thread (e.g. when called from inside FastAPI/async code).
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
        max_retries: int = MAX_TTS_RETRIES
) -> str:
    """Synchronous wrapper for generating a single edge-tts audio file."""
    return _run_coro_blocking(
        lambda: generate_tts_audio_async(
            text=text,
            output_path=output_path,
            voice_profile=voice_profile,
            custom_male=custom_male,
            custom_female=custom_female,
            max_retries=max_retries
        )
    )


async def _run_pass(
        tasks: List[Dict[str, Any]],
        concurrency: int,
        silent_on_fail: bool
) -> List[Dict[str, Any]]:
    """Runs tasks concurrently on ONE event loop; returns the tasks that failed."""
    semaphore = asyncio.Semaphore(max(1, concurrency))

    async def _worker(item: Dict[str, Any]):
        async with semaphore:
            await generate_tts_audio_async(
                text=item["text"],
                output_path=item["output_path"],
                voice_profile=item.get("voice_profile", "Male"),
                custom_male=item.get("custom_male"),
                custom_female=item.get("custom_female"),
                max_retries=item.get("max_retries", MAX_TTS_RETRIES),
                silent_on_fail=silent_on_fail
            )

    results = await asyncio.gather(*[_worker(t) for t in tasks], return_exceptions=True)
    failed = []
    for task, res in zip(tasks, results):
        if isinstance(res, Exception):
            failed.append(task)
    return failed


async def generate_batch_tts_async(
        tasks: List[Dict[str, Any]],
        concurrency: int = DEFAULT_CONCURRENCY
) -> None:
    """
    Generates many TTS files concurrently on a single event loop with a bounded semaphore.
    Pass 1: full concurrency, no silent fallback.
    Pass 2: only the failures, lower concurrency (helps when Edge throttles), silent fallback allowed.
    Both passes are parallel, so a few failures never turn into a slow serial loop.
    """
    if not tasks:
        return

    concurrency = max(1, min(concurrency, len(tasks)))
    t0 = time.perf_counter()
    failed = await _run_pass(tasks, concurrency, silent_on_fail=False)
    print(f"[TTS] Pass 1: {len(tasks) - len(failed)}/{len(tasks)} ok in {time.perf_counter() - t0:.1f}s")

    if failed:
        retry_conc = min(RETRY_PASS_CONCURRENCY, len(failed))
        print(f"[TTS] Retrying {len(failed)} failed entries at concurrency {retry_conc}...")
        t1 = time.perf_counter()
        await _run_pass(failed, retry_conc, silent_on_fail=True)
        print(f"[TTS] Pass 2 done in {time.perf_counter() - t1:.1f}s")


def generate_batch_tts(
        tasks: List[Dict[str, Any]],
        max_workers: int = DEFAULT_CONCURRENCY,
        concurrency: Optional[int] = None
) -> None:
    """
    Sync entry point. `max_workers` / `concurrency` = number of simultaneous Edge-TTS requests.
    (Name kept for backward compatibility; it's now one event loop, not one thread per request.)
    """
    if not tasks:
        return
    conc = concurrency if concurrency is not None else max_workers
    print(f"[TTS] Generating {len(tasks)} entries with {conc} concurrent requests...")
    _run_coro_blocking(lambda: generate_batch_tts_async(tasks, concurrency=conc))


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
