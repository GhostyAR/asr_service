FROM python:3.12-slim

WORKDIR /app

# curl is required by the compose healthcheck
RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir fastapi==0.110.0 "uvicorn[standard]==0.29.0" pydantic-settings==2.1.0 python-dotenv==1.0.0 python-multipart==0.0.9

COPY mock_asr_service/ ./mock_asr_service/

EXPOSE 8000

CMD ["uvicorn", "mock_asr_service.main:app", "--host", "0.0.0.0", "--port", "8000"]
