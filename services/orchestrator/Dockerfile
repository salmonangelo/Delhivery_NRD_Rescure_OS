FROM python:3.12-slim
WORKDIR /app
COPY services/orchestrator/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY packages ./packages
COPY services/orchestrator/orchestrator ./orchestrator
ENV PYTHONPATH=/app
EXPOSE 8004
CMD ["uvicorn", "orchestrator.main:app", "--host", "0.0.0.0", "--port", "8004"]
