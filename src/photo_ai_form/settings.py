from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Render задаёт PORT сам; HOST=0.0.0.0 и FORWARDED_ALLOW_IPS=* — в render.yaml
    host: str = "127.0.0.1"
    port: int = 8000
    forwarded_allow_ips: str = "127.0.0.1"

    llm_provider: Literal["mock", "openrouter", "gigachat"] = "mock"
    llm_timeout: float = 90.0

    openrouter_api_key: str = ""
    openrouter_models: list[str] = [
        "google/gemma-4-31b-it:free",
        "nvidia/nemotron-3.5-super-vl:free",
        "google/gemma-4-26b-a4b-it:free",
    ]

    gigachat_credentials: str = ""
    gigachat_scope: str = "GIGACHAT_API_PERS"
    gigachat_model: str = "GigaChat-2-Pro"
    gigachat_ca_bundle: Path = ROOT / "certs" / "russian_trusted_root_ca.pem"

    config_dir: Path = ROOT / "config"
    max_photos: int = 3
    max_photo_mb: int = 10
    image_max_side: int = 1280
    rate_limit_per_hour: int = 20

    telegram_bot_token: str = ""
    telegram_chat_id: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
