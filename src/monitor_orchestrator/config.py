from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MONITOR_", env_file=".env", extra="ignore")
    log_dir: Path = Path("./data/processing")
    log_level: str = "INFO"
    api_key: SecretStr = SecretStr("")
