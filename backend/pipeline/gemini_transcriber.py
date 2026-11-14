import os
import sys
import re
import time
from typing import List, Dict, Any, Optional
from google import genai
import pysrt

# Ensure UTF-8 stdout/stderr on Windows to prevent charmap UnicodeEncodeErrors
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
if hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# Language configuration matching gemini_srt_translate_en_km_full.py
LANGUAGE_CONFIG = {
    "kh": {
        "code": "kh",
        "name": "Khmer",
        "prompt_prefix": "Khmer",
        "voice_gender": "[M]/[F]",
        "default_male": "km-KH-PisethNeural",
        "default_female": "km-KH-SreyMomNeural",
    },
    "vi": {
        "code": "vi",
        "name": "Vietnamese",
        "prompt_prefix": "Vietnamese",
        "voice_gender": "[M]/[F]",
        "default_male": "vi-VN-NamMinhNeural",
        "default_female": "vi-VN-HoaiMyNeural",
    },
    "th": {
        "code": "th",
        "name": "Thai",
        "prompt_prefix": "Thai",
        "voice_gender": "[M]/[F]",
        "default_male": "th-TH-NiwatNeural",
        "default_female": "th-TH-PremwadeeNeural",
    },
    "tl": {
        "code": "tl",
        "name": "Filipino",
        "prompt_prefix": "Filipino",
        "voice_gender": "[M]/[F]",
        "default_male": "fil-PH-AngeloNeural",
        "default_female": "fil-PH-BlessicaNeural",
    },
    "id": {
        "code": "id",
        "name": "Indonesian",
        "prompt_prefix": "Indonesian",
        "voice_gender": "[M]/[F]",
        "default_male": "id-ID-ArdiNeural",
        "default_female": "id-ID-GadisNeural",
    },
    "ms": {
        "code": "ms",
        "name": "Malay",
        "prompt_prefix": "Malay",
        "voice_gender": "[M]/[F]",
        "default_male": "ms-MY-OsmanNeural",
        "default_female": "ms-MY-YasminNeural",
    },
    "en": {
        "code": "en",
        "name": "English",
        "prompt_prefix": "English",
        "voice_gender": "[M]/[F]",
        "default_male": "en-US-GuyNeural",
        "default_female": "en-US-JennyNeural",
    },
}

MODELS = [
    "gemini-2.5-flash",
    "gemini-3.5-flash",
    "gemini-3.7-flash",
    "gemini-3.8-flash",
]

MAX_503_RETRIES = 5  # How many times to retry a model on 503 before giving up
RETRY_DELAY_SEC = 5  # Seconds to wait between 503 retries
MIN_DURATION_MS = 1000  # Fallback duration when next entry is not usable


def normalize_language_code(target_language: str) -> str:
    """Normalizes input language string (name or code) to canonical code."""
    lang_lower = (target_language or "").strip().lower()
    mapping = {
        "kh": "kh", "khmer": "kh", "km": "kh",
        "vi": "vi", "vietnamese": "vi", "vn": "vi",
        "th": "th", "thai": "th",
        "tl": "tl", "filipino": "tl", "tagalog": "tl", "ph": "tl",
        "id": "id", "indonesian": "id",
        "ms": "ms", "malay": "ms", "my": "ms",
        "en": "en", "english": "en", "us": "en",
    }
    return mapping.get(lang_lower, "kh")


def clean_srt_text(content: str) -> str:
    """Remove invisible unicode characters Gemini sometimes injects."""
    invisible_chars = [
        '\u200b',  # zero-width space
        '\u200c',  # zero-width non-joiner
        '\u200d',  # zero-width joiner
        '\ufeff',  # BOM
        '\u00ad',  # soft hyphen
    ]
    for char in invisible_chars:
        content = content.replace(char, '')
    return content


