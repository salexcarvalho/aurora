# Runbook: Aurora híbrida (VPS + Whisper local via Tailscale)

Decisão: [ADR 0023](../adr/0023-aurora-hibrida-vps-whisper-local-tailscale.md). Contrato do agente:
[stt-agent-contract](../reference/stt-agent-contract.md). Whisper na GPU local: [stt-gpu](stt-gpu.md).

> **NENHUM deploy foi feito.** Este runbook é o roteiro para a implantação futura. Não há `.env` real, hostname real nem
> IP no repositório. Substitua os placeholders (`<host-stt>.<tailnet>.ts.net`, `<STT_AGENT_PORT>`, `<TOKEN>`) só no
> ambiente, nunca em arquivos versionados.

## Pré-requisitos Tailscale (comuns)

1. Tailnet com **MagicDNS** ativo. Os dois nós entram na mesma tailnet.
2. **Tags** nos nós: VPS com `tag:aurora-vps`; máquina local com `tag:aurora-stt`.
3. **ACL** que permita somente `tag:aurora-vps` alcançar `tag:aurora-stt` na porta `<STT_AGENT_PORT>`. Exemplo de
   regra (adapte ao formato da sua política):

   ```json
   { "action": "accept", "src": ["tag:aurora-vps"], "dst": ["tag:aurora-stt:<STT_AGENT_PORT>"] }
   ```

   Sem regra ampla (`*:*`). Nenhum outro nó, usuário ou compartilhamento (node sharing) alcança o agente.
4. Expor o agente **apenas** por bind na interface tailnet ou por `tailscale serve` (tailnet apenas).
   **NUNCA** usar `tailscale funnel` para o agente; funnel publica na internet.
5. Confirmar o hostname MagicDNS real na implantação: `tailscale status` na máquina local. O nome completo vira
   `AURORA_STT_REMOTE_URL` apenas no ambiente da VPS.

## Variáveis de ambiente (VPS)

> Nomes conferidos contra `backend/app/services/stt_remote.py` e `.env.example` em 2026-11-14. Releia o módulo antes
> de implantar, pois ele pode mudar.

| Variável | Padrão | Descrição |
|---|---|---|
| `AURORA_STT_REMOTE_ENABLED` | `false` | liga o cliente remoto; desligado não faz nenhuma chamada |
| `AURORA_STT_REMOTE_URL` | vazio | `https://<host-stt>.<tailnet>.ts.net:<STT_AGENT_PORT>` |
| `AURORA_STT_REMOTE_ALLOWED_SUFFIXES` | `.ts.net` | cliente recusa host fora destes sufixos |
| `AURORA_STT_REMOTE_TOKEN` | vazio | Bearer de serviço; só em secret do ambiente |
| `AURORA_STT_REMOTE_CONNECT_TIMEOUT_S` | `3` | timeout de conexão |
| `AURORA_STT_REMOTE_READ_TIMEOUT_S` | `10` | timeout de leitura por requisição |
| `AURORA_STT_REMOTE_TOTAL_TIMEOUT_S` | `20` | teto total, incluindo retries |
| `AURORA_STT_REMOTE_MAX_ATTEMPTS` | `3` | tentativas totais (backoff exponencial com jitter) |
| `AURORA_STT_REMOTE_BACKOFF_BASE_S` | `0.25` | base do backoff |
| `AURORA_STT_REMOTE_HEALTH_TTL_S` | `15` | cache do resultado de `/v1/health` |
| `AURORA_STT_REMOTE_BREAKER_THRESHOLD` | `3` | falhas seguidas que abrem o circuit breaker |
| `AURORA_STT_REMOTE_BREAKER_COOLDOWN_S` | `30` | pausa (s) com o breaker aberto |
| `AURORA_STT_REMOTE_ALLOW_LOCALHOST` | `false` | permite loopback só em desenvolvimento |

O agente local tem as suas próprias variáveis (token esperado, bind, diretório permitido para `source_ref`); documente-as
junto do código do agente quando ele existir.

## Seção VPS

