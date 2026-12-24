FROM python:3.12-slim
WORKDIR /app
COPY services/tms-adapter/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY packages ./packages
COPY services/tms-adapter/tms_adapter ./tms_adapter
ENV PYTHONPATH=/app
EXPOSE 8001
CMD ["uvicorn", "tms_adapter.main:app", "--host", "0.0.0.0", "--port", "8001"]
