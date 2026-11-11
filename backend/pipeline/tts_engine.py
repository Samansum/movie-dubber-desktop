import os
import asyncio
import edge_tts
from pathlib import Path
from pydub import AudioSegment

MALE_VOICE = "en-US-GuyNeural"
FEMALE_VOICE = "en-US-JennyNeural"

def get_voice_for_profile(voice_profile: str, custom_male: str = None, custom_female: str = None) -> str:
    profile = (voice_profile or "").strip().lower()
    if profile == "female":
        return custom_female or FEMALE_VOICE
    return custom_male or MALE_VOICE

async def generate_tts_audio_async(
    text: str,
    output_path: str,
    voice_profile: str = "Male",
    custom_male: str = None,
    custom_female: str = None
) -> str:
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    voice = get_voice_for_profile(voice_profile, custom_male, custom_female)
    
    clean_text = text.strip()
    if not clean_text:
        # Create a tiny silent audio if empty
        silent = AudioSegment.silent(duration=500, frame_rate=44100)
        silent.export(output_path, format="mp3")
        return output_path
        
    communicate = edge_tts.Communicate(clean_text, voice)
    await communicate.save(output_path)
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

def get_audio_duration_ms(file_path: str) -> int:
    """Returns the duration of an audio file in milliseconds."""
    try:
        audio = AudioSegment.from_file(file_path)
        return len(audio)
    except Exception as e:
        print(f"Error reading audio duration for {file_path}: {e}")
        return 0
