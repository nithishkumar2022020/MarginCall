# syntax=docker/dockerfile:1
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY shared /build/shared
COPY service_b_verifier/pyproject.toml /build/service_b_verifier/pyproject.toml
COPY service_b_verifier/math_verifier /build/service_b_verifier/math_verifier

ARG INSTALL_EXTRAS=""

# Install shared library and Service B via pinned uv into /opt/venv
RUN pip install --no-cache-dir uv==0.6.6 && \
    uv pip install --python /opt/venv/bin/python --no-cache /build/shared && \
    uv pip install --python /opt/venv/bin/python --no-cache "/build/service_b_verifier${INSTALL_EXTRAS}"

FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONPATH="/app/shared:/app" \
    PORT=8080 \
    GOOGLE_GENAI_USE_ENTERPRISE=true \
    GOOGLE_CLOUD_PROJECT=gemini-sprints26hyd-1328 \
    GOOGLE_CLOUD_LOCATION=global

RUN groupadd --gid 10001 vericall && \
    useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin vericall

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY --chown=10001:10001 shared /app/shared
COPY --chown=10001:10001 service_b_verifier/math_verifier /app/math_verifier

USER 10001:10001

EXPOSE 8080

CMD ["sh", "-c", "exec uvicorn math_verifier.server:app --host 0.0.0.0 --port \"${PORT:-8080}\""]
