# Contrato HTTP do agente STT local (v1)

Contrato mínimo entre o cliente `stt_remote` (VPS) e o agente STT na máquina local. Origem: [ADR 0023](../adr/0023-aurora-hibrida-vps-whisper-local-tailscale.md).
O agente só é alcançável pela tailnet, em `https://<host-stt>.<tailnet>.ts.net:<STT_AGENT_PORT>` (ou `http` quando o
transporte já é a tailnet e não há `tailscale serve`). Nunca por domínio público.

## Headers

| Header | Obrigatório | Regra |
|---|---|---|
| `Authorization: Bearer <token>` | sim, em todos os endpoints | token de serviço; ausente ou inválido gera `401` |
| `Idempotency-Key` | opcional em `POST /v1/jobs` | a chave canônica é `idempotency_key` no corpo; se o header vier, deve coincidir (divergência gera `400`) |
| `Content-Type: application/json` | em `POST` | outro tipo gera `415` |
| `X-Request-Id` | opcional | eco no log, sem conteúdo sensível |

## Endpoints

### `GET /v1/health`

`200`:

```json
{
  "status": "ok",
  "model": "large-v3-turbo",
  "device": "cuda",
  "gpu": { "name": "<gpu>", "vram_total_mb": 0, "vram_used_mb": 0 },
  "queue_depth": 0,
  "version": "1"
}
```

`status` aceita `ok` ou `degraded`. Em CPU, `gpu` pode ser `null`. Os números acima são ilustrativos de formato.

### `POST /v1/jobs`

Corpo JSON, máximo **8 KiB**:

```json
{
  "idempotency_key": "<string 8-128 chars [A-Za-z0-9._:-]>",
  "source_ref": "<referência opaca ao áudio local>",
  "language": "pt",
  "options": {}
}
```

- `language` opcional (padrão do agente). `options` opcional, só chaves em allowlist do agente; chave desconhecida gera `422`.
- `source_ref` é um identificador opaco resolvido localmente dentro de um diretório permitido. Nunca é caminho de
  arquivo livre, URL ou conteúdo de áudio.
- Resposta `202`: `{"job_id": "<id>", "state": "queued"}`.
- Mesma `idempotency_key` com mesmo corpo: mesmo `job_id` (estado atual do job, `202` ou `200`). Mesma chave com corpo diferente: `409`.

### `GET /v1/jobs/{job_id}`

`200`:

```json
{ "state": "queued|running|done|failed", "progress": 0.0, "error_code": null }
```

`progress` é opcional (0.0 a 1.0). `error_code` só aparece em `failed`. Job inexistente: `404`.

### `GET /v1/jobs/{job_id}/result`

`200` quando `state=done`, resposta máxima de **1 MiB**:

```json
{
  "text": "...",
  "segments": [ { "start": 0.0, "end": 1.2, "text": "..." } ],
  "language": "pt",
  "duration_s": 0.0,
  "model": "large-v3-turbo"
}
```

Job ainda não concluído: `409` com `error_code=not_ready`. Job `failed`: `409` com o `error_code` do job. Resultado acima do limite: o agente falha o job com `result_too_large` em vez de truncar.

## Erros

Formato: `{"error_code": "<codigo>", "message": "<texto curto sem dados sensíveis>"}`.

| HTTP | Quando | `error_code` | Retry no cliente |
|---|---|---|---|
| 400 | JSON inválido, key divergente do header | `bad_request` | não |
| 401 | token ausente ou inválido | `unauthorized` | não |
| 403 | origem fora da ACL/allowlist do agente | `forbidden` | não |
| 404 | job inexistente | `not_found` | não |
| 409 | key reutilizada com corpo diferente; resultado não pronto | `idempotency_conflict`, `not_ready` | não (polling para `not_ready`) |
| 413 | corpo maior que 8 KiB | `payload_too_large` | não |
| 415 | `Content-Type` incorreto | `unsupported_media_type` | não |
| 422 | schema, `source_ref` ou `options` inválidos | `invalid_request`, `source_not_found` | não |
| 429 | fila cheia ou limite de taxa; envia `Retry-After` | `rate_limited` | sim, com backoff e jitter |
| 500 | falha interna | `internal_error` | só `GET` |
| 503 | modelo carregando, GPU indisponível; pode enviar `Retry-After` | `unavailable` | sim |
| 504 | timeout interno | `timeout` | sim |

Códigos de falha de job (`error_code` em `failed`): `transcription_failed`, `source_unreadable`, `out_of_memory`,
`result_too_large`, `timeout`, `cancelled`.

## Limites

| Item | Limite |
|---|---|
| Corpo de `POST /v1/jobs` | 8 KiB |
| Resposta de `/result` | 1 MiB |
| Redirecionamentos | nenhum (cliente não segue) |
| Concorrência | definida pelo agente; excesso gera `429`/`503` |

## Regras de cliente

- Retry só em `GET` e `POST /v1/jobs` (idempotente por `idempotency_key`), com backoff exponencial e jitter, dentro de `TOTAL_TIMEOUT`.
- Nunca enviar áudio, nunca logar texto transcrito, token ou `source_ref` em claro.
- Host do agente deve casar com a allowlist de sufixos configurada.