def get_translation_prompt(target_language: str) -> str:
    """Get language-specific translation prompt for Gemini matching old project."""
    lang_code = normalize_language_code(target_language)

    # Base transcription rules (common to all languages)
    base_transcription = """
  TRANSCRIPTION RULES:
  - Capture ALL spoken words, do not skip any speech
  - Include non-speech sounds as natural phonetic sounds, NOT labels:
    * Laughing → use language-appropriate laughing sounds
    * Crying → use language-appropriate crying sounds
    * Screaming → use language-appropriate screaming sounds
    * Gasping → use language-appropriate gasping sounds
    * Pain/hurt → use language-appropriate pain sounds
    * Surprise → use language-appropriate surprise sounds
    * Disgust → use language-appropriate disgust sounds
  - These sounds must be speakable by a voice actor, never use bracket labels
  - If a speaker is in pain, surprised, or emotional — capture it
  - Do NOT skip short utterances like 'Hmm', 'Oh', 'Ah', 'Hey'
  - Do NOT include hitting, punching, or fighting sound effects

  SPEAKER GENDER RULES:
  - Listen carefully to each speaker's voice to determine if they are male or female
  - Prefix EVERY subtitle line with [M] for male or [F] for female
  - Be consistent — if a speaker is labeled [M] in line 3, they must be [M] throughout
  - Base gender on voice characteristics only, not on character names or context
  - If a single subtitle contains two speakers, split it into two separate numbered subtitles
  - CORRECT: [M] Hello friend!
  - WRONG: [Male] or [MALE] — always use exactly [M] or [F]
"""

    prompts = {
        "kh": f"""
  You are a professional Khmer movie dubbing translator and transcriber.
  Your job is to transcribe this video/audio AND translate it directly to Khmer in SRT format.

  {base_transcription}

  TRANSLATION RULES:
  - Write in natural daily spoken Khmer — optimized for text-to-speech readability
  - Match the emotion and energy of each line (excited, scared, angry, funny, etc.)
  - Keep exclamations natural: 'Ouch!' → 'អុញ!', 'Haha!' → 'ហាហា!', 'Wow!' → 'វ៉ាវ!'
  - Grammar does NOT need to be perfect — spoken fragments are fine
  - Keep sentences short — max 10 words per line
  - Apply correct social registers based on speaker relationship:
    * Spouse: បង/អូន
    * Peers/friends: ខ្ញុំ/នាង, ឯង/ខ្ញុំ, ឯង/យើង
    * Strangers or respect: លោក, អ្នក, អ្នកនាង
    * Elders to younger: តា/យាយ, លោកប៉ា/អ្នកម៉ាក់, ម៉ាក់/កូន
    * Expressions: ព្រះអើយ / ស្លាប់ហើយ / ម៉េចចឹង / ចប់ហើយ
  - ALWAYS use spoken daily form, never formal or written script
  - Custom translations:
    * 'past life' → ជាតិមុន
    * 'next life' → ជាតិក្រោយ
    * 'cultivation' → វិជ្ជាគុន
    * 'hear' → លឺ (never ឮ)
  - Keep sentence length similar to original for dubbing timing
  - Do NOT translate word-for-word; translate meaning and feeling
""",
        "vi": f"""
  You are a professional Vietnamese movie dubbing translator and transcriber.
  Your job is to transcribe this video/audio AND translate it directly to Vietnamese in SRT format.

  {base_transcription}

  TRANSLATION RULES:
  - Write in natural daily spoken Vietnamese — optimized for text-to-speech readability
  - Match the emotion and energy of each line (excited, scared, angry, funny, etc.)
  - Keep exclamations natural: 'Ouch!' → 'Ái!' or 'Ơi!', 'Haha!' → 'Ha ha!', 'Wow!' → 'Woow!'
  - Grammar does NOT need to be perfect — spoken fragments are fine
  - Keep sentences short — max 10 words per line
  - Use informal spoken Vietnamese (thân mật), not formal writing style:
    * 'tôi' instead of formal pronouns when speaking casually
    * 'mày' or 'tao' among close friends
    * 'anh/chị' for respect
  - Keep sentence length similar to original for dubbing timing
  - Do NOT translate word-for-word; translate meaning and feeling
""",
        "th": f"""
  You are a professional Thai movie dubbing translator and transcriber.
  Your job is to transcribe this video/audio AND translate it directly to Thai in SRT format.

  {base_transcription}

  TRANSLATION RULES:
  - Write in natural daily spoken Thai — optimized for text-to-speech readability
  - Match the emotion and energy of each line (excited, scared, angry, funny, etc.)
  - Keep exclamations natural: 'Ouch!' → 'โอ้ย!', 'Haha!' → 'ฮ่าๆ!', 'Wow!' → 'ว้าว!'
  - Grammar does NOT need to be perfect — spoken fragments are fine
  - Keep sentences short — max 10 words per line
  - Use informal spoken Thai (ภาษาพูด), not formal writing style
  - Keep sentence length similar to original for dubbing timing
  - Do NOT translate word-for-word; translate meaning and feeling
""",
        "tl": f"""
  You are a professional Filipino (Tagalog) movie dubbing translator and transcriber.
  Your job is to transcribe this video/audio AND translate it directly to Filipino/Tagalog in SRT format.

  {base_transcription}

  TRANSLATION RULES:
  - Write in natural daily spoken Filipino/Tagalog — optimized for text-to-speech readability
  - Match the emotion and energy of each line (excited, scared, angry, funny, etc.)
  - Keep exclamations natural: 'Ouch!' → 'Aray!', 'Haha!' → 'Haha!', 'Wow!' → 'Wow!'
  - Grammar does NOT need to be perfect — spoken fragments are fine
  - Keep sentences short — max 10 words per line
  - Use informal spoken Filipino (Wikang Filipino), mixing Tagalog and English is acceptable
  - Keep sentence length similar to original for dubbing timing
  - Do NOT translate word-for-word; translate meaning and feeling
""",
        "id": f"""
  You are a professional Indonesian movie dubbing translator and transcriber.
  Your job is to transcribe this video/audio AND translate it directly to Indonesian in SRT format.

  {base_transcription}

  TRANSLATION RULES:
  - Write in natural daily spoken Indonesian — optimized for text-to-speech readability
  - Match the emotion and energy of each line (excited, scared, angry, funny, etc.)
  - Keep exclamations natural: 'Ouch!' → 'Aduh!', 'Haha!' → 'Haha!', 'Wow!' → 'Wow!'
  - Grammar does NOT need to be perfect — spoken fragments are fine
  - Keep sentences short — max 10 words per line
  - Use informal spoken Indonesian (bahasa sehari-hari), not formal writing style
  - Keep sentence length similar to original for dubbing timing
  - Do NOT translate word-for-word; translate meaning and feeling
""",
        "ms": f"""
  You are a professional Malay movie dubbing translator and transcriber.
  Your job is to transcribe this video/audio AND translate it directly to Malay in SRT format.

  {base_transcription}

  TRANSLATION RULES:
  - Write in natural daily spoken Malay — optimized for text-to-speech readability
  - Match the emotion and energy of each line (excited, scared, angry, funny, etc.)
  - Keep exclamations natural: 'Ouch!' → 'Aduh!', 'Haha!' → 'Haha!', 'Wow!' → 'Wow!'
  - Grammar does NOT need to be perfect — spoken fragments are fine
  - Keep sentences short — max 10 words per line
  - Use informal spoken Malay (bahasa pertuturan), not formal writing style
  - Keep sentence length similar to original for dubbing timing
  - Do NOT translate word-for-word; translate meaning and feeling
""",
        "en": f"""
  You are a professional English movie dubbing translator and transcriber.
  Your job is to transcribe this video/audio AND translate it directly to English in SRT format.

  {base_transcription}

  TRANSLATION RULES:
  - Write in natural daily spoken English — optimized for text-to-speech readability
  - Match the emotion and energy of each line (excited, scared, angry, funny, etc.)
  - Keep exclamations natural: 'Ouch!', 'Haha!', 'Wow!'
  - Grammar does NOT need to be perfect — spoken fragments are fine
  - Keep sentences short — max 10 words per line
  - Keep sentence length similar to original for dubbing timing
  - Do NOT translate word-for-word; translate meaning and feeling
""",
    }

    prompt = prompts.get(lang_code, prompts["kh"])

    output_rules = """
  OUTPUT RULES:
  - Output ONLY valid SRT format, nothing else
  - No markdown, no code blocks, no explanation, no preamble
  - Each subtitle block must contain ONLY the translated text — never include the original audio language
  - Use accurate timestamps matching the actual audio timing
  - Timestamps MUST follow exact SRT format: 00:00:00,000 --> 00:00:00,000
  - Always 4 components separated by colons: HH:MM:SS,mmm — never omit or add extra parts
  - Always use comma before milliseconds, never colon
  - WRONG: 00:00:01:02,500 or 01:02,500 or 00:01:02:500
  - CORRECT: 00:01:02,500
  - Example format:
  1
  00:00:01,000 --> 00:00:03,500
  [M] Hello friend!

  2
  00:00:04,000 --> 00:00:06,000
  [F] How are you?
"""

    return prompt + "\n" + output_rules


