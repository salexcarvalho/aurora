# Backend — FastAPI + engine de agentes
# Build context = raiz do projeto (para copiar docs/reference).

# Aurora · Cérebro por assinatura (ADR 0022): CLI `claude` opcional na imagem.
# AI_CLIS=claude (padrão) instala a versão fixada em /opt/ai; AI_CLIS=none mantém a imagem sem CLI.
FROM node:24-slim AS ai-clis
ARG AI_CLIS=claude
ARG CLAUDE_CODE_VERSION=2.1.325
RUN case "$AI_CLIS" in \
      claude) npm install -g --prefix /opt/ai --include=optional --fetch-retries=5 "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
              && /opt/ai/bin/claude --version ;; \
      *)      mkdir -p /opt/ai/bin ;; \
    esac \
    && npm cache clean --force

FROM python:3.12-slim

ARG INSTALL_BROWSER_AUTOMATION=false
ARG INSTALL_LOCAL_STT=false
# Libs CUDA 12 (cuBLAS + cuDNN 9) para o STT na GPU. Só faz sentido com INSTALL_LOCAL_STT=true.
ARG INSTALL_STT_GPU=false

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# ffmpeg (libopus): converte a voz da Aurora para OGG/Opus (Telegram sendVoice).
RUN apt-get update && \
    apt-get install -y --no-install-recommends ffmpeg && \
    rm -rf /var/lib/apt/lists/*

# Código + metadados do pacote
COPY backend/pyproject.toml ./
COPY backend/requirements.lock ./requirements.lock
COPY backend/requirements-automation.lock ./requirements-automation.lock
COPY backend/requirements-stt.lock ./requirements-stt.lock
COPY backend/requirements-stt-gpu.lock ./requirements-stt-gpu.lock
COPY backend/app ./app
COPY backend/migrations ./migrations
COPY backend/alembic.ini ./alembic.ini
COPY backend/docker-entrypoint.sh ./docker-entrypoint.sh
RUN chmod +x docker-entrypoint.sh

# Instala a aplicação e dependências. Browser, STT local e STT GPU são extras independentes.
RUN pip install --upgrade pip && \
    pip install --require-hashes -r requirements.lock && \
    if [ "$INSTALL_BROWSER_AUTOMATION" = "true" ]; then \
      pip install --require-hashes -r requirements-automation.lock; \
    fi && \
    if [ "$INSTALL_LOCAL_STT" = "true" ]; then \
      pip install --require-hashes -r requirements-stt.lock; \
    fi && \
    if [ "$INSTALL_STT_GPU" = "true" ]; then \
      pip install --require-hashes -r requirements-stt-gpu.lock; \
    fi && \
    pip install --no-deps . && \
    if [ "$INSTALL_BROWSER_AUTOMATION" = "true" ]; then \
      playwright install --with-deps chromium; \
    fi

# Aurora · Cérebro por assinatura: o node só é necessário quando há CLI; sem ele a imagem
# continua funcionando (AURORA_LLM_PROVIDER=anthropic_api).
COPY --from=ai-clis /opt/ai /opt/ai
COPY --from=ai-clis /usr/local/bin/node /usr/local/bin/node
ENV PATH="/opt/ai/bin:$PATH"

# Dados de referência (seed dos agentes/projetos/tarefas + metas)
COPY docs/reference ./docs/reference
ENV REFERENCE_DIR=/app/docs/reference

EXPOSE 8091

ENTRYPOINT ["./docker-entrypoint.sh"]
