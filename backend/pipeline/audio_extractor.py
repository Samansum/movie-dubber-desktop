import os
import re
import sys
import shutil
import subprocess
from pathlib import Path
from typing import List, Dict, Any, Tuple, Optional

def _run_cmd(cmd: List[str], **kwargs) -> subprocess.CompletedProcess:
    """Runs a subprocess with BELOW_NORMAL_PRIORITY_CLASS on Windows so media playback is never starved."""
    if sys.platform == "win32":
        flags = kwargs.get("creationflags", 0)
        kwargs["creationflags"] = flags | subprocess.BELOW_NORMAL_PRIORITY_CLASS
    return subprocess.run(cmd, **kwargs)

def get_media_duration(file_path: str) -> float:
    """Uses ffprobe to get precise duration in seconds."""
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        file_path
    ]
    try:
        res = _run_cmd(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
        return float(res.stdout.strip())
    except Exception as e:
        print(f"Error getting media duration with ffprobe: {e}")
        return 0.0

def extract_audio(video_path: str, output_wav_path: str) -> str:
    """Extracts audio track from video as standard 44.1kHz stereo PCM WAV."""
    os.makedirs(os.path.dirname(output_wav_path), exist_ok=True)
    cmd = [
        "ffmpeg", "-y",
        "-threads", "2",
        "-i", video_path,
        "-vn",
        "-acodec", "pcm_s16le",
        "-ar", "44100",
        "-ac", "2",
        output_wav_path
    ]
    _run_cmd(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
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
        "-threads", "2",
        "-i", wav_path,
        "-af", f"silencedetect=noise={silence_thresh_db}dB:d={min_silence_sec}",
        "-f", "null",
        "-"
    ]
    process = _run_cmd(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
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

    # Scale search window and tail merge threshold for smaller chunk lengths while preserving 7-min defaults
    effective_window = min(search_window_sec, target_chunk_sec * 0.15)
    tail_threshold = min(30.0, target_chunk_sec * 0.25)

    # If the total duration is less than or around target chunk + search window, don't split
    if total_duration <= target_chunk_sec + effective_window:
        split_points = [0.0, total_duration]
    else:
        # Detect silences across the audio
        silences = detect_silence_intervals(wav_path, silence_thresh_db, min_silence_sec)
        
        split_points = [0.0]
        current_time = 0.0
        
        while current_time + target_chunk_sec < total_duration:
            ideal_cut = current_time + target_chunk_sec
            min_bound = ideal_cut - effective_window
            max_bound = ideal_cut + effective_window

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

            if best_cut >= total_duration - tail_threshold:
                break

            split_points.append(best_cut)
            current_time = best_cut

        split_points.append(total_duration)

    # Now extract the chunks using ffmpeg (sample-accurate 44.1kHz PCM WAV cutting to ensure zero drift)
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
            "-t", f"{duration:.3f}",
            "-i", wav_path,
            "-c:a", "pcm_s16le",
            "-ar", "44100",
            "-ac", "2",
            chunk_path
        ]
        _run_cmd(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        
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

def get_demucs_device() -> str:
    """
    Determines whether Demucs can safely run on CUDA or must fall back to CPU.
    Validates by attempting a real tensor calculation on cuda:0; if the GPU
    architecture (e.g. sm_120 Blackwell) has no compiled kernels in the current
    PyTorch build, it catches RuntimeError/Exception and safely returns 'cpu'.
    """
    try:
        import torch
        if torch.cuda.is_available():
            t = torch.zeros(1, device="cuda")
            _ = t + 1
            return "cuda"
    except Exception as e:
        print(f"[Demucs] CUDA available check passed but tensor execution failed ({e}); falling back to CPU.")
    return "cpu"

def get_demucs_device_info() -> Dict[str, Any]:
    """
    Returns detailed info about device being used (device type, GPU model name, VRAM).
    """
    device = get_demucs_device()
    info = {"device": device, "device_name": "CPU", "vram_gb": 0.0}
    if device == "cuda":
        try:
            import torch
            info["device_name"] = torch.cuda.get_device_name(0)
            props = torch.cuda.get_device_properties(0)
            info["vram_gb"] = round(props.total_memory / (1024**3), 1)
        except Exception:
            info["device_name"] = "NVIDIA CUDA GPU"
    return info

def _read_log_tail(log_path: str, lines_count: int = 25) -> str:
    """Reads the last N lines of a log file for error reporting."""
    if not os.path.exists(log_path):
        return ""
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
            return "".join(lines[-lines_count:]).strip()
    except Exception:
        return ""

def _find_chunk_no_vocals(batch_out_dir: str, chunk_file: str) -> Optional[str]:
    """Finds no_vocals.wav for a given track inside Demucs output directory."""
    stem = Path(chunk_file).stem
    expected = os.path.join(batch_out_dir, "htdemucs", stem, "no_vocals.wav")
    if os.path.exists(expected):
        return expected
    for root, _, files in os.walk(batch_out_dir):
        if stem.lower() in root.lower():
            for f in files:
                if f.lower() == "no_vocals.wav":
                    return os.path.join(root, f)
    for root, _, files in os.walk(batch_out_dir):
        for f in files:
            if f.lower() == "no_vocals.wav":
                return os.path.join(root, f)
    return None

def _find_chunk_vocals(batch_out_dir: str, chunk_file: str) -> Optional[str]:
    """Finds vocals.wav (audio without background sound) for a given track inside Demucs output directory."""
    stem = Path(chunk_file).stem
    expected = os.path.join(batch_out_dir, "htdemucs", stem, "vocals.wav")
    if os.path.exists(expected):
        return expected
    for root, _, files in os.walk(batch_out_dir):
        if stem.lower() in root.lower():
            for f in files:
                if f.lower() == "vocals.wav":
                    return os.path.join(root, f)
    for root, _, files in os.walk(batch_out_dir):
        for f in files:
            if f.lower() == "vocals.wav":
                return os.path.join(root, f)
    return None

def _convert_to_pcm(input_wav: str, output_wav: str, max_duration: Optional[float] = None) -> None:
    """Standardizes audio as 44.1kHz 16-bit stereo PCM WAV, optionally trimmed to exact max_duration."""
    out_dir = os.path.dirname(output_wav)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    cmd = [
        "ffmpeg", "-y",
        "-threads", "2",
        "-i", input_wav,
    ]
    if max_duration is not None and max_duration > 0:
        cmd.extend(["-t", f"{max_duration:.3f}"])
    cmd.extend([
        "-acodec", "pcm_s16le",
        "-ar", "44100",
        "-ac", "2",
        output_wav
    ])
    _run_cmd(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)

def slice_audio_file(input_wav: str, slice_dir: str, slice_duration: float = 600.0) -> List[str]:
    """
    Slices an audio file into consecutive contiguous chunks of slice_duration seconds.
    Uses sample-accurate PCM WAV cutting to ensure zero drift.
    """
    total_dur = get_media_duration(input_wav)
    if total_dur <= 0:
        return [input_wav]

    os.makedirs(slice_dir, exist_ok=True)
    slice_paths = []
    start = 0.0
    idx = 0
    while start < total_dur:
        dur = min(slice_duration, total_dur - start)
        slice_path = os.path.join(slice_dir, f"slice_{idx:05d}.wav")
        cmd = [
            "ffmpeg", "-y",
            "-i", input_wav,
            "-ss", f"{start:.3f}",
            "-t", f"{dur:.3f}",
            "-c:a", "pcm_s16le",
            slice_path
        ]
        _run_cmd(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        slice_paths.append(slice_path)
        start += dur
        idx += 1
    return slice_paths

def extract_background_audio(
    input_audio_or_video_path: str,
    output_background_wav_path: str,
    output_no_background_wav_path: Optional[str] = None,
    temp_dir: Optional[str] = None,
    chunk_paths: Optional[List[str]] = None,
    chunk_durations: Optional[List[float]] = None,
    progress_callback: Optional[Any] = None,
    max_chunk_sec: float = 600.0,
    batch_size: int = 4
) -> str:
    """
    Extracts background sound (instrumental, effects, ambience without vocals)
    and audio without background sound (isolated vocals/speech)
    from video or audio file using Demucs.
    If the audio exceeds max_chunk_sec (~10 min) or chunk_paths is provided,
    it processes in chunks to prevent PyTorch tensor memory overflow (e.g. 34GB+),
    separates each chunk on GPU/CPU, and joins both background and no-background tracks seamlessly.
    """
    out_dir = os.path.dirname(output_background_wav_path)
    if not output_no_background_wav_path:
        output_no_background_wav_path = os.path.join(out_dir, "audio_without_background.wav") if out_dir else "audio_without_background.wav"

    bg_done = os.path.exists(output_background_wav_path) and os.path.getsize(output_background_wav_path) > 0
    no_bg_done = (not output_no_background_wav_path) or (
        os.path.exists(output_no_background_wav_path) and os.path.getsize(output_no_background_wav_path) > 0
    )
    if bg_done and no_bg_done:
        return output_background_wav_path

    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    temp_dir = temp_dir or (os.path.join(out_dir, "temp") if out_dir else "temp")
    if temp_dir:
        os.makedirs(temp_dir, exist_ok=True)
    bg_chunks_dir = os.path.join(temp_dir, "bg_chunks")
    os.makedirs(bg_chunks_dir, exist_ok=True)
    no_bg_chunks_dir = os.path.join(temp_dir, "no_bg_chunks")
    os.makedirs(no_bg_chunks_dir, exist_ok=True)

    # 1. Determine target chunks
    target_chunks: List[str] = []
    auto_slice_dir = None
    cleanup_input_wav = False
    clean_wav_input = input_audio_or_video_path

    if chunk_paths and len(chunk_paths) > 0 and all(os.path.exists(p) for p in chunk_paths):
        target_chunks = list(chunk_paths)
    else:
        if not input_audio_or_video_path.lower().endswith(".wav"):
            clean_wav_input = os.path.join(temp_dir, f"demucs_input_{os.getpid()}.wav")
            extract_audio(input_audio_or_video_path, clean_wav_input)
            cleanup_input_wav = True

        total_dur = get_media_duration(clean_wav_input)
        if total_dur <= max_chunk_sec:
            target_chunks = [clean_wav_input]
        else:
            print(f"[Demucs] Audio duration {total_dur:.1f}s exceeds chunk limit {max_chunk_sec}s; auto-slicing into {max_chunk_sec}s chunks to prevent tensor memory overflow...")
            auto_slice_dir = os.path.join(temp_dir, f"auto_slices_{os.getpid()}")
            target_chunks = slice_audio_file(clean_wav_input, auto_slice_dir, slice_duration=max_chunk_sec)

    total_chunks = len(target_chunks)
    dev_info = get_demucs_device_info()
    device = dev_info["device"]
    env = os.environ.copy()
    env["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"

    if device == "cuda":
        print(f"[Demucs] Starting background extraction on GPU '{dev_info['device_name']}' ({dev_info['vram_gb']} GB VRAM) for {total_chunks} chunk(s)...")
    else:
        print(f"[Demucs] Starting background extraction on CPU (multi-core) for {total_chunks} chunk(s)...")

    # Fast path: Single chunk
    if total_chunks == 1:
        chunk_file = target_chunks[0]
        demucs_out_dir = os.path.join(temp_dir, f"demucs_out_single_{os.getpid()}")
        demucs_log_path = os.path.join(temp_dir, f"demucs_single_{os.getpid()}.log")
        os.makedirs(demucs_out_dir, exist_ok=True)
        try:
            cmd = [
                sys.executable, "-m", "demucs.separate",
                "-n", "htdemucs",
                "-d", device,
                "--two-stems", "vocals",
                "-o", demucs_out_dir,
            ]
            if device == "cpu":
                cmd.extend(["--shifts", "0", "-j", "4"])
            cmd.append(chunk_file)

            with open(demucs_log_path, "w", encoding="utf-8") as log_f:
                res = _run_cmd(cmd, env=env, stdout=log_f, stderr=subprocess.STDOUT, text=True)

            if res.returncode != 0:
                error_tail = _read_log_tail(demucs_log_path)
                raise RuntimeError(f"Demucs separation failed with code {res.returncode}: {error_tail}")

            no_vocals_file = _find_chunk_no_vocals(demucs_out_dir, chunk_file)
            if not no_vocals_file or not os.path.exists(no_vocals_file):
                raise FileNotFoundError(f"Demucs failed to produce no_vocals.wav in {demucs_out_dir}")

            single_dur = chunk_durations[0] if (chunk_durations and len(chunk_durations) > 0) else None
            _convert_to_pcm(no_vocals_file, output_background_wav_path, max_duration=single_dur)

            vocals_file = _find_chunk_vocals(demucs_out_dir, chunk_file)
            if vocals_file and os.path.exists(vocals_file):
                if output_no_background_wav_path:
                    _convert_to_pcm(vocals_file, output_no_background_wav_path, max_duration=single_dur)
                    print(f"[Demucs] Successfully generated audio without background file: {output_no_background_wav_path}")
                if chunk_paths and len(chunk_paths) == 1:
                    chunk_no_bg = os.path.join(os.path.dirname(chunk_file), f"{Path(chunk_file).stem}_no_bg.wav")
                    _convert_to_pcm(vocals_file, chunk_no_bg, max_duration=single_dur)
            else:
                print(f"[Demucs] Warning: Demucs did not produce vocals.wav in {demucs_out_dir}")

            if progress_callback:
                progress_callback(1, 1, "Completed")
            print(f"[Demucs] Successfully generated background sound file: {output_background_wav_path}")
            return output_background_wav_path
        finally:
            if os.path.exists(demucs_log_path):
                try: os.remove(demucs_log_path)
                except Exception: pass
            if os.path.exists(demucs_out_dir):
                shutil.rmtree(demucs_out_dir, ignore_errors=True)
            shutil.rmtree(bg_chunks_dir, ignore_errors=True)
            shutil.rmtree(no_bg_chunks_dir, ignore_errors=True)
            if cleanup_input_wav and os.path.exists(clean_wav_input):
                try: os.remove(clean_wav_input)
                except Exception: pass

    # Multi-chunk processing:
    all_bg_chunk_paths = [os.path.join(bg_chunks_dir, f"bg_chunk_{i:05d}.wav") for i in range(total_chunks)]
    all_no_bg_chunk_paths = [os.path.join(no_bg_chunks_dir, f"no_bg_chunk_{i:05d}.wav") for i in range(total_chunks)]

    # Identify chunks that still need separation (resumes seamlessly if partially done)
    pending_items = []
    for idx, (chunk_file, bg_out_file, no_bg_out_file) in enumerate(zip(target_chunks, all_bg_chunk_paths, all_no_bg_chunk_paths)):
        bg_ok = os.path.exists(bg_out_file) and os.path.getsize(bg_out_file) > 0
        no_bg_ok = os.path.exists(no_bg_out_file) and os.path.getsize(no_bg_out_file) > 0
        if bg_ok and no_bg_ok:
            continue
        pending_items.append((idx, chunk_file, bg_out_file, no_bg_out_file))

    completed_count = total_chunks - len(pending_items)
    if progress_callback:
        progress_callback(completed_count, total_chunks, f"{completed_count}/{total_chunks} chunks ready")

    # Process pending chunks in batches of batch_size
    batch_idx = 0
    while batch_idx < len(pending_items):
        batch = pending_items[batch_idx : batch_idx + batch_size]
        batch_files = [item[1] for item in batch]
        batch_out_dir = os.path.join(temp_dir, f"demucs_out_b_{os.getpid()}")
        batch_log_path = os.path.join(temp_dir, f"demucs_b_{os.getpid()}.log")
        os.makedirs(batch_out_dir, exist_ok=True)

        cmd = [
            sys.executable, "-m", "demucs.separate",
            "-n", "htdemucs",
            "-d", device,
            "--two-stems", "vocals",
            "-o", batch_out_dir,
        ]
        if device == "cpu":
            cmd.extend(["--shifts", "0", "-j", "4"])
        cmd.extend(batch_files)

        batch_str = f"{batch[0][0] + 1}-{batch[-1][0] + 1}" if len(batch) > 1 else f"{batch[0][0] + 1}"
        print(f"[Demucs] Separating chunk(s) {batch_str} of {total_chunks}...")

        try:
            with open(batch_log_path, "w", encoding="utf-8") as log_f:
                res = _run_cmd(cmd, env=env, stdout=log_f, stderr=subprocess.STDOUT, text=True)

            if res.returncode != 0:
                error_tail = _read_log_tail(batch_log_path)
                raise RuntimeError(f"Demucs failed on chunk(s) {batch_str}: {error_tail}")

            # For each item in batch, extract its no_vocals.wav and vocals.wav
            for idx, chunk_file, bg_out_file, no_bg_out_file in batch:
                chunk_stem = Path(chunk_file).stem
                no_vocals = _find_chunk_no_vocals(batch_out_dir, chunk_file)
                if not no_vocals or not os.path.exists(no_vocals):
                    raise FileNotFoundError(f"Could not find no_vocals.wav for chunk {chunk_stem} in {batch_out_dir}")

                item_dur = chunk_durations[idx] if (chunk_durations and idx < len(chunk_durations)) else None
                _convert_to_pcm(no_vocals, bg_out_file, max_duration=item_dur)

                vocals = _find_chunk_vocals(batch_out_dir, chunk_file)
                if vocals and os.path.exists(vocals):
                    _convert_to_pcm(vocals, no_bg_out_file, max_duration=item_dur)
                    if chunk_paths and len(chunk_paths) == total_chunks:
                        chunk_no_bg = os.path.join(os.path.dirname(chunk_file), f"{chunk_stem}_no_bg.wav")
                        _convert_to_pcm(vocals, chunk_no_bg, max_duration=item_dur)
                else:
                    print(f"[Demucs] Warning: Could not find vocals.wav for chunk {chunk_stem} in {batch_out_dir}")

                completed_count += 1
                if progress_callback:
                    pct = round((completed_count / total_chunks) * 100, 1)
                    progress_callback(completed_count, total_chunks, f"{completed_count}/{total_chunks} ({pct}%)")

        finally:
            if os.path.exists(batch_log_path):
                try: os.remove(batch_log_path)
                except Exception: pass
            if os.path.exists(batch_out_dir):
                shutil.rmtree(batch_out_dir, ignore_errors=True)

        batch_idx += batch_size

    # Verify all bg chunks exist
    for idx, bg_f in enumerate(all_bg_chunk_paths):
        if not os.path.exists(bg_f) or os.path.getsize(bg_f) == 0:
            raise FileNotFoundError(f"Missing background audio chunk {idx}: {bg_f}")

    # Concatenate all background chunks
    print(f"[Demucs] Concatenating {total_chunks} background audio chunks into final output...")
    concat_list_file = os.path.join(temp_dir, f"concat_bg_{os.getpid()}.txt")
    try:
        with open(concat_list_file, "w", encoding="utf-8") as f:
            for p in all_bg_chunk_paths:
                escaped = os.path.abspath(p).replace("\\", "/")
                f.write(f"file '{escaped}'\n")

        concat_cmd = [
            "ffmpeg", "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", concat_list_file,
            "-c", "copy",
            output_background_wav_path
        ]
        _run_cmd(concat_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        print(f"[Demucs] Successfully assembled background audio: {output_background_wav_path}")
    finally:
        if os.path.exists(concat_list_file):
            try: os.remove(concat_list_file)
            except Exception: pass

    # Concatenate all audio without background chunks
    if output_no_background_wav_path:
        has_all_no_bg = all(os.path.exists(p) and os.path.getsize(p) > 0 for p in all_no_bg_chunk_paths)
        if has_all_no_bg:
            print(f"[Demucs] Concatenating {total_chunks} audio without background chunks into final output...")
            concat_no_bg_list_file = os.path.join(temp_dir, f"concat_no_bg_{os.getpid()}.txt")
            try:
                with open(concat_no_bg_list_file, "w", encoding="utf-8") as f:
                    for p in all_no_bg_chunk_paths:
                        escaped = os.path.abspath(p).replace("\\", "/")
                        f.write(f"file '{escaped}'\n")

                concat_cmd = [
                    "ffmpeg", "-y",
                    "-f", "concat",
                    "-safe", "0",
                    "-i", concat_no_bg_list_file,
                    "-c", "copy",
                    output_no_background_wav_path
                ]
                _run_cmd(concat_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
                print(f"[Demucs] Successfully assembled audio without background: {output_no_background_wav_path}")
            finally:
                if os.path.exists(concat_no_bg_list_file):
                    try: os.remove(concat_no_bg_list_file)
                    except Exception: pass
        else:
            print(f"[Demucs] Warning: Not all audio without background chunks were created; skipping concatenation.")

    # Clean up temporary background chunks, audio without background chunks, and auto slices
    shutil.rmtree(bg_chunks_dir, ignore_errors=True)
    shutil.rmtree(no_bg_chunks_dir, ignore_errors=True)
    if auto_slice_dir and os.path.exists(auto_slice_dir):
        shutil.rmtree(auto_slice_dir, ignore_errors=True)
    if cleanup_input_wav and os.path.exists(clean_wav_input):
        try: os.remove(clean_wav_input)
        except Exception: pass

    return output_background_wav_path

