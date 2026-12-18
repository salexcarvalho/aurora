# Host agent (Linux nativo)

Sidecar fora do Docker que executa o que o backend containerizado não alcança:
abrir terminal/Claude/Codex, rodar agentes headless, captura de tela com OCR.
Código: `backend/app/host_agent.py` (rotas) e `backend/app/host_agent_runner.py` (bind e `.env`).

## Instalação (systemd --user, sem sudo)

```bash
JARVIS_ENV_FILE=/caminho/do/.env scripts/install-host-agent.sh   # default: <repo>/.env
scripts/install-host-agent.sh --print                            # só mostra a unit
```

Requer `backend/.venv`, `DESKTOP_HOST_AGENT_TOKEN` (>= 32 chars) e, para ações de risco,
`HOST_AGENT_APPROVAL_SECRET` (>= 32 chars, diferente do token) no `.env`. O script gera a unit a partir de
`scripts/systemd/jarvis-host-agent.service` apontando para o repo onde ele está; rodar de novo é seguro.
`GET /host/health` não exige token.

## Rede

Escuta **sempre em 127.0.0.1**. `HOST_AGENT_BIND=0.0.0.0` ou `::` é recusado (aviso no log).
O backend em Docker chega por `host.docker.internal` (`host-gateway`), que é o IP de `docker0`
(ex.: 172.17.0.1), não loopback. Para isso há um segundo socket, só nesse IP privado:

- `HOST_AGENT_BIND_DOCKER_BRIDGE=true`: autodetecta o IP de `docker0` (a unit já liga isto).
- `HOST_AGENT_EXTRA_BIND=ip1,ip2`: IPv4 privados extras (wildcard e IP público são recusados).

Qualquer container da máquina alcança a ponte, por isso o token e a aprovação abaixo continuam obrigatórios.

## Aprovação assinada

Rotas de risco (`open-app`, `open-claude`, `launch-agent`, `run-agent`, `screenshot`/`read-text`) exigem, além do
token estático, o header `X-Aurora-Approval`: HMAC-SHA256 de ação + sha256 do payload canônico (caminho + corpo)
+ expiração de 5 min + nonce de uso único. O backend só assina depois da confirmação do usuário
(`operational_tools.execute`); sem `HOST_AGENT_APPROVAL_SECRET` o host agent responde 403.
O mesmo valor precisa estar no ambiente do backend (container) e do host agent.

## Agentes de código

- Terminal: `orca-ide agent launch --worktree path:<cwd>` (nunca `orca`, que é o leitor de tela do GNOME);
  sem Orca, `gnome-terminal`/`x-terminal-emulator`. WSL (`wt.exe`) só se o kernel for WSL.
- Headless: `claude -p` com `--settings backend/app/resources/claude-aurora-settings.json`,
  `--setting-sources ""`, perfil (`read_only`/`edit`/`edit_test`) e `--max-turns`; `codex exec --sandbox workspace-write`.
