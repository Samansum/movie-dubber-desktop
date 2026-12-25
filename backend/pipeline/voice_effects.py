import os
import re
import subprocess
from typing import Any, Dict, Optional, Set, Tuple

VOICE_EFFECTS: Dict[str, list[Dict[str, str]]] = {
    "character": [
        {
            "id": "none",
            "label": "None",
            "description": "No character alteration; baseline dubbed voice.",
        },
        {
            "id": "toddler",
            "label": "Toddler / Small Child (3-5 yrs)",
            "description": "Higher pitch (~1.45x) with lighter low-end and brighter formants for very young children.",
        },
        {
            "id": "child",
            "label": "Child / Young",
            "description": "Higher pitch with brighter formant shift.",
        },
        {
            "id": "elderly",
            "label": "Older Adult / Elderly",
            "description": "Slightly lower pitch, reduced high frequencies, optional subtle tremor/raspy texture.",
        },
        {
            "id": "deep",
            "label": "Deep / Heavy",
            "description": "Lowered pitch and boosted low-mids for large or intimidating characters.",
        },
        {
            "id": "monster",
            "label": "Monster / Demon / Creature",
            "description": "Deep pitch drop, doubled/layered voice, and slight distortion or ring modulation.",
        },
        {
            "id": "robot",
            "label": "Robot / AI / Sci-Fi",
            "description": "Subtle flanger, vocoder, or metallic delay.",
        },
        {
            "id": "whisper",
            "label": "Whisper",
            "description": "High-pass filter with light compression (or dedicated whisper style if supported by TTS).",
        },
    ],
    "environment": [
        {
            "id": "phone",
            "label": "Phone / Radio / Walkie-Talkie",
            "description": "Band-pass filter (~300 Hz to ~3 kHz) with light distortion.",
        },
        {
            "id": "pa_system",
            "label": "TV / Megaphone / PA System",
            "description": "Harsher mid-range band-pass filter with subtle metallic slap-back echo.",
        },
        {
            "id": "reverb_large",
            "label": "Large Room / Hall / Cave",
            "description": "Medium-to-long reverb to match open or echoing spaces.",
        },
        {
            "id": "muffled",
            "label": "Muffled / Behind Wall / Helmet",
            "description": "Low-pass filter to reduce high frequencies and simulate blocked sound.",
        },
        {
            "id": "dream",
            "label": "Dream / Flashback / Inner Monologue",
            "description": "Airy reverb with subtle chorus or slight high-pass filter for a detached feel.",
        },
        {
            "id": "crowd",
            "label": "Crowd / Group / Multiple Voices",
            "description": (
                "Duplicates the same voice into 4–8 layered copies with slight timing offsets (20–60 ms), "
                "subtle pitch/formant variations, stereo panning, and light reverb to sound like multiple "
                "people speaking or shouting together."
            ),
        },
    ],
}

VALID_EFFECT_IDS: Set[str] = {
    item["id"]
    for group in VOICE_EFFECTS.values()
    for item in group
}

NON_NONE_EFFECT_IDS: Set[str] = VALID_EFFECT_IDS - {"none"}

