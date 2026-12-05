FROM registry-1.docker.io/library/python:3.13.16-slim-bookworm@sha256:73aa5faee130c60da030e105ec971ccf57473fbd22ce73bd6fc9ba99a40b838d
WORKDIR /opt/parser
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY deploy/knowledge/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --require-hashes -r requirements.txt
COPY agent/src/after_sales_agent/knowledge_parser_worker.py ./worker.py
USER 65534:65534
ENTRYPOINT ["python", "/opt/parser/worker.py"]
