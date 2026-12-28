# Multi-arch friendly (amd64 + arm64) for a Raspberry Pi or any Docker host.
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data \
    PORT=8097 \
    TZ=America/New_York \
    TIMEZONE=America/New_York \
    NTFY_SERVER_URL=https://ntfy.sh \
    WHISPER_MODEL=small.en \
    WHISPER_MODEL_DIR=/opt/whisper \
    WHISPER_COMPUTE_TYPE=float32

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl tzdata tesseract-ocr ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && python -c "from faster_whisper import WhisperModel; WhisperModel('small.en', device='cpu', compute_type='float32', download_root='/opt/whisper')"

COPY app ./app

RUN mkdir -p /data \
    && useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app /data /opt/whisper

USER appuser

VOLUME ["/data"]
EXPOSE 8097

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD curl -fsS "http://127.0.0.1:${PORT}/api/health" || exit 1

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