1. Instalar Tailscale, autenticar com chave de autenticação de uso único e aplicar `tag:aurora-vps`.
2. Subir backend/cockpit com `AURORA_STT_REMOTE_ENABLED=false` primeiro; validar que o cockpit funciona sem STT remoto.
3. Gravar `AURORA_STT_REMOTE_TOKEN` como secret do ambiente (nunca em arquivo versionado nem em linha de comando).
4. Do shell da VPS, conferir a conectividade:

   ```bash
   tailscale ping <host-stt>.<tailnet>.ts.net
   curl -sS -H "Authorization: Bearer $AURORA_STT_REMOTE_TOKEN" \
     https://<host-stt>.<tailnet>.ts.net:<STT_AGENT_PORT>/v1/health
   ```

5. Só então `AURORA_STT_REMOTE_ENABLED=true` e reiniciar o backend.
6. Firewall do provedor e do host: nenhuma porta de entrada para o agente; só o HTTPS do cockpit fica público.

## Seção máquina local

1. Instalar Tailscale, aplicar `tag:aurora-stt`.
2. Subir o Whisper na GPU conforme [stt-gpu](stt-gpu.md) e o agente STT com bind **somente** na interface tailnet
   (ou em loopback + `tailscale serve`).
3. Definir o token esperado do agente a partir do mesmo secret da VPS.
4. Restringir o diretório de onde o agente resolve `source_ref` (sem links simbólicos para fora).
5. A gravação Teams/PipeWire continua como está; não altere esse fluxo. Teste gravação com o agente ligado e desligado.

## Checklist de verificação

- [ ] Na máquina local: a porta não escuta em interface pública.

  ```bash
  ss -ltnp | grep ':<STT_AGENT_PORT>'
  ```

  O endereço local deve ser o da interface tailnet (ou loopback com `tailscale serve`), nunca `0.0.0.0` nem `[::]`
  nem o IP de LAN/WAN.
- [ ] Teste externo: de uma máquina fora da tailnet (rede móvel, por exemplo), conectar em `<STT_AGENT_PORT>` no IP/nome
  público da máquina local deve falhar por timeout ou recusa.

  ```bash
  curl -sS --max-time 5 https://<host-publico-ou-ip>:<STT_AGENT_PORT>/v1/health
  ```

- [ ] `tailscale serve status` não lista `funnel`; `tailscale funnel status` vazio.
- [ ] Nó fora de `tag:aurora-vps` (ex.: outro dispositivo da tailnet) não alcança o agente.
- [ ] Sem token ou com token errado: `401`.
- [ ] Agente desligado: a Aurora mostra indisponibilidade e não tenta outro caminho.
- [ ] Logs da VPS e do agente sem token, texto transcrito, áudio ou caminhos locais.

## Rotação de token

1. Gerar novo token aleatório e longo no gerenciador de secrets.
2. Configurar o agente para aceitar temporariamente o token novo e o antigo (se o agente suportar) ou fazer a troca em
   janela curta.
3. Atualizar `AURORA_STT_REMOTE_TOKEN` na VPS e reiniciar o backend.
4. Validar `/v1/health` com o token novo; revogar o antigo no agente.
5. Registrar data da rotação (sem o valor) e revisar logs em busca de `401` inesperados.

Rotacionar também se: suspeita de vazamento, saída de pessoa com acesso, ou troca de nó da tailnet.

## Rollback

1. VPS: `AURORA_STT_REMOTE_ENABLED=false` e reiniciar o backend. O cliente remoto deixa de existir em execução.
2. Máquina local: parar o agente e remover o `tailscale serve` associado.
3. Remover a regra de ACL do par `tag:aurora-vps` para `tag:aurora-stt`, se for desativar de vez.
4. O STT local original (via [stt-gpu](stt-gpu.md)) continua funcionando sem mudanças.

## Troubleshooting do modo degradado

| Sintoma | Causa provável | Verificar |
|---|---|---|
| Aurora diz "transcrição local indisponível" | agente offline, notebook suspenso, fora da tailnet | `tailscale status` dos dois lados; agente rodando |
| Falha imediata na conexão | ACL, tag errada ou MagicDNS | `tailscale ping`; regra de ACL; nome do host |
| `401` | token divergente ou expirado | comparar secrets sem imprimir; rotacionar |
| `403` | origem fora da allowlist do agente | tag da VPS |
| Cliente recusa o host | `URL` fora de `ALLOWED_SUFFIXES` | sufixo `.ts.net` e hostname |
| `429`/`503` constantes | fila cheia ou modelo carregando / VRAM esgotada | `queue_depth` em `/v1/health`; `nvidia-smi` |
| Jobs lentos | GPU compartilhada, CPU fallback | `device` em `/v1/health` |
| Retries esgotados | rede instável | `TOTAL_TIMEOUT_S`, `MAX_ATTEMPTS`; breaker aberto; latência da tailnet |

