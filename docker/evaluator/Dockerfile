FROM python:3.11-slim-bookworm

COPY requirements.txt constraints.txt /tmp/
RUN pip install --no-cache-dir -r /tmp/requirements.txt -c /tmp/constraints.txt \
 && rm /tmp/requirements.txt /tmp/constraints.txt

COPY rules/ /rules/
RUN cd /rules && sha256sum -c SHA256SUMS

RUN useradd -m eval && mkdir -p /eval && chown eval:eval /eval

ENV SEMGREP_SEND_METRICS=off

USER eval
WORKDIR /eval
