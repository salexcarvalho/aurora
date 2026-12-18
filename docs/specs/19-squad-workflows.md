# Spec 19 — Squads temporários e Command Center Pro

## Objetivo

Permitir que os 16 agentes permanentes participem de workflows temporários,
sequenciais e recuperáveis, sem importar executores, sessões ou prompts do
Squads100. A interface diária passa a mostrar os módulos pessoais como painéis
operacionais e oferece uma área própria para iniciar e acompanhar squads.

## Escopo

- definições versionadas e somente leitura em `docs/reference/configs/squads.json`;
- execuções persistentes com passos, eventos, artefatos e checkpoints;
- dispatcher local com lease e retomada após reinicialização;
- execução sequencial pelo `agent_runtime` e `agent_registry` existentes;
- três workflows iniciais: Conselho de Marketing, Estúdio de Conteúdo e
  Conselho Web/UX;
- painel React para catálogo, histórico, progresso e aprovação;
- limite de passos, tentativas e tokens por definição;
- nenhuma publicação, alteração de campanha ou comando de shell.

## Fora de escopo

- importar automaticamente agentes do Squads100;
- executar outro CLI de IA;
- permitir chamada direta entre agentes;
- publicar conteúdo ou alterar sistemas externos;
- marketplace de prompts e ferramentas;
- loops autônomos de revisão.

## Estados

Run: `queued`, `running`, `waiting_approval`, `completed`, `error`, `cancelled`.

Step: `pending`, `running`, `completed`, `error`, `skipped`.

O índice do passo é monotônico. Um checkpoint concluído só prossegue depois de
aprovação explícita do proprietário. Cancelamento é terminal e nunca executa o
passo seguinte.

## Segurança

- permissões `squads.read` e `squads.manage`;
- objetivo limitado e tratado como entrada não confiável;
- ferramentas externas não são injetadas no primeiro release;
- eventos e auditoria não armazenam credenciais;
- artefatos armazenam apenas saídas textuais do workflow;
- nenhum agente chama outro agente diretamente.

## Critérios de aceite

1. Catálogo retorna três definições válidas.
2. Usuário pode iniciar, listar, consultar, aprovar, retomar e cancelar uma run.
3. Reinicialização recupera runs em fila ou com lease vencido.
4. Cada passo possui no máximo duas tentativas e produz um artefato versionado.
5. O runtime usa somente `agent_registry`, `agent_runtime` e `llm.py` indiretamente.
6. Testes não fazem chamadas reais de IA.
7. Migração suporta `upgrade`, `downgrade` e novo `upgrade`.
