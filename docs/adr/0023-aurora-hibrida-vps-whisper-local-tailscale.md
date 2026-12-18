# ADR 0023 — Aurora híbrida: cockpit na VPS, Whisper local via Tailscale

**Status:** Aceito
**Data:** 2026-11-14
**Relacionados:** [ADR 0014](0014-calendar-voice-and-immersive-cockpit.md) (STT local),
[ADR 0022](0022-cerebro-por-assinatura.md), [runbook stt-gpu](../runbooks/stt-gpu.md),
[runbook de implantação híbrida](../runbooks/aurora-hibrida-implantacao.md),
[contrato do agente STT](../reference/stt-agent-contract.md)

> Nenhum deploy foi feito. Este ADR e o runbook descrevem o alvo; nada aqui usa `.env` real, hostname real ou IP.

## Contexto

Hoje a Aurora roda inteira na máquina local: backend, cockpit, Whisper (faster-whisper na GPU, RTX 4050 de 6 GiB) e
gravação de reuniões Teams via PipeWire. Queremos o cockpit e a API acessíveis de uma VPS, sem levar a transcrição
para fora da máquina que tem a GPU, o áudio e as credenciais locais.

Premissas já decididas (não reabertas aqui):

- o Whisper **não** roda na VPS nesta fase;
- endpoints de STT nunca são públicos;
- VPS e agente local só conversam pela rede Tailscale, por hostname MagicDNS (parametrizado, confirmado na implantação)
  e com autenticação de serviço Bearer;
- a VPS não recebe áudio bruto nem credenciais locais; o agente devolve só o resultado contratado;
- domínio público nunca substitui Tailscale, e a porta do agente nunca fica atrás de proxy público;
- a gravação Teams/PipeWire local permanece intacta.

## Decisão

Dividir a Aurora em dois lados ligados só pela tailnet:

1. **VPS (cockpit):** frontend, backend FastAPI e banco. Um cliente HTTP (`stt_remote`) chama o agente STT local.
   Desligado por padrão (`AURORA_STT_REMOTE_ENABLED=false`).
2. **Máquina local (agente STT):** serviço HTTP mínimo que expõe só a interface de [contrato](../reference/stt-agent-contract.md)
   (`/v1/health`, `/v1/jobs`, `/v1/jobs/{id}`, `/v1/jobs/{id}/result`), ligado apenas à interface Tailscale, sobre o
   Whisper GPU já existente. O áudio é lido do disco local a partir de um `source_ref` opaco; nunca trafega pela rede.

O agente aceita só tráfego originado da tag Tailscale da VPS (ACL) e exige `Authorization: Bearer`. A resposta é limitada
ao resultado do contrato (texto, segmentos, idioma, duração, modelo).

### Diagrama de fluxos

```mermaid
flowchart LR
    U[Usuário<br/>navegador] -->|HTTPS público| V
    subgraph VPS[VPS - tag:aurora-vps]
        V[Cockpit + backend FastAPI]
        C[Cliente stt_remote<br/>allowlist de host + timeouts + retry]
        V --> C
    end
    C -->|tailnet WireGuard<br/>HTTP/S + Bearer<br/>porta STT_AGENT_PORT| A
    subgraph LOCAL[Máquina local - tag:aurora-stt]
        A[Agente STT<br/>bind só na interface tailnet]
        Q[Fila de jobs<br/>idempotency_key]
        W[faster-whisper]
        G[(GPU RTX 4050<br/>6 GiB VRAM)]
        D[(Áudio local<br/>fora da rede)]
        P[Gravação Teams / PipeWire<br/>intacta]
        A --> Q --> W --> G
        W -. lê por source_ref .-> D
        P --> D
    end
    I((Internet pública)) -. sem rota ao agente .-x A
```

### Portas (parametrizadas)

| Componente | Variável / placeholder | Interface | Exposição |
|---|---|---|---|
| Cockpit/API na VPS | `<VPS_HTTPS_PORT>` | pública (443 via proxy reverso) | pública, com auth da Aurora |
| Backend na VPS | `<BACKEND_PORT>` | loopback / rede interna do compose | nunca direta |
| Banco na VPS | `<DB_PORT>` | rede interna do compose | nunca publicada |
| Agente STT local | `<STT_AGENT_PORT>` | só interface tailnet | tailnet, ACL só da VPS |
| Tailscale | gerenciada pelo cliente | UDP de saída | sem porta de entrada pública |

