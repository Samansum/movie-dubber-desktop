import os
import re
import subprocess
from pathlib import Path
from typing import List, Dict, Any, Tuple

def get_media_duration(file_path: str) -> float:
    """Uses ffprobe to get precise duration in seconds."""
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        file_path
    ]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
        return float(res.stdout.strip())
    except Exception as e:
        print(f"Error getting media duration with ffprobe: {e}")
        return 0.0

def extract_audio(video_path: str, output_wav_path: str) -> str:
    """Extracts audio track from video as standard 44.1kHz stereo PCM WAV."""
    os.makedirs(os.path.dirname(output_wav_path), exist_ok=True)
    cmd = [
        "ffmpeg", "-y",
        "-i", video_path,
        "-vn",
        "-acodec", "pcm_s16le",
        "-ar", "44100",
        "-ac", "2",
        output_wav_path
    ]
    subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
    return output_wav_path

def detect_silence_intervals(
    wav_path: str,
    silence_thresh_db: float = -30.0,
    min_silence_sec: float = 0.5
) -> List[Tuple[float, float]]:
    """
    Uses ffmpeg silencedetect filter to find silence start and end intervals.
    Returns list of (start_sec, end_sec).
    """
    cmd = [
        "ffmpeg",
        "-i", wav_path,
        "-af", f"silencedetect=noise={silence_thresh_db}dB:d={min_silence_sec}",
        "-f", "null",
        "-"
    ]
    process = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    stderr_output = process.stderr

    silence_starts = []
    silence_ends = []
    
    # Example lines:
    # [silencedetect @ ...] silence_start: 24.32
    # [silencedetect @ ...] silence_end: 25.12 | silence_duration: 0.8
    for line in stderr_output.splitlines():
        start_match = re.search(r"silence_start:\s*([0-9.]+)", line)
        if start_match:
            silence_starts.append(float(start_match.group(1)))
        end_match = re.search(r"silence_end:\s*([0-9.]+)", line)
        if end_match:
            silence_ends.append(float(end_match.group(1)))

    intervals = []
    for s in silence_starts:
        # find matching end > s
        matching_ends = [e for e in silence_ends if e > s]
        if matching_ends:
            intervals.append((s, matching_ends[0]))
        else:
            intervals.append((s, s + min_silence_sec))

    return intervals

def chunk_audio_at_silence(
    wav_path: str,
    chunks_dir: str,
    target_chunk_sec: float = 420.0,  # ~7 minutes
    search_window_sec: float = 45.0,  # Search +/- 45 seconds around 7 minutes
    silence_thresh_db: float = -30.0,
    min_silence_sec: float = 0.5
) -> List[Dict[str, Any]]:
    """
    Chunks audio into roughly 7-minute segments, preferring cuts inside silence intervals.
    """
    os.makedirs(chunks_dir, exist_ok=True)
    total_duration = get_media_duration(wav_path)
    if total_duration <= 0.0:
        raise ValueError(f"Invalid audio duration for {wav_path}")

    # If the total duration is less than or around target chunk + search window, don't split
    if total_duration <= target_chunk_sec + search_window_sec:
        split_points = [0.0, total_duration]
    else:
        # Detect silences across the audio
        silences = detect_silence_intervals(wav_path, silence_thresh_db, min_silence_sec)
        
        split_points = [0.0]
        current_time = 0.0
        
        while current_time + target_chunk_sec < total_duration:
            ideal_cut = current_time + target_chunk_sec
            min_bound = ideal_cut - search_window_sec
            max_bound = ideal_cut + search_window_sec

            # Find silences whose midpoint falls within [min_bound, max_bound]
            candidates = []
            for s_start, s_end in silences:
                mid = (s_start + s_end) / 2.0
                if min_bound <= mid <= max_bound:
                    # Score candidate by closeness to ideal_cut and silence duration
                    duration = s_end - s_start
                    distance = abs(mid - ideal_cut)
                    candidates.append((distance, -duration, mid))

            if candidates:
                candidates.sort()
                best_cut = candidates[0][2]
            else:
                best_cut = ideal_cut

            # Ensure progress
            if best_cut <= current_time + 10.0:
                best_cut = current_time + target_chunk_sec

            if best_cut >= total_duration - 30.0:
                break

            split_points.append(best_cut)
            current_time = best_cut

        split_points.append(total_duration)

    # Now extract the chunks using ffmpeg
    chunks_metadata = []
    for i in range(len(split_points) - 1):
        start_t = split_points[i]
        end_t = split_points[i + 1]
        duration = end_t - start_t
        chunk_filename = f"chunk_{i}.wav"
        chunk_path = os.path.join(chunks_dir, chunk_filename)
        
        cmd = [
            "ffmpeg", "-y",
            "-ss", f"{start_t:.3f}",
            "-to", f"{end_t:.3f}",
            "-i", wav_path,
            "-c", "copy",
            chunk_path
        ]
        subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        
        chunks_metadata.append({
            "chunk_index": i,
            "subtitle_num": i + 1,
            "filename": chunk_filename,
            "filepath": chunk_path,
            "start_time": round(start_t, 3),
            "end_time": round(end_t, 3),
            "duration": round(duration, 3),
            "srt_filename": f"subtitle_{i + 1}.srt",
            "dubbed_audio_filename": f"dubbed_chunk_{i}.wav",
            "has_srt": False,
            "has_dubbed_audio": False,
            "entries_count": 0
        })

    return chunks_metadata
