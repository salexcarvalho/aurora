# Runbook: Aurora falando com o Meetbot (rede docker compartilhada)

A Aurora envia a agenda do dia ao Meetbot (`backend/app/services/meetbot_sync.py`). O meeting-bot publica a porta
só em `127.0.0.1:39173` no host; de dentro do container, `host.docker.internal:39173` recebe `Connection refused`
(`meetbot_sync_error`). A solução é colocar o backend do Aurora na rede docker do meeting-bot, sem expor porta.

## Ativar

Pré-requisito: o meeting-bot precisa estar rodando (a rede externa `meeting-bot_default` só existe com o compose
dele criado). Confira com `docker network ls | grep meeting-bot_default`.

Acrescente o override ao `COMPOSE_FILE` do `.env` (separador `:`):

```bash
COMPOSE_FILE=docker-compose.yml:docker-compose.gpu.yml:docker-compose.meetbot.yml
```

Sem `COMPOSE_FILE`, use `-f`:

```bash
docker compose -f docker-compose.yml -f docker-compose.meetbot.yml up -d
```

O override (`docker-compose.meetbot.yml`) faz duas coisas no serviço `backend`:

- entra também na rede externa `meeting-bot_default` (mantém a rede `default` do Aurora, onde está o `db`);
- define `MEETBOT_URL=${MEETBOT_URL:-http://meeting-bot-backend-1:3000}` (nome do container do meeting-bot e porta
  interna). Não use o nome `backend`: dentro do Aurora ele resolve para o próprio backend.

Sem o override, o compose base fica igual (`MEETBOT_URL` padrão `http://host.docker.internal:39173`).

## Conferir

```bash
docker compose exec backend python -c "import urllib.request as u; print(u.urlopen('http://meeting-bot-backend-1:3000', timeout=5).status)"
docker compose logs backend | grep meetbot_sync
```

Qualquer resposta HTTP (mesmo 401/404) prova que a rede funciona; erro de conexão ou de DNS não.

## Erros

| Sintoma | Causa | Correção |
| --- | --- | --- |
| `network meeting-bot_default declared as external, but could not be found` | meeting-bot parado ou nunca criado | subir o meeting-bot e repetir; ou tirar o override do `COMPOSE_FILE` |
| `Connection refused` em `host.docker.internal:39173` | override não ativo | incluir `docker-compose.meetbot.yml` e recriar o backend |
| nome não resolve | container do meeting-bot com outro nome | `docker ps` e ajustar `MEETBOT_URL` no `.env` |
| HTTP 401 | token divergente | `MEETBOT_AGENT_TOKEN` do Aurora deve ser igual ao `AGENT_TOKEN` do meeting-bot |
