# Single-service image for Render: API + frontend in one container, no separate Celery worker.
# Local development uses docker-compose.yml with backend/Dockerfile instead.
FROM python:3.12-slim-trixie

WORKDIR /app

# WeasyPrint (PDF preview) needs Pango; Liberation fonts are metric-compatible with
# Times New Roman / Courier New, so the PDF lays out like the .docx in Word
RUN apt-get update \
 && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-liberation \
 && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ .
COPY frontend/ /frontend/

# No worker: builds run inside the web process, GENERATION_CONCURRENCY at a time (keep 1–2 on
# 512 MB). More uvicorn processes: WEB_CONCURRENCY. All tuning variables are listed in README.md.
# CLIENT_IP_HEADER: Render's Cloudflare edge sets True-Client-IP; X-Forwarded-For can be
# forged by the client (rate limits per address rely on this). API_DOCS: no public /docs.
ENV FRONTEND_DIR=/frontend \
    UPLOADS_DIR=/app/uploads \
    GENERATED_DIR=/app/generated \
    CELERY_TASK_ALWAYS_EAGER=true \
    GENERATION_CONCURRENCY=2 \
    CLIENT_IP_HEADER=True-Client-IP \
    API_DOCS=false

EXPOSE 8000

# Render passes the port in $PORT
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
