# Avaliação externa — voz, wake word e OpenJarvis

Data: 2026-07-19  
Escopo: análise técnica e de compatibilidade; nenhuma importação automática.

## Decisão executiva

| Fonte | Decisão | Motivo principal |
|---|---|---|
| `pipeeeeees/waze-voicepack-links` | Não importar áudio | catálogo GPL, mas áudios externos sem licença individual verificável |
| Fish Audio `Jarvis português` | Não usar | página declara “Modelo Clone” e não comprova autorização da identidade vocal |
| `Twsman1/JARVIS` | Não copiar código | repositório sem licença explícita e com problemas de empacotamento/proveniência |
| OpenJarvis oficial | Candidato futuro, isolado | Apache-2.0 e API OpenAI-compatible; deve entrar como engine local, não como outro orquestrador |
| `yogen-ghodke-113/VoiceClaw` | Referência, não importar | Apache-2.0, mas a voz é Gemini Live cloud, não um modelo local |
| `ReSono-Labs/OpenClaw_Browser_Voice` | Não importar | OpenAI/Gemini cloud e licença PolyForm Noncommercial |

## Catálogo Waze

Revisão do commit `52e9bd8232f33fe98398748b276354f734d756cc` do
[repositório](https://github.com/pipeeeeees/waze-voicepack-links/):

- o repositório contém catálogo e scripts, não um modelo TTS pt-BR;
- as entradas JARVIS apontam para pacotes MP3 externos de frases de navegação;
- o README reconhece pacotes comunitários de personagens, celebridades e atores
  com qualidade variável;
- a GPL-3.0 do repositório não concede automaticamente direitos sobre cada
  gravação hospedada fora dele;
- os pacotes não geram fala dinâmica e não substituem Piper.

Conclusão: não baixar, versionar, converter nem tocar esses arquivos no Aurora.
O máximo aproveitável é a ideia abstrata de frases curtas e consistentes.

## Fish Audio

A [página indicada](https://fish.audio/pt/m/ec426c7ea3554caba8a5b077a4c701aa/)
classifica “Jarvis português” como **Modelo Clone**, publicado por um usuário. A
página descreve timbre profissional/calmo, mas não identifica a origem do dataset
nem apresenta consentimento do intérprete ou titular da identidade vocal.

Os [Termos de Uso](https://fish.audio/pt/terms/) responsabilizam quem fornece o
conteúdo, proíbem violação de direitos de terceiros e não transferem ao usuário
direitos sobre conteúdo alheio. Assim, nem a disponibilidade pública nem um plano
pago sanam uma cadeia de direitos ausente.

Conclusão: não cadastrar esse `reference_id`, não guardar chave Fish Audio e não
fazer chamadas à API para essa voz. As características abstratas — masculino,
grave, calmo, claro e medido — continuam válidas para selecionar ou produzir uma
voz original, com dataset próprio/autorizado.

## `Twsman1/JARVIS`

Revisão do commit `6bb7fd36ec35103793f3c109d23d021bd35d1216` do
[repositório](https://github.com/Twsman1/JARVIS):

### Ideias aproveitáveis por implementação própria

- wake word leve antes do Whisper;
- VAD baseado em modelo para delimitar fala;
- `faster-whisper` local em CPU/int8;
- diagnóstico explícito de modelo, dispositivo e backend local;
- fallback entre inferência local e provedor alternativo.

### Bloqueios para copiar código

- o próprio README declara ausência de licença explícita;
- dependências estão sem versões e o arquivo se chama `requeriments.txt`;
- o repositório versiona `jarvis.log`, screenshots, temporários e dezenas de
  arquivos `pyc`;
- `openjarvis/OpenJarvis` é um gitlink sem `.gitmodules`, logo um clone normal
  não entrega a dependência prometida;
- o log rastreado contém caminhos locais e registra falhas recorrentes de
  `torchaudio`, modelo Vosk e SDK OpenJarvis;
- Tkinter, `sounddevice` e `pyttsx3` não se encaixam na arquitetura web
  React/FastAPI do Aurora atual.

Conclusão: nenhuma cópia de código ou ativos. Vosk/Silero podem ser avaliados a
partir dos projetos oficiais e de suas próprias licenças, com benchmarks no
pipeline atual.

## OpenJarvis oficial

O projeto oficial [open-jarvis/OpenJarvis](https://github.com/open-jarvis/OpenJarvis)
é Apache-2.0 e oferece engines locais, métricas de energia/custo e um servidor
[OpenAI-compatible](https://open-jarvis.github.io/OpenJarvis/deployment/api-server/)
com `/v1/chat/completions`, `/v1/models` e `/health`.

### Forma compatível recomendada

```text
Aurora FastAPI -> roteador LLM existente -> adapter OpenAI-compatible
                                      -> OpenJarvis em 127.0.0.1
                                      -> Ollama/llama.cpp/modelo local
```

- executar como processo/contêiner separado e preso a `127.0.0.1`;
- usar engine direta ou agente `simple`; não habilitar ferramentas no
  OpenJarvis, pois RBAC, confirmação e auditoria pertencem ao Aurora atual;
- tratar como novo provedor local com health check, timeout, limite de tokens,
  circuit breaker e fallback já existentes;
- não compartilhar automaticamente e-mails, agenda, memória ou credenciais;
- medir TTFT, tokens/s, RAM, CPU/GPU, consumo e qualidade pt-BR antes de promover;
- manter `backend/app/services/llm.py` como única porta de entrada.

### O que não fazer

- não embutir o SDK diretamente no processo principal sem isolamento;
- não executar dois orquestradores/agentes com ferramentas sobre a mesma
  solicitação;
- não usar `0.0.0.0` sem autenticação/rede restrita;
- não ativar download automático de modelos em produção.

## Próxima prova de conceito recomendada

1. Instalar o OpenJarvis oficial em ambiente isolado, sem alterar o runtime
   principal.
2. Servir `qwen3:4b` ou modelo equivalente já licenciado em localhost, no modo
   `simple`/engine direta.
3. Cadastrar no Aurora como provedor OpenAI-compatible local sem chave real.
4. Executar conjunto fixo de 30 comandos pt-BR, incluindo roteamento, resumo e
   recusas de ferramenta.
5. Comparar com o Ollama direto; só manter a camada OpenJarvis se suas métricas,
   roteamento/telemetria ou aprendizagem justificarem a complexidade adicional.

## VoiceClaw e OpenClaw Browser Voice

O [VoiceClaw](https://github.com/yogen-ghodke-113/VoiceClaw) transmite PCM de
16 kHz do navegador diretamente para Gemini Live com credencial efêmera e usa a
voz predefinida `Algenib`. Não existe modelo ou ativo vocal para incorporar ao
Piper. São aproveitáveis como conceitos a interrupção quando o usuário fala, o
streaming e a visualização baseada em energia. Adotar seu runtime exigiria
Gemini API, enviaria áudio à nuvem e substituiria parte do pipeline local.

O [OpenClaw Browser Voice](https://github.com/ReSono-Labs/OpenClaw_Browser_Voice)
oferece OpenAI Realtime, `whisper-1` + `tts-1` e Gemini Live. O desenho correto
de manter chaves longas no servidor e emitir segredos curtos ao navegador é uma
boa referência para uma futura opção cloud. Porém, não contém Piper nem voz
original, exige OpenAI/Google e usa PolyForm Noncommercial 1.0.0; publicação ou
uso comercial requer licença separada. Nenhum arquivo foi copiado.
