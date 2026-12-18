# Spec 24 — Voz, identidade sonora e ativação por palmas

## Objetivo

Dar ao Aurora uma identidade vocal original, consistente e configurável, com
ativação opcional por duas palmas e sem gravação ou envio de áudio pelo detector.

## Identidade vocal

O perfil-base do Aurora deve comunicar inteligência, precisão e autoridade:

- português brasileiro com dicção clara;
- voz adulta, masculina e grave;
- ritmo moderadamente lento e entonação controlada;
- processamento discreto, sem metalização forte;
- mesma voz-base em marketing, arquitetura, diagnóstico ou outra especialidade;
- especializações podem alterar energia e concisão, mas não identidade, pitch ou
  seleção da voz-base.

No fallback Web Speech, o perfil usa `rate=0.96`, `pitch=0.78` e `volume=0.96`.
A seleção considera apenas vozes pt naturais/neurais (Natural, Neural, Online,
Google), priorizando pt-BR; sem elas o navegador não fala. A voz principal vem do
edge-tts (neural); o Piper foi removido.

O sistema não promete sotaque britânico quando isso prejudicar o português. A
qualidade depende de uma voz licenciada disponível no ambiente.

## Assinatura sonora

Os sinais `activate`, `clap`, `response`, `standby` e `error` são produzidos no
dispositivo por osciladores, envelopes e filtro passa-baixa. Eles:

- não carregam arquivos, samples, músicas ou gravações externas;
- permanecem curtos e abaixo da fala; `activate` é uma progressão original de
  aproximadamente um segundo, não uma trilha ou trecho de obra existente;
- podem ser desativados sem afetar STT, TTS ou comandos;
- respeitam bloqueios de autoplay, falhando de forma silenciosa e segura.

## Ativação por duas palmas

### Estado e ciclo de vida

- desligada por padrão e habilitada explicitamente em Configurações ou no HUD;
- estados: `disabled`, `requesting`, `armed`, `suspended`, `triggered`,
  `denied`, `unsupported` e `error`;
- arma 700 ms depois de abrir o stream, evitando captar o próprio sinal de
  ativação;
- com opt-in persistido, pode armar na tela inicial e iniciar o Aurora sem o
  clique de boot;
- suspende e encerra seu stream durante STT, TTS ou quando o recurso é
  desligado;
- habilitá-lo no HUD coloca o STT normal em espera, garantindo exclusão mútua;
- ao reconhecer duas palmas, toca a assinatura, fala a confirmação e só então
  inicia o STT existente.

### Detector

- `AnalyserNode` com frames temporais de 1.024 amostras;
- sensibilidade configurável de 25% a 100%, padrão 68%;
- piso de ruído adaptativo e limiar mínimo de pico;
- validação conjunta de pico, RMS, diferença pico/RMS e fator de crista para
  identificar transientes, inclusive palmas moderadas em microfone distante;
- exige queda do sinal antes de aceitar a segunda palma;
- intervalo válido entre palmas: 180 a 900 ms;
- primeiro evento expira depois de 1.050 ms;
- cooldown após ativação: 3.500 ms;
- ruído alto sustentado não pode ser interpretado como duas palmas.

## Privacidade e segurança

- O detector não usa `MediaRecorder`.
- Nenhum frame, waveform, transcript ou arquivo sai do navegador.
- Nenhum áudio ou dado biométrico é persistido.
- Preferências locais armazenam somente flags e sensibilidade.
- A interface informa claramente quando o detector está armado, suspenso,
  indisponível ou sem permissão.
- Nenhuma amostra protegida, voz de personagem ou clone não autorizado integra
  o repositório.

## Interface

- Configurações oferece preview da assinatura, dois toggles e sensibilidade.
- HUD exibe telemetria `Palmas`, erro acionável e controle rápido.
- O botão de microfone continua sendo alternativa integral à palma.
- Estados possuem texto; informação não depende apenas de cor ou animação.

## Critérios de aceite

- A voz do Aurora mantém os mesmos parâmetros ao trocar de especialidade.
- Duas palmas válidas, separadas por liberação, ativam a escuta uma única vez.
- Som alto sustentado, uma única palma e eventos fora da janela não ativam.
- O detector libera todas as tracks e o `AudioContext` ao suspender.
- A assinatura e a saudação nunca são enviadas ao STT como comando.
- A saudação inicial é “Olá, Usuário. Como posso ajudar hoje?”.
- A ativação é opt-in e não persiste qualquer conteúdo de áudio.
- Falta de permissão ou suporte apresenta mensagem clara e mantém o botão.
- Vitest, build TypeScript/Vite, pytest e smoke do HUD passam.
