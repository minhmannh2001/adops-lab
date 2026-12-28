# Build context is the repo root: the API imports the shared telemetry helper from ../ingest.
FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.10 /uv /bin/uv
COPY ingest /src/ingest
WORKDIR /src/api
COPY api/pyproject.toml api/uv.lock ./
RUN uv sync --frozen --no-dev
COPY api/adops_api ./adops_api
EXPOSE 8000
HEALTHCHECK --interval=5s CMD ["/src/api/.venv/bin/python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/docs')"]
CMD ["/src/api/.venv/bin/uvicorn", "adops_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
