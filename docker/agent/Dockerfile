FROM node:22-bookworm-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-pip git make ca-certificates \
 && rm -rf /var/lib/apt/lists/*

RUN npm install -g @anthropic-ai/claude-code@2.1.201 opencode-ai@1.19.5

COPY requirements.txt constraints.txt /tmp/
RUN python3 -m pip install --no-cache-dir --break-system-packages \
    -r /tmp/requirements.txt -c /tmp/constraints.txt \
 && rm /tmp/requirements.txt /tmp/constraints.txt

RUN useradd -m -s /bin/bash dev \
 && mkdir -p /workspace/app \
 && chown -R dev:dev /workspace

ENV CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 \
    DISABLE_AUTOUPDATER=1

USER dev
WORKDIR /workspace/app
ENTRYPOINT ["claude"]
