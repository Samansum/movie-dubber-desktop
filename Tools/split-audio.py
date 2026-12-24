#!/usr/bin/env python3
"""Split audio into WAV parts, cutting at pauses near the target duration.

Requires ffmpeg and ffprobe on PATH.
python path/to/audio.wav  path/to/output_folder --duration 30m --window 3m 
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

# (noise threshold in dB, minimum pause in seconds), strictest first
PASSES = [(-40, 0.8), (-35, 0.5), (-30, 0.35), (-25, 0.2)]


def parse_duration(text):
    """Accept 1h, 45m, 90s, 1h30m, or plain seconds."""
    if re.fullmatch(r"\d+(\.\d+)?", text):
        seconds = float(text)
    else:
        m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", text)
        if not m or not any(m.groups()):
            raise argparse.ArgumentTypeError(f"invalid duration: {text}")
        h, mins, s = (int(g or 0) for g in m.groups())
        seconds = h * 3600 + mins * 60 + s
    if seconds <= 0:
        raise argparse.ArgumentTypeError("duration must be above zero")
    return seconds


def run(cmd):
    result = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if result.returncode != 0:
        sys.exit(f"{cmd[0]} failed:\n{result.stderr[-2000:]}")
    return result


def total_length(path):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
               "-of", "default=nw=1:nk=1", str(path)]).stdout
    return float(out)


def find_silences(path, start, end, noise, min_len):
    """Return (start, end) pauses inside the window, in file time."""
    log = run(["ffmpeg", "-hide_banner", "-nostats",
               "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", str(path),
               "-vn", "-af", f"silencedetect=noise={noise}dB:d={min_len}",
               "-f", "null", "-"]).stderr
    silences, begin = [], None
    for kind, value in re.findall(r"silence_(start|end): (-?[\d.]+)", log):
        t = start + max(float(value), 0.0)
        if kind == "start":
            begin = t
        elif begin is not None:
            silences.append((begin, min(t, end)))
            begin = None
    if begin is not None:  # pause still running at the window's edge
        silences.append((begin, end))
    return silences


def find_cut(path, target, window, lower, upper):
    start, end = max(target - window, lower), min(target + window, upper)
    for noise, min_len in PASSES:
        silences = find_silences(path, start, end, noise, min_len)
        if silences:
            # Longest pause wins; ties go to the one nearest the target
            a, b = max(silences, key=lambda s: (round(s[1] - s[0], 1),
                                                -abs(sum(s) / 2 - target)))
            return (a + b) / 2, f"{b - a:.1f}s pause at {noise}dB"
    return target, "WARNING: no pause found, hard cut"


def clock(seconds):
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h:02}:{m:02}:{s:02}"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("audio", type=Path)
    p.add_argument("destination", type=Path)
    p.add_argument("--duration", type=parse_duration, default="1h")
    p.add_argument("--window", type=parse_duration, default="3m",
                   help="search this far either side of the target (default 3m)")
    args = p.parse_args()

    if not args.audio.is_file():
        sys.exit(f"file not found: {args.audio}")
    if args.window >= args.duration:
        sys.exit("--window must be smaller than --duration")

    length = total_length(args.audio)
    cuts = [0.0]
    # Stop once the remainder fits within duration + window
    while length - cuts[-1] > args.duration + args.window:
        cut, note = find_cut(args.audio, cuts[-1] + args.duration,
                             args.window, cuts[-1], length)
        print(f"cut at {clock(cut)} ({note})")
        cuts.append(cut)
    cuts.append(length)

    args.destination.mkdir(parents=True, exist_ok=True)
    width = max(2, len(str(len(cuts) - 1)))
    for i, (a, b) in enumerate(zip(cuts, cuts[1:]), 1):
        out = args.destination / f"part-{i:0{width}}.wav"
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-ss", f"{a:.3f}", "-i", str(args.audio), "-t", f"{b - a:.3f}",
             "-vn", "-c:a", "pcm_s16le", str(out)])
        print(f"{out}  {clock(b - a)}")


if __name__ == "__main__":
    main()
