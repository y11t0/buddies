from typing import Annotated, Self
from urllib.parse import urlsplit

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from buddies.core.identity import normalize_scope


LOCAL = {("http", "localhost"), ("http", "127.0.0.1")}


class Settings(BaseSettings):
    """Server configuration, read from BUDDIES_* environment variables or a .env file."""

    model_config = SettingsConfigDict(env_prefix="BUDDIES_", env_file=".env", extra="ignore")

    database_url: str = "postgresql://buddies:buddies@localhost:5432/buddies"
    host: str = "127.0.0.1"
    port: int = 8090

    # The repos this server keeps memory for, separated by commas: `github.com/acme`
    # is every repo of that owner. Left out, it is every repo its members work in,
    # their personal ones too.
    repos: Annotated[list[str], NoDecode] = []

    # Sign-in through the company's identity provider: left out, members use
    # their tokens alone. `url` is the address people's browsers and agents
    # reach this server at, and the three below come from the application
    # registered with the provider.
    url: str | None = None
    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: str | None = None

    # Search by meaning as well as by words: left out, search is by words alone.
    # `embeddings_url` is an OpenAI-compatible API (the address that has
    # /embeddings below it), local or remote, and the key is for one that asks.
    embeddings_url: str | None = None
    embeddings_model: str | None = None
    embeddings_key: str | None = None

    @field_validator(
        "url", "oidc_issuer", "oidc_client_id", "oidc_client_secret",
        "embeddings_url", "embeddings_model", "embeddings_key", mode="before",
    )  # fmt: skip
    @classmethod
    def _unset_when_empty(cls, value: object) -> object:
        """A compose file passes a variable that is not set as an empty one."""
        return value or None

    @field_validator("repos", mode="before")
    @classmethod
    def _repos_by_name(cls, value: str | list[str]) -> list[str]:
        entries = value.split(",") if isinstance(value, str) else value
        return [normalize_scope(entry) for entry in entries if entry.strip()]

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

    @model_validator(mode="after")
    def _a_model_has_an_address(self) -> Self:
        if bool(self.embeddings_url) != bool(self.embeddings_model):
            raise ValueError("search by meaning needs BUDDIES_EMBEDDINGS_URL and BUDDIES_EMBEDDINGS_MODEL together")
        return self
