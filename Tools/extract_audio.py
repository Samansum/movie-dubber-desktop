#!/usr/bin/env python3
"""Extract audio from a video as 16 kHz mono WAV (what Whisper uses).

Usage: python extract_audio.py input.mp4 output.wav
"""
import argparse
import sys
import wave
from pathlib import Path

import av

SAMPLE_RATE = 16000


def main():
    parser = argparse.ArgumentParser(description="Extract WAV audio from a video")
    parser.add_argument("input", type=Path, help="video file")
    parser.add_argument("output", type=Path, help="WAV file to write")
    args = parser.parse_args()

    if not args.input.is_file():
        sys.exit(f"Input file not found: {args.input}")
    if args.input.resolve() == args.output.resolve():
        sys.exit("Input and output must be different files")

    with av.open(str(args.input)) as container:
        if not container.streams.audio:
            sys.exit(f"No audio track in: {args.input}")

        resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
        args.output.parent.mkdir(parents=True, exist_ok=True)

        with wave.open(str(args.output), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)  # 16-bit
            wav.setframerate(SAMPLE_RATE)

            for frame in container.decode(audio=0):  # first audio track
                for out in resampler.resample(frame):
                    wav.writeframes(out.to_ndarray().tobytes())

            for out in resampler.resample(None):  # flush remaining samples
                wav.writeframes(out.to_ndarray().tobytes())

    print(f"Saved: {args.output}")


if __name__ == "__main__":
    main()
