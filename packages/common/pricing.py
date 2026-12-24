from __future__ import annotations

from dataclasses import dataclass
from packages.common.config import Settings, get_settings


@dataclass(frozen=True)
class CostSnapshot:
    llm_input_tokens: int
    llm_output_tokens: int
    outbound_messages: int
    voice_fallback_calls: int
    llm_cost_inr: float
    whatsapp_cost_inr: float
    voice_cost_inr: float
    infra_cost_inr: float
    total_cost_inr: float


def calculate_conversation_cost_inr(
    llm_input_tokens: int = 0,
    llm_output_tokens: int = 0,
    outbound_messages: int = 0,
    voice_fallback_calls: int = 0,
    settings: Settings | None = None,
) -> CostSnapshot:
    cfg = settings or get_settings()
    llm_usd = (
        (max(llm_input_tokens, 0) / 1_000_000.0) * cfg.llm_input_cost_per_1m_usd
        + (max(llm_output_tokens, 0) / 1_000_000.0) * cfg.llm_output_cost_per_1m_usd
    )
    llm_cost_inr = llm_usd * cfg.usd_to_inr
    whatsapp_cost_inr = max(outbound_messages, 0) * cfg.whatsapp_msg_cost_inr
    voice_cost_inr = max(voice_fallback_calls, 0) * cfg.voice_fallback_cost_inr
    infra_cost_inr = cfg.infra_amortized_per_shipment_inr
    total = llm_cost_inr + whatsapp_cost_inr + voice_cost_inr + infra_cost_inr
    return CostSnapshot(
        llm_input_tokens=llm_input_tokens,
        llm_output_tokens=llm_output_tokens,
        outbound_messages=outbound_messages,
        voice_fallback_calls=voice_fallback_calls,
        llm_cost_inr=round(llm_cost_inr, 4),
        whatsapp_cost_inr=round(whatsapp_cost_inr, 4),
        voice_cost_inr=round(voice_cost_inr, 4),
        infra_cost_inr=round(infra_cost_inr, 4),
        total_cost_inr=round(total, 4),
    )
