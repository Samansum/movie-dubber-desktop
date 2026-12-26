#!/usr/bin/env python3
"""Audio/video to SRT with local Whisper (auto GPU/CPU).

Usage: python transcribe.py input.wav output.srt [--language en] [--model large-v3]

Speech is extracted with Silero VAD first, then transcribed with openai-whisper.
Subtitle times match the original file.
One run does it all: transcribe, separate speakers, split by sentence and
add [M] [F] [MD] [FD] prefixes. Dream lines come from --dream.

Each speaker gets separate subtitles (pyannote), and the speaker of every
subtitle is saved next to the SRT as <name>.speakers.json.
"""
import argparse
import json
import os
import re
import sys
from bisect import bisect_left, bisect_right
from pathlib import Path

import numpy as np
import torch
import whisper
from faster_whisper.vad import VadOptions, get_speech_timestamps  # used for VAD only

MODEL_CACHE_DIR = r"C:\Users\Saman\AppData\Local\Buzz\Buzz\Cache\models\whisper"
SAMPLE_RATE = 16000
MAX_CHARS = 84        # per subtitle (about two lines of 42)
MAX_DURATION = 6.0    # seconds per subtitle
MAX_GAP = 0.8         # a longer pause starts a new subtitle
MAX_WORD = 1.5        # longest a single word can last, in seconds
STRAY_DURATION = 0.2  # one character this brief after a pause is mistimed
STRAY_GAP = 3.0       # join it to the word before if the pause is at most this
# rare punctuation forms Whisper sometimes writes, changed to the usual ones
SMALL_FORMS = str.maketrans("﹖﹗︖︕﹐﹔﹒．｡﹑", "？！？！，；。。。、")
DANGLING_GAP = 4.0    # "还有 ... <pause> ..." stays together up to this pause
HARD_GAP = 2.0        # a silence this long always ends a sentence
HANGING_CHARS = 2     # this few words after a comma, then silence, open the next line
HANGING_GAP = 20.0    # only if the silence is at most this long
STRAY_CHARS = 5       # this few words by "another speaker" mid-sentence are relabelled
STRAY_TIME = 0.4      # ...only if also this brief (seconds); longer is a real reply
PHRASE_GAP = 0.2      # speakers only change at a comma or a pause longer than this
RETRY_THRESHOLD = 0.2  # looser voice detection, for retries only
HOLE_MIN = 1.0        # speech this long without words is transcribed again
HOLE_JOIN = 2.0       # holes this close are retried together
HOLE_PAD = 0.5        # extra audio on each side of a retry
SENTENCE_ENDS = ("。", "！", "？", "!", "?", ".", "…")
COMMAS = ("，", "、", "；", ",", ";")
# makes Whisper write punctuation for Chinese
ZH_PROMPT = "大家好，这是一段对话。你听到了吗？好的！"
SHORT_CHARS = 8       # a subtitle this short is joined to the one before
MERGE_GAP = 1.5       # only if the pause between them is at most this long
MERGE_DURATION = 8.0  # and the joined subtitle is at most this long


RATE = SAMPLE_RATE
MALE_BELOW = 155      # median voice pitch in Hz
FEMALE_ABOVE = 175
TAG = re.compile(r"^\[(?:M|F|MD|FD|\?|\?D|SPEAKER_\d+)\]\s*")

def resolve_model_path(model_name):
    cached = os.path.join(MODEL_CACHE_DIR, model_name + ".pt")
    return cached if os.path.exists(cached) else model_name


def extract_speech(audio, threshold=0.5):
    """Return the speech-only audio and the original (start, end) of each part."""
    options = VadOptions(threshold=threshold, min_silence_duration_ms=500, speech_pad_ms=200)
    regions = [(r["start"], r["end"]) for r in get_speech_timestamps(audio, options)]
    if not regions:
        return None, []
    speech = np.concatenate([audio[start:end] for start, end in regions])
    return speech, [(s / SAMPLE_RATE, e / SAMPLE_RATE) for s, e in regions]


def make_time_mapper(regions):
    """Convert a time in the speech-only audio back to the original file."""
    offsets, total = [], 0.0
    for start, end in regions:
        offsets.append(total)
        total += end - start

    def to_original(t, is_end=False):
        find = bisect_left if is_end else bisect_right
        i = max(find(offsets, t) - 1, 0)
        start, end = regions[i]
        return min(start + t - offsets[i], end)

    return to_original


