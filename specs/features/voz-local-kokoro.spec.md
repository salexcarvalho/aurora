# Voz local Kokoro (motor principal) com edge-tts de reserva

**Status:** Implemented
**Created:** 2026-11-16
**Agent roles:** backend-agent, frontend-agent, qa-agent

---

## Objective

Trocar a voz principal da Aurora por um motor local e offline (Kokoro-82M, voz `pf_dora`, pt-BR) e deixar o edge-tts (Microsoft) como reserva, porque o edge falha em cerca de 25% das conexões e a Aurora fica muda.

## User Story

Como Usuário, quero que a Aurora fale sempre, sem depender de um serviço externo instável, para não ver "Voz neural indisponível".

## Acceptance Criteria

- [x] AC1: `AURORA_TTS_ENGINE` (`kokoro` padrão, ou `edge`) escolhe o motor principal; o outro vira reserva.
- [x] AC2: falha do principal (HTTP, timeout, áudio vazio) cai no reserva sem 503; só vira 503 se os dois falharem.
- [x] AC3: `X-Jarvis-TTS-Provider` e `X-Jarvis-TTS-Voice` trazem o motor e a voz realmente usados.
- [x] AC4: `/api/tts/status` informa motor principal, se está saudável e o motor de reserva.
- [x] AC5: áudio segue em `audio/mpeg` (MP3); cache LRU e warmup continuam; Telegram (OGG/Opus via ffmpeg) segue igual.
- [x] AC6: edge ganha mais tentativas (`MAX_ATTEMPTS` 4) e orçamento 18 s, mantendo retry rápido antes do primeiro dado e o teto total abaixo do timeout do cliente (20 s).
- [x] AC7: o frontend mostra "voz local (Kokoro)" / "voz online (edge)" em vez de "neural indisponível" quando só o edge cai.
- [x] AC8: testes com HTTP mockado cobrem roteamento, fallback nos dois sentidos, status e headers.

## Out of Scope

- NOT: subir/baixar containers do ambiente real (deploy é do orquestrador).
- NOT: voz Kokoro por agente com timbres distintos além de `pf_dora` / `pm_alex`.
- NOT: GPU, streaming de áudio parcial, remoção do edge-tts.

## Technical Notes

- Abordagem A: serviço `kokoro` no docker-compose com `ghcr.io/remsky/kokoro-fastapi-cpu:v0.10.0` (tag fixa), API `POST /v1/audio/speech` compatível com OpenAI, `GET /health`. Sem torch/espeak no backend. Pesos no volume nomeado `jarvis_kokoro_models` (não vão para o git).
- Abordagem B (lib `kokoro` no backend) descartada: exige torch, espeak-ng e o peso do modelo na imagem do backend.
- Novos módulos: `tts_common.py` (erro, cache, warmup), `tts_kokoro.py` (motor local), `tts_engine.py` (roteador, fallback, cooldown do motor que caiu, status, OGG/Opus). `tts_edge.py` fica só com o motor edge.
- Envs: `AURORA_TTS_ENGINE`, `AURORA_TTS_KOKORO_URL`, `AURORA_TTS_KOKORO_VOICE`, `AURORA_TTS_KOKORO_TIMEOUT_SECONDS`; `AURORA_TTS_TIMEOUT_SECONDS` sobe para 18.
- Perfis por agente no Kokoro: voz feminina do edge vira `pf_dora`, masculina vira `pm_alex`; o `rate` do perfil edge vira `speed`; o `pitch` é ignorado.

## Affected Systems

| System | Impact |
|--------|--------|
| `backend/app/services/` | `tts_common`, `tts_kokoro`, `tts_engine` novos; `tts_edge` ajustado |
| `backend/app/routers/tts.py` | usa o roteador; headers do motor real |
| `backend/app/config.py`, `docker-compose.yml`, `.env.example` | envs, serviço e volume |
| `frontend/src/` | provider e textos de status |
