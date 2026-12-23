#!/usr/bin/env python3
"""
Convert an SRT subtitle file into one time-aligned WAV file using Edge TTS.

Install:
    pip install edge-tts numpy imageio-ffmpeg
    (a system ffmpeg on PATH is used first; imageio-ffmpeg is the fallback)

Usage:
    python srt-to-audio.py input.srt output/audio.wav
    python srt-to-audio.py input.srt output/audio.wav --voice km-KH-PisethNeural --threads 10
"""

import argparse
import asyncio
import html
import inspect
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave
from dataclasses import dataclass
from pathlib import Path

import edge_tts
import numpy as np

SAMPLE_RATE = 24000      # Edge TTS native rate
MALE_VOICE = "km-KH-PisethNeural"      # used for [M]
FEMALE_VOICE = "km-KH-SreymomNeural"   # used for [F]
DEFAULT_VOICE = MALE_VOICE             # used when there is no [M]/[F]
DEFAULT_THREADS = 10
MAX_RETRIES = 5          # retries after the first attempt (6 attempts total)
RETRY_DELAY = 2          # seconds
MAX_SPEED = 1.4
REQUEST_TIMEOUT = 60     # seconds, so a hung connection counts as a failure

TIME_RE = re.compile(
    r"(\d+):(\d{1,2}):(\d{1,2})[,.](\d{1,3})\s*-->\s*"
    r"(\d+):(\d{1,2}):(\d{1,2})[,.](\d{1,3})"
)
GENDER_RE = re.compile(r"\[\s*([MF])\s*\]", re.IGNORECASE)
UNCLEAR_RE = re.compile(r"\[\s*unclear[^\]]*\]", re.IGNORECASE)
STRAY_TIME_RE = re.compile(r"\d{1,2}:\d{2}:\d{2}[,.]\d{1,3}")

print_lock = threading.Lock()


def log(message):
    with print_lock:
        print(message, flush=True)


@dataclass
class Entry:
    index: int
    start: float
    end: float
    text: str
    gender: str | None = None   # "M", "F" or None
    audio: Path | None = None   # raw PCM file, set when TTS succeeds
    error: str | None = None


# ---------------------------------------------------------------- SRT parsing

def read_text(path):
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        log("Warning: file is not UTF-8, reading it as cp1252")
        return data.decode("cp1252", errors="replace")


def to_seconds(h, m, s, ms):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000


def clean_text(lines):
    text = " ".join(line.strip() for line in lines)
    text = re.sub(r"<[^>]*>|\{\\[^}]*\}", "", text)   # <i>, {\an8}, etc.
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def split_tags(text):
    """Return (gender, speakable text) with [M]/[F] and transcription notes removed."""
    match = GENDER_RE.search(text)
    gender = match.group(1).upper() if match else None
    text = GENDER_RE.sub(" ", text)
    if UNCLEAR_RE.search(text):   # e.g. "00:00:58,040 [unclear/garbled: ...]"
        text = STRAY_TIME_RE.sub(" ", UNCLEAR_RE.sub(" ", text))
    return gender, re.sub(r"\s+", " ", text).strip()


def parse_srt(path):
    lines = read_text(path).splitlines()
    timings = [(i, m) for i, line in enumerate(lines) if (m := TIME_RE.search(line))]
    entries = []

    for n, (line_no, match) in enumerate(timings):
        stop = timings[n + 1][0] if n + 1 < len(timings) else len(lines)
        body = lines[line_no + 1:stop]
        # Drop the next entry's sequence number and the blank lines around it.
        while body and not body[-1].strip():
            body.pop()
        if n + 1 < len(timings) and body and body[-1].strip().isdigit():
            body.pop()

        g = match.groups()
        gender, text = split_tags(clean_text(body))
        entries.append(Entry(n + 1, to_seconds(*g[:4]), to_seconds(*g[4:]), text, gender))

    return entries


# ---------------------------------------------------------------- audio helpers

def find_ffmpeg():
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        sys.exit("Error: ffmpeg not found. Run: pip install imageio-ffmpeg")


def decode(ffmpeg, source, target, speed=1.0):
    """Decode audio to mono 16-bit raw PCM, optionally changing tempo (pitch kept)."""
    cmd = [ffmpeg, "-v", "error", "-y", "-i", str(source)]
    if speed > 1.0:
        cmd += ["-filter:a", f"atempo={speed:.6f}"]
    cmd += ["-f", "s16le", "-ac", "1", "-ar", str(SAMPLE_RATE), str(target)]
    result = subprocess.run(cmd, capture_output=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode(errors="replace").strip())
    if target.stat().st_size == 0:
        raise RuntimeError("decoded audio is empty")


# ---------------------------------------------------------------- TTS workers

async def request_tts(text, voice, path, args):
    options = {"rate": args.rate, "volume": args.volume, "pitch": args.pitch}
    # Newer edge-tts retries internally; turn that off so only our retry rule applies.
    if "max_retries" in inspect.signature(edge_tts.Communicate).parameters:
        options["max_retries"] = 0
    communicate = edge_tts.Communicate(text, voice, **options)
    await asyncio.wait_for(communicate.save(str(path)), REQUEST_TIMEOUT)