Os valores concretos ficam fora do repositório e são definidos na implantação.

### Autenticação

- Transporte: tailnet (WireGuard) + ACL com tags (`tag:aurora-vps` → `tag:aurora-stt` somente em `<STT_AGENT_PORT>`).
- Aplicação: `Authorization: Bearer <token>` de serviço, longo e aleatório, comparado em tempo constante no agente.
  Um token por par VPS/agente; rotação conforme o runbook; nunca em log, URL ou query string.
- O cliente só chama hosts que casem com `AURORA_STT_REMOTE_ALLOWED_SUFFIXES` (padrão `.ts.net`). Loopback só com
  `AURORA_STT_REMOTE_ALLOW_LOCALHOST=true`, para desenvolvimento.
- Sem redirecionamentos seguidos pelo cliente; sem fallback para outro host.

### Timeouts

| Parâmetro | Variável | Papel |
|---|---|---|
| Conexão | `AURORA_STT_REMOTE_CONNECT_TIMEOUT_S` | falha rápida se o agente está offline |
| Leitura | `AURORA_STT_REMOTE_READ_TIMEOUT_S` | por requisição (health, criar job, consultar) |
| Total | `AURORA_STT_REMOTE_TOTAL_TIMEOUT_S` | teto da operação inteira, incluindo retries e polling |

Valores padrão ficam no `.env.example` e no runbook; este ADR não os fixa. Após falhas seguidas, um circuit breaker
(`BREAKER_THRESHOLD`/`BREAKER_COOLDOWN_S`) evita insistir num agente offline.

### Retry

- Backoff exponencial com jitter, até `AURORA_STT_REMOTE_MAX_ATTEMPTS` tentativas, dentro do teto total.
- Só em `GET` e em `POST /v1/jobs` (idempotente por `idempotency_key`). Nenhum outro `POST`.
- Reintenta apenas falhas de conexão, timeout e HTTP 502/503/504/429 (respeitando `Retry-After`). Nunca 4xx de
  validação ou autenticação.

### Idempotência

`POST /v1/jobs` exige `idempotency_key` no corpo (o header `Idempotency-Key` é opcional; se enviado, deve coincidir). Mesma chave com mesmo
corpo devolve o mesmo `job_id`; mesma chave com corpo diferente devolve `409`. A VPS gera a chave de forma determinística
(por exemplo, derivada do identificador interno da reunião e da versão do pedido).

### Auditoria

Registrar (VPS e agente): timestamp, `job_id`, hash/prefixo da `idempotency_key`, estado, duração, tamanho da
resposta, código HTTP, `error_code`, modelo, device, `queue_depth` e latências.

**Nunca registrar:** token Bearer (nem parcial), conteúdo de áudio, texto transcrito, `source_ref` em claro (só hash
curto), caminhos locais, cabeçalhos de autorização, corpo completo de requisição ou resposta, nomes de participantes.

### Modo degradado

Agente offline, lento, não autorizado ou com `/v1/health` fora do ar: a Aurora informa **indisponibilidade da
transcrição local** e segue com o restante do cockpit. Não há fallback para STT na VPS, STT cloud nem tunnel público.
O estado de saúde é cacheado por `AURORA_STT_REMOTE_HEALTH_TTL_S` para não martelar o agente; jobs pendentes ficam como
`pendente` e podem ser reenviados com a mesma `idempotency_key` quando o agente voltar.

## Alternativas rejeitadas

| Alternativa | Motivo da rejeição |
|---|---|
| Whisper na VPS | A VPS candidata não teria GPU equivalente; CPU é lenta (ver benchmark em [stt-gpu](../runbooks/stt-gpu.md)); exigiria enviar áudio bruto à VPS, o que a decisão proíbe. |
| STT cloud (API de terceiros) | Envia áudio de reuniões a terceiros, cria custo variável e dependência externa; contraria a premissa local-first. |
| Tunnel público (domínio/proxy/funnel) expondo o agente | Aumenta a superfície de ataque: o endpoint ficaria alcançável da internet, dependendo só de um token. Rejeitado em qualquer forma, inclusive `tailscale funnel`. |
| Domínio público apontando para o agente | Mesmo risco; além disso, enfraquece a ACL por identidade da tailnet. |

