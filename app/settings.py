from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent


def _path(name: str, default: str) -> Path:
    value = Path(os.getenv(name, default))
    return value if value.is_absolute() else BASE_DIR / value


DEMO_SECRET_KEY = "local-development-key"

DEMO_OWNER_PASSWORD = "demo123"

DEMO_OWNER_EMAIL = "demo@lingua.local"

@dataclass(frozen=True)
class Settings:
    app_env: str = os.getenv("APP_ENV", "development")
    secret_key: str = os.getenv("APP_SECRET_KEY", DEMO_SECRET_KEY)
    owner_email: str = os.getenv("OWNER_EMAIL", DEMO_OWNER_EMAIL)
    owner_password: str = os.getenv("OWNER_PASSWORD", DEMO_OWNER_PASSWORD)
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    openai_model: str = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
    openai_transcription_model: str = os.getenv("OPENAI_TRANSCRIPTION_MODEL", "gpt-4o-mini-transcribe")
    openai_tts_model: str = os.getenv("OPENAI_TTS_MODEL", "gpt-4o-mini-tts")
    openai_tts_voice: str = os.getenv("OPENAI_TTS_VOICE", "cedar")
    youtube_api_key: str = os.getenv("YOUTUBE_API_KEY", "")
    obsidian_path: Path = _path("OBSIDIAN_VAULT_PATH", "obsidian-vault")
    database_path: Path = _path("DATABASE_PATH", "data/lingua360.db")
    voice_path: Path = _path("VOICE_STORAGE_PATH", "data/voices")
    reference_audio_path: Path = _path("REFERENCE_AUDIO_PATH", "data/reference_audio")
    telegram_enabled: bool = os.getenv("TELEGRAM_ENABLED", "false").lower() == "true"


    @property
    def local(self) -> bool:
        return self.app_env.strip().lower() in {"development", "test", "local"}

    def __post_init__(self):
        if not self.local and (
            self.secret_key.strip() == DEMO_SECRET_KEY or len(self.secret_key.strip()) < 32
            or self.owner_password.strip() == DEMO_OWNER_PASSWORD or len(self.owner_password.strip()) < 12
            or self.owner_email.strip().lower() == DEMO_OWNER_EMAIL or not self.owner_email.strip()
        ):
            raise ValueError("Configure owner credentials and a separate application secret")


settings = Settings()