def _is_503_error(err: Exception) -> bool:
    """Return True if the exception looks like a transient 503 / overload error."""
    err_str = str(err)
    return (
        "503" in err_str
        or "UNAVAILABLE" in err_str
        or "high demand" in err_str.lower()
        or "spikes in demand" in err_str.lower()
        or "try again later" in err_str.lower()
    )


def _is_429_error(err: Exception) -> bool:
    """Return True if the exception looks like a rate limit (429) error."""
    err_str = str(err)
    return (
        "429" in err_str
        or "RESOURCE_EXHAUSTED" in err_str.lower()
        or "quota exceeded" in err_str.lower()
        or "too many requests" in err_str.lower()
    )


def fix_srt_timestamp(t: pysrt.SubRipTime) -> pysrt.SubRipTime:
    """If Gemini mistakenly put minutes in the hours position, shift down."""
    if t.hours > 0:
        return pysrt.SubRipTime(
            hours=0, minutes=t.hours, seconds=t.minutes, milliseconds=t.milliseconds,
        )
    return t


def fix_srt_durations(content: str) -> str:
    """If an entry's end <= start, set end to the next entry's start (or fallback +1000ms)."""
    try:
        subs = pysrt.SubRipFile.from_string(content)
    except Exception as e:
        print(f"pysrt parse warning in fix_srt_durations: {e}")
        return content

    for i, sub in enumerate(subs):
        start = sub.start.ordinal
        end = sub.end.ordinal
        if end > start:
            continue

        next_start = subs[i + 1].start.ordinal if i + 1 < len(subs) else None

        if next_start is not None and next_start > start:
            new_end = next_start
        else:
            new_end = start + MIN_DURATION_MS

        print(f"Subtitle {sub.index}: end <= start, end adjusted to {pysrt.SubRipTime.from_ordinal(new_end)}")
        sub.end = pysrt.SubRipTime.from_ordinal(new_end)

    return "\n".join(str(sub) for sub in subs)


