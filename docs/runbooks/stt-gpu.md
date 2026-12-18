# Runbook: Whisper (STT) na GPU

O backend usa faster-whisper (ctranslate2 4.8.1). Por padrão roda na CPU (`int8`). Este runbook ativa a GPU NVIDIA
(testado em RTX 4050 Laptop, 6 GB, driver 615.71.09) por um override opt-in; a imagem padrão não muda de tamanho.

Para expor este Whisper local a uma Aurora hospedada em VPS (somente via Tailscale, sem áudio na rede e sem fallback
público), veja [aurora-hibrida-implantacao.md](aurora-hibrida-implantacao.md) e o
[ADR 0023](../adr/0023-aurora-hibrida-vps-whisper-local-tailscale.md).

## Ativar

Pré-requisitos no host: driver NVIDIA, `nvidia-container-toolkit` (o Docker precisa listar o runtime `nvidia` em
`docker info | grep -i runtimes`) e `nvidia-smi` funcionando.

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
```

O override (`docker-compose.gpu.yml`) faz três coisas no serviço `backend`:

- build args `INSTALL_LOCAL_STT=true` e `INSTALL_STT_GPU=true` (instala cuBLAS 12 e cuDNN 9 de
  `backend/requirements-stt-gpu.lock`, com hashes; a imagem com STT+GPU ficou com 4,6 GB, contra 2,7 GB da padrão);
- `gpus: all` (acesso à GPU);
- `LOCAL_STT_ENABLED=true`, `LOCAL_STT_DEVICE=cuda`, `LOCAL_STT_MODEL=large-v3-turbo`, `LOCAL_STT_COMPUTE_TYPE=float16`.

Para trocar sem editar o arquivo: `LOCAL_STT_MODEL_GPU`, `LOCAL_STT_COMPUTE_TYPE_GPU`, `LOCAL_STT_DEVICE_GPU` no `.env`
(valem só com o override). O modelo é baixado no primeiro uso para `storage/whisper` (large-v3-turbo: cerca de 1,6 GB).

O entrypoint do backend acrescenta `site-packages/nvidia/{cublas,cudnn}/lib` ao `LD_LIBRARY_PATH` quando esses
diretórios existem. Na imagem sem GPU não existem e nada muda.

### Verificar

```bash
curl -s -H "Authorization: Bearer <token>" http://127.0.0.1:8091/api/stt/status | jq
```

Campos relevantes: `device` (efetivo), `device_requested`, `compute_type`, `model`, `gpu` (`name`, `vram_total_mb`,
`vram_used_mb`, ou `null`), `avg_transcribe_ms` e `transcribe_samples` (média das últimas 20 transcrições),
`fallback_reason` (preenchido quando caiu para CPU). `nvidia-smi` dentro do container também deve listar a GPU.

## Como o device é escolhido

| `LOCAL_STT_DEVICE` | Comportamento |
| --- | --- |
| `auto` (padrão do código) | usa CUDA se houver GPU e as libs CUDA carregarem; senão CPU, com log `warning` (`stt_cuda_unavailable`) |
| `cuda` | igual, mas a falha é logada como `error`. Por padrão cai para CPU (`LOCAL_STT_CUDA_FALLBACK_CPU=true`); com `false` responde 503 até a GPU voltar |
| `cpu` | nunca toca CUDA |

`LOCAL_STT_COMPUTE_TYPE` vazio/`auto` = `float16` em cuda e `int8` em cpu; valor explícito é respeitado (um tipo só de
GPU, como `float16`, é trocado por `int8` ao cair para CPU). O `docker-compose.yml` principal continua com
`LOCAL_STT_DEVICE=cpu` e `int8` como defaults; só o override usa GPU.

Atenção: se o fallback para CPU acontecer com um modelo grande (large-v3-turbo), a transcrição fica lenta e pode
estourar `LOCAL_STT_TIMEOUT_SECONDS`. Confira `fallback_reason` no status.

## Voltar para CPU

```bash
docker compose up -d --build
```

Sem o `-f docker-compose.gpu.yml` o backend volta ao modelo/CPU do `.env` (`LOCAL_STT_MODEL=base`, `int8`). O
`--build` descarta as libs CUDA da imagem. Não há migration nem estado a desfazer.

## Se o driver NVIDIA mudar

1. `nvidia-smi` no host: confirme que o driver carrega e mostra a versão de CUDA suportada. As libs do container são
   CUDA 12 (cuBLAS 12.9, cuDNN 9.28); qualquer driver que suporte CUDA 12 ou superior serve (drivers novos são
   retrocompatíveis).
2. Se o container não enxerga a GPU depois de atualizar o driver ou o kernel: `sudo nvidia-ctk runtime configure
   --runtime=docker && sudo systemctl restart docker` (reinicia o Docker; faça em janela combinada).
3. Teste isolado, sem tocar na stack:
   `docker run --rm --gpus all --entrypoint nvidia-smi jarvis-backend:stt-gpu-test` (imagem de teste GPU; o `nvidia-smi` vem do runtime).
4. Se o ctranslate2 ou o cuDNN forem atualizados (`requirements-stt*.lock`), reconstrua com `--build` e rode o
   benchmark abaixo antes de promover.
5. Driver antigo demais (sem CUDA 12): `device` volta para `cpu` com `fallback_reason` explicando.

## Troubleshooting

| Sintoma | Causa provável | Ação |
| --- | --- | --- |
| `fallback_reason`: `nenhuma GPU CUDA visível ao backend` | container sem `gpus: all` | subir com `-f docker-compose.gpu.yml`; `docker info` deve listar runtime `nvidia` |
| `fallback_reason`: `bibliotecas CUDA ausentes: libcublas.so.12, libcudnn_ops.so.9` | imagem sem `INSTALL_STT_GPU=true` ou `LD_LIBRARY_PATH` sem `nvidia/cublas/lib` e `nvidia/cudnn/lib` | reconstruir com `--build`; dentro do container: `echo $LD_LIBRARY_PATH` e `ls /usr/local/lib/python3.12/site-packages/nvidia/` |
| `Could not load library libcudnn_ops.so.9` seguido de abort do processo | cuDNN fora do `LD_LIBRARY_PATH` (o pré-teste do serviço evita isso; só ocorre ao usar ctranslate2 fora do serviço) | exportar o `LD_LIBRARY_PATH` como no entrypoint |
| `falha ao carregar o modelo na GPU: CUDA failed with error out of memory` | VRAM ocupada por outros processos (a GPU é compartilhada com o desktop) | `nvidia-smi`; usar `medium` com `int8_float16` (cerca de 1,3 GB) ou `small` |
| 503 `STT na GPU indisponível` | `LOCAL_STT_DEVICE=cuda` com `LOCAL_STT_CUDA_FALLBACK_CPU=false` e GPU indisponível | corrigir a GPU ou liberar o fallback |
| Primeira transcrição lenta | carga de kernels/cuDNN | normal; o `warmup()` carrega o modelo, mas a primeira inferência ainda inicializa o cuDNN |

## Benchmark (RTX 4050 Laptop 6 GB, com cerca de 1,4 GB já usados por outros processos)

Imagem `jarvis-backend:stt-gpu-test` (build deste branch). Três amostras PT-BR geradas com Piper
(`pt_BR-faber-medium`, `length_scale` 1,3): 8,9 s, 25,8 s e 57,5 s, com os nomes Aurora, Corp, Cliente Exemplo,
ScoutManager, InfraVision, Orca, Claude Code e Usuário (27, 73 e 150 palavras de referência). `beam_size=2`, VAD
ligado, sem `initial_prompt`. Latência = média de 3 execuções depois de 1 aquecimento, sem contar a carga do modelo.
WER = distância de Levenshtein em palavras, normalizando caixa e pontuação (números por extenso contra dígitos contam
como erro, igual para todas as configs). VRAM = pico do `nvidia-smi` menos a linha de base de 1395 MiB.

| Config | Carga (s) | Latência 9 s | Latência 26 s | Latência 58 s | WER 9/26/58 s | VRAM extra (pico total) |
| --- | --- | --- | --- | --- | --- | --- |
| a) CPU small int8 | 2,4 | 3,62 s | 8,48 s | 14,43 s | 11,1 / 11,0 / 12,7 % | 0 (RAM) |
| b) GPU small float16 | 1,3 | 0,33 s | 0,86 s | 3,80 s (1) | 11,1 / 15,1 / 16,7 % | 1097 MiB (2492) |
| c) GPU large-v3-turbo float16 | 3,7 a 9 (2) | 0,56 s | 0,94 s | 2,21 s | 3,7 / 13,7 / 10,7 % | 2313 MiB (3708) |
| d) GPU medium int8_float16 | 6 a 25 (2) | 1,03 s | 2,22 s | 4,05 s | 3,7 / 11,0 / 11,3 % | 1321 MiB (2716) |
| e) c) com `initial_prompt` de nomes | 26 (2) | 0,60 s | 1,01 s | 2,14 s | 3,7 / 9,6 / 9,3 % | 2313 MiB (3708) |

(1) O `small` fez fallback de temperatura e alucinou uma frase no fim da amostra longa, o que explica a latência e o WER
piores. (2) A carga varia com o cache de disco: quente (arquivos em cache) contra fria. A máquina era compartilhada
com outros processos durante a medição, então os tempos de CPU têm ruído a CPU variou de 6,4 a 9,9 s na amostra de 26 s e de 9,9 a 17,6 s na de 58 s).
Resultados brutos (JSON com hipóteses) ficam fora do repositório.

Observações: o tempo de áudio típico de um comando de voz é de 3 a 10 s; nessa faixa o turbo responde em cerca de
0,5 s contra 3,6 s do small na CPU (cerca de 6x a 7x mais rápido) e erra menos palavras nas amostras curtas. O `initial_prompt` com os nomes
do projeto melhora o WER do turbo (13,7 para 9,6 % na amostra de 26 s); recomenda-se incluí-lo em
`LOCAL_STT_INITIAL_PROMPT`. Nomes como ScoutManager e Claude Code ainda saem como "Coach Manager" e "Cloud Code".

### Recomendação

`large-v3-turbo` em `float16` (padrão do override): menor WER nas amostras curtas, a melhor latência nas longas e pico
de 3,7 GiB dos 6 GiB (sobram cerca de 2,4 GiB). Se a VRAM apertar (outros apps na GPU), use `medium` com `int8_float16`
(`LOCAL_STT_MODEL_GPU=medium`, `LOCAL_STT_COMPUTE_TYPE_GPU=int8_float16`): usa cerca de 1 GiB a menos, WER parecido e
latência cerca de 2x maior. O `small` na GPU não compensa: pior WER que a CPU nas amostras longas.

### Reproduzir

```bash
# amostras: sNN.wav + refNN.txt (referência) em um diretório, ex.: /tmp/bench
docker build -f backend/Dockerfile --build-arg INSTALL_LOCAL_STT=true --build-arg INSTALL_STT_GPU=true \
  -t jarvis-backend:stt-gpu-test .
docker run --rm --gpus all --entrypoint bash \
  -v /tmp/bench:/bench -v "$PWD/backend/scripts/bench_stt.py:/bench/bench_stt.py:ro" \
  -v "$PWD/backend/docker-entrypoint.sh:/app/docker-entrypoint.sh:ro" \
  -v "$PWD/storage/whisper:/app/storage/whisper" jarvis-backend:stt-gpu-test -c \
  "source <(sed -n '/^SITE_PACKAGES/,/^done/p' /app/docker-entrypoint.sh); \
   python /bench/bench_stt.py --samples /bench --model large-v3-turbo --device cuda --compute-type float16"
# VRAM: em outro terminal, nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 200
```

O container de teste é separado da stack (não use `docker compose up/down` para medir).
