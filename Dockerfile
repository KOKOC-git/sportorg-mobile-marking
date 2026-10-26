# Multi-stage or slim python container for sportorg-mobile-marking
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MOBILE_MARKING_MOBILE_DB=/app/data/mobile_marking.db \
    MOBILE_MARKING_HOST=0.0.0.0 \
    MOBILE_MARKING_PORT=8080

WORKDIR /app

# Install runtime dependencies (curl for healthcheck, tzdata for correct timezone timestamps)
RUN apt-get update && \
    apt-get install -y --no-install-recommends curl tzdata && \
    rm -rf /var/lib/apt/lists/*

# Copy backend requirements and install
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

# Create non-root user and persistent directories
RUN useradd -u 1000 -m -s /bin/bash appuser && \
    mkdir -p /app/data /app/backups /app/backend/downloads && \
    chown -R appuser:appuser /app

# Copy application code
COPY --chown=appuser:appuser . /app

USER appuser

EXPOSE 8080

HEALTHCHECK --interval=15s --timeout=5s --start-period=5s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8080/api/health >/dev/null || exit 1

ENTRYPOINT ["python3", "backend/server.py", "--host", "0.0.0.0", "--port", "8080"]
