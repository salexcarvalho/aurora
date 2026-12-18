# Roadmap

## Current Priorities
Revisado em 2026-08-23 após a rodada "corrija tudo".

1. Credenciais OAuth de Google e Microsoft (Spec 18/21) — único bloqueio
   restante para as integrações pessoais. O cofre AES-GCM já está configurado.
2. Tornar o host agent persistente via `systemd --user` (unit em
   `scripts/systemd/`).
3. Elevar cobertura de `integration_connectors` (61%) e `personal_data` (56%).
4. Investigar falha não reproduzida de `pytest --cov` (suspeita de teste
   sensível a tempo sob instrumentação).

## Concluído nesta rodada
- Formatação repo-wide (ruff format + prettier) e E501/format no gate do CI.
- Lint nas duas stacks no CI: `ruff check` + `ruff format --check`,
  `npm run lint` + `npm run format:check`.
- `--cov-fail-under=80` no CI (cobertura atual 82%).
- Bug de event loop: `subprocess.check_output` em `async def` (`agent_tools.py`)
  congelava o backend por até ~25s durante o briefing. `ASYNC221` no gate.
- `react-router` 6→7: 5 vulnerabilidades → **0**.
- `backend/.venv` reconstruída — destravou o host agent, `/api/local-projects`
  (503→200) e `system/stats` com `source: "host"`.
- `INTEGRATION_CREDENTIAL_MASTER_KEY` gerada; duplicatas do `.env` removidas.
- Página `/performance` (Spec 14) e 59 testes novos (368→428).

## Short-Term
- Testes para `integration_connectors` (61%) e `personal_data` (56%).
- Cobrir `app/seed/seed.py` (0%).
- Elevar `--cov-fail-under` de 80 para 85 conforme a cobertura sobe.

## Medium-Term
- Browser automation sair de experimental (hoje é opt-in com confirmação).
- Obsidian vault real-time sync.
- Export de relatório em PDF a partir do markdown.
- Agendamento de briefing por horário.
- Migrar ASYNC230/ASYNC240 restantes para `asyncio.to_thread` se algum deles
  passar a operar sobre arquivo grande.

## Long-Term
- Multi-user mode (family/team RBAC profiles)
- Mobile-responsive frontend improvements
- Agent plugin system (custom agents beyond 16)
- Vector store for semantic memory search
- Local model support (Ollama as LLM provider)

## Technical Debt
- `docker-compose` com credenciais de postgres hardcoded (aceitável local).
- Sem estratégia automatizada de backup do banco.
- `app/seed/seed.py` com 0% de cobertura.
- Achados ASYNC230/ASYNC240 fora do gate (unlink de temp, leitura de /proc):
  custo desprezível, mas continuam sendo I/O bloqueante em corrotina.

## Risks
See `.ai/risks.md`

## Open Items
- TBD: Obsidian sync conflict resolution strategy