def detect_speakers(audio, device, num_speakers=None):
    """Return (start, end, speaker) turns for the original audio."""
    from pyannote.audio import Pipeline

    pipeline = Pipeline.from_pretrained(
        "pyannote/speaker-diarization-community-1", token=os.environ.get("HF_TOKEN"))
    pipeline.to(torch.device(device))
    output = pipeline(
        {"waveform": torch.from_numpy(audio).unsqueeze(0), "sample_rate": SAMPLE_RATE},
        num_speakers=num_speakers)
    return [(t.start, t.end, speaker) for t, speaker in output.exclusive_speaker_diarization]


def speaker_at(start, end, turns):
    """Speaker who overlaps a word the most, or else the nearest one."""
    if not turns:
        return None
    # positive = overlap, negative = distance to the turn
    return max(turns, key=lambda t: min(end, t[1]) - max(start, t[0]))[2]


def timestamp(seconds):
    ms = round(seconds * 1000)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def inside_names(words, names):
    """Positions of words that must stay with the word before them."""
    text, starts = "", []
    for w in words:
        starts.append(len(text))
        text += w
    glued = set()
    for name in names:
        at = text.find(name)
        while at >= 0:
            glued.update(i for i, pos in enumerate(starts) if at < pos < at + len(name))
            at = text.find(name, at + 1)
    return glued


def split_long(words, blocked):
    """Cut a too-long sentence at a comma, else its longest pause."""
    text = "".join(w[2] for w in words).strip()
    if len(text) <= MAX_CHARS and words[-1][1] - words[0][0] <= MAX_DURATION:
        return [words]
    choices = [i for i in range(1, len(words)) if words[i] not in blocked]
    if not choices:
        return [words]
    middle = (words[0][0] + words[-1][1]) / 2

    def score(i):
        comma = words[i - 1][2].strip().endswith(COMMAS)
        sides_ok = min(i, len(words) - i) >= 3
        pause = round(words[i][0] - words[i - 1][1], 1)
        return sides_ok, comma, pause, -abs(words[i][0] - middle)

    cut = max(choices, key=score)
    return split_long(words[:cut], blocked) + split_long(words[cut:], blocked)


def find_holes(spans, words):
    """Stretches of speech (at least HOLE_MIN long) that have no words."""
    holes = []
    for start, end in spans:
        for w in words:
            a, b = w["start"], min(w["end"], w["start"] + MAX_WORD)
            if b <= start or a >= end:
                continue
            if a - start >= HOLE_MIN:
                holes.append((start, a))
            start = max(start, b)
        if end - start >= HOLE_MIN:
            holes.append((start, end))
    return holes


def fill_holes(segments, audio, regions, transcribe):
    """Transcribe skipped speech again on its own. All times are original times."""
    words = sorted((w for seg in segments for w in seg["words"]), key=lambda w: w["start"])
    holes = find_holes(regions, words)
    clips = []  # neighbouring holes share one clip, for more context
    for start, end in holes:
        if clips and start - clips[-1][1] <= HOLE_JOIN and end - clips[-1][0] <= 28:
            clips[-1][1] = end
        else:
            clips.append([start, end])

    added = []
    for n, (start, end) in enumerate(clips, 1):
        print(f"Retrying skipped speech {n}/{len(clips)}: {timestamp(start)}")
        offset = max(start - HOLE_PAD, 0)
        clip = audio[int(offset * SAMPLE_RATE):int((end + HOLE_PAD) * SAMPLE_RATE)]
        for seg in transcribe(clip)["segments"]:
            new = []
            for w in seg.get("words", []):
                a, b = w["start"] + offset, w["end"] + offset
                if any(x <= (a + b) / 2 <= y for x, y in holes):  # not already written
                    new.append({**w, "start": a, "end": b})
            if new:
                added.append({"words": new})
    print(f"Recovered {sum(len(s['words']) for s in added)} words")
    return sorted((s for s in segments + added if s["words"]),
                  key=lambda s: s["words"][0]["start"])


