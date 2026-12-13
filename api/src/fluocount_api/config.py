from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FLUOCOUNT_", extra="ignore")

    database_url: str = "postgresql+psycopg://fluocount:fluocount@db:5432/fluocount"
    data_dir: Path = Path("/data")
    admin_email: str = ""
    admin_password: str = ""
    cookie_secure: bool = False  # à activer dès que le site est servi en HTTPS
    session_days: int = 30
    link_days: int = 7
    max_file_mb: int = 500
    max_pairs_per_job: int = 200
    user_quota_gb: int = 50
    chunk_mb: int = 8
    stale_job_minutes: int = 10


@lru_cache
def get_settings() -> Settings:
    return Settings()
