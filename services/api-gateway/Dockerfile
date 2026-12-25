FROM python:3.12-slim
WORKDIR /app
COPY services/api-gateway/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY packages ./packages
COPY services/api-gateway/api_gateway ./api_gateway
# Optional sibling packages for USE_REMOTE_SERVICES=false single-container deploys (Render/Railway)
COPY services/tms-adapter/tms_adapter ./services/tms-adapter/tms_adapter
COPY services/safety-guard/safety_guard ./services/safety-guard/safety_guard
COPY services/ops-audit/ops_audit ./services/ops-audit/ops_audit
COPY services/orchestrator/orchestrator ./services/orchestrator/orchestrator
ENV PYTHONPATH=/app
EXPOSE 8000
CMD ["uvicorn", "api_gateway.main:app", "--host", "0.0.0.0", "--port", "8000"]