def build_cues(segments, to_original, turns, names=()):
    """One sentence per subtitle: (start, end, text, speaker, words)."""
    words = []  # [start, end, word, speaker]
    for segment in segments:
        for w in segment.get("words", []):
            start = to_original(w["start"])
            end = max(to_original(w["end"], is_end=True), start)
            end = min(end, start + MAX_WORD)  # stops a word stretching over silence
            speaker = speaker_at(start, end, turns)
            word = w["word"].translate(SMALL_FORMS)
            # punctuation at the start of a word belongs to the word before
            rest = word.lstrip().lstrip("".join(SENTENCE_ENDS + COMMAS))
            if rest != word.lstrip():
                if words:
                    words[-1][2] += word.lstrip()[:len(word.lstrip()) - len(rest)]
                word = rest
                if not word:
                    continue
            words.append([start, end, word, speaker])

    # one very brief character, alone after a pause, is mistimed: move it back
    for i in range(1, len(words)):
        start, end, word, _ = words[i]
        alone = i + 1 == len(words) or words[i + 1][0] - end > MAX_GAP
        if (alone and len(word.strip().rstrip("".join(SENTENCE_ENDS + COMMAS))) == 1
                and end - start <= STRAY_DURATION
                and MAX_GAP < start - words[i - 1][1] <= STRAY_GAP):
            words[i][0] = words[i][1] = words[i - 1][1]
            words[i][3] = words[i - 1][3]

    # a few words left hanging after a sentence are moved to what follows them
    last_end = 0  # index just after the latest sentence end
    for i in range(1, len(words)):
        if words[i - 1][2].strip().endswith(SENTENCE_ENDS):
            last_end = i
        pause = words[i][0] - words[i - 1][1]
        tail = "".join(w[2] for w in words[last_end:i]).strip()
        if (last_end and HARD_GAP < pause <= DANGLING_GAP
                and 0 < len(tail) <= STRAY_CHARS
                and all(w[3] == words[i][3] for w in words[last_end:i])):
            for w in words[last_end:i]:
                w[0] += pause
                w[1] += pause
            continue
        # the same after a comma, but only for one or two characters: 他, 我想
        if MAX_GAP < pause <= HANGING_GAP:
            for j in range(i - 1, max(i - 2 - HANGING_CHARS, 0), -1):
                if words[j - 1][2].strip().endswith(COMMAS + SENTENCE_ENDS):
                    tail = "".join(w[2] for w in words[j:i]).strip()
                    if (len(tail) <= HANGING_CHARS
                            and not tail.endswith(COMMAS + SENTENCE_ENDS)):
                        for w in words[j:i]:
                            w[0] += pause
                            w[1] += pause
                            w[3] = words[i][3]
                    break

    glued = inside_names([w[2] for w in words], names)
    blocked = [words[i] for i in glued]

    # 1. sentences end at punctuation or a long silence
    sentences = []
    for i, word in enumerate(words):
        if not sentences or (i not in glued and (
                words[i - 1][2].strip().endswith(SENTENCE_ENDS)
                or word[0] - words[i - 1][1] > HARD_GAP)):
            sentences.append([])
        sentences[-1].append(word)

    for sentence in sentences:
        # one speaker per phrase (the one talking longest), so a speaker change
        # detected mid-phrase never cuts a word: 客 | 气 | 了
        begin = 0
        for i, word in enumerate(sentence):
            if (i + 1 == len(sentence) or word[2].strip().endswith(COMMAS)
                    or sentence[i + 1][0] - word[1] > PHRASE_GAP):
                talk = {}
                for w in sentence[begin:i + 1]:
                    talk[w[3]] = talk.get(w[3], 0) + w[1] - w[0]
                speaker = max(talk, key=talk.get)
                for w in sentence[begin:i + 1]:
                    w[3] = speaker
                begin = i + 1
        # 2. split where the speaker changes; a few stray words are relabelled
        runs = []
        for word in sentence:
            if not runs or (word[3] != runs[-1][-1][3] and word not in blocked):
                runs.append([])
            runs[-1].append(word)
        # a few words after the last comma, cut off by a speaker change,
        # start the next speaker's line
        for left, right in zip(runs, runs[1:]):
            if (len("".join(w[2] for w in right).strip()) <= STRAY_CHARS
                    or right[0][0] - left[-1][1] > MAX_GAP):
                continue
            commas = [i for i, w in enumerate(left) if w[2].strip().endswith(COMMAS)]
            if not commas:
                continue
            tail = left[commas[-1] + 1:]
            if (tail and tail[0] not in blocked
                    and len("".join(w[2] for w in tail).strip()) <= STRAY_CHARS):
                for w in tail:
                    w[3] = right[0][3]
                right[:0] = tail
                del left[commas[-1] + 1:]
        main_run = max(runs, key=lambda r: len("".join(w[2] for w in r).strip()))
        parts = []
        for run in runs:
            short = (len("".join(w[2] for w in run).strip()) <= STRAY_CHARS
                     and run[-1][1] - run[0][0] < STRAY_TIME)
            speaker = main_run[0][3] if short else run[0][3]
            if parts and parts[-1][0] == speaker:
                parts[-1][1].extend(run)
            else:
                parts.append((speaker, list(run)))
        # 3. split only what is still too long
        for speaker, part in parts:
            for cue in split_long(part, blocked):
                yield (cue[0][0], cue[-1][1], "".join(w[2] for w in cue), speaker,
                       [w[:3] for w in cue])


