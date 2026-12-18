# Documentação — Aurora Command Center

Documentação **Spec-Driven Development (SDD)** do projeto. A implementação deve seguir estes documentos; mudanças de rumo viram um novo ADR ou uma revisão de spec **antes** do código.

## Como navegar

| Pasta / Arquivo | Conteúdo |
|---|---|
| [adr/](adr/) | **Architecture Decision Records** — decisões arquiteturais numeradas e o *porquê* de cada uma. |
| [specs/](specs/) | **Specs por feature** — o que cada parte do sistema faz, entradas/saídas, contratos e critérios de aceite. |
| [reference/](reference/) | Pacote de especificação original (os `.md`/`.json` que originaram o projeto). Fonte de verdade conceitual e dados de seed. |
| [runbooks/](runbooks/) | Runbooks operacionais, incluindo [implantação híbrida VPS + Whisper local](runbooks/aurora-hibrida-implantacao.md) e [contrato do agente STT](reference/stt-agent-contract.md). |
| [diagrams/](diagrams/) | Diagramas (fluxos, arquitetura) em Mermaid. |

## Specs

| # | Spec | Resumo |
|---|---|---|
| 00 | [overview.md](specs/00-overview.md) | Visão geral, escopo MVP 1+2, glossário. |
| 01 | [data-model.md](specs/01-data-model.md) | Esquema PostgreSQL (6 entidades) + seed. |
| 02 | [api-contracts.md](specs/02-api-contracts.md) | Endpoints FastAPI, payloads, SSE. |
| 03 | [agents.md](specs/03-agents.md) | Os 16 agentes, system prompts, formato de resposta. |
| 04 | [briefing-engine.md](specs/04-briefing-engine.md) | Orquestração do briefing, consolidação, modo degradado. |
| 05 | [security.md](specs/05-security.md) | SecurityGuard (Sentinela), ações proibidas. |
| 06 | [prompt-builder.md](specs/06-prompt-builder.md) | Geração de prompts Codex/Claude Code. |
| 07 | [frontend.md](specs/07-frontend.md) | Telas, componentes, cores, animações. |
| 08 | [voice.md](specs/08-voice.md) | Interface de voz (STT/TTS), wake word, orb animado. |
| 18 | [personal-integrations.md](specs/18-personal-integrations.md) | Google, Gmail, Microsoft Mail, radar e digest. |
| 19 | [squad-workflows.md](specs/19-squad-workflows.md) | Squads temporários, checkpoints e Command Center Pro. |
| 20 | [unified-cockpit.md](specs/20-unified-cockpit.md) | Cockpit inicial, voz revisável e projetos WSL/Claude Code. |
| 21 | [calendar-local-stt-sbom.md](specs/21-calendar-local-stt-sbom.md) | Microsoft Calendar, STT local, HUD imersivo e SBOM. |
| 22 | [instagram-content-intelligence.md](specs/22-instagram-content-intelligence.md) | Pesquisa semanal de conteúdo com scoring e deltas. |
| 23 | [premium-design-and-face.md](specs/23-premium-design-and-face.md) | Cockpit bento, design tokens e FACE reativa. |
| 24 | [voice-identity-and-clap-activation.md](specs/24-voice-identity-and-clap-activation.md) | Voz original, assinatura sonora e ativação opt-in por duas palmas. |
| - | [aurora-orquestrador.md](aurora-orquestrador.md) | Núcleo orquestrador Aurora: seleção de squad e plano pendente de aprovação (sem execução). |
| - | [aurora-sessao-orquestradora.md](aurora-sessao-orquestradora.md) | Sessão persistente orquestrada pelo Opus: tarefas, pacote de despacho, handoff, complete e resume (só registra, não executa). |

Revisões transversais: [arquitetura dos agentes e compatibilidade com
Squads100](reference/agent-architecture-review.md) e [direitos autorais, marca e
estratégia de nome](legal-and-branding.md). Catálogo de squads e políticas da
Aurora: [reference/aurora-squads-catalog.md](reference/aurora-squads-catalog.md).

## ADRs

| # | Decisão | Status |
|---|---|---|
| [0001](adr/0001-backend-python-fastapi.md) | Backend em Python (FastAPI) | Aceito |
| [0002](adr/0002-persistence-postgresql.md) | Persistência em PostgreSQL | Aceito |
| [0003](adr/0003-agents-real-llm.md) | Agentes com LLM real (OpenRouter/GPT-5) + modo degradado | Aceito |
| [0004](adr/0004-briefing-streaming-sse.md) | Briefing ao vivo via SSE | Aceito |
| [0005](adr/0005-frontend-react-vite.md) | Frontend React + Vite + Tailwind | Aceito |
| [0006](adr/0006-voice-interface.md) | Interface de voz via Web Speech API | Aceito |
| [0011](adr/0011-personal-integrations-oauth.md) | Google/Gmail/Microsoft com OAuth e dados normalizados | Aceito |
| [0012](adr/0012-squad-workflows.md) | Squads temporários sobre os agentes permanentes | Aceito |
| [0013](adr/0013-unified-cockpit-and-safe-workspaces.md) | Cockpit unificado e workspaces locais seguros | Aceito |
| [0014](adr/0014-calendar-voice-and-immersive-cockpit.md) | Microsoft Calendar, STT local e Cockpit imersivo | Aceito |
| [0015](adr/0015-instagram-content-intelligence.md) | Inteligência de conteúdo do Instagram baseada em evidência | Aceito |
| [0016](adr/0016-premium-design-layer-and-face.md) | Camada visual premium e modo FACE reativo | Aceito |
| [0017](adr/0017-original-voice-identity-and-clap-activation.md) | Identidade sonora original e ativação por palmas | Aceito |
| [0018](adr/0018-critical-voice-routing-and-streaming.md) | Inicialização explícita, roteamento híbrido e streaming real | Aceito |
| [0019](adr/0019-aurora-claude-api-budget-and-subscription-cli.md) | Aurora usa Claude: API com teto + assinatura via CLI | Aceito |
| [0020](adr/0020-aurora-squads-catalog-yaml.md) | Catálogo de squads da Aurora em YAML versionado | Aceito |
| [0021](adr/0021-aurora-v3-execucao-via-orca.md) | Aurora v3: execução via Orca | Aceito |
| [0022](adr/0022-cerebro-por-assinatura.md) | Cérebro da Aurora pela assinatura Claude (CLI) | Aceito |
| [0023](adr/0023-aurora-hibrida-vps-whisper-local-tailscale.md) | Aurora híbrida: cockpit na VPS, Whisper local via Tailscale | Aceito |
| [0024](adr/0024-sessao-orquestradora-opus.md) | Sessão persistente orquestrada pelo Opus (registra e despacha pacotes; não executa) | Aceito |
| [0025](adr/0025-aurora-v5-push-de-branch-aprovado.md) | Aurora v5: push de branch aprovado (R2) | Proposto |

## Princípio condutor

Fluxo de segurança obrigatório em qualquer ação com efeito colateral:

```txt
observar → analisar → sugerir → confirmar → executar → registrar
```
