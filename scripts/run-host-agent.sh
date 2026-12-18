#!/usr/bin/env bash
# Sobe o Aurora Host Agent direto no host (fora do Docker).
#
# O backend containerizado encaminha as ferramentas nativas (abrir apps/terminal
# de agentes, screenshot+OCR, executar claude/codex) para este sidecar via
# http://host.docker.internal:8092. O serviço escuta em 127.0.0.1 e, opcional,
# no IP de docker0 (HOST_AGENT_BIND_DOCKER_BRIDGE=true) — nunca em 0.0.0.0.
#
# Requisitos:
#   - backend/.venv com deps instaladas (pip install -e backend)
#   - DESKTOP_HOST_AGENT_TOKEN (>= 32 chars) no .env ou no ambiente
#   - JARVIS_ENV_FILE (opcional): .env a usar; default <repo>/.env
#
# Em produção local use o systemd --user: scripts/install-host-agent.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT/backend"

# O runner lê somente as variáveis estritamente necessárias do .env. Chaves de
# LLM, JWT e banco nunca entram no ambiente do executor nativo.
exec .venv/bin/python -m app.host_agent_runner