# Map of effect_id -> (ffmpeg_filter_flag, filter_graph, output_channels)
_EFFECT_FILTERS: Dict[str, Tuple[str, str, int]] = {
    "toddler": (
        "-af",
        "asetrate=34800,aresample=24000,atempo=0.689655,"
        "highpass=f=320,"
        "equalizer=f=3500:t=q:w=1.4:g=5,"
        "equalizer=f=1200:t=q:w=1.5:g=-2,"
        "alimiter=limit=0.95",
        1,
    ),
    "child": (
        "-af",
        "asetrate=30000,aresample=24000,atempo=0.8,equalizer=f=3000:t=q:w=1.5:g=4,highpass=f=180,alimiter=limit=0.95",
        1,
    ),
    "elderly": (
        "-af",
        "asetrate=22080,aresample=24000,atempo=1.086956,lowpass=f=3200,tremolo=f=5.5:d=0.12,alimiter=limit=0.95",
        1,
    ),
    "deep": (
        "-af",
        "asetrate=19200,aresample=24000,atempo=1.25,equalizer=f=160:t=q:w=1.2:g=6,equalizer=f=320:t=q:w=1.5:g=3,alimiter=limit=0.95",
        1,
    ),
    "monster": (
        "-filter_complex",
        "[0:a]asplit=2[a1][a2];"
        "[a1]asetrate=16320,aresample=24000,atempo=1.470588,equalizer=f=120:t=q:w=1.2:g=6[low];"
        "[a2]asetrate=18000,aresample=24000,atempo=1.333333,adelay=18|18,acrusher=bits=10:mode=log:aa=1:mix=0.35[grit];"
        "[low][grit]amix=inputs=2:weights=1 0.55:normalize=0,acompressor=threshold=-14dB:ratio=3:attack=5:release=50,alimiter=limit=0.95",
        1,
    ),
    "robot": (
        "-af",
        "flanger=delay=4:depth=3:regen=45:width=60:speed=0.8,aecho=0.8:0.72:14|28:0.45|0.3,highpass=f=220,lowpass=f=5500,alimiter=limit=0.95",
        1,
    ),
    "whisper": (
        "-filter_complex",
        "[0:a]highpass=f=1000,highpass=f=1000,lowpass=f=6500,"
        "equalizer=f=3200:t=q:w=1.2:g=6,"
        "acompressor=threshold=-28dB:ratio=6:attack=2:release=40:makeup=4,"
        "volume=0.85[dry];"
        "anoisesrc=color=pink:amplitude=0.06:sample_rate=24000,"
        "highpass=f=1200,lowpass=f=6000[noise];"
        "[dry][noise]amix=inputs=2:duration=first:weights=1 0.35:normalize=0,"
        "alimiter=limit=0.95",
        1,
    ),
    "phone": (
        "-af",
        "highpass=f=450,highpass=f=450,lowpass=f=2600,lowpass=f=2600,"
        "equalizer=f=1300:t=q:w=1.0:g=7,"
        "acompressor=threshold=-20dB:ratio=6:attack=3:release=50:makeup=2,"
        "alimiter=limit=0.95",
        1,
    ),
    "pa_system": (
        "-af",
        "highpass=f=450,lowpass=f=3800,equalizer=f=1800:t=q:w=1.4:g=6,aecho=0.8:0.85:55:0.35,acompressor=threshold=-16dB:ratio=5:attack=5:release=60,alimiter=limit=0.95",
        1,
    ),
    "reverb_large": (
        "-af",
        "highpass=f=160,aecho=0.8:0.75:60|120|210|320:0.4|0.3|0.2|0.12,alimiter=limit=0.95",
        1,
    ),
    "muffled": (
        "-af",
        "lowpass=f=1150,equalizer=f=250:t=q:w=1.2:g=3,equalizer=f=1800:t=q:w=1.0:g=-5,alimiter=limit=0.95",
        1,
    ),
    "dream": (
        "-af",
        "highpass=f=220,chorus=0.8:0.7:35|50:0.18|0.14:0.15|0.2:1.2|1.5,"
        "aecho=0.85:0.75:75|150:0.22|0.12,alimiter=limit=0.95",
        1,
    ),
    "crowd": (
        "-filter_complex",
        "[0:a]asplit=5[c0][c1][c2][c3][c4];"
        "[c0]aformat=channel_layouts=stereo,pan=stereo|c0=0.75*c0|c1=0.75*c0,volume=1.0[p0];"
        "[c1]asetrate=25800,aresample=24000,atempo=0.930233,adelay=55|55,highpass=f=220,lowpass=f=4600,aformat=channel_layouts=stereo,pan=stereo|c0=0.15*c0|c1=0.85*c0,volume=0.72[p1];"
        "[c2]asetrate=22080,aresample=24000,atempo=1.086956,adelay=85|85,highpass=f=180,lowpass=f=4200,aformat=channel_layouts=stereo,pan=stereo|c0=0.85*c0|c1=0.15*c0,volume=0.72[p2];"
        "[c3]asetrate=26880,aresample=24000,atempo=0.892857,adelay=118|118,highpass=f=320,lowpass=f=5200,aformat=channel_layouts=stereo,pan=stereo|c0=0.25*c0|c1=0.75*c0,volume=0.60[p3];"
        "[c4]asetrate=21360,aresample=24000,atempo=1.123596,adelay=152|152,highpass=f=160,lowpass=f=3800,aformat=channel_layouts=stereo,pan=stereo|c0=0.75*c0|c1=0.25*c0,volume=0.60[p4];"
        "[p0][p1][p2][p3][p4]amix=inputs=5:duration=longest:normalize=0,"
        "equalizer=f=2200:t=q:w=1.3:g=3,"
        "acompressor=threshold=-16dB:ratio=3:attack=5:release=60,alimiter=limit=0.95",
        2,
    ),
}


