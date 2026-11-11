import os
import subprocess
from pathlib import Path
from typing import List, Dict, Any, Optional
from pydub import AudioSegment
from backend.pipeline.tts_engine import generate_tts_audio, get_audio_duration_ms

def adjust_audio_tempo(input_file: str, output_file: str, speed: float) -> str:
    """
    Adjusts audio tempo (pitch-preserving) using ffmpeg atempo filter.
    speed is clamped between 1.0 and 1.4.
    """
    speed = max(1.0, min(1.4, speed))
    if abs(speed - 1.0) < 0.01:
        # No adjustment needed, copy or use input
        return input_file

    os.makedirs(os.path.dirname(output_file), exist_ok=True)
    cmd = [
        "ffmpeg", "-y",
        "-i", input_file,
        "-filter:a", f"atempo={speed:.4f}",
        "-vn",
        output_file
    ]
    subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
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
    Creates blank audio of exact chunk length, then overlays SRT entries
    following the user's specific algorithm:
    - Slot = end_ms - start_ms
    - If slot < audio_length: speed up to fit, max speed 1.4. If still doesn't fit, clamp at 1.4.
    - If slot >= audio_length: keep original speed (no slowdown).
    - Overlay on blank audio without cutting off overlaps.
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

    for entry in sorted_entries:
        entry_id = entry.get("id", 1)
        text = entry.get("text", "").strip()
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

        # Algorithm speed calculation
        if slot_ms < audio_len_ms:
            # slot is smaller than audio length -> speed up
            ratio = audio_len_ms / float(slot_ms)
            # max speed is 1.4
            speed = min(ratio, 1.4)
            
            tempo_output = os.path.join(temp_dir, f"chunk_{chunk_index}_entry_{entry_id}_speed.wav")
            adjusted_path = adjust_audio_tempo(entry_tts_path, tempo_output, speed)
            processed_seg = AudioSegment.from_file(adjusted_path)
        else:
            # slot is bigger than or equal to audio length -> keep original speed
            processed_seg = audio_seg

        # Overlay without cutoff on overlap:
        # Extend canvas if the audio segment extends past the end of the current canvas
        end_pos_needed = start_ms + len(processed_seg)
        if end_pos_needed > len(canvas):
            extra_ms = end_pos_needed - len(canvas)
            canvas = canvas + AudioSegment.silent(duration=extra_ms, frame_rate=44100)

        # Overlay the entry audio at start_ms
        canvas = canvas.overlay(processed_seg, position=start_ms)

    # Maintain length integrity: pad or trim to exact target duration for chunk synchronization
    if len(canvas) < target_duration_ms:
        canvas = canvas + AudioSegment.silent(duration=target_duration_ms - len(canvas), frame_rate=44100)
    elif len(canvas) > target_duration_ms:
        canvas = canvas[:target_duration_ms]

    # Export final dubbed chunk audio
    canvas.export(output_dubbed_path, format="wav")
    return output_dubbed_path