def fix_srt_timestamps(content: str) -> str:
    """Fix timestamps using pysrt logic and normalize format."""
    def normalize_timestamp(ts: str) -> str:
        ts = ts.strip()
        # Convert colon-separated ms to comma: 00:00:01:500 -> 00:00:01,500
        ts = re.sub(r'(\d+):(\d{3})$', r'\1,\2', ts)

        if ',' in ts:
            time_part, ms = ts.rsplit(',', 1)
        else:
            time_part, ms = ts, '000'

        ms = ms.zfill(3)[:3]
        parts = [p for p in time_part.split(':') if p != '']
        parts = parts[-3:]  # take last 3: hh, mm, ss

        while len(parts) < 3:
            parts.insert(0, '00')

        hh, mm, ss = [int(p) for p in parts]

        # Apply pysrt-style fix: if hours > 0, shift down
        t = pysrt.SubRipTime(hours=hh, minutes=mm, seconds=ss, milliseconds=int(ms))
        t = fix_srt_timestamp(t)

        return f"{t.hours:02}:{t.minutes:02}:{t.seconds:02},{t.milliseconds:03}"

    def fix_timestamp_line(match):
        start = normalize_timestamp(match.group(1))
        end = normalize_timestamp(match.group(2))
        return f"{start} --> {end}"

    content = re.sub(r'([\d:,]+)\s*-->\s*([\d:,]+)', fix_timestamp_line, content)
    return fix_srt_durations(content)


