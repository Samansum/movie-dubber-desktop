import concurrent.futures
import os
import wave
from typing import List, Dict, Any, Optional

import numpy as np

from backend.pipeline.tts_engine import (
    SAMPLE_RATE,
    decode_to_pcm,
    find_ffmpeg,
    generate_batch_tts,
    generate_tts_audio,
    is_entry_audio_valid_and_current,
)
from backend.pipeline.voxcpm_engine import (
    generate_voxcpm_audio,
    is_voxcpm_character_tag,
    list_character_voices,
)
from backend.pipeline.gemini_transcriber import (
    fix_srt_entry_timestamps,
    ms_to_srt_time,
    srt_time_to_ms,
)
from backend.pipeline.voice_effects import (
    apply_voice_effect,
    extract_effect_tag,
    get_effect_channels,
    normalize_voice_effect,
)

MAX_SPEEDUP = 1.75


def adjust_audio_tempo(input_file: str, output_file: str, speed: float) -> str:
    """
    Adjusts audio tempo (pitch-preserving) using ffmpeg atempo filter,
    outputting 24kHz mono 16-bit raw PCM.
    """
    speed = max(1.0, min(MAX_SPEEDUP, speed))
    if abs(speed - 1.0) < 0.01:
        return input_file

    ffmpeg = find_ffmpeg()
    decode_to_pcm(ffmpeg, input_file, output_file, speed=speed)
    return output_file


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
    chunk_duration_sec: Optional[float] = None,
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

    for e in entries:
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
                    next_e["start_ms"] - 50 if next_e["start_ms"] > cur["start_ms"] + 100 else cur["start_ms"] + 1000,
                )
                cur["start"] = ms_to_srt_time(cur["start_ms"])
                cur["end"] = ms_to_srt_time(cur["end_ms"])
        elif cur["start_ms"] >= max_chunk_ms:
            cur["start_ms"] = max(0, max_chunk_ms - 2000)
            cur["end_ms"] = max_chunk_ms
            cur["start"] = ms_to_srt_time(cur["start_ms"])
            cur["end"] = ms_to_srt_time(cur["end_ms"])

    return fix_srt_entry_timestamps(cleaned)


