import os
import re
import subprocess
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from backend.config import get_settings
from backend.pipeline.tts_engine import (
    SAMPLE_RATE,
    _move_into_place,
    _safe_remove,
    _write_silence_sync,
    clean_text_for_tts,
    decode_to_pcm,
    find_ffmpeg,
    has_speakable_content,
    save_entry_metadata,
)
from backend.pipeline.voice_effects import (
    VALID_EFFECT_IDS,
    apply_voice_effect,
    extract_effect_tag,
    normalize_voice_effect,
)

AUDIO_EXTENSIONS = {".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac"}
_GENDER_TAGS = {"m", "f", "male", "female", "my", "fy", "mm", "fm", "mo", "fo", "mb", "fb", "?"}

_MODEL_LOCK = threading.Lock()
_INFERENCE_LOCK = threading.Lock()
_VOXCPM_MODEL: Any = None
_VOXCPM_MODEL_ID: Optional[str] = None


def list_character_voices(characters_dir: Optional[str] = None) -> List[str]:
    """Return sorted audio filenames from the VoxCPM2 characters directory."""
    settings = get_settings()
    target_dir = Path(characters_dir or settings.voxcpm_characters_dir)
    if not target_dir.exists() or not target_dir.is_dir():
        return []

    files = [
        entry.name
        for entry in target_dir.iterdir()
        if entry.is_file() and entry.suffix.lower() in AUDIO_EXTENSIONS
    ]
    files.sort(key=lambda name: name.lower())
    return files


def extract_character_tag(text: str, known_characters: Optional[List[str]] = None) -> Optional[str]:
    """
    Extract [character-filename] from subtitle text, ignoring [M]/[F] gender tags.
    If known_characters is provided, matches case-insensitively against those filenames.
    """
    if not text:
        return None

    known_map = {c.lower(): c for c in (known_characters or [])}
    for match in re.finditer(r"\[([^\[\]]+)\]", text):
        raw = match.group(1).strip()
        if not raw or raw.lower() in _GENDER_TAGS or raw.lower() in VALID_EFFECT_IDS:
            continue
        if known_map:
            if raw.lower() in known_map:
                return known_map[raw.lower()]
        elif Path(raw).suffix.lower() in AUDIO_EXTENSIONS:
            return raw
    return None


def is_voxcpm_character_tag(
    text: str,
    voice_profile: str = "",
    known_characters: Optional[List[str]] = None,
) -> Optional[str]:
    """
    Determine whether an entry should use VoxCPM2 based on its [x] tag or voice_profile.
    Returns the character filename if VoxCPM2 should be used, or None for Edge-TTS ([M]/[F]/[?]).
    """
    chars = known_characters if known_characters is not None else list_character_voices()
    tag = extract_character_tag(text, chars)
    if tag:
        return tag
    vp = (voice_profile or "").strip()
    if vp and vp.lower() not in _GENDER_TAGS:
        return extract_character_tag(f"[{vp}]", chars)
    return None


def resolve_character_audio_path(
    text: str,
    default_character: Optional[str] = None,
    characters_dir: Optional[str] = None,
) -> str:
    """Resolve the reference audio file path for VoxCPM2 voice cloning."""
    settings = get_settings()
    target_dir = Path(characters_dir or settings.voxcpm_characters_dir)
    characters = list_character_voices(str(target_dir))
    if not characters:
        raise FileNotFoundError(f"No character audio files found in {target_dir}")

    chosen = extract_character_tag(text, characters)
    if not chosen and default_character:
        known_map = {c.lower(): c for c in characters}
        chosen = known_map.get(default_character.strip().lower())
    if not chosen:
        chosen = characters[0]

    char_path = target_dir / chosen
    if not char_path.exists():
        raise FileNotFoundError(f"Character audio file not found: {char_path}")
    return str(char_path)


def _get_voxcpm_model():
    """Lazy-load and cache a single VoxCPM2 model instance."""
    global _VOXCPM_MODEL, _VOXCPM_MODEL_ID
    settings = get_settings()
    model_id = settings.voxcpm_model_id or "openbmb/VoxCPM2"

    with _MODEL_LOCK:
        if _VOXCPM_MODEL is not None and _VOXCPM_MODEL_ID == model_id:
            return _VOXCPM_MODEL

        from voxcpm import VoxCPM

        print(f"[VoxCPM2] Loading model '{model_id}'...")
        _VOXCPM_MODEL = VoxCPM.from_pretrained(
            model_id,
            load_denoiser=False,
            device="auto",
        )
        _VOXCPM_MODEL_ID = model_id
        print(f"[VoxCPM2] Model '{model_id}' loaded.")
        return _VOXCPM_MODEL


