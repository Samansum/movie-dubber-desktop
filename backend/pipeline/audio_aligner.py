import os
import sys
import subprocess
import tempfile
from pathlib import Path
from typing import List, Dict, Any, Optional
from pydub import AudioSegment
from backend.pipeline.tts_engine import generate_tts_audio, generate_batch_tts, get_audio_duration_ms

MAX_SPEEDUP = 1.75

def adjust_audio_tempo(input_file: str, output_file: str, speed: float) -> str:
    """
    Adjusts audio tempo (pitch-preserving) using ffmpeg atempo filter.
    Chains atempo filters if speed > 2.0 (atempo supports 0.5-2.0 per filter).
    """
    speed = max(1.0, min(MAX_SPEEDUP, speed))
    if abs(speed - 1.0) < 0.01:
        return input_file

    os.makedirs(os.path.dirname(output_file), exist_ok=True)

    if speed <= 2.0:
        atempo = f"atempo={speed:.4f}"
    else:
        atempo = f"atempo=2.0,atempo={speed / 2.0:.4f}"

    cmd = [
        "ffmpeg", "-y",
        "-threads", "2",
        "-i", input_file,
        "-filter:a", atempo,
        "-vn",
        output_file
    ]
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.BELOW_NORMAL_PRIORITY_CLASS
    subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, **kwargs)
    return output_file

def build_chunk_dubbed_audio(
    chunk_index: int,
    chunk_duration_sec: float,
    srt_entries: List[Dict[str, Any]],
    tts_dir: str,
    output_dubbed_path: str,
    temp_dir: Optional[str] = None,
    male_voice: str = None,
    female_voice: str = None
) -> str:
    """
    Creates blank audio of chunk length, then overlays synthesized SRT entries:
    - Slot = end_ms - start_ms
    - If slot < audio_length: speed up to fit (up to MAX_SPEEDUP 1.75x).
    - If slot >= audio_length: keep original speed.
    - If entry extends past canvas, extends canvas duration.
    - Overlay on blank audio at start_ms.
    """
    os.makedirs(tts_dir, exist_ok=True)
    os.makedirs(os.path.dirname(output_dubbed_path), exist_ok=True)

    if temp_dir is None:
        temp_dir = os.path.join(os.path.dirname(output_dubbed_path), "temp")
    os.makedirs(temp_dir, exist_ok=True)

    target_duration_ms = int(round(chunk_duration_sec * 1000))
    # Create blank canvas audio
    canvas = AudioSegment.silent(duration=target_duration_ms, frame_rate=44100)

    # Sort entries by start_ms
    sorted_entries = sorted(srt_entries, key=lambda x: x.get("start_ms", 0))

    # Pre-generate missing TTS entries concurrently in a single event loop
    missing_tts_tasks = []
    for entry in sorted_entries:
        entry_id = entry.get("id", 1)
        text = (entry.get("text") or "").strip()
        if not text:
            continue
        entry_tts_path = os.path.join(tts_dir, f"chunk_{chunk_index}_entry_{entry_id}.mp3")
        if not os.path.exists(entry_tts_path) or os.path.getsize(entry_tts_path) == 0:
            missing_tts_tasks.append({
                "text": text,
                "output_path": entry_tts_path,
                "voice_profile": entry.get("voice_profile", "Male"),
                "custom_male": male_voice,
                "custom_female": female_voice
            })

    if missing_tts_tasks:
        generate_batch_tts(missing_tts_tasks, concurrency=5)

    for entry in sorted_entries:
        entry_id = entry.get("id", 1)
        text = (entry.get("text") or "").strip()
        if not text:
            continue

        start_ms = entry.get("start_ms", 0)
        end_ms = entry.get("end_ms", start_ms + 1000)
        slot_ms = max(100, end_ms - start_ms)
        voice_profile = entry.get("voice_profile", "Male")

        # TTS file for this entry
        entry_tts_path = os.path.join(tts_dir, f"chunk_{chunk_index}_entry_{entry_id}.mp3")

        # Generate TTS if it does not exist
        if not os.path.exists(entry_tts_path) or os.path.getsize(entry_tts_path) == 0:
            generate_tts_audio(
                text=text,
                output_path=entry_tts_path,
                voice_profile=voice_profile,
                custom_male=male_voice,
                custom_female=female_voice
            )

        # Load entry audio
        try:
            audio_seg = AudioSegment.from_file(entry_tts_path)
        except Exception as e:
            print(f"Error loading TTS audio for entry {entry_id}: {e}")
            continue

        audio_len_ms = len(audio_seg)
        if audio_len_ms <= 0:
            continue

        # Speed up if audio length exceeds slot duration
        if slot_ms < audio_len_ms:
            speed_ratio = audio_len_ms / float(slot_ms)
            speed_ratio = min(MAX_SPEEDUP, speed_ratio)

            adjusted_path = os.path.join(temp_dir, f"adj_chunk_{chunk_index}_entry_{entry_id}.wav")
            try:
                adjust_audio_tempo(entry_tts_path, adjusted_path, speed_ratio)
                audio_seg = AudioSegment.from_file(adjusted_path)
            except Exception as e:
                print(f"Tempo adjustment failed for entry {entry_id}, using original: {e}")

        # Extend canvas if entry audio extends past end of current canvas
        entry_end = start_ms + len(audio_seg)
        if entry_end > len(canvas):
            extension = entry_end - len(canvas)
            canvas = canvas + AudioSegment.silent(duration=extension, frame_rate=44100)

        # Overlay entry audio at start_ms
        canvas = canvas.overlay(audio_seg, position=start_ms)

    # Export full chunk dubbed audio
    canvas.export(output_dubbed_path, format="wav")
    print(f"[OK] Chunk {chunk_index} dubbed audio saved to {output_dubbed_path} ({len(canvas)}ms)")
    return output_dubbed_path
