# ADR 0015 — Inteligência de conteúdo do Instagram baseada em evidência

**Status:** Aceito  
**Data:** 2026-07-19

## Contexto

O domínio de Social Media do Aurora precisa comparar conteúdo de Instagram sem
inventar métricas, misturar formatos ou transformar conteúdo externo em
instruções executáveis. A API oficial da Meta não fornece livremente os dados de
posts de qualquer concorrente; automação de navegador e scraping também criam
riscos de termos de uso, bloqueio e manutenção.

## Decisão

Criar um módulo persistente de pesquisa, ligado conceitualmente ao agente
Eco, com:

- entrevista e perfis de referência configuráveis por usuário;
- importação manual, CSV ou JSON de métricas observadas, sem scraping embutido;
- cálculo determinístico em Python de medianas por perfil e formato, outlier
  score, alcance relativo, comment rate, GATE/POLÊMICA, temas e deltas;
- conteúdo limitado à primeira linha/200 caracteres da legenda;
- relatórios versionados e comparáveis por rodada semanal;
- nenhuma ferramenta, publicação, DM ou mutação no Instagram;
- uso opcional de IA apenas em uma evolução explícita, sempre por
  `backend/app/services/llm.py` e com fallback local.

## Consequências

- A qualidade do relatório depende das métricas fornecidas; campos ausentes são
  exibidos como `faltante` e nunca imputados silenciosamente.
- Perfis com menos de seis posts maduros recebem baixa confiança e posts com
  menos de 48 horas ficam fora do ranking principal.
- A coleta inicial recomendada é exportação/planilha. Uma futura integração Meta
  Graph deve ser OAuth oficial e limitada às contas autorizadas pelo usuário.
- O módulo usa `agents.*`, evitando ampliar o núcleo de RBAC nesta entrega.