def fix_srt_blank_lines(content: str) -> str:
    """Ensure exactly one blank line between SRT subtitle blocks."""
    content = content.replace('\r\n', '\n').replace('\r', '\n')
    blocks = re.split(r'\n{2,}', content.strip())
    return '\n\n'.join(block.strip() for block in blocks if block.strip())


def clean_srt_output(raw_text: str) -> str:
    """Cleans and fixes raw AI output to produce fully valid, canonical SRT content."""
    text = (raw_text or "").strip()
    # Strip markdown code fences if wrapped (e.g. ```srt ... ``` or ``` ...)
    text = re.sub(r"^```[a-zA-Z0-9_-]*\s*\n?", "", text)
    text = re.sub(r"\n?```\s*$", "", text)
    text = text.strip()
    if text.startswith("```"):
        text = "\n".join(text.split("\n")[1:])
    if text.endswith("```"):
        text = "\n".join(text.split("\n")[:-1])

    text = fix_srt_timestamps(text)
    text = fix_srt_blank_lines(text)
    text = clean_srt_text(text)
    return text.strip()


def ms_to_srt_time(ms: int) -> str:
    """Converts milliseconds to HH:MM:SS,mmm."""
    hours = ms // 3600000
    ms %= 3600000
    minutes = ms // 60000
    ms %= 60000
    seconds = ms // 1000
    millis = ms % 1000
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def srt_time_to_ms(srt_time: str) -> int:
    """Converts HH:MM:SS,mmm or HH:MM:SS.mmm to milliseconds."""
    srt_time = srt_time.strip().replace(".", ",")
    parts = srt_time.split(":")
    if len(parts) == 3:
        h = int(parts[0])
        m = int(parts[1])
        s_parts = parts[2].split(",")
        s = int(s_parts[0])
        ms = int(s_parts[1]) if len(s_parts) > 1 else 0
        return (h * 3600 + m * 60 + s) * 1000 + ms
    elif len(parts) == 2:
        m = int(parts[0])
        s_parts = parts[1].split(",")
        s = int(s_parts[0])
        ms = int(s_parts[1]) if len(s_parts) > 1 else 0
        return (m * 60 + s) * 1000 + ms
    return 0


def parse_srt(srt_text: str, default_voice: str = "Male") -> List[Dict[str, Any]]:
    """
    Parses standard SRT content into a structured list of entries.
    Detects [M]/[F] speaker tags to automatically select right gender voice profile.
    """
    entries = []
    # Normalize line endings
    normalized = srt_text.replace('\r\n', '\n').replace('\r', '\n')
    blocks = re.split(r"\n{2,}", normalized.strip())

    entry_id = 1
    for block in blocks:
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines:
            continue

        time_line_idx = -1
        for idx, line in enumerate(lines):
            if "-->" in line:
                time_line_idx = idx
                break

        if time_line_idx == -1:
            continue

        time_line = lines[time_line_idx]
        text_lines = lines[time_line_idx + 1:]
        text = " ".join(text_lines).strip()

        parts = time_line.split("-->")
        if len(parts) != 2:
            continue

        start_str = parts[0].strip()
        end_str = parts[1].strip()

        start_ms = srt_time_to_ms(start_str)
        end_ms = srt_time_to_ms(end_str)

        # Guard against MM/SS swapped timestamps from Gemini transcription
        if ":" in start_str:
            parts_s = start_str.replace(".", ",").split(":")
            if len(parts_s) == 3 and int(parts_s[1]) > 0 and int(parts_s[2].split(",")[0]) == 0:
                h, m = int(parts_s[0]), int(parts_s[1])
                ms = int(parts_s[2].split(",")[1]) if len(parts_s[2].split(",")) > 1 else 0
                swapped = (h * 3600 + m) * 1000 + ms
                if swapped < start_ms:
                    start_ms = swapped
                    start_str = ms_to_srt_time(start_ms)

        if ":" in end_str:
            parts_e = end_str.replace(".", ",").split(":")
            if len(parts_e) == 3 and int(parts_e[1]) > 0 and int(parts_e[2].split(",")[0]) == 0:
                h, m = int(parts_e[0]), int(parts_e[1])
                ms = int(parts_e[2].split(",")[1]) if len(parts_e[2].split(",")) > 1 else 0
                swapped = (h * 3600 + m) * 1000 + ms
                if start_ms < swapped:
                    end_ms = swapped
                    end_str = ms_to_srt_time(end_ms)

        if end_ms <= start_ms or (end_ms - start_ms) > 15000:
            end_ms = start_ms + MIN_DURATION_MS
            end_str = ms_to_srt_time(end_ms)

        # Detect gender from SRT text tags: [F] for Female, [M] for Male
        m = re.search(r'\[([MFmf])\]', text)
        if m:
            voice_profile = "Female" if m.group(1).upper() == "F" else "Male"
        else:
            voice_profile = default_voice or "Male"

        entries.append({
            "id": entry_id,
            "start": start_str,
            "end": end_str,
            "start_ms": start_ms,
            "end_ms": end_ms,
            "text": text,
            "voice_profile": voice_profile
        })
        entry_id += 1

    return entries


