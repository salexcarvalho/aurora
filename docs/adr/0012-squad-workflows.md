# ADR 0012 — Squads temporários sobre os agentes permanentes

## Status

Aceito em 2026-07-14.

## Contexto

O Aurora possui 16 agentes governados, enquanto o Squad100 contém dezenas de
papéis especializados e pipelines úteis. Importar todos como agentes
permanentes aumentaria sobreposição, custo, superfície de ferramentas e risco
de loops. O runner externo também usa execução de CLI sem o modelo de segurança
do Aurora.

## Decisão

Manter os 16 agentes como equipe permanente e adicionar uma camada separada de
workflows temporários. Definições ficam versionadas; estado, eventos, passos e
artefatos ficam no PostgreSQL. O dispatcher reutiliza o padrão de lease e
heartbeat dos briefings, mas squads possuem tabelas próprias para não misturar
relatórios diários com produção de artefatos.

Todo passo de IA passa pelo `agent_registry` e, consequentemente, por `llm.py`.
O primeiro release não injeta ferramentas com efeitos externos. Checkpoints são
explícitos e nenhuma revisão pode criar recursão entre agentes.

## Consequências

- novas tabelas e permissões exigem migração reversível;
- o frontend passa a distinguir equipe principal de squads temporários;
- prompts do Squad100 não são copiados; os conceitos são reimplementados;
- publicação, Ads e vídeo permanecem módulos futuros e opt-in;
- polling autenticado é usado no primeiro release; SSE pode ser acrescentado
  depois sem alterar o modelo persistente.
