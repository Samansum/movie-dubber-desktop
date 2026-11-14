import os
import sys
import subprocess
from pathlib import Path
from typing import List, Optional

def _run_cmd(cmd: List[str], **kwargs) -> subprocess.CompletedProcess:
    """Runs a subprocess with BELOW_NORMAL_PRIORITY_CLASS on Windows so media playback is never starved."""
    if sys.platform == "win32":
        flags = kwargs.get("creationflags", 0)
        kwargs["creationflags"] = flags | subprocess.BELOW_NORMAL_PRIORITY_CLASS
    return subprocess.run(cmd, **kwargs)

def export_final_video(
    original_video_path: str,
    chunk_dubbed_paths: List[str],
    output_dir: str,
    output_filename: str,
    temp_dir: str,
    background_audio_path: Optional[str] = None
) -> str:
    """
    Concatenates all chunk dubbed audios into one continuous audio track,
    then combines it with the original video stream (and optional background audio)
    into the exported video file.
    """
    os.makedirs(output_dir, exist_ok=True)
    os.makedirs(temp_dir, exist_ok=True)

    if not chunk_dubbed_paths:
        raise ValueError("No dubbed chunk audios provided for export.")

    for path in chunk_dubbed_paths:
        if not os.path.exists(path):
            raise FileNotFoundError(f"Dubbed chunk audio not found: {path}")

    # Create concat list file
    concat_file_path = os.path.join(temp_dir, "concat_dubbed_chunks.txt")
    with open(concat_file_path, "w", encoding="utf-8") as f:
        for p in chunk_dubbed_paths:
            # ffmpeg concat demuxer requires forward slashes or escaped backslashes
            normalized_p = Path(p).as_posix()
            f.write(f"file '{normalized_p}'\n")

    # Combine dubbed chunk audios into a single full WAV
    full_dubbed_audio_path = os.path.join(temp_dir, "full_dubbed_audio.wav")
    concat_cmd = [
        "ffmpeg", "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", concat_file_path,
        "-c", "pcm_s16le",
        full_dubbed_audio_path
    ]
    _run_cmd(concat_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)

    # Ensure output filename has proper extension
    if not output_filename.lower().endswith((".mp4", ".mkv", ".mov")):
        ext = Path(original_video_path).suffix or ".mp4"
        output_filename = f"{output_filename}{ext}"

    final_output_path = os.path.join(output_dir, output_filename)

    # Check if background audio is provided and exists
    has_bg = background_audio_path and os.path.exists(background_audio_path) and os.path.getsize(background_audio_path) > 0

    if has_bg:
        print(f"Combining dubbed audio and background audio with video: {background_audio_path}")
        # Mux original video stream with mixed audio (dubbed speech + background audio)
        mux_cmd = [
            "ffmpeg", "-y",
            "-i", original_video_path,
            "-i", full_dubbed_audio_path,
            "-i", background_audio_path,
            "-filter_complex", "[1:a][2:a]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.98[aout]",
            "-map", "0:v:0",
            "-map", "[aout]",
            "-c:v", "copy",
            "-c:a", "aac",
            "-b:a", "192k",
            "-shortest",
            final_output_path
        ]
    else:
        print("Exporting video with dubbed audio only (background muted or not available).")
        # Mux original video stream with new dubbed audio stream only
        mux_cmd = [
            "ffmpeg", "-y",
            "-i", original_video_path,
            "-i", full_dubbed_audio_path,
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-c:v", "copy",
            "-c:a", "aac",
            "-b:a", "192k",
            "-shortest",
            final_output_path
        ]

    _run_cmd(mux_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)

    return final_output_path
