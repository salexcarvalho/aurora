# Feature — Aurora age direto (backend)

## Cenário: sem confirmação falsa

Dado um pedido de ação no computador (abrir navegador, VS Code, ler a tela) que
chegou ao LLM, então o backend não o executou (quem executa é o frontend antes do
LLM) e a Aurora diz em uma frase que não conseguiu executar daqui, sem "Abrindo...".
A integração de e-mail não está conectada: isso só é dito quando pedirem e-mail.

## Cenário: agir direto

Dada uma consulta (R0) ou uma proposta/registro (R1: plano, tarefa, memória), a
Aurora executa sem pedir permissão. Pergunta só antes de escrita sensível (push,
merge, deploy, apagar), que continua passando por aprovação. Corp/Cliente segue
somente leitura e `solicitar_push` segue só pedindo aprovação.

## Cenário: data no turno

Dado qualquer turno, a data/hora local (America/Sao_Paulo, dia da semana pt-BR)
vai no turno do usuário, junto do contexto interno, nunca no system prompt nem no
histórico gravado. A Aurora não chama `agora` para saber a data.

## Cenário: timeout curto

Dado o chat, cada rodada do CLI/API tem no máximo `AURORA_CHAT_TIMEOUT_SECONDS`
(30 s) e o canal de voz roda no máximo `AURORA_VOICE_MAX_ITERATIONS` (3) rodadas.
Ao estourar o tempo, a resposta é uma frase curta e amigável (HTTP 200, nunca 500)
e o turno fica gravado. Outras falhas continuam 503.

## Cenário: agenda ampla

Dados pedidos como "o que eu tenho segunda?", "estou livre amanhã?", "tem call
hoje?", o contexto interno traz a agenda do período. Todo turno com snapshot traz
também um resumo mínimo de hoje e amanhã (até 5 eventos por dia). A ferramenta
`agenda` aceita `data_inicio`/`data_fim` (máximo 14 dias; dias sem snapshot vêm com
`sem_dados: true`) e descreve a agenda do Aurora, não o Outlook.

## Cenário: cache do prompt

O system prompt da Aurora é idêntico entre turnos: nada de data, hora, sessão ou
resumo nele.

## Decisão

- Ações no host continuam executadas pelo frontend; o backend não ganha ferramenta
  de host. Se o pedido chega ao LLM, a resposta honesta é "não consegui executar daqui".
- Estouro de tempo vira resposta 200 com texto amigável (em vez de 503), para o
  cockpit/voz não tratar como falha de rede. O turno e as ferramentas já executadas
  ficam gravados.
- Data e resumo de hoje/amanhã entram no turno (não no system) para preservar o
  prompt caching; ficam fora do histórico gravado para não envelhecer.
- Intenção de agenda: palavras fortes (agenda, reunião, call, compromisso...)
  disparam sozinhas; as fracas (tenho, livre, ocupado, marcado, horário) só com
  referência de tempo, para evitar ruído.
- Novas variáveis: `AURORA_CHAT_TIMEOUT_SECONDS` (30), `AURORA_VOICE_MAX_ITERATIONS` (3).
