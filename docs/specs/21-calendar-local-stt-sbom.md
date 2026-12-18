# Spec 21 — Microsoft Calendar, STT progressivo e SBOM

## Microsoft Calendar

- O usuário pode conectar Agenda Microsoft separadamente do e-mail ou ampliar
  uma conta já conectada.
- O OAuth solicita `Calendars.Read` apenas para `calendar`/`both`.
- A sincronização lê calendários e a janela configurada do `calendarView`,
  normaliza fuso, dia inteiro, local, estado e URL e substitui apenas o cache da
  conta sincronizada.
- Falhas de uma conta não bloqueiam outras; 401, 403, 429, timeout e resposta
  inválida usam os estados de integração existentes.

## STT local progressivo

`GET /api/stt/status` informa disponibilidade, engine, modelo e limites sem
carregar o modelo. `POST /api/stt/transcribe` recebe um bloco binário de áudio,
autenticado por `voices.*`, e retorna `text`, `language` e `duration_seconds`.

Limites padrão: 5 MiB por bloco, 30 segundos de processamento, uma transcrição
concorrente e texto de até 2.000 caracteres. O cliente captura blocos curtos e
usa Web Speech quando o serviço local, `MediaRecorder` ou microfone não estiver
disponível.

## Modo imersivo

- A página não usa altura fixa nem oculta overflow global.
- O campo de voz continua sendo o principal controle da primeira dobra.
- Briefing, Agenda, Tarefas, E-mails, Notícias e Morning Jest aparecem em uma
  grade com estados independentes de carregamento, erro, vazio e pronto.
- A grade usa os mesmos dados e rotas do Cockpit; não duplica contratos de API.
- A ativação e o microfone usam o mesmo núcleo reativo, com linguagem visual
  própria para escuta, processamento e fala.
- Os arcos mantêm rotação contínua. Ao ouvir, o equalizador responde ao espectro
  real do microfone; ao falar/processar, usa animação determinística do estado.
- O medidor usa Web Audio apenas em memória e reaproveita o stream no STT local;
  no fallback do navegador, solicita um stream visual separado sob a mesma
  permissão. Não cria gravação persistente nem envia frequências ao backend.
- O fundo do campo é azul e sem grade ou círculos decorativos grandes.
- O núcleo inteiro é clicável, acessível por teclado e expõe `aria-pressed`.
- `prefers-reduced-motion` desliga os movimentos contínuos globalmente.

## Cadeia de suprimentos

O script `scripts/python-supply-chain.sh` audita todos os locks com hashes e
gera arquivos `*.cdx.json` por perfil. A CI publica os SBOMs como artefato. Uma
vulnerabilidade conhecida faz a etapa falhar e deve ser corrigida ou documentada
explicitamente; nunca será ignorada silenciosamente.

## Critérios de aceite

- testes unitários dos conectores, OAuth, sincronização, serviço/endpoint STT e
  fallback do hook de voz;
- teste de interface confirmando os seis cards no modo imersivo;
- teste do bloqueio/liberação do núcleo durante o boot e do estado visual de
  fala;
- teste do analisador de frequência e da origem `microphone` do equalizador;
- build TypeScript, pytest, `pip-audit`, geração CycloneDX e validação do Docker
  Compose concluídos.
