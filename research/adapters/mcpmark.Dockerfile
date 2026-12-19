# Filesystem-only recovery image for the pinned MCPMark checkout.
# The official evaluator and tasks are mounted read-only by mcpmark_adapter.py.
FROM python@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates wget unzip \
    && rm -rf /var/lib/apt/lists/*

ARG NODE_VERSION=20.19.2
RUN mkdir -p /opt/node && cd /tmp \
    && wget -q https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-x64.tar.xz \
    && wget -q https://nodejs.org/dist/v${NODE_VERSION}/SHASUMS256.txt \
    && grep " node-v${NODE_VERSION}-linux-x64.tar.xz$" SHASUMS256.txt | sha256sum -c - \
    && python -m tarfile -e node-v${NODE_VERSION}-linux-x64.tar.xz /opt/node \
    && rm node-v${NODE_VERSION}-linux-x64.tar.xz SHASUMS256.txt

ENV PATH="/opt/node/node-v20.19.2-linux-x64/bin:${PATH}"

RUN python -m pip install --no-cache-dir \
    litellm==1.80.0 mcp==1.12.1 python-dotenv==1.1.1 \
    nest-asyncio==1.6.0 PyYAML==6.0.2

RUN npm exec --yes --package=@modelcontextprotocol/server-filesystem@2025.12.18 -- node --version

# MCP 1.12.1 relies on the Pydantic 2.11 API. Keep the upstream lock's
# Pydantic/HTTPX versions and use the V0.6 OpenAI SDK supported by LiteLLM.
RUN python -m pip install --no-cache-dir \
    pydantic==2.11.7 pydantic-settings==2.10.1 httpx==0.28.1 openai==2.2.0 \
    && python -m pip check
