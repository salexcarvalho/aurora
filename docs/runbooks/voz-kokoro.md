# Runbook — Voz local (Kokoro) com reserva edge-tts

Spec: `specs/features/voz-local-kokoro.spec.md`. Decisão: `.ai/decisions.md` (2026-11-16, voz local Kokoro).

## Como funciona

- Principal: serviço `kokoro` do docker-compose (`ghcr.io/remsky/kokoro-fastapi-cpu:v0.10.0`, tag fixa), voz `pf_dora` (pt-BR). O backend chama `POST /v1/audio/speech` (API compatível com OpenAI, `response_format=mp3`, `stream=false`) e `GET /health`.
- Fatiamento: o frontend (`speechChunks.ts`) divide a fala em frases (1º trecho até 60 caracteres, demais até 120; frases curtas são agrupadas) e sintetiza uma por vez, pré-buscando a seguinte enquanto a atual toca (`createChunkPipeline`). Parar a voz/barge-in aborta a fila inteira.
- Reserva: edge-tts (Microsoft, online). O motor que falha fica 20 s em "cooldown" (as falas vão direto à reserva); se a reserva também falhar, o principal é tentado de novo. Só se os dois falharem a rota responde 503.
- Orçamento total por frase: 19 s (o cliente web desiste em 20 s). Kokoro: timeout proporcional ao texto (2 s + 0,15 s por caractere; 84 caracteres = 14,6 s), limitado por `AURORA_TTS_KOKORO_TIMEOUT_SECONDS` (teto, padrão 20 s) e pelo orçamento restante menos 4 s de folga reservados ao edge; o edge recebe o que sobrar (até 18 s). Timeout do Kokoro (frase pesada) deixa-o em cooldown de só 5 s; falha de conexão/HTTP, 20 s. Texto só com espaços é recusado com 422 e não coloca motor em cooldown (nem "sem tempo restante").
- `/api/tts/status` mostra `primary`, `fallback` e `healthy` de cada um; `X-Jarvis-TTS-Provider`/`X-Jarvis-TTS-Voice` mostram o motor real.

## Variáveis (`.env`, todas opcionais)

| Variável | Padrão | Efeito |
| --- | --- | --- |
| `AURORA_TTS_ENGINE` | `kokoro` | Motor principal (`kokoro` ou `edge`); o outro é a reserva |
| `AURORA_TTS_KOKORO_URL` | `http://kokoro:8880` | Servidor Kokoro-FastAPI |
| `AURORA_TTS_KOKORO_VOICE` | `pf_dora` | Voz da Aurora (`pf_dora`, `pm_alex`, `pm_santa`) |
| `AURORA_TTS_KOKORO_TIMEOUT_SECONDS` | `20` | Teto do timeout de uma síntese no Kokoro (o valor real escala com o texto: 2 s + 0,15 s/caractere) |
| `AURORA_TTS_VOICE` | `pt-BR-ThalitaMultilingualNeural` | Voz edge da Aurora |
| `AURORA_TTS_TIMEOUT_SECONDS` | `18` | Orçamento do edge (retries rápidos em falha de conexão, até 4 tentativas) |
| `AURORA_TTS_CACHE_MAX_ENTRIES` / `AURORA_TTS_WARMUP` | `64` / `true` | Cache por motor e warmup no boot (os dois motores) |

Perfis por agente no Kokoro: voz feminina do edge (Farol, Lume) vira `pf_dora`, masculina (demais) vira `pm_alex`; o `rate` do perfil edge vira `speed`; o `pitch` é ignorado. Mais simples que mapear timbres; `pm_santa` só por `AURORA_TTS_KOKORO_VOICE`.

## Deploy

1. `git pull` na branch com a mudança.
2. `docker compose pull kokoro` (imagem ~1,5 GB compactada; pesos do Kokoro-82M já vêm nela).
3. `docker compose up -d kokoro` e esperar `healthy` (`docker compose ps kokoro`, até ~90 s no 1º boot). O volume nomeado `jarvis_kokoro_models` é criado e recebe os pesos da imagem; se faltarem, o servidor baixa do Hugging Face (precisa de rede só nessa vez). Nada disso vai para o git.
4. `docker compose up -d --build backend frontend` (envs novas e código do roteador).
5. Conferir: `curl -s localhost:8091/api/tts/status` (autenticado) deve mostrar `primary.engine=kokoro`, `healthy=true`; ouvir uma fala na Aurora e ver `X-Jarvis-TTS-Provider: kokoro` na resposta de `/api/tts/synthesize`.

## Diagnóstico

- `primary.healthy=false`: `docker compose logs kokoro`; reinicie com `docker compose restart kokoro`. Enquanto isso a voz vem do edge (status mostra "voz online (edge) · reserva").
- Voz robótica ou sotaque estranho: o Kokoro pt-BR tem qualidade inferior ao inglês (nota C/D na doc do modelo) e não expande números/URLs em português; prefira frases curtas com números por extenso.
- Voltar ao edge sem mexer no código: `AURORA_TTS_ENGINE=edge` e `docker compose up -d backend`.
- Backend subiu antes do Kokoro (ou ele reiniciou): o `depends_on` do backend usa `service_started` (não `service_healthy`) de propósito, para o backend não ficar preso se o Kokoro cair. O warmup do boot roda uma vez; se o Kokoro ainda não estava saudável, as frases fixas não entram no cache e a 1ª fala de cada uma paga a síntese normal. Não há repetição automática do warmup; para aquecer depois, `docker compose restart backend` com o Kokoro `healthy`.
- Limites do container: `mem_limit: 3g` e `cpus: "6"` no `docker-compose.yml`. Medido (pf_dora, 84 caracteres): 13 a 21 s com 2 CPUs, 5 a 9 s com 8 CPUs; texto curto (~15 caracteres) ~2,5 s. Com 2 CPUs a voz caía no edge ("Voz indisponível: Kokoro (local) e edge-tts falharam"). Meça (`docker stats jarvis-kokoro`) e ajuste. OOM kill ou síntese lenta mostram `primary.healthy=false` ou fallback para o edge.
- Custo: CPU e RAM do container (estimativa 1 a 2 GB de RAM em repouso, até 6 vCPU durante a síntese; frase curta em 1 a 3 s). Sem GPU.
