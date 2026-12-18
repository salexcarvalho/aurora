# Spec 08 — Interface de Voz

Ver ADR 0006, ADR 0018 e [Spec 24](24-voice-identity-and-clap-activation.md). A
interface usa STT local por `faster-whisper` como primeira opção,
reconhecimento do navegador como fallback e TTS pelo Kokoro local (principal) com edge-tts
de reserva, e fallback explícito para Web Speech API. Ver [runbook](../runbooks/voz-kokoro.md).

## Boot / voz ativa por padrão

Ao abrir o cockpit, um **BootOverlay** verifica Core, STT, TTS e capacidade do
microfone e aguarda **clique ou barra de espaço** — gesto exigido pelos
navegadores para liberar microfone e áudio. A ativação liga a voz e diz somente
“Olá, Usuário. Como posso ajudar hoje?”. Ela nunca dispara Conselho Diário, Morning
Digest ou fan-out de agentes. Depois do boot, a barra de espaço alterna o
microfone e é ignorada enquanto o usuário digita.

## Experiência

1. Modo voz já ativo após o boot (ou botão de microfone para ligar/desligar).
2. Diz: **"Olá Aurora, bom dia, quais as ações de hoje?"**
3. O sistema detecta a **wake word** ("aurora") e tenta primeiro intenções locais
   de alta confiança. Baixa confiança usa um roteador semântico curto; conversa
   genérica volta ao Aurora sem chamar todos os especialistas.
4. Conforme o provedor gera a resposta, deltas reais chegam por SSE e o texto
   parcial aparece antes do término. O especialista é interno; a identidade
   visível e vocal permanece Aurora.
5. Aurora fala a consolidação (top 3) no final.
6. Painel ultramoderno: **orb de voz** animado que reage aos estados (ouvindo / processando / falando).

## Componentes

- `useVoice` (hook) — encapsula STT e TTS:
  - **STT:** captura local guiada por piso de ruído adaptativo, dois frames de
    fala e 850 ms de silêncio, limitada a 8 s e enviada ao `faster-whisper`
    pt-BR; fallback para `SpeechRecognition`. O modelo baixado é resolvido pelo
    snapshot local, recebe contexto fonético do ambiente e é aquecido no boot.
    Microfone expira em 5 s e transcrição em 15 s.
  - **TTS:** fila sequencial. Tenta a voz do servidor (Kokoro local, edge-tts de reserva) por agente; se
    os dois falharem (503), usa `SpeechSynthesisUtterance` somente com voz natural do
    navegador (`Natural`, `Neural`, `Online` ou `Google`); sem ela, só texto.
    A resposta é dividida em frases (`speechChunks.ts`, ~180 caracteres no
    máximo): a 1ª é sintetizada de imediato e a seguinte é pré-buscada enquanto
    a atual toca, mantendo a ordem. Falha no meio manda só o restante ao
    navegador. A latência exibida é o tempo até o 1º áudio. Provider, voz,
    idioma e motivo do fallback ficam visíveis no diagnóstico. Cada requisição
    expira em 20 s.
- `VoiceOrb` — visualizador circular animado (Framer Motion) com estados: `idle`, `listening`, `thinking`, `speaking`.
- `VoiceBriefing` (ou integração na página Briefing) — conecta `useVoice` + `useBriefingStream`: ao receber evento `agent`, enfileira a fala; ao `consolidation`, fala o Aurora.
- `/api/tts/status` — diagnóstico do edge-tts: engine, voz padrão, perfil de voz por agente, entradas em cache e problemas.

## Detecção de comando (cliente)

Normaliza o transcript (lowercase, sem acento) e dispara o briefing se contiver wake word + gatilho:

```txt
wake:    "aurora"
gatilho: "ações" | "acoes" | "briefing" | "hoje" | "bom dia" | "o que temos"
```

Comando livre após “aurora” usa roteamento híbrido. O roteador semântico recebe
contexto mínimo, retorna JSON validado e expira em 5 s. Intenções incompletas,
como criar carrossel sem tema ou plataforma, pedem esclarecimento. O glossário
fonético preserva o texto original e mantém aliases editáveis para Aurora,
Obra.i, Codex, Claude Code, Cloud Code, OpenRouter e outros nomes do ambiente.