def merge_short(cues):
    """Join leftover fragments to the previous subtitle of the same speaker."""
    merged = []
    for start, end, text, speaker, words in cues:
        if (merged
                and speaker == merged[-1][3]
                and len(text.strip()) <= SHORT_CHARS
                and start - merged[-1][1] <= MERGE_GAP
                and end - merged[-1][0] <= MERGE_DURATION):
            prev_start, _, prev_text, _, prev_words = merged[-1]
            merged[-1] = (prev_start, end, prev_text + text, speaker, prev_words + words)
        else:
            merged.append((start, end, text, speaker, words))
    return merged


def pitches(audio):
    """Pitch in Hz of each clearly voiced 40 ms frame."""
    size, hop = 640, 320
    low, high = RATE // 350, RATE // 70  # lag range
    found = []
    for i in range(0, len(audio) - size + 1, hop):
        frame = audio[i:i + size] - audio[i:i + size].mean()
        if np.sqrt(np.mean(frame ** 2)) < 0.01:  # too quiet
            continue
        r = np.fft.irfft(np.abs(np.fft.rfft(frame, 2048)) ** 2)[:high + 2]
        r = r / r[0] * size / (size - np.arange(len(r)))  # correct for overlap
        best = r[low:high + 1].max()
        if best < 0.5:  # not a clear voice
            continue
        for lag in range(low, high + 1):  # first strong peak avoids octave errors
            if r[lag] >= 0.85 * best and r[lag - 1] <= r[lag] >= r[lag + 1]:
                found.append(RATE / lag)
                break
    return found


def gender(values):
    if len(values) < 20:
        return "?"
    pitch = np.median(values)
    return "M" if pitch < MALE_BELOW else "F" if pitch > FEMALE_ABOVE else "?"


def to_seconds(stamp):
    h, m, s = stamp.strip().replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def number_list(text):
    numbers = set()
    for part in filter(None, text.split(",")):
        first, _, last = part.partition("-")
        numbers.update(range(int(first), int(last or first) + 1))
    return numbers


def add_tags(audio, srt_path, dream_text, overrides):
    blocks = [b.split("\n", 2) for b in
              re.split(r"\n\s*\n", srt_path.read_text(encoding="utf-8-sig").strip())]
    speakers_path = srt_path.with_suffix(".speakers.json")
    speakers = {}
    if speakers_path.is_file():
        speakers = json.loads(speakers_path.read_text(encoding="utf-8"))
    else:
        print("No speakers.json: judging each line on its own (less reliable)")

    values = {}  # speaker -> pitches from all their lines
    for number, times, _ in blocks:
        start, end = (int(to_seconds(t) * RATE) for t in times.split("-->"))
        key = speakers.get(number.strip()) or f"line {number.strip()}"
        values.setdefault(key, []).extend(pitches(audio[start:end]))

    genders = {key: gender(v) for key, v in values.items()}
    genders.update(item.split("=", 1) for item in overrides)
    dream = number_list(dream_text)

    with srt_path.open("w", encoding="utf-8") as out:
        for number, times, text in blocks:
            key = speakers.get(number.strip()) or f"line {number.strip()}"
            old = re.match(r"\[([MF])D?\]", text)
            base = old[1] if old and not speakers else genders[key]
            tag = base + ("D" if int(number) in dream else "")
            out.write(f"{number}\n{times}\n[{tag}] {TAG.sub('', text)}\n\n")

    for key in sorted(speakers and genders):
        if values.get(key):
            print(f"{key}: {genders[key]} ({np.median(values[key]):.0f} Hz)")
    print(f"Tagged {len(blocks)} entries in {srt_path}")


