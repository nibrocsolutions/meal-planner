import os
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Meal Planner"
    data_dir: Path = Path("./data")
    database_url: str | None = None
    host: str = "0.0.0.0"
    port: int = 8097
    ntfy_server_url: str = "https://ntfy.sh"
    ntfy_topic: str = ""
    ntfy_token: str = ""
    timezone: str = "America/New_York"
    vision_api_base_url: str = ""
    vision_api_key: str = ""
    vision_model: str = ""

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite:///{self.data_dir / 'meal-planner.db'}"

    @property
    def resolved_timezone(self) -> str:
        return os.environ.get("TZ") or os.environ.get("TIMEZONE") or self.timezone


settings = Settings()
