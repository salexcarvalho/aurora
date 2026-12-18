# Spec 23 — Interface premium e FACE reativa

## Objetivo

Modernizar o Cockpit sem alterar sua operação, oferecendo uma leitura mais clara
dos dados pessoais e uma experiência de voz visualmente ativa e acessível.

## Direção visual

- Estética: command center sci-fi sóbrio, sem logos ou recursos proprietários.
- Base: azul-marinho escuro, ciano e azul elétrico, com cores semânticas para
  sucesso, atenção e erro.
- Tipografia: sans para leitura e mono/HUD para metadados operacionais.
- Superfícies: vidro discreto, bordas luminosas e profundidade moderada.
- Estrutura: sidebar, topbar e grade bento responsiva de doze colunas.

## Cockpit

Os seis cards operacionais continuam independentes e configuráveis:

1. tarefas;
2. briefing;
3. agenda;
4. e-mails;
5. notícias;
6. Morning Jest, preservado como fonte explícita.

Em telas largas, briefing e agenda ganham maior largura contextual. Em telas
menores, todos os cards formam uma coluna sem rolagem horizontal.

## FACE

- A raiz autenticada `/` redireciona para `/cockpit/immersive`, que é a tela
  inicial do Command Center; o Cockpit completo permanece em `/cockpit`.
- Entrada pelo item FACE da topbar, tecla `F` ou `?face=1`.
- Saída por `Esc` ou nova pressão de `F`.
- Atalhos são ignorados em input, textarea, select e conteúdo editável.
- Uma barra neural exibe somente telemetria real: estado, agente, TTS, STT,
  comandos da sessão e relógio local.
- O núcleo usa estados visuais distintos para ocioso, ouvindo, pensando,
  falando, sucesso e erro.
- Órbitas executam movimento contínuo; o medidor de frequência usa dados do
  microfone quando disponíveis e animação segura como fallback visual.
- Radar em perspectiva, varredura e leituras laterais reforçam o estado do canal
  sem bloquear a interação ou introduzir métricas fictícias.
- O fundo usa gradientes radiais discretos e não exibe grade quadriculada.

## Acessibilidade e desempenho

- Todos os controles preservam rótulos acessíveis e foco visível.
- `prefers-reduced-motion: reduce` elimina movimento não essencial.
- Animações novas usam `transform` e `opacity`, evitando custo de layout.
- Contraste reforçado é aplicado com `prefers-contrast: more`.

## Critérios de aceite

- A camada `design-layer` é a última folha de estilo no navegador de produção.
- Os seis cards aparecem em desktop e mobile, sem overflow horizontal.
- `F`, `Esc` e `?face=1` funcionam; digitação não dispara navegação.
- A transformação orbital muda entre frames com movimento permitido.
- A varredura do radar muda entre frames e recolhe telemetria secundária no
  mobile.
- O waveform informa sua fonte (`microphone` ou `animated`).
- Build TypeScript, Vitest e smoke Docker passam sem erros no console.