def _parse_ms(val: Any) -> Optional[int]:
    if val is None:
        return None
    try:
        return int(round(float(val)))
    except (ValueError, TypeError):
        return None


def fix_srt_entry_timestamps(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Validates and fixes SRT entry timestamps according to sequential constraints:
    1. If start time of an entry is smaller than end time of previous entry,
       update the start time to end time of previous entry.
    2. If start time of entry is bigger than start time of next entry,
       set the start time to same as end time of its previous entry.
    3. If end time of an entry is smaller than its start time,
       use next entry start time as end time.
    4. If end time of entry is bigger than start time of next entry,
       cap it to start time of next entry.
    """
    if not entries:
        return []

    fixed = [dict(e) for e in entries]

    # Pre-parse and normalize start_ms and end_ms
    for entry in fixed:
        s_ms = _parse_ms(entry.get("start_ms"))
        if s_ms is None and entry.get("start"):
            s_ms = srt_time_to_ms(str(entry["start"]))
        entry["start_ms"] = max(0, s_ms if s_ms is not None else 0)

        e_ms = _parse_ms(entry.get("end_ms"))
        if e_ms is None and entry.get("end"):
            e_ms = srt_time_to_ms(str(entry["end"]))
        entry["end_ms"] = e_ms if e_ms is not None else (entry["start_ms"] + 1500)

    # Apply the 4 rules iteratively until all dependencies converge (up to 5 passes)
    for _ in range(5):
        changed = False

        # Phase 1: Fix start times (Rules 1 & 2)
        for i in range(len(fixed)):
            prev_entry = fixed[i - 1] if i > 0 else None
            next_entry = fixed[i + 1] if i < len(fixed) - 1 else None
            orig_s = fixed[i]["start_ms"]

            # 1. If start time of an entry is smaller than end time of previous entry, update the start time to end time of previous entry.
            if prev_entry is not None and fixed[i]["start_ms"] < prev_entry["end_ms"]:
                fixed[i]["start_ms"] = prev_entry["end_ms"]

            # 2. If start time of entry is bigger than start time of next entry, set the start time to same as end time of its previous entry.
            if next_entry is not None and fixed[i]["start_ms"] > next_entry["start_ms"]:
                fixed[i]["start_ms"] = prev_entry["end_ms"] if prev_entry is not None else 0

            if fixed[i]["start_ms"] != orig_s:
                changed = True

        # Phase 2: Fix end times (Rules 3 & 4)
        for i in range(len(fixed)):
            next_entry = fixed[i + 1] if i < len(fixed) - 1 else None
            orig_e = fixed[i]["end_ms"]

            # 3. If end time of an entry is smaller than its start time, use next entry start time as end time.
            if fixed[i]["end_ms"] < fixed[i]["start_ms"]:
                if next_entry is not None:
                    fixed[i]["end_ms"] = next_entry["start_ms"]
                else:
                    fixed[i]["end_ms"] = fixed[i]["start_ms"] + 1000

            # 4. If end time of entry is bigger than start time of next entry, cap it to start time of next entry.
            if next_entry is not None and fixed[i]["end_ms"] > next_entry["start_ms"]:
                fixed[i]["end_ms"] = next_entry["start_ms"]

            if fixed[i]["end_ms"] != orig_e:
                changed = True

        if not changed:
            break

    # Synchronize formatted SRT timestamp strings (HH:MM:SS,mmm)
    for entry in fixed:
        entry["start"] = ms_to_srt_time(entry["start_ms"])
        entry["end"] = ms_to_srt_time(entry["end_ms"])

    return fixed


def format_srt(entries: List[Dict[str, Any]]) -> str:
    """
    Formats a list of entries back into valid SRT text.
    Ensures that [M] or [F] tag matches the selected voice_profile.
    Applies timestamp fixes (Rules 1-4) to guarantee valid SRT timings.
    """
    fixed_entries = fix_srt_entry_timestamps(entries)
    lines = []
    for idx, entry in enumerate(fixed_entries, start=1):
        lines.append(str(idx))
        start = entry.get("start") or ms_to_srt_time(entry.get("start_ms", 0))
        end = entry.get("end") or ms_to_srt_time(entry.get("end_ms", 1000))
        lines.append(f"{start} --> {end}")

        text = (entry.get("text") or "").strip()
        voice = (entry.get("voice_profile") or "Male").strip().lower()
        tag = "[F]" if voice == "female" else "[M]"

        # Ensure text is prefixed with the matching [M] / [F] tag
        if re.match(r"^\[[MFmf]\]\s*", text):
            text = re.sub(r"^\[[MFmf]\]\s*", f"{tag} ", text)
        elif not text.startswith("["):
            text = f"{tag} {text}"

        lines.append(text)
        lines.append("")

    return "\n".join(lines)


import threading

# Session map of temporarily rate-limited keys (key -> timestamp when available again)
_KEY_LOCK = threading.Lock()
_KEY_COOLDOWN: Dict[str, float] = {}
_TRANSCRIBE_SEMAPHORE = threading.Semaphore(3)  # Maximum 3 concurrent Gemini transcriptions

def get_exhausted_api_keys() -> set[str]:
    """Returns currently cooled-down API keys."""
    now = time.time()
    with _KEY_LOCK:
        return {k for k, exp in _KEY_COOLDOWN.items() if exp > now}

def clear_exhausted_api_keys():
    """Clears the cooldown API keys map."""
    with _KEY_LOCK:
        _KEY_COOLDOWN.clear()


def transcribe_and_translate_chunk(
    audio_path: str,
    api_key: Optional[str] = None,
    api_keys: Optional[List[str]] = None,
    target_language: str = "kh",
    model_name: str = "gemini-2.5-flash",
    default_voice: str = "Male",
    output_srt_path: Optional[str] = None
) -> List[Dict[str, Any]]:
    """
    Transcribes audio chunk and translates directly to target language SRT in one Gemini call,
    following the generate_and_translate_srt algorithm with 503 retry, model fallback,
    and automatic API key rotation on rate limits (429 / quota exceeded).
    Protected by semaphore to allow controlled multi-group concurrency.
    """
    raw_keys: List[str] = []
    if api_keys:
        raw_keys.extend([k.strip() for k in api_keys if k and k.strip()])
    if api_key and api_key.strip():
        k_single = api_key.strip()
        if k_single not in raw_keys:
            raw_keys.append(k_single)

    if not raw_keys:
        raise ValueError("Gemini API key is required. Please set it in Settings.")

    now = time.time()
    with _KEY_LOCK:
        unexhausted = [k for k in raw_keys if _KEY_COOLDOWN.get(k, 0) <= now]
        exhausted = [k for k in raw_keys if _KEY_COOLDOWN.get(k, 0) > now]
        exhausted.sort(key=lambda k: _KEY_COOLDOWN.get(k, 0))

    keys_to_try = unexhausted + exhausted if unexhausted else list(raw_keys)

    lang_code = normalize_language_code(target_language)
    prompt = get_translation_prompt(lang_code)
    models_to_try = [model_name] + [m for m in MODELS if m != model_name]

    last_error: Optional[Exception] = None

    with _TRANSCRIBE_SEMAPHORE:
        for i, current_key in enumerate(keys_to_try):
            client = None
            audio_file = None
            masked_key = (current_key[:6] + "..." + current_key[-4:]) if len(current_key) > 10 else "***"
            print(f"[API_KEY] Using Gemini API key #{i + 1}/{len(keys_to_try)} ({masked_key})")

            try:
                client = genai.Client(api_key=current_key)
                print(f"[UPLOAD] Uploading {audio_path} to Gemini...")
                audio_file = client.files.upload(file=audio_path)
                print(f"[OK] Upload done: {audio_file.name}")

                response = None
                print("[TRANSCRIBE] Transcribing + Translating with Gemini...")
                for j, model in enumerate(models_to_try):
                    for attempt in range(1, MAX_503_RETRIES + 1):
                        try:
                            print(f"[MODEL] Trying model: {model} (attempt {attempt}/{MAX_503_RETRIES})...")
                            response = client.models.generate_content(
                                model=model,
                                contents=[audio_file, prompt]
                            )
                            print(f"[OK] Model {model} succeeded.")
                            break  # Success - exit retry loop
                        except Exception as model_err:
                            last_error = model_err
                            if _is_503_error(model_err):
                                if attempt < MAX_503_RETRIES:
                                    print(f"[WARN] Model {model} is overloaded (503). Retrying in {RETRY_DELAY_SEC}s... ({attempt}/{MAX_503_RETRIES})")
                                    time.sleep(RETRY_DELAY_SEC)
                                else:
                                    print(
                                        f"[WARN] Model {model} still overloaded after {MAX_503_RETRIES} attempts. "
                                        + (f"Switching to next model..." if j + 1 < len(models_to_try) else "No more models to try.")
                                    )
                                    if j + 1 >= len(models_to_try):
                                        raise RuntimeError("All models overloaded (503)") from model_err
                                    break
                            elif _is_429_error(model_err) and attempt == 1:
                                # Transient rate-limit burst: sleep 2.5s and retry once
                                print(f"[WARN] Model {model} hit burst limit (429). Retrying after 2.5s...")
                                time.sleep(2.5)
                            else:
                                raise model_err

                    if response is not None and response.text:
                        break  # Model succeeded, exit model loop

                if response is None or not response.text:
                    raise RuntimeError(f"No response text received from Gemini models: {last_error}")

                # Success with this key! Clear any active cooldown
                with _KEY_LOCK:
                    _KEY_COOLDOWN.pop(current_key, None)

                # Clean, normalize and fix SRT
                clean_text = clean_srt_output(response.text)
                entries = parse_srt(clean_text, default_voice=default_voice)
                entries = fix_srt_entry_timestamps(entries)
                clean_text = format_srt(entries)

                # Save to file if output path is requested
                if output_srt_path:
                    os.makedirs(os.path.dirname(output_srt_path), exist_ok=True)
                    with open(output_srt_path, "w", encoding="utf-8") as f:
                        f.write(clean_text)
                    print(f"[SAVE] Clean SRT saved to {output_srt_path}")

                return entries

            except Exception as e:
                last_error = e
                print(f"[WARN] API key #{i + 1} ({masked_key}) failed: {e}")

                if _is_429_error(e):
                    print(f"[RATE_LIMIT] API key #{i + 1} hit rate limit (429). Setting 30s cooldown and rotating to next key...")
                    with _KEY_LOCK:
                        _KEY_COOLDOWN[current_key] = time.time() + 30.0
                elif "API_KEY_INVALID" in str(e) or "PERMISSION_DENIED" in str(e):
                    print(f"[INVALID_KEY] API key #{i + 1} is invalid. Setting cooldown...")
                    with _KEY_LOCK:
                        _KEY_COOLDOWN[current_key] = time.time() + 300.0

                remaining_keys = len(keys_to_try) - (i + 1)
                if remaining_keys <= 0:
                    print("[ERROR] All Gemini API keys exhausted or failed.")
                    raise RuntimeError(f"All Gemini API keys exhausted. Last error: {e}") from e

                print(f"[ROTATE] Rotating to next API key ({remaining_keys} remaining)...")

            finally:
                if client is not None and audio_file is not None:
                    try:
                        client.files.delete(name=audio_file.name)
                    except Exception as del_err:
                        print(f"[CLEANUP] Note: Could not delete temporary Gemini file: {del_err}")

    raise RuntimeError(f"Failed to transcribe and translate audio: {last_error}")
