# syntax=docker/dockerfile:1
FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 HOME=/tmp
# Légende des images annotées : la police intégrée à Pillow n'a pas les accents.
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
COPY api/requirements.lock /tmp/requirements.lock
RUN pip install --no-deps -r /tmp/requirements.lock
COPY pipeline /app/pipeline
COPY api /app/api
RUN pip install --no-deps /app/pipeline /app/api \
    && useradd --uid 10001 --no-create-home fluocount \
    && install -d -o fluocount /data
USER fluocount
WORKDIR /app/api
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn fluocount_api.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'"]
