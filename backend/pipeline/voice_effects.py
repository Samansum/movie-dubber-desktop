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
    "child": (
        "-af",
        "asetrate=30000,aresample=24000,atempo=0.8,equalizer=f=3000:t=q:w=1.5:g=4,highpass=f=180",
        1,
    ),
    "elderly": (
        "-af",
        "asetrate=22080,aresample=24000,atempo=1.086956,lowpass=f=3200,tremolo=f=5.5:d=0.2",
        1,
    ),
    "deep": (
        "-af",
        "asetrate=19200,aresample=24000,atempo=1.25,equalizer=f=160:t=q:w=1.2:g=6,equalizer=f=320:t=q:w=1.5:g=3",
        1,
    ),
    "monster": (
        "-filter_complex",
        "[0:a]asplit=2[a1][a2];"
        "[a1]asetrate=16320,aresample=24000,atempo=1.470588,equalizer=f=120:t=q:w=1.2:g=6[low];"
        "[a2]asetrate=18000,aresample=24000,atempo=1.333333,adelay=18|18,acrusher=bits=10:mode=log:aa=1:mix=0.35[grit];"
        "[low][grit]amix=inputs=2:weights=1 0.55:normalize=0,acompressor=threshold=-14dB:ratio=3:attack=5:release=50",
        1,
    ),
    "robot": (
        "-af",
        "flanger=delay=4:depth=3:regen=45:width=60:speed=0.8,aecho=0.8:0.88:14|28:0.45|0.3,highpass=f=220,lowpass=f=5500",
        1,
    ),
    "whisper": (
        "-af",
        "highpass=f=700,equalizer=f=2800:t=q:w=1.2:g=4,acompressor=threshold=-22dB:ratio=4:attack=5:release=80,volume=1.35",
        1,
    ),
    "phone": (
        "-af",
        "highpass=f=300,lowpass=f=3000,acrusher=bits=9:mode=log:aa=1:mix=0.25,acompressor=threshold=-18dB:ratio=4:attack=5:release=60",
        1,
    ),
    "pa_system": (
        "-af",
        "highpass=f=450,lowpass=f=3800,equalizer=f=1800:t=q:w=1.4:g=6,aecho=0.8:0.85:55:0.35,acompressor=threshold=-16dB:ratio=5:attack=5:release=60",
        1,
    ),
    "reverb_large": (
        "-af",
        "aecho=0.8:0.88:60|120|210|320:0.45|0.35|0.25|0.15",
        1,
    ),
    "muffled": (
        "-af",
        "lowpass=f=650,lowpass=f=650,equalizer=f=220:t=q:w=1.2:g=3",
        1,
    ),
    "dream": (
        "-af",
        "highpass=f=180,chorus=0.7:0.9:45|60:0.35|0.28:0.25|0.35:2|2.3,aecho=0.8:0.88:80|170:0.4|0.25",
        1,
    ),
    "crowd": (
        "-filter_complex",
        "[0:a]asplit=5[c0][c1][c2][c3][c4];"
        "[c0]aformat=channel_layouts=stereo,pan=stereo|c0=0.8*c0|c1=0.2*c0[p0];"
        "[c1]asetrate=24720,aresample=24000,atempo=0.970874,adelay=24|24,aformat=channel_layouts=stereo,pan=stereo|c0=0.25*c0|c1=0.75*c0[p1];"
        "[c2]asetrate=23280,aresample=24000,atempo=1.030928,adelay=38|38,aformat=channel_layouts=stereo,pan=stereo|c0=0.65*c0|c1=0.35*c0[p2];"
        "[c3]asetrate=25200,aresample=24000,atempo=0.952381,adelay=49|49,aformat=channel_layouts=stereo,pan=stereo|c0=0.35*c0|c1=0.65*c0[p3];"
        "[c4]asetrate=22800,aresample=24000,atempo=1.052632,adelay=58|58,aformat=channel_layouts=stereo,pan=stereo|c0=0.5*c0|c1=0.5*c0[p4];"
        "[p0][p1][p2][p3][p4]amix=inputs=5:duration=longest:normalize=0,volume=0.4,aecho=0.8:0.88:45|95:0.3|0.18,acompressor=threshold=-14dB:ratio=3:attack=5:release=60",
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


def apply_voice_effect(
    ffmpeg: str,
    source_path: str,
    target_path: str,
    effect_id: Optional[str],
    sample_rate: int = 24000,
) -> bool:
    """
    Apply an FFmpeg voice effect filter to source_path and write to target_path.
    Returns True if an effect was applied, False if effect is 'none' or unknown.
    """
    effect = normalize_voice_effect(effect_id)
    if effect == "none" or effect not in _EFFECT_FILTERS:
        return False

    flag, filter_graph, channels = _EFFECT_FILTERS[effect]
    os.makedirs(os.path.dirname(target_path) or ".", exist_ok=True)

    cmd = [
        ffmpeg,
        "-v", "error",
        "-y",
        "-i", str(source_path),
        flag, filter_graph,
        "-ac", str(channels),
        "-ar", str(sample_rate),
    ]
    if str(target_path).lower().endswith(".mp3"):
        cmd += ["-codec:a", "libmp3lame", "-b:a", "192k"]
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
