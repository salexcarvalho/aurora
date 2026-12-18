# ADR 0006 — Interface ativada por voz (Web Speech API)

- **Status:** Aceito
- **Data:** 2026-06-10
- **Decisores:** Usuário

## Contexto

O usuário quer operar o Aurora **por voz**, hands-free: dizer "Olá Aurora, bom dia, quais as ações de hoje?" para disparar o briefing, e ouvir **os agentes respondendo em voz**, num painel ultramoderno — sem digitar.

## Decisão

Usar a **Web Speech API** nativa do navegador, 100% no frontend:

- **STT (reconhecimento):** `webkitSpeechRecognition` / `SpeechRecognition` em `pt-BR`, modo contínuo, para captar comandos e detectar a **wake word** ("aurora").
- **TTS (síntese):** `speechSynthesis` + `SpeechSynthesisUtterance`. Cada agente "fala" seu resumo; vozes pt-BR distintas são atribuídas por agente quando disponíveis.
- **Orquestração de voz no cliente:** ao detectar o comando, dispara o briefing existente (`POST /api/briefing/run` + SSE). Conforme cada evento `agent` chega, o texto é enfileirado na fila de fala (TTS), sincronizado com a animação do card. A consolidação do Aurora é falada por último.

### Por que Web Speech API (e não Whisper/ElevenLabs/TTS de API)

- **Zero custo e zero backend** para voz — ideal para app local pessoal.
- Funciona muito bem no Chrome (navegador do usuário).
- Privacidade: nada de áudio sai para serviços extras além do que o próprio navegador já faz.
- Caminho de evolução aberto: trocar TTS por uma voz neural (ex.: ElevenLabs) ou STT por Whisper local é encapsulável atrás do mesmo hook.

## Consequências

- Depende de suporte do navegador. Em navegadores sem `SpeechRecognition` (ex.: Firefox), o modo voz degrada para entrada por texto (o input atual continua funcionando).
- Requer permissão de microfone (HTTPS ou `localhost` — atendido).
- A qualidade/idioma das vozes TTS depende das vozes instaladas no SO; fazemos best-effort para pt-BR e caímos na voz padrão se necessário.
- Nenhuma mudança no backend: a engine de briefing e o SSE permanecem iguais.

## Alternativas consideradas

- **Whisper (STT) + TTS neural via API:** mais qualidade, porém custo, latência e complexidade de backend — fora do espírito local/MVP. Fica como evolução (ADR futuro).
- **Picovoice/wake-word dedicado:** melhor detecção de wake word offline, mas adiciona dependência; a detecção por palavra-chave simples no resultado do STT já atende.
