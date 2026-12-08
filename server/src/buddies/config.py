from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Server configuration, read from BUDDIES_* environment variables or a .env file."""

    model_config = SettingsConfigDict(env_prefix="BUDDIES_", env_file=".env", extra="ignore")

    database_url: str = "postgresql://buddies:buddies@localhost:5432/buddies"
    host: str = "127.0.0.1"
    port: int = 8090
