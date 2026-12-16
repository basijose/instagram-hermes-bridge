from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration. Secrets come from the environment, never defaults."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Meta app identity (public values; configurable but have real defaults from the task)
    meta_app_id: str = Field(default="1502457792070522", alias="META_APP_ID")
    meta_business_id: str = Field(default="1207641854921177", alias="META_BUSINESS_ID")
    meta_config_id: str = Field(default="1193132439940665", alias="META_CONFIG_ID")

    # Secrets (REQUIRED from env; no defaults)
    meta_app_secret: str = Field(alias="META_APP_SECRET")
    meta_webhook_verify_token: str = Field(alias="META_WEBHOOK_VERIFY_TOKEN")
    bridge_api_key: str = Field(alias="BRIDGE_API_KEY")
    token_encryption_key: str = Field(alias="TOKEN_ENCRYPTION_KEY")
    csrf_secret: str = Field(alias="CSRF_SECRET", min_length=32)

    # URLs
    meta_redirect_uri: str = Field(alias="META_REDIRECT_URI")
    meta_webhook_url: str = Field(default="", alias="META_WEBHOOK_URL")
    public_base_url: str = Field(default="https://waapi.coprica.com", alias="PUBLIC_BASE_URL")

    # Graph API / storage
    graph_api_version: str = Field(default="v27.0", alias="GRAPH_API_VERSION")
    database_path: str = Field(default="./data/bridge.db", alias="DATABASE_PATH")

    # OAuth scopes requested for Instagram Unified Login
    oauth_scopes: str = Field(
        default="instagram_business_basic,instagram_business_content_publish,"
                "instagram_business_manage_comments,instagram_business_manage_insights",
        alias="OAUTH_SCOPES",
    )

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = Field(default="INFO", alias="LOG_LEVEL")

    @property
    def scope_list(self) -> list[str]:
        return [s.strip() for s in self.oauth_scopes.split(",") if s.strip()]

    def ensure_data_dir(self) -> None:
        Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
