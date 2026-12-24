FROM python:3.12-slim
WORKDIR /app
COPY services/safety-guard/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY packages ./packages
COPY services/safety-guard/safety_guard ./safety_guard
ENV PYTHONPATH=/app
EXPOSE 8002
CMD ["uvicorn", "safety_guard.main:app", "--host", "0.0.0.0", "--port", "8002"]
