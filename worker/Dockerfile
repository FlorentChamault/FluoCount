# syntax=docker/dockerfile:1
# Pipeline d'analyse FluoCount. Après le build, plus aucun accès réseau n'est nécessaire.
#   CPU : docker build -f worker/Dockerfile -t fluocount-worker .
#   GPU : ajouter --build-arg TORCH_INDEX=https://download.pytorch.org/whl/cu132   (non testé : pas de GPU ici)

FROM python:3.11-slim AS weights
# Révision et empreinte figées : un build ne peut pas embarquer un autre modèle par surprise.
ARG MODEL_REVISION=7c61431b5fbb078f3296754bd15d9f51b320f837
ARG MODEL_SHA256=0f1cc3f7ecdd8a037a57c6c48d9d8921391be4cbce3fa9f13c3e3a2e1253c667
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
# Le téléchargement (1,2 Go) reprend là où il s'est arrêté en cas de coupure.
RUN mkdir /models && for i in 1 2 3 4 5; do \
      curl -fsSL -C - -o /models/cpsam_v2 \
        "https://huggingface.co/mouseland/cellpose-sam/resolve/${MODEL_REVISION}/cpsam_v2" && break; \
      sleep 5; \
    done \
    && echo "${MODEL_SHA256}  /models/cpsam_v2" | sha256sum -c -

FROM python:3.11-slim
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    FLUOCOUNT_MODEL_PATH=/models/cpsam_v2 \
    HOME=/tmp MPLCONFIGDIR=/tmp
RUN pip install --index-url "${TORCH_INDEX}" torch==2.15.0 torchvision==0.29.2
COPY worker/requirements.lock /tmp/worker.lock
COPY api/requirements.lock /tmp/api.lock
RUN pip install --no-deps -r /tmp/worker.lock -r /tmp/api.lock
COPY --from=weights /models /models
COPY pipeline /app/pipeline
COPY api /app/api
COPY worker /app/worker
RUN pip install --no-deps /app/pipeline /app/api /app/worker \
    && useradd --uid 10001 --no-create-home fluocount \
    && install -d -o fluocount /data
USER fluocount
WORKDIR /data
# En ligne de commande par défaut ; docker-compose.yml lance le worker à la place.
ENTRYPOINT ["fluocount"]
