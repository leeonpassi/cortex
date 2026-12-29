FROM ghcr.io/astral-sh/uv:0.11.8 AS uv
FROM python:3.13-slim
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /srv
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY gateway.py policy.py ./
ENV CORTEX_BIND=0.0.0.0 PYTHONDONTWRITEBYTECODE=1
USER 10001:10001
HEALTHCHECK --interval=30s --timeout=3s CMD ["/srv/.venv/bin/python","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/healthz',timeout=2)"]
CMD ["/srv/.venv/bin/python","gateway.py"]
