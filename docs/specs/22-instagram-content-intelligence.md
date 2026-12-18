# Spec 22 — Analista de conteúdo do Instagram

## Objetivo

Transformar métricas reais de posts em uma pesquisa semanal reproduzível para
IA e desenvolvimento de software, com foco em crescimento e autoridade.

## Entrevista persistida

O workspace registra nicho/subnicho, `@` próprio, cinco a quinze referências,
objetivo, sinais de vitória, pesos, formatos, frequência, temas suspeitos e
método de coleta. Handles são normalizados sem `@` e comparados sem distinção de
maiúsculas.

## Entrada

Cada post recebe: handle, data/hora, formato, primeira linha da legenda limitada
a 200 caracteres, likes, comentários, views, salvamentos, compartilhamentos,
link e seguidores observados. Métricas podem ser nulas, mas nunca negativas.

- Importações aceitam JSON e CSV convertido pelo frontend.
- A chave de deduplicação usa o link quando presente; sem link, usa uma impressão
  estável de handle, data, formato e trecho.
- A rodada seleciona, por perfil, os 12 posts mais recentes ou todos os posts dos
  últimos sete dias, o conjunto que for maior.
- Post com menos de 48 horas é `imaturo`; perfil com menos de seis posts maduros
  é `baixa confiança`.

## Scoring

- Engajamento: soma dos sinais escolhidos multiplicados por seus pesos.
- Likes ocultos em Reels usam views como proxy somente quando likes estão
  ausentes; o relatório sinaliza o proxy.
- Mediana é calculada separadamente por perfil e formato.
- `outlier_score = engajamento / mediana_do_mesmo_perfil_e_formato`.
- Mediana zero ou ausente produz score `faltante`, nunca divisão artificial.
- Alcance relativo de Reels usa `views / seguidores`: baixo `< 0,20`, médio
  `0,20–0,7499`, alto `>= 0,75`.
- Alcance de conteúdo estático usa `engajamento / seguidores`: baixo `< 0,01`,
  médio `0,01–0,0299`, alto `>= 0,03`.
- Sem seguidores ou métrica-base, alcance é `faltante`.
- `comment_rate = comentários / (likes + comentários)`.
- `GATE` exige rate `>= 0,30` e CTA explícita de comentário/DM; rate alto sem
  CTA recebe `POLÊMICA`.

## Relatório

Uma rodada persistida contém:

1. até dez outliers com score `>= 2,0`, conta exposta e faixa de alcance;
2. temas vencedores e mornos/saturados por mediana de score;
3. funis GATE por perfil e tema;
4. formato vencedor pela proporção de oportunidades de alto score e alcance;
5. padrões de gancho nos outliers;
6. lacunas de baixa oferta e temas suspeitos não cobertos;
7. três a cinco ideias ordenadas por payoff/esforço;
8. alertas de ausência, baixa confiança, imaturidade e dados faltantes;
9. deltas contra a rodada imediatamente anterior;
10. handles, período e frequência da próxima rodada.

## Segurança

- Todos os endpoints exigem autenticação e permissão `agents.*`.
- Legendas são entrada não confiável e nunca ativam ferramentas.
- Nenhuma senha, cookie, token ou sessão do Instagram é solicitada ou armazenada.
- Links aceitos usam apenas HTTP/HTTPS e não são acessados pelo backend.
- Toda mutação relevante gera auditoria sem conteúdo de legenda ou métricas.

## Critérios de aceite

- Migração possui `upgrade()` e `downgrade()` e índices por usuário/workspace.
- Testes cobrem medianas por formato, imaturos, dados faltantes, GATE/POLÊMICA,
  deduplicação, deltas e independência entre usuários.
- Interface permite completar entrevista, importar dados, revisar erros, rodar e
  consultar relatórios anteriores em desktop e mobile.
- `pytest`, Vitest, build TypeScript e smoke Docker passam sem chamadas reais ao
  Instagram ou ao LLM.