def process_entry(entry, total, tmp, ffmpeg, args):
    mp3 = tmp / f"{entry.index}.mp3"
    pcm = tmp / f"{entry.index}.pcm"
    tag = f"[{entry.index}/{total}]"
    voice = {"M": args.male_voice, "F": args.female_voice}.get(entry.gender, args.voice)

    for attempt in range(MAX_RETRIES + 1):
        try:
            asyncio.run(request_tts(entry.text, voice, mp3, args))
            decode(ffmpeg, mp3, pcm)   # also validates the download
            entry.audio = pcm
            log(f"{tag} done")
            return
        except Exception as exc:
            reason = str(exc) or type(exc).__name__
            if attempt < MAX_RETRIES:
                log(f"{tag} failed: {reason} | retry {attempt + 1}/{MAX_RETRIES} in {RETRY_DELAY}s")
                time.sleep(RETRY_DELAY)
            else:
                entry.error = reason
                log(f"{tag} GAVE UP after {MAX_RETRIES} retries: {reason}")


def run_tts(entries, total, tmp, ffmpeg, args):
    jobs = queue.Queue()
    for entry in entries:
        jobs.put(entry)

    def worker():
        while True:
            try:
                entry = jobs.get_nowait()
            except queue.Empty:
                return
            process_entry(entry, total, tmp, ffmpeg, args)

    # Daemon threads so Ctrl+C stops the program right away.
    threads = [threading.Thread(target=worker, daemon=True)
               for _ in range(min(args.threads, len(entries)))]
    for thread in threads:
        thread.start()
    for thread in threads:
        while thread.is_alive():
            thread.join(0.2)


# ---------------------------------------------------------------- timeline

def fit_to_slot(entry, ffmpeg):
    """Return (samples, speed). Speeds up only if too long, never above MAX_SPEED."""
    samples = np.fromfile(entry.audio, dtype=np.int16)
    slot = entry.end - entry.start
    duration = len(samples) / SAMPLE_RATE

    if duration <= slot:
        return samples, 1.0

    speed = min(duration / slot, MAX_SPEED) if slot > 0 else MAX_SPEED
    fast = entry.audio.with_suffix(".fast.pcm")
    decode(ffmpeg, entry.audio.with_suffix(".mp3"), fast, speed)
    return np.fromfile(fast, dtype=np.int16), speed


def build_timeline(entries, ffmpeg, output):
    # Blank track as long as the latest end time.
    end_time = max(e.end for e in entries)
    track = np.zeros(round(end_time * SAMPLE_RATE), dtype=np.int32)
    sped_up = overflowed = 0

    for entry in entries:
        if entry.audio is None:
            continue
        samples, speed = fit_to_slot(entry, ffmpeg)
        start = round(entry.start * SAMPLE_RATE)
        stop = start + len(samples)

        sped_up += speed > 1.0
        overflowed += len(samples) / SAMPLE_RATE > entry.end - entry.start + 0.01

        if stop > len(track):   # never cut a clip: extend the track instead
            track = np.pad(track, (0, stop - len(track)))
        track[start:stop] += samples   # overlapping clips are summed

    # If overlaps push the level past 16-bit range, lower the whole track.
    peak = int(np.abs(track).max(initial=0))
    if peak > 32767:
        track = track * (32767 / peak)
        log(f"Overlaps exceeded full scale; volume scaled to {32767 / peak:.0%}")

    output.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(output), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(track.astype(np.int16).tobytes())

    log(f"Sped up: {sped_up} | Still longer than slot at {MAX_SPEED}x: {overflowed}")
    log(f"Saved {output} ({len(track) / SAMPLE_RATE:.2f}s)")


# ---------------------------------------------------------------- main

def main():
    parser = argparse.ArgumentParser(description="SRT to time-aligned audio with Edge TTS")
    parser.add_argument("srt", type=Path, help="input .srt file")
    parser.add_argument("output", type=Path, help="output .wav file")
    parser.add_argument("--threads", type=int, default=DEFAULT_THREADS)
    parser.add_argument("--voice", default=DEFAULT_VOICE, help="voice for entries without [M]/[F]")
    parser.add_argument("--male-voice", default=MALE_VOICE)
    parser.add_argument("--female-voice", default=FEMALE_VOICE)
    parser.add_argument("--rate", default="+0%", help='e.g. --rate="+10%%"')
    parser.add_argument("--volume", default="+0%")
    parser.add_argument("--pitch", default="+0Hz")
    args = parser.parse_args()

    if args.threads < 1:
        parser.error("--threads must be at least 1")
    if not args.srt.is_file():
        parser.error(f"SRT file not found: {args.srt}")

    entries = parse_srt(args.srt)
    if not entries:
        sys.exit("Error: no subtitle entries found")

    ffmpeg = find_ffmpeg()
    # Entries with nothing speakable (empty, "...", "♪") stay silent.
    jobs = [e for e in entries if any(c.isalnum() for c in e.text)]
    log(f"{len(entries)} entries, {len(jobs)} to synthesize, {args.threads} threads")

    with tempfile.TemporaryDirectory() as tmp:
        run_tts(jobs, len(entries), Path(tmp), ffmpeg, args)

        if jobs and not any(e.audio for e in jobs):
            sys.exit("Error: every TTS job failed; no output written")

        build_timeline(entries, ffmpeg, args.output)

    failed = [e for e in jobs if e.error]
    if failed:
        log(f"\n{len(failed)} entries failed and are silent in the output:")
        for e in failed:
            log(f"  #{e.index} at {e.start:.2f}s: {e.text[:60]}")
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nCancelled")