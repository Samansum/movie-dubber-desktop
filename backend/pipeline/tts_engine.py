import os
import re
import asyncio
from typing import List, Dict, Any, Optional
import edge_tts
from pathlib import Path
from pydub import AudioSegment

MALE_VOICE = "km-KH-PisethNeural"
FEMALE_VOICE = "km-KH-SreyMomNeural"

def clean_text_for_tts(text: str) -> str:
    """
    Cleans SRT text before sending to TTS:
    - Removes invisible unicode characters Gemini sometimes injects
    - Strips [M], [F], and other bracket speaker labels
    - Collapses extra whitespace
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
    # Strip any other bracketed speech labels
    text = re.sub(r'\[.*?\]', '', text)
    # Collapse multiple whitespaces
    return ' '.join(text.split()).strip()

def get_voice_for_profile(voice_profile: str, custom_male: str = None, custom_female: str = None) -> str:
    profile = (voice_profile or "").strip().lower()
    if profile == "female" or profile == "f":
        return custom_female or FEMALE_VOICE
    return custom_male or MALE_VOICE

async def generate_tts_audio_async(
    text: str,
    output_path: str,
    voice_profile: str = "Male",
    custom_male: str = None,
    custom_female: str = None,
    max_retries: int = 3
) -> str:
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    voice = get_voice_for_profile(voice_profile, custom_male, custom_female)

    clean_text = clean_text_for_tts(text)
    if not clean_text:
        # Create a tiny silent audio if empty
        silent = AudioSegment.silent(duration=500, frame_rate=44100)
        silent.export(output_path, format="mp3")
        return output_path

    for attempt in range(1, max_retries + 1):
        try:
            communicate = edge_tts.Communicate(clean_text, voice)
            await communicate.save(output_path)
            if os.path.exists(output_path) and os.path.getsize(output_path) > 100:
                return output_path
        except Exception as e:
            print(f"  Retry {attempt}/{max_retries} failed for {output_path}: {e}")
            await asyncio.sleep(1)

    # Fallback to silent segment if TTS failed
    print(f"[ERROR] Failed TTS after {max_retries} retries for: {clean_text[:40]}")
    silent = AudioSegment.silent(duration=1000, frame_rate=44100)
    silent.export(output_path, format="mp3")
    return output_path

def generate_tts_audio(
    text: str,
    output_path: str,
    voice_profile: str = "Male",
    custom_male: str = None,
    custom_female: str = None
) -> str:
    """Synchronous wrapper for generating edge-tts audio."""
    return asyncio.run(
        generate_tts_audio_async(
            text=text,
            output_path=output_path,
            voice_profile=voice_profile,
            custom_male=custom_male,
            custom_female=custom_female
        )
    )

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
                custom_female=item.get("custom_female")
            )

    await asyncio.gather(*[_worker(t) for t in tasks], return_exceptions=True)

def generate_batch_tts(tasks: List[Dict[str, Any]], concurrency: int = 5) -> None:
    """Synchronous entry point for generating multiple TTS files in a single event loop."""
    if not tasks:
        return
    asyncio.run(generate_batch_tts_async(tasks, concurrency=concurrency))

def get_audio_duration_ms(file_path: str) -> int:
    """Returns the duration of an audio file in milliseconds."""
    try:
        audio = AudioSegment.from_file(file_path)
        return len(audio)
    except Exception as e:
        print(f"Error reading audio duration for {file_path}: {e}")
        return 0