## Máquina de estados e prazos

O diagnóstico correlaciona a interação inteira pelos estados `idle`,
`listening`, `transcribing`, `routing`, `thinking`, `executing`, `speaking`,
`completed` e `error`. Há limites de 5 s para microfone, 15 s para STT, 5 s
para roteamento, 12 s para primeiro token, 20 s por ferramenta, 10 s para TTS e
120 s de parede total. Cancelamento interrompe a requisição do navegador e
marca o job persistente do backend como cancelado. Não há retomada automática
de um job antigo ao reabrir a página.

O painel opt-in exibe provedor/modelo, agente interno, origem e tempo do
roteamento, primeiro token, duração, tokens/s, tentativas, fallbacks, HTTP,
contexto e erro saneado. Tokens, áudio e prompts completos nunca são exibidos.

## Fila de fala (TTS)

- Falar **uma** mensagem por vez (sequencial), respeitando a ordem de chegada (= ordem dos agentes).
- `onend` de cada utterance dispara a próxima da fila.
- Botão "parar voz" → `speechSynthesis.cancel()` e limpa a fila.
- Duplicatas idênticas do reconhecimento são suprimidas por dois segundos; o mesmo comando volta a ser aceito depois dessa janela.
- Segmentos parciais interrompidos para TTS/cancelamento são descartados e
  hesitações isoladas (`um`, `hum`, `ahn`) não chegam ao roteador.
- A requisição de voz neural tem timeout/cancelamento no cliente e usa renovação automática da sessão HTTP.
- Resumos longos são enunciados; ações sugeridas são opcionais (config) para não ficar verboso.

## Vozes neurais (edge-tts)

Todos os agentes usam vozes neurais pt-BR do edge-tts: Aurora com
`pt-BR-ThalitaMultilingualNeural` (`AURORA_TTS_VOICE`), Farol e Lume com
`pt-BR-FranciscaNeural` e os demais com `pt-BR-AntonioNeural`, cada um com
ritmo/tom próprios (`tts_edge.AGENT_PROFILES`). Não existe voz masculina
Multilingual em pt-BR.

O backend tenta uma segunda vez em falha rápida, dentro do orçamento de
`AURORA_TTS_TIMEOUT_SECONDS`; timeout não repete. Frases repetidas saem de um
cache LRU em memória (`AURORA_TTS_CACHE_MAX_ENTRIES`). Falha final devolve 503 e
o cliente decide entre voz natural do navegador ou só texto. O texto falado é
enviado à Microsoft; os logs registram apenas tamanhos.

## Identidade sonora e palmas

O Aurora usa um perfil vocal base estável mesmo quando assume uma
especialização. Os sinais de interface são sintetizados localmente, sem samples
ou gravações de obras existentes. A ativação opcional por duas palmas analisa
somente energia e transientes no navegador, nunca grava ou envia áudio e é
suspensa enquanto o STT/TTS está ativo. Parâmetros, privacidade e critérios de
aceite estão definidos na Spec 24 e no ADR 0017.

## Estados do Orb

| Estado | Quando | Visual |
|---|---|---|
| idle | parado | brilho suave, lento |
| listening | STT ativo | anel pulsando ciano, reativo |
| thinking | briefing running, sem fala | rotação/shimmer |
| speaking | TTS falando | ondas reativas na cor do agente atual |

## Degradação

- Sem STT local e sem `SpeechRecognition`: mostra aviso; comandos de texto
  continuam disponíveis no Cockpit completo, sem editor na tela imersiva.
- Sem edge-tts (rede/timeout): usa uma voz pt natural do navegador via Web
  Speech API (informando provider, voz e motivo); sem voz natural, só texto.
- Permissão de microfone negada: mensagem orientando como habilitar.

## Acessibilidade / Controle

- Toda ação por voz tem equivalente por clique (não quebra o fluxo atual).
- Indicador visual de "ouvindo" sempre presente quando o microfone está ativo (privacidade).
