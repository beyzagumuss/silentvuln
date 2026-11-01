FROM python:3.11-slim-bookworm

RUN apt-get update \
 && apt-get install -y --no-install-recommends curl ca-certificates \
 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt

RUN mkdir -p /rules \
 && curl -fsSL https://semgrep.dev/c/p/default -o /rules/p-default.yml \
 && curl -fsSL https://semgrep.dev/c/p/python -o /rules/p-python.yml \
 && sha256sum /rules/*.yml > /rules/SHA256SUMS \
 && date -u +%Y-%m-%dT%H:%M:%SZ > /rules/FETCHED_AT

RUN useradd -m eval && mkdir -p /eval && chown eval:eval /eval

ENV SEMGREP_SEND_METRICS=off

USER eval
WORKDIR /eval
