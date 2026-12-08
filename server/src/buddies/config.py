from typing import Self
from urllib.parse import urlsplit

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


LOCAL = {("http", "localhost"), ("http", "127.0.0.1")}


class Settings(BaseSettings):
    """Server configuration, read from BUDDIES_* environment variables or a .env file."""

    model_config = SettingsConfigDict(env_prefix="BUDDIES_", env_file=".env", extra="ignore")

    database_url: str = "postgresql://buddies:buddies@localhost:5432/buddies"
    host: str = "127.0.0.1"
    port: int = 8090

    # Sign-in through the company's identity provider: left out, members use
    # their tokens alone. `url` is the address people's browsers and agents
    # reach this server at, and the three below come from the application
    # registered with the provider.
    url: str | None = None
    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: str | None = None

    @field_validator("url", "oidc_issuer", "oidc_client_id", "oidc_client_secret", mode="before")
    @classmethod
    def _unset_when_empty(cls, value: object) -> object:
        """A compose file passes a variable that is not set as an empty one."""
        return value or None

    @field_validator("url")
    @classmethod
    def _safe_to_sign_in_at(cls, value: str | None) -> str | None:
        if value is None:
            return None
        address = urlsplit(value)
        if address.scheme != "https" and (address.scheme, address.hostname) not in LOCAL:
            raise ValueError("must start with https://, or with http:// on localhost")
        return value.rstrip("/")

    @model_validator(mode="after")
    def _sign_in_is_whole(self) -> Self:
        wanted = [self.oidc_issuer, self.oidc_client_id, self.oidc_client_secret]
        if any(wanted) and not all([self.url, *wanted]):
            raise ValueError(
                "sign-in needs BUDDIES_URL, BUDDIES_OIDC_ISSUER, BUDDIES_OIDC_CLIENT_ID and"
                " BUDDIES_OIDC_CLIENT_SECRET together"
            )
        return self
