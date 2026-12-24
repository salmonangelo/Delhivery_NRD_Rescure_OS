from __future__ import annotations

from fastapi import FastAPI

from packages.common.schemas import GuardPostRequest, GuardPostResponse, GuardPreRequest, GuardPreResponse
from safety_guard.guard import SafetyGuard

app = FastAPI(title="Dellivery Safety Guard Service", version="1.0.0")
_guard = SafetyGuard()


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "safety-guard"}


@app.post("/v1/guard/pre", response_model=GuardPreResponse)
async def guard_pre(req: GuardPreRequest) -> GuardPreResponse:
    return _guard.pre_llm_check(req)


@app.post("/v1/guard/post", response_model=GuardPostResponse)
async def guard_post(req: GuardPostRequest) -> GuardPostResponse:
    return _guard.post_llm_check(req)
