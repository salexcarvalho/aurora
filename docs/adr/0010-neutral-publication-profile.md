# ADR 0010 — Perfil neutro para publicação

**Status:** aceito  
**Data:** 2026-07-13

## Contexto

O produto separa IDs internos de apresentação. Versões anteriores usavam uma apresentação temática com nomes de propriedades de terceiros, o que cria risco desnecessário em publicação; a build pública usa apenas nomes originais.

## Decisão

Separar identidade técnica de apresentação. Os IDs internos continuam estáveis. Backend, seed, prompts, relatórios, título da API, frontend e wake word consomem um perfil validado em `brand-profiles.json`.

O perfil padrão do código é `aurora` (codinomes originais); o perfil `neutral` usa nomes puramente funcionais. Toda distribuição pública deve passar pelo gate de `docs/legal-and-branding.md`.

`piper-tts`, por declarar GPL-3.0-or-later, deixa as dependências centrais e passa a extra opcional com lock próprio.

## Consequências

- mudar perfil exige reiniciar/rodar seed e reconstruir o frontend;
- registros existentes recebem nomes e papéis do perfil ativo de forma idempotente;
- os IDs dos agentes são os mesmos nos dois perfis e aparecem em logs técnicos e contratos da API;
- o perfil neutro reduz risco, mas não substitui busca de marca nem revisão jurídica;
- distribuições que habilitem Piper devem cumprir as licenças aplicáveis.

## Rollback

Definir `BRAND_PROFILE` para o perfil anterior, executar o seed e reconstruir o frontend. (O Piper foi removido do projeto posteriormente: ver `.ai/decisions.md`, 2026-11-14.)
