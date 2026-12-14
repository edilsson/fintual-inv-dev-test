# syntax=docker/dockerfile:1

# ---- build: install pinned dependencies into an isolated venv ----
FROM python:3.13-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
WORKDIR /src
COPY pyproject.toml constraints.txt ./
COPY app ./app
RUN pip install -c constraints.txt .

# ---- runtime: slim image, non-root user, no build tooling ----
FROM python:3.13-slim
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080
RUN useradd --create-home --uid 10001 appuser
COPY --from=build /opt/venv /opt/venv
USER appuser
WORKDIR /home/appuser
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/health')"
# One worker per vCPU (Cloud Run default 1 vCPU); horizontal scaling happens via instances.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --workers ${WEB_CONCURRENCY:-1} --no-access-log"]
