from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from pydantic import BaseModel, Field


def _load_project_dotenv() -> None:
    """Load root .env for local dev/eval without overriding explicit host/Docker env vars."""
    env_path = Path(__file__).resolve().parents[2] / ".env"
    if not env_path.exists():
        return
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(env_path, override=False)


_load_project_dotenv()


def _bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _list_env(name: str, default: list[str]) -> list[str]:
    raw = os.getenv(name)
    if not raw:
        return default
    return [item.strip() for item in raw.split(",") if item.strip()]


class Settings(BaseModel):
    # Deployment mode
    use_remote_services: bool = Field(default_factory=lambda: _bool_env("USE_REMOTE_SERVICES", False))

    # Microservice URLs (when use_remote_services=True)
    tms_adapter_url: str = Field(default_factory=lambda: os.getenv("TMS_ADAPTER_URL", "http://localhost:8001"))
    safety_guard_url: str = Field(default_factory=lambda: os.getenv("SAFETY_GUARD_URL", "http://localhost:8002"))
    ops_audit_url: str = Field(default_factory=lambda: os.getenv("OPS_AUDIT_URL", "http://localhost:8003"))
    orchestrator_url: str = Field(default_factory=lambda: os.getenv("ORCHESTRATOR_URL", "http://localhost:8004"))

    # TMS config
    tms_provider: str = Field(default_factory=lambda: os.getenv("TMS_PROVIDER", "sandbox"))
    tms_base_url: str = Field(default_factory=lambda: os.getenv("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net"))
    tms_api_key: str = Field(default_factory=lambda: os.getenv("TMS_API_KEY", ""))
    tms_rate_limit_per_min: int = Field(default_factory=lambda: int(os.getenv("TMS_RATE_LIMIT_PER_MIN", "26")))
    tms_timeout_seconds: float = Field(default_factory=lambda: float(os.getenv("TMS_TIMEOUT_SECONDS", "12.0")))
    tms_max_retries: int = Field(default_factory=lambda: int(os.getenv("TMS_MAX_RETRIES", "4")))
    tms_poll_interval_seconds: int = Field(default_factory=lambda: int(os.getenv("TMS_POLL_INTERVAL_SECONDS", "30")))
    tms_poll_enabled: bool = Field(default_factory=lambda: _bool_env("TMS_POLL_ENABLED", False))
    tms_webhook_secret: str = Field(default_factory=lambda: os.getenv("TMS_WEBHOOK_SECRET", ""))

    # LLM config (multi-provider free-tier failover chain -> deterministic rule parser)
    llm_provider: str = Field(default_factory=lambda: os.getenv("LLM_PROVIDER", "gemini"))
    llm_fallback_order: list[str] = Field(
        default_factory=lambda: _list_env("LLM_FALLBACK_ORDER", ["gemini", "groq", "openrouter"])
    )
    llm_model: str = Field(default_factory=lambda: os.getenv("LLM_MODEL", "gemini-3.5-flash-lite"))
    gemini_api_key: str = Field(default_factory=lambda: os.getenv("GEMINI_API_KEY", ""))
    groq_api_key: str = Field(default_factory=lambda: os.getenv("GROQ_API_KEY", ""))
    groq_model: str = Field(default_factory=lambda: os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"))
    groq_base_url: str = Field(default_factory=lambda: os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1"))
    openrouter_api_key: str = Field(default_factory=lambda: os.getenv("OPENROUTER_API_KEY", ""))
    openrouter_model: str = Field(default_factory=lambda: os.getenv("OPENROUTER_MODEL", "openrouter/free"))
    openrouter_base_url: str = Field(
        default_factory=lambda: os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    )
    llm_timeout_seconds: float = Field(default_factory=lambda: float(os.getenv("LLM_TIMEOUT_SECONDS", "15.0")))
    llm_max_retries: int = Field(default_factory=lambda: int(os.getenv("LLM_MAX_RETRIES", "3")))
    llm_min_interval_seconds: float = Field(
        default_factory=lambda: float(os.getenv("LLM_MIN_INTERVAL_SECONDS", "0.0"))
    )

    # Storage
    database_url: str = Field(default_factory=lambda: os.getenv("DATABASE_URL", "sqlite:///./data/runtime/ndr_rescue.db"))
    idempotency_db_path: str = Field(
        default_factory=lambda: os.getenv("IDEMPOTENCY_DB_PATH", "./data/runtime/tms_idempotency.db")
    )
    redis_url: str = Field(default_factory=lambda: os.getenv("REDIS_URL", ""))

    # Eval & compliance (fail-closed by default; set ENABLE_EVAL_HOOKS=true only for grading env)
    enable_eval_hooks: bool = Field(default_factory=lambda: _bool_env("ENABLE_EVAL_HOOKS", False))
    ops_support_email: str = Field(default_factory=lambda: os.getenv("OPS_SUPPORT_EMAIL", "ops@dellivery.example"))
    ops_support_phone: str = Field(default_factory=lambda: os.getenv("OPS_SUPPORT_PHONE", "+91-124-400-0100"))
    voice_fallback_enabled: bool = Field(default_factory=lambda: _bool_env("VOICE_FALLBACK_ENABLED", True))
    voice_fallback_webhook_url: str = Field(default_factory=lambda: os.getenv("VOICE_FALLBACK_WEBHOOK_URL", ""))
    voice_fallback_cost_inr: float = Field(default_factory=lambda: float(os.getenv("VOICE_FALLBACK_COST_INR", "2.50")))

    # Pricing (₹ cost per rescued shipment)
    usd_to_inr: float = Field(default_factory=lambda: float(os.getenv("USD_TO_INR", "84.0")))
    llm_input_cost_per_1m_usd: float = Field(default_factory=lambda: float(os.getenv("LLM_INPUT_COST_PER_1M_USD", "0.30")))
    llm_output_cost_per_1m_usd: float = Field(
        default_factory=lambda: float(os.getenv("LLM_OUTPUT_COST_PER_1M_USD", "2.50"))
    )
    whatsapp_msg_cost_inr: float = Field(default_factory=lambda: float(os.getenv("WHATSAPP_MSG_COST_INR", "0.145")))
    infra_amortized_per_shipment_inr: float = Field(
        default_factory=lambda: float(os.getenv("INFRA_AMORTIZED_PER_SHIPMENT_INR", "0.20"))
    )

    # Gateway
    cors_origins: list[str] = Field(
        default_factory=lambda: _list_env("CORS_ORIGINS", ["http://localhost:3000", "http://127.0.0.1:3000"])
    )
    log_level: str = Field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reload_settings() -> Settings:
    get_settings.cache_clear()
    return get_settings()
