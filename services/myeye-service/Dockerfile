# syntax=docker/dockerfile:1.7
# Build from the repository root so shared packages are available:
#   docker build -f services/myeye-service/Dockerfile -t myeye-service .

FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
COPY packages/ ./packages/
COPY services/myeye-service/pyproject.toml ./service/pyproject.toml
COPY services/myeye-service/app ./service/app
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install ./packages/common-errors ./packages/logger ./packages/telemetry ./packages/tenant-db \
 && /opt/venv/bin/pip install ./service

FROM python:3.12-slim AS runtime
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN groupadd -r app && useradd -r -g app -u 10001 app
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
COPY services/myeye-service/migrations ./migrations
COPY infrastructure/myeye/components.yaml /etc/myeye/components.yaml
USER 10001
EXPOSE 8008
HEALTHCHECK --interval=30s --timeout=3s --retries=3 \
  CMD python -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:8008/health/live', timeout=2)" || exit 1
# Migrations run as a separate step (compose `myeye-migrate` / Kubernetes initContainer):
#   python -m tenant_db.migrate --dir /app/migrations
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8008", "--proxy-headers", "--no-server-header"]
