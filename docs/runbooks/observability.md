# Runbook de observabilidade

## Configuração

- `LOG_LEVEL=INFO` controla o nível global.
- `LOG_FORMAT=json` produz uma linha JSON por evento; `text` é legível no desenvolvimento.
- toda resposta HTTP inclui `X-Correlation-ID`.
- um `X-Correlation-ID` de entrada válido é preservado; valores fora do formato seguro são substituídos.
- briefings executados em segundo plano recebem correlação própria, persistida no contexto do job.

## Investigação

1. copie o `X-Correlation-ID` mostrado pelo cliente ou pela resposta;
2. filtre as linhas do backend pelo campo `correlation_id`;
3. correlacione início/fim HTTP, briefing/job, provider/model e tipo de erro;
4. use IDs internos, nunca conteúdo de prompt ou segredo, como chave de busca.

Exemplo local:

```bash
docker compose logs backend | rg '"correlation_id":"ID_AQUI"'
```

## Política de dados

O formatter mascara padrões conhecidos de `Bearer`, API keys, senha, token, cookie e secret. Redação é defesa adicional, não autorização para logar conteúdo sensível. Não registrar:

- cabeçalhos de autorização/cookies;
- `.env`, chaves ou payload criptografado do cofre;
- corpo de captura de tela, áudio, OCR ou prompt completo;
- senha, refresh token ou conteúdo de cliente.

Ao adicionar um novo campo de log, prefira estado, duração, contagem, provider, modelo, código de erro e IDs opacos. Adicione teste de redação antes de registrar qualquer valor controlado pelo usuário.

## Alertas operacionais sugeridos

- taxa de HTTP 5xx e `duration_ms` p95;
- `authentication`, `rate_limit`, `timeout` e circuito aberto por provider;
- jobs com lease expirado/reclamados e briefings em erro;
- falha de TTS/host agent e crescimento da fila;
- aumento de chamadas LLM por briefing ou uso acima do orçamento configurado.
