# syntax=docker/dockerfile:1
# Build from repository root:
#   docker build -f service_a_orchestrator/Dockerfile -t vericall-orchestrator .

FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /build

RUN pip install --no-cache-dir uv==0.6.6

COPY shared /build/shared
COPY service_a_orchestrator/pyproject.toml /build/service_a_orchestrator/pyproject.toml
COPY service_a_orchestrator/orchestrator /build/service_a_orchestrator/orchestrator

ENV VIRTUAL_ENV=/opt/venv \
    PATH="/opt/venv/bin:${PATH}"

ARG INSTALL_EXTRAS=""

WORKDIR /build/service_a_orchestrator
RUN uv venv /opt/venv && \
    uv pip install --no-cache /build/shared && \
    uv pip install --no-cache ".${INSTALL_EXTRAS}"

FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:${PATH}" \
    PORT=8080 \
    GOOGLE_GENAI_USE_ENTERPRISE=true \
    GOOGLE_CLOUD_PROJECT=gemini-sprints26hyd-1328 \
    GOOGLE_CLOUD_LOCATION=global \
    GCP_PROJECT_ID=gemini-sprints26hyd-1328 \
    GCP_REGION=us-central1 \
    GCS_VAULT_BUCKET=gemini-sprints26hyd-1328-vericall-vault \
    VERICALL_DATASETS_DIR=/app/datasets

RUN groupadd --gid 10001 vericall && \
    useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin vericall && \
    mkdir -p /app /tmp/vericall_media && \
    chown -R 10001:10001 /app /tmp/vericall_media

COPY --from=builder /opt/venv /opt/venv
COPY --chown=10001:10001 shared /app/shared
COPY --chown=10001:10001 datasets /app/datasets
COPY --chown=10001:10001 infra/infra_manifest.json /app/infra/infra_manifest.json
COPY --chown=10001:10001 service_a_orchestrator/orchestrator /app/service_a_orchestrator/orchestrator

WORKDIR /app/service_a_orchestrator
USER 10001:10001

EXPOSE 8080

CMD ["sh", "-c", "exec uvicorn orchestrator.main:app --host 0.0.0.0 --port \"${PORT:-8080}\""]