def _encode_wav_to_mp3(ffmpeg: str, wav_path: str, mp3_path: str) -> None:
    """Convert WAV output to MP3 at 24kHz mono."""
    cmd = [
        ffmpeg,
        "-v", "error",
        "-y",
        "-i", str(wav_path),
        "-ac", "1",
        "-ar", str(SAMPLE_RATE),
        "-codec:a", "libmp3lame",
        "-b:a", "192k",
        str(mp3_path),
    ]
    kwargs: Dict[str, Any] = {"capture_output": True}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.BELOW_NORMAL_PRIORITY_CLASS

    result = subprocess.run(cmd, **kwargs)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode(errors="replace").strip() or "ffmpeg mp3 encode failed")


def _write_wav_pcm16(wav_path: str, wav_data: np.ndarray, sample_rate: int) -> None:
    """Write float or int numpy audio array to a 16-bit mono WAV file."""
    import wave

    arr = np.asarray(wav_data, dtype=np.float32)
    if arr.ndim > 1:
        arr = np.mean(arr, axis=-1 if arr.shape[-1] <= 8 else 0)
    arr = np.clip(arr, -1.0, 1.0)
    pcm16 = (arr * 32767.0).astype(np.int16)

    with wave.open(wav_path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm16.tobytes())


def generate_voxcpm_audio(
    text: str,
    output_path: str,
    voice_profile: str = "Male",
    default_character: Optional[str] = None,
    pcm_path: Optional[str] = None,
    voice_effect: Optional[str] = None,
) -> str:
    """
    Generate a single TTS entry sequentially using VoxCPM2 voice cloning.
    Uses [character-filename] from text (or default_character) to locate the reference audio.
    """
    output_dir = os.path.dirname(output_path)
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)

    resolved_effect = normalize_voice_effect(
        voice_effect if voice_effect is not None else extract_effect_tag(text)
    )

    clean_text = clean_text_for_tts(text)
    if not clean_text or not has_speakable_content(clean_text):
        _write_silence_sync(output_path, 500)
        if pcm_path:
            os.makedirs(os.path.dirname(pcm_path), exist_ok=True)
            Path(pcm_path).write_bytes(b"\x00" * (SAMPLE_RATE // 2 * 2))
        save_entry_metadata(output_path, voice_profile, text, voice_effect=resolved_effect)
        return output_path

    ref_audio_path = resolve_character_audio_path(text, default_character=default_character)
    sidecar_txt = Path(ref_audio_path).with_suffix(".txt")
    prompt_text: Optional[str] = None
    if sidecar_txt.exists():
        try:
            content = sidecar_txt.read_text(encoding="utf-8").strip()
            if content:
                prompt_text = content
        except Exception:
            prompt_text = None

    ffmpeg = find_ffmpeg()
    uid = uuid.uuid4().hex[:10]
    tmp_wav = output_path + f".tmp_{uid}.wav"
    tmp_fx_wav = output_path + f".tmp_fx_{uid}.wav"
    tmp_mp3 = output_path + f".tmp_{uid}.mp3"
    tmp_pcm = (pcm_path + f".tmp_{uid}.pcm") if pcm_path else None

    try:
        with _INFERENCE_LOCK:
            model = _get_voxcpm_model()
            gen_kwargs: Dict[str, Any] = {
                "text": clean_text,
                "reference_wav_path": ref_audio_path,
                "cfg_value": 2.0,
                "inference_timesteps": 10,
                "normalize": True,
            }
            if prompt_text:
                gen_kwargs["prompt_wav_path"] = ref_audio_path
                gen_kwargs["prompt_text"] = prompt_text

            wav = model.generate(**gen_kwargs)
            sample_rate = getattr(getattr(model, "tts_model", None), "sample_rate", SAMPLE_RATE)

        _write_wav_pcm16(tmp_wav, wav, sample_rate)

        if resolved_effect != "none":
            if apply_voice_effect(ffmpeg, tmp_wav, tmp_fx_wav, resolved_effect, SAMPLE_RATE):
                _move_into_place(tmp_fx_wav, tmp_wav)

        _encode_wav_to_mp3(ffmpeg, tmp_wav, tmp_mp3)

        if not os.path.exists(tmp_mp3) or os.path.getsize(tmp_mp3) <= 100:
            raise RuntimeError("VoxCPM2 produced invalid or empty audio.")

        if tmp_pcm:
            decode_to_pcm(ffmpeg, tmp_wav, tmp_pcm)
            _move_into_place(tmp_pcm, pcm_path)  # type: ignore[arg-type]

        _move_into_place(tmp_mp3, output_path)
        save_entry_metadata(output_path, voice_profile, text, voice_effect=resolved_effect)
        return output_path
    finally:
        _safe_remove(tmp_wav)
        _safe_remove(tmp_fx_wav)
        _safe_remove(tmp_mp3)
        _safe_remove(tmp_pcm)
