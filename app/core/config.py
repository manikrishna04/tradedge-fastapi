from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / ".env")


def _parse_csv(raw_value: str | None, default: list[str]) -> list[str]:
    if not raw_value:
        return default

    return [item.strip() for item in raw_value.split(",") if item.strip()]


class Settings(BaseModel):
    app_name: str = "TradEdge FastAPI"
    environment: str = "development"
    log_level: str = "INFO"
    api_prefix: str = "/api/xflow"
    host: str = "0.0.0.0"
    port: int = 8000
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ]
    )
    xflow_api_base: str = "https://api.xflowpay.com/v1"
    xflow_secret_key: str = ""
    xflow_parent_account_id: str | None = None
    xflow_platform_account_id: str | None = None
    request_timeout_seconds: float = 30.0

    @property
    def normalized_xflow_base(self) -> str:
        trimmed = self.xflow_api_base.strip().rstrip("/")
        if trimmed.endswith("/v1") or trimmed.endswith("/v2") or trimmed.endswith("/v3"):
            return trimmed
        return f"{trimmed}/v1"

    @property
    def resolved_parent_account_id(self) -> str | None:
        return self.xflow_parent_account_id or self.xflow_platform_account_id

    @property
    def is_xflow_configured(self) -> bool:
        return bool(self.xflow_secret_key.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(
        app_name=os.getenv("APP_NAME", "TradEdge FastAPI"),
        environment=os.getenv("APP_ENV", "development"),
        log_level=os.getenv("LOG_LEVEL", "INFO"),
        api_prefix=os.getenv("API_PREFIX", "/api/xflow"),
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "8000")),
        cors_origins=_parse_csv(
            os.getenv("CORS_ORIGINS"),
            [
                "http://localhost:3000",
                "http://127.0.0.1:3000",
            ],
        ),
        xflow_api_base=os.getenv("XFLOW_API_BASE", "https://api.xflowpay.com/v1"),
        xflow_secret_key=os.getenv("XFLOW_SECRET_KEY", ""),
        xflow_parent_account_id=os.getenv("XFLOW_PARENT_ACCOUNT_ID") or None,
        xflow_platform_account_id=os.getenv("XFLOW_PLATFORM_ACCOUNT_ID") or None,
        request_timeout_seconds=float(os.getenv("REQUEST_TIMEOUT_SECONDS", "30")),
    )
