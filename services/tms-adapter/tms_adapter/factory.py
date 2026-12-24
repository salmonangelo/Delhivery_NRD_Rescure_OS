from __future__ import annotations

from typing import Callable

from packages.common.config import Settings, get_settings
from tms_adapter.base import BaseTMSProvider
from tms_adapter.sandbox import SandboxTMSProvider

ProviderBuilder = Callable[[Settings], BaseTMSProvider]


def _build_sandbox(cfg: Settings) -> BaseTMSProvider:
    return SandboxTMSProvider(
        base_url=cfg.tms_base_url,
        default_api_key=cfg.tms_api_key,
        rate_limit_per_min=cfg.tms_rate_limit_per_min,
        timeout_seconds=cfg.tms_timeout_seconds,
        max_retries=cfg.tms_max_retries,
        idempotency_db_path=cfg.idempotency_db_path,
    )


PROVIDERS: dict[str, ProviderBuilder] = {
    "sandbox": _build_sandbox,
}


def register_provider(name: str, builder: ProviderBuilder) -> None:
    """Register a custom real-carrier BaseTMSProvider implementation."""
    PROVIDERS[name.strip().lower()] = builder


def create_tms_provider(settings: Settings | None = None) -> BaseTMSProvider:
    cfg = settings or get_settings()
    key = cfg.tms_provider.strip().lower()
    builder = PROVIDERS.get(key)
    if builder is None:
        raise ValueError(f"Unknown TMS_PROVIDER={cfg.tms_provider!r}. Available: {sorted(PROVIDERS)}")
    return builder(cfg)