def main():
    parser = argparse.ArgumentParser(description="Audio/video to SRT with local Whisper")
    parser.add_argument("input", type=Path, help="audio or video file")
    parser.add_argument("output", type=Path, help="SRT file to write")
    parser.add_argument("--model", default="large-v3", help="large-v3 or large-v3-turbo")
    parser.add_argument("--language", default="zh", help="zh (default), en, km, ... or auto")
    parser.add_argument("--num-speakers", type=int, help="set if you know how many")
    parser.add_argument("--no-speakers", action="store_true", help="skip speaker detection")
    parser.add_argument("--no-tags", action="store_true", help="skip [M]/[F] prefixes")
    parser.add_argument("--dream", default="", help="dream entry numbers, e.g. 12-18,40")
    parser.add_argument("--set", action="append", default=[], help="SPEAKER_01=F")
    parser.add_argument("--keep-files", action="store_true",
                        help="keep .words.json and .speakers.json")
    parser.add_argument("--tags-only", action="store_true",
                        help="redo the tags on an existing SRT without transcribing")
    parser.add_argument("--names", type=Path, help="text file, one name per line, never split")
    args = parser.parse_args()

    if not args.input.is_file():
        sys.exit(f"Input file not found: {args.input}")

    if args.tags_only:
        if not args.output.is_file():
            sys.exit(f"SRT not found: {args.output}")
        add_tags(whisper.load_audio(str(args.input)), args.output, args.dream, args.set)
        return

    names = []
    if args.names:
        lines = args.names.read_text(encoding="utf-8-sig").splitlines()
        names = [line.strip() for line in lines if line.strip()]

    print("Extracting speech...")
    audio = whisper.load_audio(str(args.input))
    speech, regions = extract_speech(audio)
    if speech is None:
        sys.exit("No speech found")
    print(f"Speech: {len(speech) / SAMPLE_RATE:.0f}s of {len(audio) / SAMPLE_RATE:.0f}s")

    device = "cuda" if torch.cuda.is_available() else "cpu"
    turns = []
    if not args.no_speakers:
        print("Detecting speakers...")
        turns = detect_speakers(audio, device, args.num_speakers)
        print(f"Speakers found: {len({t[2] for t in turns})}")
        if device == "cuda":
            torch.cuda.empty_cache()  # free video memory for Whisper

    model_path = resolve_model_path(args.model)
    print(f"Loading {model_path} on {device}...")
    model = whisper.load_model(model_path, device=device)

    def transcribe(clip):
        return model.transcribe(
            clip,
            language=None if args.language == "auto" else args.language,
            initial_prompt=ZH_PROMPT if args.language == "zh" else None,
            carry_initial_prompt=args.language == "zh",
            fp16=device == "cuda",
            word_timestamps=True,
            condition_on_previous_text=False,  # reduces repeated-text loops
            verbose=False,
        )

    result = transcribe(speech)

    # back to original times, then retry whatever Whisper skipped
    to_original = make_time_mapper(regions)
    segments = []
    for seg in result["segments"]:
        words = [{**w, "start": to_original(w["start"]),
                  "end": to_original(w["end"], is_end=True)} for w in seg.get("words", [])]
        segments.append({"words": words})
    # also retry quieter speech that the main pass never heard
    _, loose = extract_speech(audio, RETRY_THRESHOLD)
    segments = fill_holes(segments, audio, loose, transcribe)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    cues = build_cues(segments, lambda t, is_end=False: t, turns, names)
    cues = merge_short([c for c in cues if c[2].strip()])
    with args.output.open("w", encoding="utf-8") as srt:
        for i, (start, end, text, speaker, _) in enumerate(cues, 1):
            srt.write(f"{i}\n{timestamp(start)} --> {timestamp(end)}\n{text.strip()}\n\n")

    # word timings, used when fixing line breaks
    words_path = args.output.with_suffix(".words.json")
    words_path.write_text(json.dumps(
        [{"speaker": c[3], "words": c[4]} for c in cues], ensure_ascii=False), encoding="utf-8")

    if turns:
        speakers_path = args.output.with_suffix(".speakers.json")
        speakers = {i: cue[3] for i, cue in enumerate(cues, 1)}
        speakers_path.write_text(json.dumps(speakers, indent=2), encoding="utf-8")
        print(f"Speaker list saved to {speakers_path}")

    if not args.no_tags:
        print("Adding voice tags...")
        add_tags(audio, args.output, args.dream, args.set)

    if not args.keep_files:  # remove the helper files
        for suffix in (".words.json", ".speakers.json"):
            args.output.with_suffix(suffix).unlink(missing_ok=True)

    print(f"Language: {result['language']}")
    print(f"Done: subtitles saved to {args.output}")


if __name__ == "__main__":
    main()