def normalize_voice_effect(effect: Optional[str]) -> str:
    """Return a valid effect ID, defaulting to 'none'."""
    if not effect:
        return "none"
    cleaned = str(effect).strip().lower()
    return cleaned if cleaned in VALID_EFFECT_IDS else "none"


def extract_effect_tag(text: str) -> str:
    """Extract the first known [effect] tag from SRT entry text, or 'none'."""
    if not text:
        return "none"
    for match in re.finditer(r"\[([^\[\]]+)\]", text):
        raw = match.group(1).strip().lower()
        if raw in NON_NONE_EFFECT_IDS:
            return raw
    return "none"


def strip_effect_tags(text: str) -> str:
    """Remove all known [effect] tags from SRT entry text."""
    if not text:
        return ""
    pattern = r"\[\s*(?:" + "|".join(re.escape(eid) for eid in sorted(VALID_EFFECT_IDS)) + r")\s*\]\s*"
    return re.sub(pattern, "", text, flags=re.IGNORECASE).strip()


def get_effect_channels(effect_id: Optional[str]) -> int:
    """Return output channel count (1 for mono, 2 for stereo) for a voice effect."""
    effect = normalize_voice_effect(effect_id)
    if effect in _EFFECT_FILTERS:
        return _EFFECT_FILTERS[effect][2]
    return 1


def _build_atempo_chain(speed: float) -> str:
    """Build an FFmpeg atempo filter chain for speeds > 1.0."""
    parts = []
    remaining = speed
    while remaining > 2.0:
        parts.append("atempo=2.0")
        remaining /= 2.0
    parts.append(f"atempo={remaining:.6f}")
    return ",".join(parts)


def apply_voice_effect(
    ffmpeg: str,
    source_path: str,
    target_path: str,
    effect_id: Optional[str],
    sample_rate: int = 24000,
    speed: float = 1.0,
) -> bool:
    """
    Apply an FFmpeg voice effect filter to source_path and write to target_path.
    When speed > 1.01, tempo adjustment (atempo) is applied BEFORE the effect filter
    in the same FFmpeg pass so reverb/delay/pitch effects are not distorted by time-stretching.
    Supports .mp3 and raw .pcm (s16le) targets.
    Returns True if an effect was applied, False if effect is 'none' or unknown.
    """
    effect = normalize_voice_effect(effect_id)
    if effect == "none" or effect not in _EFFECT_FILTERS:
        return False

    flag, filter_graph, channels = _EFFECT_FILTERS[effect]
    os.makedirs(os.path.dirname(target_path) or ".", exist_ok=True)

    if speed > 1.01:
        atempo_chain = _build_atempo_chain(speed)
        if flag == "-af":
            filter_graph = f"{atempo_chain},{filter_graph}"
        else:
            filter_graph = f"[0:a]{atempo_chain}[spd];" + filter_graph.replace("[0:a]", "[spd]", 1)

    cmd = [
        ffmpeg,
        "-v", "error",
        "-y",
        "-i", str(source_path),
        flag, filter_graph,
        "-ac", str(channels),
        "-ar", str(sample_rate),
    ]
    target_lower = str(target_path).lower()
    if target_lower.endswith(".mp3"):
        cmd += ["-codec:a", "libmp3lame", "-b:a", "192k"]
    elif target_lower.endswith(".pcm"):
        cmd += ["-f", "s16le"]
    cmd.append(str(target_path))

    kwargs: Dict[str, Any] = {"capture_output": True}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.BELOW_NORMAL_PRIORITY_CLASS

    result = subprocess.run(cmd, **kwargs)
    if result.returncode != 0:
        raise RuntimeError(
            f"ffmpeg voice effect '{effect}' failed: "
            + (result.stderr.decode(errors="replace").strip() or "unknown error")
        )
    if not os.path.exists(target_path) or os.path.getsize(target_path) == 0:
        raise RuntimeError(f"ffmpeg voice effect '{effect}' produced empty output")
    return True