def _entry_id_for(entry: Dict[str, Any], idx: int) -> int:
    raw_id = entry.get("id")
    return int(raw_id) if raw_id is not None and str(raw_id).isdigit() else (idx + 1)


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
    gain_db: float = 10.0,
    tts_engine: str = "edge-tts",
    default_character: Optional[str] = None,
) -> str:
    """
    Creates blank audio matching the exact chunk duration, then overlays synthesized SRT entries
    using the fast 24kHz raw-PCM pipeline inspired by Tools/srt-to-audio.py:
    1. Sanitizes and repairs SRT timestamps.
    2. Pre-generates missing/outdated entry MP3s and decodes them to 24kHz mono s16le PCM in parallel.
    3. Ensures every cached entry also has an up-to-date PCM file (decoded in parallel).
    4. Checks durations directly from PCM byte length (zero subprocesses) and runs parallel
       ffmpeg atempo adjustments only for clips exceeding their subtitle slot (up to MAX_SPEEDUP).
    5. Assembles the timeline via direct numpy int16 -> float32 array addition at 24kHz.
    6. Applies gain_db (+10 dB by default) with soft tanh limiting and writes PCM_16 WAV via wave.
    """
    os.makedirs(tts_dir, exist_ok=True)
    os.makedirs(os.path.dirname(output_dubbed_path), exist_ok=True)

    if temp_dir is None:
        temp_dir = os.path.join(os.path.dirname(output_dubbed_path), "temp")
    os.makedirs(temp_dir, exist_ok=True)

    ffmpeg = find_ffmpeg()
    sorted_entries = sanitize_srt_entries(srt_entries, chunk_duration_sec)

    # Phase 1: Collect tasks for missing or outdated audio files
    known_characters = list_character_voices()
    edge_tasks = []
    voxcpm_tasks = []
    entry_paths: Dict[int, tuple[str, str]] = {}  # idx -> (mp3_path, pcm_path)

    for idx, entry in enumerate(sorted_entries):
        text = (entry.get("text") or "").strip()
        if not text:
            continue

        entry_id = _entry_id_for(entry, idx)
        entry_tts_path = os.path.join(tts_dir, f"chunk_{chunk_index}_entry_{entry_id}.mp3")
        entry_pcm_path = os.path.join(temp_dir, f"chunk_{chunk_index}_entry_{entry_id}.pcm")
        entry_paths[idx] = (entry_tts_path, entry_pcm_path)

        voice_profile = entry.get("voice_profile", "Male")
        voice_effect = normalize_voice_effect(entry.get("voice_effect") or extract_effect_tag(text))
        is_current = is_entry_audio_valid_and_current(
            entry_tts_path, voice_profile, text, voice_effect=voice_effect
        )

        if force_tts or not is_current:
            if os.path.exists(entry_tts_path) and (force_tts or os.path.getsize(entry_tts_path) <= 100):
                try:
                    os.remove(entry_tts_path)
                except Exception:
                    pass
            if os.path.exists(entry_pcm_path):
                try:
                    os.remove(entry_pcm_path)
                except Exception:
                    pass

            task = {
                "text": text,
                "output_path": entry_tts_path,
                "pcm_path": entry_pcm_path,
                "voice_profile": voice_profile,
                "voice_effect": voice_effect,
                "custom_male": male_voice,
                "custom_female": female_voice,
                "char_tag": is_voxcpm_character_tag(text, voice_profile, known_characters),
            }
            if task["char_tag"]:
                voxcpm_tasks.append(task)
            else:
                edge_tasks.append(task)

    # Phase 2: TTS generation + immediate PCM decode
    if edge_tasks:
        print(f"[SRT Group {chunk_index + 1}] Multi-threaded Edge-TTS: generating {len(edge_tasks)} entries with {max_workers} threads...")
        generate_batch_tts(edge_tasks, max_workers=max_workers)

    if voxcpm_tasks:
        print(f"[SRT Group {chunk_index + 1}] Single-threaded VoxCPM2 TTS: generating {len(voxcpm_tasks)} entries sequentially...")
        for seq_idx, task in enumerate(voxcpm_tasks, start=1):
            print(f"[SRT Group {chunk_index + 1}] VoxCPM2 entry {seq_idx}/{len(voxcpm_tasks)} ({task['char_tag']})...")
            generate_voxcpm_audio(
                text=task["text"],
                output_path=task["output_path"],
                voice_profile=task.get("voice_profile", "Male"),
                default_character=task.get("char_tag") or default_character,
                pcm_path=task.get("pcm_path"),
                voice_effect=task.get("voice_effect"),
            )

    # Phase 3: Post-batch verification & parallel PCM decode for any cached MP3s missing fresh PCM
    decode_tasks = []
    for idx, entry in enumerate(sorted_entries):
        if idx not in entry_paths:
            continue
        entry_tts_path, entry_pcm_path = entry_paths[idx]
        text = (entry.get("text") or "").strip()
        voice_profile = entry.get("voice_profile", "Male")
        voice_effect = normalize_voice_effect(entry.get("voice_effect") or extract_effect_tag(text))

        if not is_entry_audio_valid_and_current(entry_tts_path, voice_profile, text, voice_effect=voice_effect):
            entry_id = _entry_id_for(entry, idx)
            print(f"[SRT Group {chunk_index + 1}] Recovering missing/outdated TTS for entry {entry_id}...")
            char_tag = is_voxcpm_character_tag(text, voice_profile, known_characters)
            if char_tag:
                generate_voxcpm_audio(
                    text=text,
                    output_path=entry_tts_path,
                    voice_profile=voice_profile,
                    default_character=char_tag,
                    pcm_path=entry_pcm_path,
                    voice_effect=voice_effect,
                )
            else:
                generate_tts_audio(
                    text=text,
                    output_path=entry_tts_path,
                    voice_profile=voice_profile,
                    custom_male=male_voice,
                    custom_female=female_voice,
                    pcm_path=entry_pcm_path,
                    voice_effect=voice_effect,
                )

        need_decode = (
            not os.path.exists(entry_pcm_path)
            or os.path.getsize(entry_pcm_path) == 0
            or os.path.getmtime(entry_pcm_path) < os.path.getmtime(entry_tts_path)
        )
        if need_decode and os.path.exists(entry_tts_path) and os.path.getsize(entry_tts_path) > 100:
            decode_tasks.append((entry_tts_path, entry_pcm_path))

    if decode_tasks:
        workers = min(16, max(4, (os.cpu_count() or 4) * 2))

        def _do_decode(pair):
            src, dst = pair
            try:
                decode_to_pcm(ffmpeg, src, dst)
            except Exception as e:
                print(f"[Decode Error] {src} -> {e}")

        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            list(executor.map(_do_decode, decode_tasks))

    # Phase 4: Instant PCM duration check & parallel tempo + voice effect processing
    fx_tasks = []
    # idx -> (pcm_path, channels)
    final_pcm_map: Dict[int, tuple[str, int]] = {}

    for idx, entry in enumerate(sorted_entries):
        if idx not in entry_paths:
            continue
        entry_tts_path, entry_pcm_path = entry_paths[idx]
        if not os.path.exists(entry_pcm_path) or os.path.getsize(entry_pcm_path) == 0:
            continue

        start_ms = _get_entry_start_ms(entry)
        end_ms = _get_entry_end_ms(entry, start_ms)
        slot_sec = max(0.1, (end_ms - start_ms) / 1000.0)
        duration_sec = (os.path.getsize(entry_pcm_path) // 2) / float(SAMPLE_RATE)

        speed_ratio = min(MAX_SPEEDUP, duration_sec / slot_sec) if duration_sec > slot_sec else 1.0
        text = (entry.get("text") or "").strip()
        voice_effect = normalize_voice_effect(entry.get("voice_effect") or extract_effect_tag(text))

        if speed_ratio > 1.01 or voice_effect != "none":
            entry_id = _entry_id_for(entry, idx)
            adj_pcm_path = os.path.join(temp_dir, f"adj_chunk_{chunk_index}_entry_{entry_id}.pcm")
            out_channels = get_effect_channels(voice_effect)
            fx_tasks.append((entry_tts_path, adj_pcm_path, speed_ratio, voice_effect, idx, entry_pcm_path))
            final_pcm_map[idx] = (adj_pcm_path, out_channels)
        else:
            final_pcm_map[idx] = (entry_pcm_path, 1)

    if fx_tasks:
        workers = min(16, max(4, (os.cpu_count() or 4) * 2))

        def _do_speed_and_effect(task_info):
            src, dst, ratio, effect, idx_key, fallback_pcm = task_info
            try:
                if effect != "none":
                    apply_voice_effect(ffmpeg, src, dst, effect, SAMPLE_RATE, speed=ratio)
                else:
                    decode_to_pcm(ffmpeg, src, dst, speed=ratio)
            except Exception as e:
                print(f"[Tempo/Effect Error] {src} ({effect}, {ratio:.2f}x) -> {e}")
                final_pcm_map[idx_key] = (fallback_pcm, 1)

        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            list(executor.map(_do_speed_and_effect, fx_tasks))

    # Phase 5: High-speed numpy timeline assembly at native 24kHz stereo (supports stereo effects like crowd)
    total_samples = max(SAMPLE_RATE, int(round(chunk_duration_sec * SAMPLE_RATE)))
    canvas = np.zeros((total_samples, 2), dtype=np.float32)
    embedded_count = 0

    for idx, entry in enumerate(sorted_entries):
        pcm_info = final_pcm_map.get(idx)
        if not pcm_info:
            continue
        pcm_path, channels = pcm_info
        if not pcm_path or not os.path.exists(pcm_path):
            continue

        raw_samples = np.fromfile(pcm_path, dtype=np.int16)
        if raw_samples.size == 0:
            continue

        if channels == 2:
            frame_count = raw_samples.size // 2
            if frame_count == 0:
                continue
            samples = raw_samples[: frame_count * 2].reshape(frame_count, 2).astype(np.float32) / 32768.0
        else:
            samples = raw_samples.astype(np.float32) / 32768.0

        start_ms = _get_entry_start_ms(entry)
        start_sample = max(0, int(round(start_ms * SAMPLE_RATE / 1000.0)))
        if start_sample >= total_samples:
            continue

        end_sample = min(total_samples, start_sample + len(samples))
        chunk_len = end_sample - start_sample
        if chunk_len > 0:
            if channels == 2:
                canvas[start_sample:end_sample] += samples[:chunk_len]
            else:
                canvas[start_sample:end_sample] += samples[:chunk_len, None]
            embedded_count += 1

    # Phase 6: Apply gain (+10 dB) so chunk audio is louder, with soft limiting to prevent harsh digital clipping
    if gain_db != 0.0:
        canvas *= 10.0 ** (gain_db / 20.0)

    threshold = 0.85
    peak = float(np.max(np.abs(canvas))) if canvas.size > 0 else 0.0
    if peak > threshold:
        over_mask = np.abs(canvas) > threshold
        signs = np.sign(canvas[over_mask])
        excess = (np.abs(canvas[over_mask]) - threshold) / (1.0 - threshold + 1e-6)
        canvas[over_mask] = signs * (threshold + (0.99 - threshold) * np.tanh(excess))

    np.clip(canvas, -1.0, 1.0, out=canvas)

    # Phase 7: Write 24kHz stereo 16-bit PCM WAV directly with stdlib wave
    pcm16 = (canvas * 32767.0).astype(np.int16)
    with wave.open(output_dubbed_path, "wb") as wav_out:
        wav_out.setnchannels(2)
        wav_out.setsampwidth(2)
        wav_out.setframerate(SAMPLE_RATE)
        wav_out.writeframes(pcm16.tobytes())

    print(
        f"[OK] Chunk {chunk_index} dubbed audio saved to {output_dubbed_path} "
        f"({len(canvas) / SAMPLE_RATE:.2f}s, +{gain_db}dB) with {embedded_count}/{len(sorted_entries)} entries embedded."
    )
    return output_dubbed_path
