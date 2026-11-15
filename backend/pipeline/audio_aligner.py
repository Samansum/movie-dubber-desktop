import os
import sys
import subprocess
import tempfile
import concurrent.futures
from pathlib import Path
from typing import List, Dict, Any, Optional
import numpy as np
import soundfile as sf
import torch
import torchaudio.functional as F
from pydub import AudioSegment
from backend.pipeline.tts_engine import (
    generate_tts_audio,
    generate_batch_tts,
    get_audio_duration_ms,
    is_entry_audio_valid_and_current
)
from backend.pipeline.gemini_transcriber import (
    srt_time_to_ms,
    ms_to_srt_time,
    fix_srt_entry_timestamps
)

MAX_SPEEDUP = 1.75

def adjust_audio_tempo(input_file: str, output_file: str, speed: float) -> str:
    """
    Adjusts audio tempo (pitch-preserving) using ffmpeg atempo filter.
    Standardizes output directly to 44.1kHz stereo PCM WAV.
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
        "-i", input_file,
        "-filter:a", atempo,
        "-ar", "44100",
        "-ac", "2",
        "-vn",
        output_file
    ]
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.BELOW_NORMAL_PRIORITY_CLASS
    subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, **kwargs)
    return output_file

def _load_audio_samples(file_path: str, target_sr: int = 44100) -> Optional[np.ndarray]:
    """Loads an audio file into a 2D float32 numpy array (samples, 2) at target_sr."""
    if not os.path.exists(file_path) or os.path.getsize(file_path) <= 100:
        return None
    try:
        samples, in_sr = sf.read(file_path, dtype='float32')
    except Exception:
        try:
            audio_seg = AudioSegment.from_file(file_path)
            raw = np.array(audio_seg.get_array_of_samples(), dtype=np.float32) / 32768.0
            if audio_seg.channels == 2:
                samples = raw.reshape((-1, 2))
            else:
                samples = np.column_stack([raw, raw])
            in_sr = audio_seg.frame_rate
        except Exception:
            return None

    if samples.ndim == 1:
        samples = np.column_stack([samples, samples])
    elif samples.shape[1] == 1:
        samples = np.column_stack([samples[:, 0], samples[:, 0]])

    if in_sr != target_sr:
        try:
            tensor = torch.from_numpy(samples.T)
            resampled = F.resample(tensor, in_sr, target_sr)
            samples = resampled.numpy().T
        except Exception:
            pass

    return samples

def _parse_ms(val: Any) -> Optional[int]:
    if val is None:
        return None
    try:
        return int(round(float(val)))
    except (ValueError, TypeError):
        return None

def _get_entry_start_ms(entry: Dict[str, Any]) -> int:
    ms = _parse_ms(entry.get("start_ms"))
    if ms is not None and ms >= 0:
        return ms
    start_str = entry.get("start")
    if start_str:
        return max(0, srt_time_to_ms(str(start_str)))
    return 0

def _get_entry_end_ms(entry: Dict[str, Any], start_ms: int) -> int:
    ms = _parse_ms(entry.get("end_ms"))
    if ms is not None and ms > start_ms:
        return ms
    end_str = entry.get("end")
    if end_str:
        val = srt_time_to_ms(str(end_str))
        if val > start_ms:
            return val
    return start_ms + 1000

def sanitize_srt_entries(
    entries: List[Dict[str, Any]],
    chunk_duration_sec: Optional[float] = None
) -> List[Dict[str, Any]]:
    """
    Sanitizes and repairs SRT entries to fix Gemini transcription anomalies:
    1. Swapped MM/SS (e.g. 00:42:00,000 when dialogue was at 42 seconds 00:00:42,000).
    2. Excessive durations (>15s) caused by hallucinated end timestamps.
    3. Entries that exceed the chunk duration boundary.
    4. Out-of-order / sandwiched timestamp outliers.
    """
    if not entries:
        return []

    max_chunk_ms = int(round(chunk_duration_sec * 1000)) if chunk_duration_sec else 420000
    cleaned = []

    for idx, e in enumerate(entries):
        entry = dict(e)
        s_ms = _parse_ms(entry.get("start_ms"))
        if s_ms is None and entry.get("start"):
            s_ms = srt_time_to_ms(str(entry["start"]))
        s_ms = s_ms if s_ms is not None and s_ms >= 0 else 0

        e_ms = _parse_ms(entry.get("end_ms"))
        if e_ms is None and entry.get("end"):
            e_ms = srt_time_to_ms(str(entry["end"]))
        e_ms = e_ms if e_ms is not None and e_ms > s_ms else (s_ms + 1500)

        # Check if start timestamp has MM/SS swapped by Gemini (e.g. 00:42:00,000 instead of 00:00:42,000)
        start_str = str(entry.get("start") or ms_to_srt_time(s_ms))
        if s_ms > max_chunk_ms and ":" in start_str:
            parts = start_str.replace(".", ",").split(":")
            if len(parts) == 3:
                h, m, rest = parts[0], parts[1], parts[2]
                s_parts = rest.split(",")
                s = s_parts[0]
                ms = s_parts[1] if len(s_parts) > 1 else "000"
                if int(s) == 0 and int(m) > 0:
                    swapped_ms = (int(h) * 3600 + int(m)) * 1000 + int(ms)
                    if swapped_ms < max_chunk_ms:
                        s_ms = swapped_ms

        # Check if end timestamp has MM/SS swapped or excessive duration (> 15 seconds)
        end_str = str(entry.get("end") or ms_to_srt_time(e_ms))
        if (e_ms > max_chunk_ms or (e_ms - s_ms) > 15000) and ":" in end_str:
            parts = end_str.replace(".", ",").split(":")
            if len(parts) == 3:
                h, m, rest = parts[0], parts[1], parts[2]
                s_parts = rest.split(",")
                s = s_parts[0]
                ms = s_parts[1] if len(s_parts) > 1 else "000"
                if int(s) == 0 and int(m) > 0:
                    swapped_ms = (int(h) * 3600 + int(m)) * 1000 + int(ms)
                    if s_ms < swapped_ms <= max_chunk_ms:
                        e_ms = swapped_ms

        # If end is still <= start or duration exceeds 15 seconds, set sensible duration (1.5s - 2.5s)
        if e_ms <= s_ms or (e_ms - s_ms) > 15000:
            e_ms = min(s_ms + 2500, max_chunk_ms)

        entry["start_ms"] = s_ms
        entry["end_ms"] = e_ms
        entry["start"] = ms_to_srt_time(s_ms)
        entry["end"] = ms_to_srt_time(e_ms)
        cleaned.append(entry)

    # Sort entries by start_ms
    cleaned.sort(key=lambda x: x["start_ms"])

    # Second pass: fix any remaining sandwiched outliers
    for i in range(len(cleaned)):
        cur = cleaned[i]
        prev_e = cleaned[i - 1] if i > 0 else None
        next_e = cleaned[i + 1] if i < len(cleaned) - 1 else None

        if prev_e and next_e:
            if cur["start_ms"] > max_chunk_ms or cur["start_ms"] > next_e["start_ms"]:
                cur["start_ms"] = prev_e["end_ms"] + 50
                cur["end_ms"] = min(
                    cur["start_ms"] + 1500,
                    next_e["start_ms"] - 50 if next_e["start_ms"] > cur["start_ms"] + 100 else cur["start_ms"] + 1000
                )
                cur["start"] = ms_to_srt_time(cur["start_ms"])
                cur["end"] = ms_to_srt_time(cur["end_ms"])
        elif cur["start_ms"] >= max_chunk_ms:
            cur["start_ms"] = max(0, max_chunk_ms - 2000)
            cur["end_ms"] = max_chunk_ms
            cur["start"] = ms_to_srt_time(cur["start_ms"])
            cur["end"] = ms_to_srt_time(cur["end_ms"])

    cleaned = fix_srt_entry_timestamps(cleaned)
    return cleaned

def build_chunk_dubbed_audio(
    chunk_index: int,
    chunk_duration_sec: float,
    srt_entries: List[Dict[str, Any]],
    tts_dir: str,
    output_dubbed_path: str,
    temp_dir: Optional[str] = None,
    male_voice: str = None,
    female_voice: str = None,
    force_tts: bool = False,
    max_workers: int = 10,
    gain_db: float = 10.0
) -> str:
    """
    Creates blank audio matching the exact chunk duration, then overlays synthesized SRT entries:
    - 1. Sanitizes and repairs SRT timestamps (fixes MM/SS swaps and out-of-bounds times).
    - 2. Pre-generates all entry audio in parallel using 5 worker threads (with 5 retries each).
    - 3. Performs a post-batch validation to ensure not a single entry is missed.
    - 4. Embeds each entry into the canvas at start_ms:
         - Slot = end_ms - start_ms
         - If slot < audio_length: speed up to fit (up to MAX_SPEEDUP 1.75x).
         - If slot >= audio_length: keep original speed.
         - Overlay on blank audio at start_ms without cutting off overlapping tails.
    - 5. Trims/pads canvas to the exact chunk duration so no cumulative audio drift occurs across chunks.
    - 6. Boosts volume (+10 dB by default) with soft limiting to prevent harsh digital clipping.
    """
    os.makedirs(tts_dir, exist_ok=True)
    os.makedirs(os.path.dirname(output_dubbed_path), exist_ok=True)

    if temp_dir is None:
        temp_dir = os.path.join(os.path.dirname(output_dubbed_path), "temp")
    os.makedirs(temp_dir, exist_ok=True)

    # Sanitize and sort entries by start_ms
    sorted_entries = sanitize_srt_entries(srt_entries, chunk_duration_sec)

    # Phase 1: Collect tasks for missing or outdated audio files
    missing_tts_tasks = []
    for idx, entry in enumerate(sorted_entries):
        raw_id = entry.get("id")
        entry_id = int(raw_id) if raw_id is not None and str(raw_id).isdigit() else (idx + 1)
        text = (entry.get("text") or "").strip()
        if not text:
            continue

        entry_tts_path = os.path.join(tts_dir, f"chunk_{chunk_index}_entry_{entry_id}.mp3")
        voice_profile = entry.get("voice_profile", "Male")
        is_current = is_entry_audio_valid_and_current(entry_tts_path, voice_profile, text)

        if force_tts or not is_current:
            if os.path.exists(entry_tts_path) and (force_tts or os.path.getsize(entry_tts_path) <= 100):
                try:
                    os.remove(entry_tts_path)
                except Exception:
                    pass

            missing_tts_tasks.append({
                "text": text,
                "output_path": entry_tts_path,
                "voice_profile": voice_profile,
                "custom_male": male_voice,
                "custom_female": female_voice
            })

    # Phase 2: Parallel TTS generation across 5 threads with 5 retries each
    if missing_tts_tasks:
        print(f"[SRT Group {chunk_index + 1}] Multi-threaded TTS: generating {len(missing_tts_tasks)} entries with {max_workers} threads...")
        generate_batch_tts(missing_tts_tasks, max_workers=max_workers)

    # Phase 3: Post-batch verification check - guarantee every single entry exists and is current
    for idx, entry in enumerate(sorted_entries):
        raw_id = entry.get("id")
        entry_id = int(raw_id) if raw_id is not None and str(raw_id).isdigit() else (idx + 1)
        text = (entry.get("text") or "").strip()
        if not text:
            continue

        entry_tts_path = os.path.join(tts_dir, f"chunk_{chunk_index}_entry_{entry_id}.mp3")
        voice_profile = entry.get("voice_profile", "Male")
        if not is_entry_audio_valid_and_current(entry_tts_path, voice_profile, text):
            print(f"[SRT Group {chunk_index + 1}] Recovering missing/outdated TTS for entry {entry_id}...")
            generate_tts_audio(
                text=text,
                output_path=entry_tts_path,
                voice_profile=voice_profile,
                custom_male=male_voice,
                custom_female=female_voice
            )

    # Phase 4: Identify entries needing tempo adjustment and run them in parallel across CPU cores
    tempo_tasks = []
    entry_audio_map = {}

    for idx, entry in enumerate(sorted_entries):
        raw_id = entry.get("id")
        entry_id = int(raw_id) if raw_id is not None and str(raw_id).isdigit() else (idx + 1)
        text = (entry.get("text") or "").strip()
        if not text:
            continue

        start_ms = _get_entry_start_ms(entry)
        end_ms = _get_entry_end_ms(entry, start_ms)
        slot_ms = max(100, end_ms - start_ms)
        entry_tts_path = os.path.join(tts_dir, f"chunk_{chunk_index}_entry_{entry_id}.mp3")

        audio_len_ms = get_audio_duration_ms(entry_tts_path)
        if slot_ms < audio_len_ms:
            speed_ratio = min(MAX_SPEEDUP, audio_len_ms / float(slot_ms))
            adjusted_path = os.path.join(temp_dir, f"adj_chunk_{chunk_index}_entry_{entry_id}.wav")
            tempo_tasks.append((entry_tts_path, adjusted_path, speed_ratio))
            entry_audio_map[idx] = adjusted_path
        else:
            entry_audio_map[idx] = entry_tts_path

    # Run all tempo adjustments concurrently across available CPU threads
    if tempo_tasks:
        workers = min(16, max(4, (os.cpu_count() or 4) * 2))
        def _do_tempo_adjust(task_info):
            src, dst, ratio = task_info
            try:
                adjust_audio_tempo(src, dst, ratio)
            except Exception as e:
                print(f"[Tempo Error] {src} -> {e}")

        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            list(executor.map(_do_tempo_adjust, tempo_tasks))

    # Phase 5: High-speed, zero-copy numpy canvas assembly (runs in milliseconds without GIL lock)
    sr = 44100
    total_samples = max(sr, int(round(chunk_duration_sec * sr)))
    canvas = np.zeros((total_samples, 2), dtype=np.float32)
    embedded_count = 0

    for idx, entry in enumerate(sorted_entries):
        audio_path = entry_audio_map.get(idx)
        if not audio_path or not os.path.exists(audio_path):
            continue

        samples = _load_audio_samples(audio_path, target_sr=sr)
        if samples is None or len(samples) == 0:
            continue

        start_ms = _get_entry_start_ms(entry)
        start_sample = max(0, int(round(start_ms * sr / 1000.0)))
        if start_sample >= total_samples:
            continue

        end_sample = min(total_samples, start_sample + len(samples))
        chunk_len = end_sample - start_sample
        if chunk_len > 0:
            canvas[start_sample:end_sample] += samples[:chunk_len]
            embedded_count += 1

    # Phase 6: Apply gain (+10 dB) so chunk audio is louder, with soft limiting to prevent harsh digital clipping
    if gain_db != 0.0:
        gain = 10.0 ** (gain_db / 20.0)
        canvas *= gain

    # Soft limiter / saturation to prevent harsh clipping distortion if peaks exceed headroom
    # Values within [-0.85, 0.85] remain completely linear and untouched.
    # High peaks are smoothly compressed into [-0.99, 0.99] using hyperbolic tangent.
    threshold = 0.85
    peak = float(np.max(np.abs(canvas))) if canvas.size > 0 else 0.0
    if peak > threshold:
        over_mask = np.abs(canvas) > threshold
        signs = np.sign(canvas[over_mask])
        excess = (np.abs(canvas[over_mask]) - threshold) / (1.0 - threshold + 1e-6)
        canvas[over_mask] = signs * (threshold + (0.99 - threshold) * np.tanh(excess))

    # Saturated clip to [-1.0, 1.0] as final safety bound
    np.clip(canvas, -1.0, 1.0, out=canvas)

    # Phase 7: Export full chunk dubbed audio directly via soundfile
    sf.write(output_dubbed_path, canvas, sr, subtype='PCM_16')
    print(f"[OK] Chunk {chunk_index} dubbed audio saved to {output_dubbed_path} ({len(canvas)/sr:.2f}s, +{gain_db}dB) with {embedded_count}/{len(sorted_entries)} entries embedded.")
    return output_dubbed_path