## Consequências

- Áudio e credenciais locais nunca saem da máquina; a VPS só vê texto e metadados contratados.
- A transcrição depende de a máquina local estar ligada e na tailnet; o modo degradado é parte do produto.
- Duas pontas para operar e atualizar (VPS e agente), com contrato versionado em `/v1`.
- Latência extra de rede da tailnet, absorvida pelo modelo assíncrono de jobs.
- Bind apenas na interface tailnet e ACL por tag viram requisitos verificáveis (checklist no runbook).
- O cliente remoto desligado por padrão não altera o comportamento atual até ser habilitado.

## Ameaças (STRIDE) e mitigações

| Categoria | Ameaça | Mitigação |
|---|---|---|
| Spoofing | Terceiro se passa pela VPS ou pelo agente | ACL por tag + Bearer; cliente só aceita host na allowlist de sufixos; HTTPS via `tailscale serve` quando usado. |
| Tampering | Alteração de pedido ou resultado em trânsito | WireGuard da tailnet; corpo máximo de 8 KiB; validação de schema; resposta limitada a 1 MiB. |
| Repudiation | Negar que um job foi pedido | Log de auditoria com `job_id` e hash da chave, sem conteúdo sensível, nos dois lados. |
| Information disclosure | Vazamento de áudio, texto ou token | Sem áudio na rede; `source_ref` opaco; logs sem conteúdo; token fora de URL e log; agente não faz bind em interface pública. |
| Denial of service | Inundar o agente ou travar a GPU | ACL restringe origem; fila limitada (`queue_depth`) com `429`/`503`; limites de tamanho e de concorrência; retry com backoff e jitter. |
| Elevation of privilege | Usar o agente para ler arquivos arbitrários | `source_ref` resolvido apenas dentro de diretório permitido (sem path traversal, sem links simbólicos para fora); agente sem execução de comandos; opções (`options`) em allowlist. |

## Limites e riscos residuais

- Token Bearer comprometido junto com um nó da tailnet permitido dá acesso ao agente; mitigado por ACL, rotação e
  escopo mínimo, não eliminado.
- A VPS comprometida enxerga todo texto transcrito que receber e pode submeter jobs com `source_ref` válidos; o agente
  restringe `source_ref` ao diretório permitido.
- Disponibilidade depende do notebook (energia, suspensão, driver, VRAM compartilhada com outros apps; o benchmark mostra
  pico de 3,7 GiB do total de 6 GiB com o modelo turbo).
- Dependência do plano de controle da Tailscale para descoberta e ACL.
- Latência e fila não foram medidas ponta a ponta; as medições do benchmark atual são locais.

## Critérios para comparar VPS (sem preços)

A escolha da VPS fica para etapa própria. O ADR só fixa os critérios; custo mensal deve ser cotado depois, com fonte e
data de consulta registradas.

| Critério | O que verificar |
|---|---|
| vCPU | núcleos dedicados vs compartilhados; arquitetura |
| RAM | cabe backend, banco e cockpit com folga |
| Disco | tipo (NVMe/SSD), capacidade, snapshots |
| Rede | banda, tráfego incluído, IPv4/IPv6, latência até a máquina local |
| Região | latência, jurisdição e requisitos de dados pessoais |
| SLA | disponibilidade contratada e histórico de incidentes |
| Backup | snapshots automáticos, retenção, restauração testada |
| Compatibilidade | cliente Tailscale suportado, Docker, acesso a firewall do provedor |
| Custo mensal | a cotar, com fonte e data da consulta (não estimado neste ADR) |

## Verificação

- Porta `<STT_AGENT_PORT>` não escuta em interface pública (`ss -ltnp`) e não responde de fora da tailnet.
- Chamada da VPS sem token, ou de nó fora da ACL, falha.
- Com o agente desligado, a Aurora mostra indisponibilidade e não tenta outro caminho.
- Gravação Teams/PipeWire local continua funcionando com o agente ligado e desligado.
