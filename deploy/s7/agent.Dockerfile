FROM ghcr.io/astral-sh/uv:0.12.1@sha256:cf4eedcaa81655197f625739489effcbe71b61ceb1506f332c3facae5deceded AS uv
FROM registry-1.docker.io/library/python:3.13.16-slim-bookworm@sha256:73aa5faee130c60da030e105ec971ccf57473fbd22ce73bd6fc9ba99a40b838d AS base

FROM base AS build
COPY --from=uv /uv /bin/uv
WORKDIR /opt/s7/agent
COPY agent/pyproject.toml agent/uv.lock ./
RUN uv sync --frozen --no-dev --no-python-downloads

FROM base
WORKDIR /opt/s7/agent
ENV PATH="/opt/s7/agent/.venv/bin:$PATH" PYTHONPATH=/opt/s7/agent/src PYTHONDONTWRITEBYTECODE=1
COPY --from=build /opt/s7/agent/.venv ./.venv
COPY agent/src ./src
COPY scripts/seed_demo_faq.py /opt/s7/seed_demo_faq.py
COPY outputs/模拟电商售后政策语料-草案.md /opt/s7/outputs/
COPY deploy/s7/agent-entry.sh deploy/s7/snapshot.py /opt/s7/
RUN command -v setpriv && chmod 0555 /opt/s7/agent-entry.sh \
    && chmod -R a+rX /opt/s7/agent/src \
    && install -d -m 0700 -o 10001 -g 10001 /data/conversations /data/chroma
EXPOSE 8000
ENTRYPOINT ["/opt/s7/agent-entry.sh"]
CMD ["python", "-m", "uvicorn", "after_sales_agent.api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--timeout-graceful-shutdown", "20", "--no-access-log"]
