# Plano: AURORA Seguro, Voz Piper, Agentes e Cockpit Moderno

## Resumo
Implementar tudo no mesmo pacote, com ordem interna segura: primeiro auth/RBAC, depois tarefas/agentes/voz, depois automações de navegador e refinamento visual. A API usará JWT bearer para autorização, e a automação inicial será limitada a navegador/telas internas com confirmação, permissões e auditoria.

Referências de voz: [OHF-Voice/piper1-gpl](https://github.com/OHF-Voice/piper1-gpl), [rhasspy/piper arquivado](https://github.com/rhasspy/piper), [rhasspy/piper-voices pt_BR](https://huggingface.co/rhasspy/piper-voices/tree/main/pt/pt_BR).

## Mudanças Principais
- **Auth/RBAC**
  - Criar login local com senha Argon2, access JWT curto via `Authorization: Bearer`, refresh token revogável e auditoria.
  - Adicionar tabelas: usuários, roles, permissões, vínculos, refresh tokens, tentativas de login, audit logs.
  - Proteger todas as APIs internas exceto health/login/refresh; frontend terá tela de login e navegação conforme permissão.
  - Criar roles padrão: Owner/Admin, Manager/Operador, Agent/User, Viewer, com as permissões listadas no pedido.

- **Tarefas e projetos**
  - Expandir tarefas com `description`, `start_date`, `end_date`, `project_id`, `requester_user_id`, `assignee_user_id`, `assignee_agent_id`.
  - Novas tarefas por voz sem data explícita entram como “hoje”; validar `end_date >= start_date`.
  - Preferir vínculo por `project_id`; manter `project_name` apenas para compatibilidade/leitura.
  - UI de tarefas com criar/editar, descrição, datas, projeto, responsável, solicitante, agente e filtros.

- **Agentes, comandos e voz**
  - Corrigir navegação por agente sem fallback para o primeiro item: Eco nunca abre Pilar; agente desconhecido pede esclarecimento.
  - Quando um agente é acionado, só ele responde; se não houver tarefa, ele responde curto que não há tarefas.
  - Sincronizar nome, cor, estado ativo e voz do agente.
  - Adicionar registro de vozes Piper por agente, endpoint de status/diagnóstico e fallback visível quando Piper falhar.
  - Usar os modelos pt_BR disponíveis (`cadu`, `edresson`, `faber`, `jeff`) e mapear variações por pitch/velocidade enquanto não houver 16 vozes brasileiras distintas.

- **Automação segura**
  - Criar backend de automações com ações permitidas: abrir URL, abrir tela interna, abrir links de projeto/tarefa.
  - Bloquear `file://`, `javascript:`, shell livre e comandos destrutivos.
  - Exigir permissão `automations.*`, confirmação para URL externa e registrar cada execução em audit log.
  - Fluxo Git/PR e controle real de desktop ficam preparados por interfaces/flags, mas desativados até existir bridge local segura.

- **Cockpit visual**
  - Refatorar a tela HUD atual sem trocar a arquitetura React: agente ativo no centro, painel lateral com tarefas relevantes, sinais recentes compactos e dock de agentes mais legível.
  - Remover a sensação de “chat lateral principal”; a lateral vira painel operacional.
  - Melhorar responsividade, estados de voz, feedback Piper, contraste, espaçamento e animações com direção visual de cockpit moderno.

## Testes e Validação
- Backend: testes de login, refresh, logout, RBAC por endpoint, auditoria, throttling, tarefas novas, validação de datas, agente alvo e automações bloqueadas/permitidas.
- Frontend: testes de intents de voz, auth provider, API com bearer token, HUD com agente ativo, fallback Piper e criação/listagem de tarefas.
- Smoke em Docker: login, listar tarefas, acionar Bússola, acionar Eco sem tarefas, sintetizar Piper, abrir URL segura.
- Cobertura mínima nos módulos alterados: auth/RBAC, tasks, voice/TTS, automations e voice intents.

## Assumptions
- Entrega será um pacote único, mas implementado em camadas para não liberar automação antes das permissões.
- JWT bearer será o padrão da API; refresh será revogável para permitir logout/invalidação.
- Bootstrap admin será feito por CLI/env, sem senha hardcoded.
- Hermes entra apenas como avaliação/adaptador futuro; não será acoplado sem checar licença, valor e segurança.
