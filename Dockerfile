# Interface web du lab multi-pays (Maison Nova) — démo publique sur Cloud Run.
# Le worker Docling (Phase 3) a son propre Dockerfile : worker/Dockerfile.
#
#   gcloud run deploy maison-nova-lab --source . --region europe-west1 ...
#   (voir docs/multinational/deploiement-cloud-run.md)

FROM mirror.gcr.io/library/python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    RAG_LAB_PUBLIC_DEMO=1

WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install . \
    && useradd --create-home --uid 10001 app

USER app
# Cloud Run fournit $PORT (8080 par défaut).
CMD ["sh", "-c", "exec uvicorn rag_enterprise_lab.multinational.web:app_from_env --factory --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips='*'"]