Não existe fallback para STT na VPS, STT cloud ou tunnel público; nunca configure um para "destravar" o modo degradado.

## Benchmark RTX 4050

Objetivo: medir latência, RTF (tempo / duração do áudio) e pico de VRAM com os modelos candidatos no hardware real
(RTX 4050 Laptop, 6 GiB), com o cenário mais próximo do uso híbrido (outros apps usando parte da GPU).

O script é `backend/scripts/bench_stt_gpu.py`. Ele usa **somente áudio sintético determinístico** (semente fixa; nunca
lê áudio real). Como o áudio sintético não é fala, **não há WER**: o que se mede é custo computacional. Para WER com
fala real, use `backend/scripts/bench_stt.py` ([stt-gpu](stt-gpu.md#reproduzir)).

Flags (`python backend/scripts/bench_stt_gpu.py --help`):

| Flag | Padrão | Função |
|---|---|---|
| `--models` | `small,medium,large-v3-turbo` | modelos, separados por vírgula |
| `--compute-types` | `int8_float16,float16` | tipos de computação, separados por vírgula |
| `--device` | `cuda` | dispositivo |
| `--duration` | `30.0` | duração do áudio sintético (s) |
| `--runs` | `3` | repetições por combinação |
| `--beam-size` | `2` | beam search |
| `--language` | `pt` | idioma |
| `--seed` | `1234` | semente do áudio sintético |
| `--output` | stdout | arquivo JSON; **recusado se estiver dentro de `storage/`** |
| `--label` | vazio | rótulo da execução |
| `--dry-run` | desligado | não carrega modelos nem exige GPU |

Passo 1, sem GPU: valide a matriz e o áudio. `--dry-run` gera o áudio sintético com a semente e imprime o plano das
6 combinações (small, medium, large-v3-turbo × int8_float16, float16).

```bash
python backend/scripts/bench_stt_gpu.py --dry-run
```

Passo 2, na máquina com a RTX 4050 (JSON fora de `storage/`):

```bash
python backend/scripts/bench_stt_gpu.py --models small,medium,large-v3-turbo \
  --compute-types int8_float16,float16 --duration 30 --runs 3 --seed 1234 \
  --label <rotulo> --output <diretorio-fora-de-storage>/rtx4050.json
```

Métricas por combinação: latência (média das execuções), RTF e VRAM (linha de base e pico, amostrados via `nvidia-smi`
durante a execução). O JSON inclui o sha256 do áudio e dados da GPU para reprodutibilidade.

Como interpretar a VRAM de 6 GiB:

- Registre a **linha de base** (`memory.used` antes de carregar o modelo) e o **pico** durante a execução; a VRAM extra
  é pico menos linha de base.
- Sobra = 6 GiB menos pico total. Deixe margem para picos de outros apps (navegador, compositor) e para o buffer de
  fila de jobs; sem margem, o agente responde `503`/`out_of_memory`.
- Se o pico total se aproxima do total da GPU, reduza o modelo ou o `compute_type` (por exemplo `int8_float16`) e meça de novo.
- Meça também com o agente atendendo um job enquanto outro app usa a GPU.

Tabela a preencher com os resultados medidos (não preencha com estimativas):

| Config | Modelo | compute_type | Linha de base VRAM (MiB) | Pico total (MiB) | VRAM extra (MiB) | Latência (s) | RTF | Data da medição |
|---|---|---|---|---|---|---|---|---|
|  |  |  |  |  |  |  |  |  |
|  |  |  |  |  |  |  |  |  |

As medições anteriores (sem agente HTTP) estão em [stt-gpu](stt-gpu.md#benchmark-rtx-4050-laptop-6-gb-com-cerca-de-14-gb-já-usados-por-outros-processos).
