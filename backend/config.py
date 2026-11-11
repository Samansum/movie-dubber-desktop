import os
import json
from pathlib import Path
from pydantic import BaseModel

DEFAULT_BASE_DIR = Path("D:/movies-dubber")

CONFIG_FILE_PATH = Path.home() / ".video_dubber_config.json"

class AppSettings(BaseModel):
    base_dir: str = str(DEFAULT_BASE_DIR)
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    target_language: str = "English"
    male_voice: str = "en-US-GuyNeural"
    female_voice: str = "en-US-JennyNeural"
    chunk_target_seconds: int = 420  # ~7 minutes
    silence_threshold_db: float = -30.0
    min_silence_duration: float = 0.5

def get_settings() -> AppSettings:
    settings = AppSettings()
    
    # Priority: Env var > Config file > Default
    if os.environ.get("GEMINI_API_KEY"):
        settings.gemini_api_key = os.environ["GEMINI_API_KEY"]
        
    if CONFIG_FILE_PATH.exists():
        try:
            with open(CONFIG_FILE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                settings = AppSettings(**data)
        except Exception as e:
            print(f"Error loading config file: {e}")
            
    # Always allow env var to override if set
    if os.environ.get("GEMINI_API_KEY") and not settings.gemini_api_key:
        settings.gemini_api_key = os.environ["GEMINI_API_KEY"]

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
    with open(CONFIG_FILE_PATH, "w", encoding="utf-8") as f:
        json.dump(new_settings.model_dump(), f, indent=2)
    os.makedirs(new_settings.base_dir, exist_ok=True)
