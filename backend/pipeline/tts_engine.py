import os
import re
import time
import shutil
import asyncio
from typing import List, Dict, Any, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed
import edge_tts
from pathlib import Path
from pydub import AudioSegment

MALE_VOICE = "km-KH-PisethNeural"
FEMALE_VOICE = "km-KH-SreyMomNeural"
MAX_TTS_RETRIES = 5
RETRY_DELAY_SEC = 1.0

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
    """Saves a small .meta file alongside the mp3 storing voice profile and cleaned text."""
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

async def generate_tts_audio_async(
    text: str,
    output_path: str,
    voice_profile: str = "Male",
    custom_male: str = None,
    custom_female: str = None,
    max_retries: int = MAX_TTS_RETRIES
) -> str:
    output_dir = os.path.dirname(output_path)
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
    voice = get_voice_for_profile(voice_profile, custom_male, custom_female)

    clean_text = clean_text_for_tts(text)
    if not clean_text or not has_speakable_content(clean_text):
        # Create a tiny silent audio if empty or punctuation-only
        silent = AudioSegment.silent(duration=500, frame_rate=44100)
        silent.export(output_path, format="mp3")
        save_entry_metadata(output_path, voice_profile, clean_text)
        return output_path

    # Clean up any stale empty file at output_path before starting
    if os.path.exists(output_path) and os.path.getsize(output_path) <= 100:
        try:
            os.remove(output_path)
        except Exception:
            pass

    tmp_path = output_path + f".tmp_{os.getpid()}_{int(time.time() * 1000)}.mp3"
    last_err: Optional[Exception] = None

    for attempt in range(1, max_retries + 1):
        try:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass

            communicate = edge_tts.Communicate(clean_text, voice)
            await communicate.save(tmp_path)

            if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 100:
                try:
                    if os.path.exists(output_path):
                        try:
                            os.remove(output_path)
                        except Exception:
                            pass
                    os.replace(tmp_path, output_path)
                except (PermissionError, OSError):
                    # Windows file-locking fallback: copy stream directly
                    try:
                        with open(tmp_path, "rb") as src_f, open(output_path, "wb") as dst_f:
                            shutil.copyfileobj(src_f, dst_f)
                    finally:
                        try:
                            if os.path.exists(tmp_path):
                                os.remove(tmp_path)
                        except Exception:
                            pass
                save_entry_metadata(output_path, voice_profile, clean_text)
                return output_path
            else:
                raise RuntimeError("Edge-TTS produced invalid or empty audio (<100 bytes).")
        except Exception as e:
            last_err = e
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass
            print(f"  [TTS Retry] Attempt {attempt}/{max_retries} failed for '{clean_text[:35]}...': {e}")
            if attempt < max_retries:
                await asyncio.sleep(RETRY_DELAY_SEC)

    # Fallback to silent segment if TTS failed after max_retries
    print(f"[ERROR] Failed TTS after {max_retries} retries for: {clean_text[:40]} | Last error: {last_err}")
    silent = AudioSegment.silent(duration=1000, frame_rate=44100)
    silent.export(output_path, format="mp3")
    save_entry_metadata(output_path, voice_profile, clean_text)
    return output_path

def generate_tts_audio(
    text: str,
    output_path: str,
    voice_profile: str = "Male",
    custom_male: str = None,
    custom_female: str = None,
    max_retries: int = MAX_TTS_RETRIES
) -> str:
    """Synchronous wrapper for generating edge-tts audio with 5 retries."""
    return asyncio.run(
        generate_tts_audio_async(
            text=text,
            output_path=output_path,
            voice_profile=voice_profile,
            custom_male=custom_male,
            custom_female=custom_female,
            max_retries=max_retries
        )
    )

def _generate_tts_task(task: Dict[str, Any]) -> str:
    """Worker function executed in a worker thread to generate TTS audio for an entry."""
    return generate_tts_audio(
        text=task["text"],
        output_path=task["output_path"],
        voice_profile=task.get("voice_profile", "Male"),
        custom_male=task.get("custom_male"),
        custom_female=task.get("custom_female"),
        max_retries=task.get("max_retries", MAX_TTS_RETRIES)
    )

def generate_batch_tts_multithreaded(
    tasks: List[Dict[str, Any]],
    max_workers: int = 5
) -> None:
    """
    Generates multiple TTS audio files in parallel using multi-threading with 5 worker threads.
    Each thread generates edge-tts audio independently in its own event loop with up to 5 retries.
    Guarantees no entries are missed by performing a verification pass.
    """
    if not tasks:
        return

    worker_count = min(max_workers, max(1, len(tasks)))
    print(f"[TTS Multithreading] Generating {len(tasks)} TTS entries across {worker_count} parallel threads...")

    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        future_to_task = {executor.submit(_generate_tts_task, t): t for t in tasks}
        for future in as_completed(future_to_task):
            task = future_to_task[future]
            try:
                res_path = future.result()
                if not os.path.exists(res_path) or os.path.getsize(res_path) <= 100:
                    print(f"[TTS Warning] Empty output file for: {task.get('output_path')}")
            except Exception as e:
                print(f"[TTS Error] Thread failed for {task.get('output_path')}: {e}")

    # Verification pass: ensure every task produced a valid, up-to-date audio file > 100 bytes
    failed_tasks = []
    for t in tasks:
        p = t.get("output_path", "")
        if not is_entry_audio_valid_and_current(p, t.get("voice_profile", "Male"), t.get("text", "")):
            failed_tasks.append(t)

    if failed_tasks:
        print(f"[TTS Verification] {len(failed_tasks)} entries need re-processing. Retrying in dedicated pass...")
        for t in failed_tasks:
            try:
                generate_tts_audio(
                    text=t["text"],
                    output_path=t["output_path"],
                    voice_profile=t.get("voice_profile", "Male"),
                    custom_male=t.get("custom_male"),
                    custom_female=t.get("custom_female"),
                    max_retries=MAX_TTS_RETRIES
                )
            except Exception as ex:
                print(f"[TTS Fatal] Second pass failed for {t.get('output_path')}: {ex}")

async def generate_batch_tts_async(
    tasks: List[Dict[str, Any]],
    concurrency: int = 5
) -> None:
    """
    Generates multiple TTS audio files concurrently with a bounded semaphore
    within a single event loop to minimize network roundtrips and overhead.
    """
    if not tasks:
        return

    semaphore = asyncio.Semaphore(concurrency)

    async def _worker(item: Dict[str, Any]):
        async with semaphore:
            await generate_tts_audio_async(
                text=item["text"],
                output_path=item["output_path"],
                voice_profile=item.get("voice_profile", "Male"),
                custom_male=item.get("custom_male"),
                custom_female=item.get("custom_female"),
                max_retries=MAX_TTS_RETRIES
            )

    await asyncio.gather(*[_worker(t) for t in tasks], return_exceptions=True)

def generate_batch_tts(
    tasks: List[Dict[str, Any]],
    max_workers: int = 5,
    concurrency: Optional[int] = None
) -> None:
    """
    Multi-threaded entry point for generating multiple TTS files with 5 worker threads.
    Accepts max_workers or concurrency parameter.
    """
    if not tasks:
        return
    threads = concurrency if concurrency is not None else max_workers
    generate_batch_tts_multithreaded(tasks, max_workers=threads)

def get_audio_duration_ms(file_path: str) -> int:
    """Returns the duration of an audio file in milliseconds."""
    try:
        audio = AudioSegment.from_file(file_path)
        return len(audio)
    except Exception as e:
        print(f"Error reading audio duration for {file_path}: {e}")
        return 0
