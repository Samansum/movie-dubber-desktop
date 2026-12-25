import os
import re
import json
from pathlib import Path
from typing import List
from pydantic import BaseModel, Field

DEFAULT_BASE_DIR = Path("D:/movies-dubber")

CONFIG_FILE_PATH = Path.home() / ".video_dubber_config.json"

class AppSettings(BaseModel):
    base_dir: str = str(DEFAULT_BASE_DIR)
    gemini_api_key: str = ""
    gemini_api_keys: List[str] = Field(default_factory=list)
    gemini_model: str = "gemini-2.5-flash"
    target_language: str = "kh"
    male_voice: str = "km-KH-PisethNeural"
    female_voice: str = "km-KH-SreyMomNeural"
    chunk_target_seconds: int = 420  # ~7 minutes
    silence_threshold_db: float = -30.0
    min_silence_duration: float = 0.5
    chunk_audio_gain_db: float = 10.0
    voxcpm_characters_dir: str = r"D:\old work\characters"
    voxcpm_model_id: str = "openbmb/VoxCPM2"
    show_srt_time_columns: bool = False

def get_settings() -> AppSettings:
    settings = AppSettings()

    # Collect env keys if any
    env_keys: List[str] = []
    if os.environ.get("GEMINI_API_KEYS"):
        env_keys.extend([k.strip() for k in re.split(r"[,;]", os.environ["GEMINI_API_KEYS"]) if k.strip()])
    for i in range(1, 10):
        val = os.environ.get(f"GEMINI_API_KEY_{i}")
        if val and val.strip():
            env_keys.append(val.strip())
    if os.environ.get("GEMINI_API_KEY") and os.environ["GEMINI_API_KEY"].strip():
        env_keys.append(os.environ["GEMINI_API_KEY"].strip())

    if CONFIG_FILE_PATH.exists():
        try:
            with open(CONFIG_FILE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                settings = AppSettings(**data)
        except Exception as e:
            print(f"Error loading config file: {e}")

    # Synchronize and clean gemini_api_keys
    cleaned_keys: List[str] = []
    for k in settings.gemini_api_keys:
        k_str = (k or "").strip()
        if k_str and k_str not in cleaned_keys:
            cleaned_keys.append(k_str)

    if settings.gemini_api_key and settings.gemini_api_key.strip():
        k_single = settings.gemini_api_key.strip()
        if k_single not in cleaned_keys:
            cleaned_keys.insert(0, k_single)

    for ek in env_keys:
        if ek not in cleaned_keys:
            cleaned_keys.append(ek)

    settings.gemini_api_keys = cleaned_keys
    settings.gemini_api_key = cleaned_keys[0] if cleaned_keys else ""
    settings.chunk_target_seconds = max(60, min(3600, int(settings.chunk_target_seconds or 420)))

    # Ensure base directory exists
    try:
        os.makedirs(settings.base_dir, exist_ok=True)
    except Exception as e:
        print(f"Warning: Could not create base_dir {settings.base_dir}: {e}")
        # fallback to documents if D: drive is not available
        fallback = Path.home() / "Documents" / "movies-dubber"
        fallback.mkdir(parents=True, exist_ok=True)
        settings.base_dir = str(fallback)

    return settings

def save_settings(new_settings: AppSettings):
    cleaned_keys: List[str] = []
    for k in new_settings.gemini_api_keys:
        k_str = (k or "").strip()
        if k_str and k_str not in cleaned_keys:
            cleaned_keys.append(k_str)

    if new_settings.gemini_api_key and new_settings.gemini_api_key.strip():
        k_single = new_settings.gemini_api_key.strip()
        if k_single not in cleaned_keys:
            cleaned_keys.insert(0, k_single)

    new_settings.gemini_api_keys = cleaned_keys
    new_settings.gemini_api_key = cleaned_keys[0] if cleaned_keys else ""
    new_settings.chunk_target_seconds = max(60, min(3600, int(new_settings.chunk_target_seconds or 420)))

    with open(CONFIG_FILE_PATH, "w", encoding="utf-8") as f:
        json.dump(new_settings.model_dump(), f, indent=2)
    os.makedirs(new_settings.base_dir, exist_ok=True)
