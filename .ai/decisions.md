# Decision Log

See also `docs/adr/` for formal Architecture Decision Records.

---

## 2026-06-10 — Python + FastAPI as Backend

### Context
Need async backend capable of running 16 LLM calls in parallel without blocking.

### Decision
Python 3.12 + FastAPI + SQLAlchemy async + asyncpg.

### Consequences
- Native asyncio — parallel agent calls via `asyncio.gather()`
- Requires `concurrency = ["greenlet", "thread"]` in coverage config (SQLAlchemy async greenlet issue)
- Strong LLM SDK support (Anthropic, httpx-based OpenRouter)

### Status
Accepted — see `docs/adr/0001-backend-python-fastapi.md`

---

## 2026-06-10 — PostgreSQL as Primary Database

### Context
Need persistent storage for agents, projects, tasks, briefings, memories, reports.

### Decision
PostgreSQL 16 via Docker. SQLAlchemy async + Alembic migrations.

### Consequences
- Full relational capabilities, JSONB available for flexible agent memory
- Alembic required for all schema changes
- Local-only — no cloud DB required

### Status
Accepted — see `docs/adr/0002-persistence-postgresql.md`

---

## 2026-06-10 — Real LLM via OpenRouter (not mocks)

### Context
16 agent personas need distinct, real AI responses — mocks don't satisfy the product goal.

### Decision
LLM_PROVIDER=openrouter by default. Anthropic as optional alternative. Degraded mode (templates) when no key set.

### Consequences
- API costs incurred per briefing run
- LLM cache added (in-memory, configurable TTL) to reduce costs
- Tests marked `@pytest.mark.llm` excluded by default

### Status
Accepted — see `docs/adr/0003-agents-real-llm.md`

---

## 2026-06-10 — SSE for Briefing Streaming

### Context
Briefing with 16 agents takes 30-60s. User needs real-time feedback as each agent finishes.

### Decision
Server-Sent Events (SSE) via `sse-starlette`. One event per agent completion.

### Consequences
- Frontend maintains persistent SSE connection during briefing
- No WebSocket complexity
- Cannot send binary data (not needed)

### Status
Accepted — see `docs/adr/0004-briefing-streaming-sse.md`

---

## 2026-06-10 — React + Vite as Frontend

### Context
Need fast SPA with good DX and animation support for Aurora theme.

### Decision
React 18 + Vite + TypeScript + Tailwind + Framer Motion.

### Consequences
- Modern stack, excellent HMR
- Framer Motion enables high-quality animations
- Served by nginx in production (proxies /api to backend)

### Status
Accepted — see `docs/adr/0005-frontend-react-vite.md`

---

## 2026-06-10 — Voice via Piper TTS (local)

### Context
Owner wants voice output without cloud TTS costs or privacy concerns.

### Decision
Piper TTS — local ONNX inference. Web Speech API as fallback.

### Consequences
- No cloud TTS costs
- Requires ONNX model files in `storage/piper/`
- Optional — system works without voice

### Status
Accepted — see `docs/adr/0006-voice-interface.md`

---

## 2026-06-10 — JWT + RBAC Auth

### Context
Single owner with potential for family/team access. Need simple but secure auth.

### Decision
JWT access token (short TTL) + HTTP-only refresh cookie + RBAC permission strings.

### Consequences
- No session storage on server (stateless)
- Permission strings like `"agents.*"` — glob matching
- Bootstrap owner from env vars on first run

### Status
Accepted

---

## 2026-07-13 — Estabilização antes da expansão de provedores

### Context
O diagnóstico confirmou falhas operacionais em autenticação, host agent,
VS Code/WSL, voz e recuperação de automações. A expansão imediata do módulo LLM
aumentaria o risco sem corrigir essas fundações.

### Decision
Executar primeiro a Etapa 1 do plano em
`docs/specs/aurora-stabilization-plan.md`, com mudanças incrementais e testes
por bloco. O refresh token será movido para cookie HTTP-only, o host agent terá
ambiente mínimo e políticas centralizadas, e o frontend usará o fluxo nativo
para aplicativos quando disponível.

### Consequences
- Mudanças coordenadas nos contratos de autenticação frontend/backend.
- Compatibilidade temporária com os fluxos legados somente onde necessária.
- Nenhuma importação automática de Squads100.
- Arquitetura multi-provider será iniciada apenas após a base crítica estar
  estável.

### Status
Accepted — implementação concluída e validada em 2026-07-13.

---

## 2026-07-13 — Provedores de IA com credenciais cifradas

### Context
Após a estabilização da Etapa 1, o Aurora precisava trocar provedor/modelo sem
mudança de código, aplicar fallback e manter chaves fora de respostas e logs.

### Decision
Adotar a fachada e o roteador descritos no ADR 0007. Configurações persistidas
sobrescrevem o mesmo provider configurado no ambiente; providers somente no
ambiente continuam disponíveis como fallback. Credenciais da UI usam AES-GCM
com chave-mestra externa.

### Consequences
- Nova tabela `ai_provider_configs`, com migração reversível.
- OpenAI usa API key da Platform; sessão Codex fica confinada a `codex exec`.
- Endpoints compatíveis arbitrários exigem allowlist de host.
- O frontend nunca recebe a credencial após o cadastro.

### Status
Accepted — núcleo e interface implementados.

---

## 2026-07-13 — Jobs locais duráveis

### Context
Briefings e eventos SSE dependiam do processo em memória, enquanto automações
não tinham identidade idempotente persistida.

### Decision
Usar PostgreSQL como fonte de verdade para job, lease, checkpoint, eventos e
ledger sanitizado. Manter o executor assíncrono no backend local e evitar um
broker externo nesta fase.

### Consequences
- Briefings interrompidos podem ser retomados sem repetir agentes concluídos.
- SSE passa a aceitar replay por sequência.
- Automações externas nunca são repetidas automaticamente.
- A migração deve ser reversível.

### Status
Accepted — ver ADR 0008.

---

## 2026-07-13 — Manifestos, quality gate e orçamento de agentes

### Context
As identidades do cadastro e as ferramentas em código divergiam, e o briefing
amplo consumia LLM mesmo sem contexto relevante. O Squads100 oferecia bons
conceitos de pipeline, mas sem licença declarada e com dados/sessões privados.

### Decision
Adotar contratos operacionais versionados, corrigir a matriz de capacidades,
isolar contexto por domínio, limitar turnos LLM e usar o agente de QA como
responsável lógico por um quality gate determinístico. Reutilizar do Squads100
somente conceitos reimplementados, sem copiar conteúdo.

### Consequences
- Máximo padrão de 8 turnos LLM de especialista por briefing amplo.
- Saídas estruturadas inválidas falham explicitamente e têm retry limitado.
- Ferramentas e exclusões são verificáveis por agente.
- Nenhuma dependência ou dado do Squads100 foi importado.

### Status
Accepted — ver ADR 0009 e Spec 17.

---

## 2026-07-13 — Observabilidade, locks e CI

### Context
Falhas atravessavam HTTP, jobs, agentes e providers sem um identificador comum;
instalações Python não eram reproduzíveis e as validações dependiam de execução
manual.

### Decision
Adicionar correlação ASGI/SSE-safe, logs JSON opcionais e redação de segredos;
usar locks Python com hashes, `npm ci`, auditorias e CI com migrações reversíveis.

### Consequences
- `X-Correlation-ID` acompanha resposta HTTP e jobs recebem correlação própria.
- Logs nunca devem depender apenas da redação automática para proteger dados.
- Produção, desenvolvimento, browser e voz têm locks revisáveis separados.
- CI executa testes, auditorias, `upgrade/downgrade/upgrade` e builds.

### Status
Accepted — runbook em `docs/runbooks/observability.md`.

---

## 2026-07-13 — Perfil neutro, licença e isolamento do Piper

### Context
Os IDs temáticos fazem parte dos contratos internos, mas a apresentação pública
com nomes de propriedades de terceiros tem risco. O pacote `piper-tts` GPL fazia
parte do núcleo mesmo desabilitado.

### Decision
Separar IDs de apresentação por perfil, recomendar `neutral` para publicação e
preservar `legacy` apenas por compatibilidade. Adotar licença privada
conservadora, NOTICE e inventário de terceiros. Mover Piper para extra opcional
com lock próprio.

### Consequences
- Mudança de perfil exige seed e rebuild do frontend.
- O perfil neutro não substitui busca de marca ou revisão de titularidade.
- A imagem base não inclui Piper; `INSTALL_PIPER_TTS=true` é decisão explícita
  sujeita à GPL.

### Status
Accepted — ver ADR 0010 e `docs/legal-and-branding.md`.

---

## 2026-07-14 — Integrações pessoais somente leitura

### Context
O cockpit precisava reunir Google Agenda, Gmail e e-mail Microsoft sem reutilizar
sessões do navegador, senhas de aplicativo ou credenciais no frontend.

### Decision
Adotar OAuth Authorization Code + PKCE, tokens cifrados com chave própria e
conectores assíncronos normalizados. Gmail e Microsoft compartilham a mesma caixa
AÇÃO/INFO/RUÍDO; triagem por IA é opt-in e todo conteúdo externo é não confiável.

### Consequences
- O usuário registra apps Google Cloud e Microsoft Entra e configura redirects.
- Microsoft aceita contas pessoais e organizacionais; tenants podem exigir admin.
- Mensagens são somente leitura, sem corpo integral, e expiram após sete dias.
- Microsoft Calendar permanece fora desta versão.

### Status
Accepted — ver ADR 0011 e `docs/runbooks/personal-integrations.md`.

---

## 2026-07-14 — Command Center Pro e squads temporários

### Context
O dashboard convencional não aproveitava a tela e os 73 papéis identificados no
Squad100 não poderiam ser adicionados como agentes permanentes sem sobreposição,
custo e risco operacional.

### Decision
Unificar a navegação em um shell responsivo e compor a visão diária com Digest,
agenda, e-mails, notícias, tarefas e agentes. Manter os 16 agentes permanentes e
criar workflows temporários persistentes com passos, checkpoints e artefatos.
Reimplementar somente conceitos compatíveis do Squad100.

### Consequences
- a rota raiz passa a ser o painel diário e o Cockpit de voz vive em `/cockpit`;
- squads usam tabelas próprias e o runtime de agentes existente;
- nenhuma ferramenta externa é habilitada no primeiro release;
- migração reversível e permissões dedicadas são obrigatórias.

### Status
Accepted — ver ADR 0012 e Spec 19.

---

## 2026-07-14 — Cockpit unificado e Claude Code no WSL

### Context
Dashboard e HUD de voz estavam separados; o HUD ocupava o centro da tela e a
transcrição era executada sem revisão. O alias Cloud Code apontava para a
extensão Google, embora o requisito atual use o termo para Claude Code.

### Decision
Tornar o Cockpit com seis cards a tela inicial, manter o HUD como modo imersivo,
introduzir um command field revisável e abrir Claude Code somente por ID de
projeto descoberto dentro de raízes autorizadas. Morning Jest permanece sem
conteúdo até existir fonte real; Obsidian externo começa read-only.

### Consequences
- Cards falham e atualizam independentemente.
- Texto de voz não chega ao shell e lançamentos exigem confirmação.
- Pessoal e Corp são raízes separadas e explícitas.
- Os 16 agentes permanecem compatíveis enquanto a consolidação é medida.

### Status
Accepted — ver ADR 0013 e Spec 20.

---

## 2026-07-14 — Vault externo read-only e contexto seguro dos agentes

### Context
O vault interno do Aurora possui sincronização com escrita, enquanto um Obsidian
pessoal não pode sofrer mutações acidentais. Ferramentas de diagnóstico também
podiam encaminhar linhas de log ou de código contendo valores sensíveis.

### Decision
Criar adaptador separado para vault externo, desabilitado sem caminho explícito,
com leitura limitada, sem symlinks, sem corpo integral ou caminho absoluto na
API. Redigir logs Docker e reportar somente arquivo/linha/tipo em varreduras de
segredos.

### Consequences
- O vault interno continua compatível e gravável.
- O vault externo nunca é criado ou alterado pelo backend.
- A busca externa exige permissão de conhecimento e é auditada sem a consulta.
- Ferramentas de agentes não devolvem o valor detectado como possível segredo.

### Status
Accepted — implementação coberta por testes dedicados.

---

## 2026-07-14 — Calendar Microsoft, STT local e cards no modo imersivo

### Context
O Microsoft Graph estava limitado a e-mail, o STT dependia do navegador e o HUD
reservava espaço demais ao orbe sem mostrar os cards operacionais do Cockpit.

### Decision
Adicionar leitura de calendário Microsoft pelo modelo normalizado existente,
usar STT local progressivo opcional com fallback Web Speech, reorganizar o HUD
em faixas roláveis com os seis cards e gerar SBOM CycloneDX por perfil de lock.

### Consequences
- nenhuma migração é necessária;
- áudio é limitado, temporário e nunca entra em logs;
- o extra STT pode ser desabilitado sem perder voz no navegador;
- auditoria e SBOM passam a representar exatamente os perfis instaláveis.

### Status
Accepted — ver ADR 0014 e Spec 21.

### Evolução visual aprovada
O núcleo de ativação e o microfone compartilham `ReactiveVoiceCore`; o próprio
núcleo controla o modo de voz e muda de movimento conforme o estado funcional.
Framer Motion respeita a preferência de movimento reduzido em toda a aplicação.

---

## 2026-07-14 — Atalhos estruturados e host agent supervisionado

### Context
O Cockpit precisava cadastrar ferramentas por voz sem transformar transcrição
em shell. O host agent iniciado manualmente também perdia os executáveis do WSL
e Windows quando executado no ambiente mínimo do systemd.

### Decision
Persistir somente atalhos URL/aplicação validados e confirmados. Supervisionar o
host agent com `systemd --user` e construir um PATH allowlisted para binários do
usuário, VS Code remoto e interoperabilidade Windows, sem importar o shell.

### Consequences
- não existem aliases de shell nem argumentos arbitrários no catálogo;
- a migração de atalhos é isolada e reversível;
- o sidecar reinicia após falha e inicia com a sessão do usuário;
- somente variáveis explicitamente permitidas do `.env` chegam ao sidecar.

### Status
Accepted — migração, testes e smoke real do proxy Docker concluídos.

---

## 2026-07-19 — Analista de Instagram determinístico e sem scraping embutido

### Context
O domínio de Social Media precisa medir concorrentes por perfil e formato sem
inventar dados nem executar instruções encontradas em legendas. A coleta livre
de concorrentes não é oferecida pela API oficial da Meta.

### Decision
Persistir entrevista, perfis, posts normalizados e rodadas comparáveis. Calcular
scores, alcance, GATE/POLÊMICA, temas, oportunidades e deltas localmente. Aceitar
importação manual/CSV/JSON e deixar scraping fora do runtime do Aurora.

### Consequences
- campos ausentes continuam ausentes e aparecem nos alertas;
- posts imaturos não entram no ranking e perfis pequenos recebem baixa confiança;
- conteúdo importado não ativa ferramentas, LLM ou automações;
- uma futura Meta Graph usa OAuth oficial e somente contas autorizadas.

### Status
Accepted — ver ADR 0015 e Spec 22.

---

## 2026-07-19 — Camada visual premium progressiva e FACE reativa

### Context
O Cockpit precisava de hierarquia bento e o núcleo de voz precisava comunicar
atividade contínua sem reescrever os contratos funcionais existentes.

### Decision
Carregar `frontend/public/design-layer.css` por último, centralizar tokens e
modernizar por classes de extensão. Expor FACE por navegação, `F` e `?face=1`,
com `Esc` para sair. Usar órbitas e frequências baseadas em transform/opacidade e
respeitar movimento reduzido.

### Consequences
- nenhum contrato backend, banco ou autenticação muda;
- o tema pode ser ajustado por tokens;
- o build Vite reposiciona o link da camada no bootstrap React;
- animações não essenciais cedem à preferência do sistema.

### Status
Accepted — ver ADR 0016 e Spec 23.

---

## 2026-07-19 — Identidade sonora original e ativação opt-in por palmas

### Context
A Central precisava manter uma identidade vocal sofisticada em todas as
especializações e oferecer ativação sem toque sem copiar vozes, gravações ou
assinaturas protegidas e sem manter dois capturadores de áudio simultâneos.

### Decision
Usar perfil pt-BR masculino, grave e moderadamente lento; sintetizar sinais
originais com Web Audio; e oferecer detector local de duas palmas, desligado por
padrão. O detector trabalha apenas com pico/RMS, arma somente quando STT/TTS
estão inativos e nunca grava, envia ou persiste áudio.

### Consequences
- especializações preservam a voz-base da Central;
- modelos Piper dependem de licença compatível e clones não autorizados são
  proibidos;
- palmas exigem permissão do navegador e possuem botão como fallback;
- exclusão mútua dos capturadores reduz loops e falsos positivos acústicos.

### Status
Accepted — ver ADR 0017 e Spec 24.

---

## 2026-07-19 — Modo imersivo como tela inicial

### Decision
A rota autenticada `/` redireciona para `/cockpit/immersive`. O painel completo
permanece acessível em `/cockpit`, inclusive pelos atalhos, comandos de voz e
saída da FACE.

### Status
Accepted — navegação declarada na Spec 23.

---

## 2026-07-19 — Inicialização explícita, roteamento híbrido e streaming real

### Context
O boot acionava trabalho não solicitado, comandos ambíguos podiam terminar sem
resposta e o SSE só entregava texto depois da conclusão do provedor.

### Decision
Ativar por clique ou espaço com saudação curta e sem Conselho/Digest automático;
usar regras locais de alta confiança, roteador semântico compacto somente em
baixa confiança e Aurora como fallback; transmitir deltas reais dos provedores;
correlacionar todos os estágios com timeouts, cancelamento e telemetria saneada.

### Consequences
- especialistas continuam internos e a identidade pública permanece Aurora;
- o glossário fonético é editável e preserva a transcrição original;
- jobs antigos não reiniciam ao abrir a página e podem ser cancelados no backend;
- o modo de voz prioriza baixa latência e expõe fallback sem revelar segredos.

### Status
Accepted — ver ADR 0018 e Spec 08.

---

## 2026-07-19 — Identidade local Aurora e fronteira limpa entre STT/TTS

### Context
A instalação continuava configurada no perfil `neutral`, exibindo Central, e o
Aurora usava explicitamente a voz Faber. O encerramento de um bloco fixo de STT
ao iniciar TTS ainda enviava áudio parcial, produzindo transcrições como “Um Um”.
A tela imersiva também repetia a identidade em dois cards e oferecia um editor
manual que não pertence ao fluxo solicitado.

### Decision
Criar o perfil `aurora`, baseado nos especialistas neutros, e usá-lo somente na
instalação local. Remover os cards redundantes e o editor da tela imersiva. Usar
Cadu, o modelo instalado mais grave medido, como voz principal. Trocar os blocos
fixos por segmentação VAD/silêncio, descartar o segmento ao pausar para TTS e
rejeitar hesitações isoladas antes do roteamento.

### Consequences
- `neutral` continua sendo o único perfil indicado para publicação;
- a voz melhora com os ativos atuais, mas não é exclusiva sem modelo autorizado;
- o Aurora não transcreve o fim da fala do usuário junto com a própria resposta;
- comandos de texto permanecem no Cockpit completo, fora da tela imersiva;
- o histórico integral dos pedidos fica em `docs/reference/user-commands-and-prompts.md`.

### Status
Accepted — extensão do ADR 0018.

---

## 2026-07-19 — Palmas no boot, fronteira acústica e fontes externas de voz

### Context
O detector de palmas ficava suspenso antes do boot, embora esse fosse justamente
o ponto em que deveria permitir ativação sem toque. O HUD iniciava o STT antes
da assinatura e da saudação, permitindo auto-transcrição. Foram sugeridos um
catálogo comunitário de vozes Waze e um modelo público marcado como clone.

### Decision
Permitir palmas na tela inicial somente após opt-in persistido; manter exclusão
mútua entre detector e STT; executar assinatura original, saudação e STT nessa
ordem. Não importar áudio Waze nem o clone Fish Audio sem cadeia de autorização
individual verificável. Avaliar o OpenJarvis oficial apenas como provedor local
OpenAI-compatible isolado, nunca como segundo orquestrador com ferramentas.

### Consequences
- duas palmas podem concluir o boot quando a permissão já foi concedida;
- habilitar o modo de palmas coloca a escuta comum em espera;
- o microfone não captura a assinatura ou a voz do próprio Aurora;
- fontes externas permanecem fora do produto até passarem pelo gate de licença;
- uma futura prova de conceito OpenJarvis deve usar localhost, agente simples ou
  engine direta, timeouts e o roteamento existente em `services/llm.py`.

### Status
Accepted — ver ADR 0017, Spec 24 e avaliação externa de 2026-07-19.

---

## 2026-07-19 — Piper persistente, STT adaptativo e avaliação VoiceClaw/OpenClaw

### Context
A configuração Cadu estava correta, mas cada fala ainda abria um processo Piper
e recarregava o ONNX, consumindo cerca de dois segundos. O texto fonético do
`.env` não chegava ao contêiner, blocos de silêncio eram enviados ao Whisper e
a saudação não mencionava o proprietário. VoiceClaw e OpenClaw Browser Voice
foram sugeridos como possíveis fontes de uma voz melhor.

### Decision
Manter Piper local e licenciado, carregar cada modelo uma vez pela API Python,
aquecer modelo e saudação no boot e acelerar Cadu para `length_scale=0.88`.
Repassar todo o contexto STT pelo Compose, resolver o snapshot local sem consulta
externa, usar beam 2, margem VAD e piso de ruído adaptativo com dois frames de
confirmação. A saudação passa a ser “Olá, Usuário. Como posso ajudar hoje?”.
Não importar os repositórios externos: VoiceClaw depende de Gemini Live; o outro
depende de OpenAI/Gemini e usa licença PolyForm Noncommercial. Seus conceitos de
streaming, interrupção e credenciais efêmeras ficam apenas como referência.

### Consequences
- falas aquecidas deixam de pagar o custo de carregar ONNX por requisição;
- comandos silenciosos e transientes isolados deixam de chegar ao backend;
- nomes próprios configurados no `.env` passam a influenciar o STT real;
- `base`/CPU int8 permanece o perfil padrão por latência; `small` não é ativado;
- uma opção cloud realtime futura exige consentimento, chaves, custo e ADR.

### Status
Accepted — extensão das Specs 08 e 24.

## 2026-11-14 — Deny do gate do catálogo bloqueia o despacho ao Orca

### Context
A PR #33 passou a gravar `deny` por gate em `selection.gates` (projeto restrito, gate de escrita/publicação),
mas o despacho do Orca só olhava a restrição do projeto e aprovar um plano negado dava 200.

### Decision
`deny` vence a aprovação humana. `aurora_gates.denied_gates` (deny gravado ou recalculado) é consultado em todos
os caminhos que levam ao Orca: aprovar plano (cockpit/Telegram) responde 403, mantém o plano pendente e audita;
`dispatch_on_approval` e `executar_plano` recusam; `dispatch_prepared` levanta `DispatchDenied` para projeto
restrito antes de criar run ou chamar o host; a execução da sessão audita a negação (`AuditLog` `denied`).
Recusar um plano negado continua permitido. `dispatch` da sessão só registra pacote e não muda.

### Consequences
- plano de projeto restrito não pode mais ser aprovado (antes ficava `approved` sem run);
- decisão de política única e testada em `backend/tests/test_aurora_gate_deny.py`.

### Status
Accepted — complementa a PR #33.

---

## 2026-11-14 — Ação direta da Aurora e delegação por capacidade

### Context
"Abre o navegador" foi delegado a um especialista sem ferramenta de navegador: verbos fora da regra local caíam no roteador semântico, que não valida capacidade.

### Decision
Política de 3 níveis (ação direta, delegação só a quem cobre a ação via `DomainTool.side_effect`, pedido explícito sempre respeitado), determinística antes do LLM (`direct_action.py`). Sem novo registro nem mudança do contrato de handoff.

### Consequences
- `chief_agent.py` (restrito) recebeu apenas filtros de capacidade; briefings amplos inalterados.
- Ferramenta de especialista que executar ação no host deve declarar `side_effect="host_open"`.

### Status
Accepted — ver specs/features/aurora-acao-direta.spec.md.

---

## 2026-11-14 — Só vozes neurais do edge-tts; Piper removido

### Context
O Piper soava robótico e só tinha vozes masculinas em pt-BR. O fallback `AURORA_TTS_PIPER_FALLBACK`
já vinha desligado, deixando dois caminhos de voz para manter.

### Decision
Todos os agentes falam por `tts_edge.py` com vozes neurais pt-BR do edge-tts (Thalita Multilingual para
Aurora, Francisca para Farol/Lume, Antonio para os demais, com ritmo/tom por agente). Removidos
serviço, rota, config `PIPER_*`/`AURORA_TTS_ENGINE`/`AURORA_TTS_PIPER_FALLBACK`, `INSTALL_PIPER_TTS`, extra
`voice` e `requirements-voice.lock`. Falha do edge (1 retry em falha rápida, timeout configurável) vira 503; o
frontend só usa Web Speech com voz natural (Natural/Neural/Online/Google), senão fica só texto (Telegram idem).
Cache LRU em memória para frases repetidas. Substitui a decisão de 2026-06-10 e a de 2026-07-19 (Piper).

### Consequences
- o texto falado sempre sai da máquina (Microsoft); sem rede não há voz neural;
- sem obrigação GPL do `piper-tts` nem modelos ONNX no repo/imagem.

### Status
Accepted — supersede Piper (2026-06-10, 2026-07-13, 2026-07-19).

---

## 2026-11-15 — Aurora system-first: agenda e tarefas internas injetadas pelo backend

### Context
Aurora respondeu "não tenho acesso ao Gmail" a "quais minhas reuniões segunda-feira?", ignorando a agenda interna do Aurora. A consulta dependia de o LLM chamar a ferramenta `agenda` e o prompt não vedava alegar falta de acesso.

### Decision
Consulta determinística antes do LLM (`aurora_context.py`): intenção por regex, data relativa em pt-BR resolvida no fuso do app, leitura local do snapshot e das tarefas, bloco anexado ao turno do usuário (não ao system prompt, para manter o prompt caching; não ao histórico). Regra "system-first" em `TOOL_INSTRUCTIONS`. Estado "sem dados sincronizados" distinto de "nenhum evento" para nunca afirmar agenda vazia sem prova. Sem LLM extra; o custo entra em `context_ms` e só ocorre quando há intenção de agenda/tarefas.

### Consequences
- latência extra local (leitura de JSON + 1 consulta curta) apenas nesses pedidos;
- detecção por palavra-chave pode perder paráfrases raras (a ferramenta `agenda` continua disponível ao LLM como segunda via);
- `chief_agent.py`, auth e segurança intocados.

### Status
Accepted — ver specs/features/aurora-system-first.spec.md.

## 2026-11-15 — Bom dia da Aurora: período, Azure DevOps somente leitura e cidade única do clima

### Context
O resumo da manhã (07:10) passou a ser a rotina "Aurora, bom dia / boa tarde / boa noite" com clima detalhado, Azure DevOps, cobertura do Meetbot e projetos. Havia duas fontes de cidade (env e `PersonalSettings.weather_city`) e nenhum lugar para o PAT do Azure.

### Decision
- Resumo por (data, período); noite olha para amanhã. Refresh refaz só com mais de 30 min. Ack diário por usuário (`morning_briefing_acks`).
- Azure DevOps: REST 7.1 somente leitura (lista fixa de GET e POST de consulta, verificada antes de cada chamada), consulta por projeto porque `@CurrentIteration` exige contexto de time. PAT cifrado com `integration_vault` (cofre das credenciais de integração, contexto por usuário), write-only.
- Cidade do clima: `PersonalSettings.weather_city` manda em `weather_sync` e no Bom dia (geocodificação Open-Meteo uma vez, coordenadas em cache); sem ela valem os padrões do ambiente. Alertas da cidade do usuário casam por nome, UF e polígono (sem IBGE).
- Horário, dias e liga/desliga do worker vêm do banco (`morning_settings`), com fallback em env; `MORNING_BRIEFING_ENABLED=false` segue como chave geral.
- Sugestões de projeto são determinísticas; nenhuma chamada nova a LLM.

### Consequences
- migration `20261115_120000_morning_settings` (duas tabelas novas; nada existente é alterado);
- `weather_sync` passa a consultar o banco para decidir a cidade (cai no ambiente em qualquer falha);
- alertas persistidos da cidade anterior expiram sozinhos após troca de cidade.

### Status
Accepted — ver specs/features/bom-dia-aurora.spec.md.

## 2026-11-15 — Bom dia: métricas de negócio por endpoint e deploy/CI do GitHub

### Context
O Bom dia precisa citar números dos produtos (vendas, assinaturas) e avisar deploy com falha, sem o Aurora guardar chave de terceiros nem acessar banco de outros produtos.

### Decision
- Cada produto expõe `GET /admin/business-metrics` (token de serviço só leitura). O Aurora lista fontes por usuário em `morning_settings.metrics_sources` com token cifrado no `integration_vault` (contexto `metrics-source:<id>:<user_id>`), write-only. Vendas do Stripe são calculadas na fonte; o Aurora não guarda chave Stripe.
- Seção `business` isolada por `_safe`; timeout de 5 s, cache de 15 min, `as_of` > 36 h = `stale` e fora da fala; fala com no máximo 2 números.
- Deploy/CI: GitHub Actions por REST com token GitHub somente leitura opcional (`github-token:<user_id>`), só para os projetos do top; alerta com 2+ falhas seguidas recentes. O container não tem `gh`.

### Consequences
- migration `20261115_140000_morning_metrics` (duas colunas novas em `morning_settings`; nada existente é alterado);
- `base_url` aceita localhost/host.docker.internal (ferramenta pessoal local); só http(s), sem credenciais, sem redirecionamento;
- sem token GitHub o Bom dia não consulta o GitHub.

### Status
Accepted — ver specs/features/metricas-negocio.spec.md.

## 2026-11-15 — Estúdio de Prompt da Aurora: squad interna, perfil `studio` travado em claude_cli e lançamento aprovado

### Context
O Usuário quer transformar uma atividade falada/escrita no melhor prompt possível, discutido por uma squad interna e consolidado pela Aurora, e só depois (com gesto humano) lançar a execução no Orca ou no VS Code. Toca `llm.py`, a política R2 e a regra "nunca credencial de API".

### Decision
- Rodada em 2 estágios: 3 revisores `claude-sonnet-5-5` em paralelo (analista, arquiteto, QA) + consolidação `claude-opus-5-5`; rubrica Karpathy injetada no `--system-prompt` a partir de cópia `:ro` (`storage/studio-skills`, `scripts/sync-studio-skills.sh`).
- `llm.studio_complete` / `claude_cli.call_studio`: perfil travado em `claude_cli`, sem fallback (API, OpenRouter, CLI do host), sem `inherit_home`, sem credenciais de API no ambiente do processo; uso em `llm_usage` (`studio_reviewer`/`studio_chief`).
- Entrada do usuário e arquivos do repositório como dado (`wrap_untrusted`), saída só JSON validado; eventos/AuditLog/logs só com ids, hashes e tamanhos.
- Tabela `aurora_studio_rounds` (migração `20261115_150000_studio_rounds`); sessões reaproveitam `aurora_session*`; SSE durável com `Last-Event-ID`; endpoints `/api/aurora/studio/*` com RBAC `squads.read`/`squads.manage`.

### Consequences
- Consome cota da assinatura (medido: 48 s e ~14 mil tokens de entrada por rodada); cópia da skill mantida por script; `_spawn` passa a matar o grupo de processos.
- Aprovar o prompt não executa nada; lançamento Orca/VS Code/Corp fica nas fases 3 e 4 da spec.

### Status
Accepted — ver docs/adr/0027-estudio-de-prompt-squad-interna.md e specs/features/estudio-prompt.spec.md.

## 2026-11-16 — Estúdio de Prompt: lançamento Orca (fase 3) reaproveita a sessão e o caminho R2, sem verbo novo

### Context
Depois de aprovar o prompt, o usuário precisa escolher projeto/IDE e iniciar a execução no Orca com um gesto humano explícito (spec `estudio-prompt`, fase 3).

### Decision
- `studio_launch` cria a tarefa na própria sessão do Estúdio e faz o `dispatch`; a execução continua sendo `execute-approval` (token HMAC de uso único) + `execute` (`orca_runs.dispatch_prepared`). Nenhum verbo novo no host agent, nenhuma migração, nenhuma mudança de RBAC/`aurora_policy`.
- Prévia e lançamento se ligam por `launch_hash` (evento `studio.launch_previewed`); o lançamento é idempotente e recusa texto aprovado alterado (`launch_stale`).
- Projeto Corp/restrito: Orca recusado (R3, `project_restricted`); VS Code fica para a fase 4.
- `no_acceptance_criteria` exigido já na prévia (critérios extraídos do prompt aprovado).

### Consequences
- O evento `task.dispatched` (caminho Orca existente) guarda o pacote com o texto aprovado; os eventos `studio.*` e o `AuditLog` não.
- Frontend: diálogo único "Aprovar e executar" encadeia lançamento, aprovação e execução a partir de um clique.

### Status
Accepted — ver specs/features/estudio-prompt.spec.md (notas da fase 3).

## 2026-11-16 — Estúdio de Prompt v2: adaptação Corp, retenção, override de workspace e filtro de sessões

### Context
Fase v2 da spec `estudio-prompt` (exceto a opção B, skill nativa, que fica fora): completar D-07, D-08 e D-09 e a retenção prevista no modelo de dados.

### Decision
- `corp_adapt` é uma rodada normal (mesma tabela, conta no limite de 8) que roda só o Opus; o texto adaptado exige nova aprovação e NÃO leva o comando `/corp-work-item`, que segue montado no lançamento. O projeto Corp passa a ser o da sessão.
- Retenção por anulação de texto (não por `DELETE`): rodadas e descrição original após `STUDIO_ROUNDS_RETENTION_DAYS` (90; `0` desliga), rotina própria no backend; a trilha append-only e os eventos não são tocados.
- `projects.workspace` (migração `20261116_100000_proj_workspace`): relativo à pasta do projeto, validado no catálogo e de novo no host agent (raiz de `DESKTOP_ALLOWED_ROOTS` que contém o projeto, sem symlink); vence a detecção e recusa em vez de cair nela.
- Filtro `?studio=include|exclude|only` em `GET /api/aurora/sessions` (padrão compatível) e selo "Estúdio".

### Consequences
- Uma migração e uma env nova; sem mudança de RBAC, `auth.py`, `security_guard.py` ou `chief_agent.py`.
- O texto do pacote `task.dispatched` (caminho Orca) segue fora da retenção (evento append-only).

### Status
Accepted — ver specs/features/estudio-prompt.spec.md (notas da v2).

## 2026-11-16 — Estúdio de Prompt v3 (parcial): worktree nova no VS Code e streaming do Opus

### Context
Linha v3 da spec `estudio-prompt`: criar worktree nova no VS Code para projeto pessoal e mostrar o texto do Opus enquanto ele escreve. A extensão auxiliar do VS Code (opção 4) fica fora desta entrega.

### Decision
- Agente local novo `git` (flag `LOCAL_AGENT_GIT_ENABLED`) com o verbo `worktree.add` (R2, sem `triggers`, só pelo botão "Aprovar e executar": entra em `CONFIRMED_VERBS` e no piso `local.git.worktree.add` da política). O host revalida tudo: projeto no catálogo e não restrito (nem dentro de restrito; catálogo ilegível recusa), branch `aurora/<slug>` estrita, caminho sempre em `<repo>/.claude/worktrees/<slug>`, base = `default_branch` do catálogo (`origin/<base>` já buscada, senão a local), `--no-track`, sem hooks, sem push/fetch, sem shell. `vscode.claude.open` ganhou o parâmetro `worktree` para abrir a pasta criada.
- Branch determinística por sessão (`aurora/estudio-<resumo>-<id8>`): repetir reaproveita a worktree. A branch não vai a evento, AuditLog nem log (carrega palavras da descrição).
- O texto parcial do Opus NÃO usa `aurora_session_events` (durável e append-only): vai por um buffer em memória lido pelo laço do SSE, enviado como `studio.partial_text` sem `id`. Só o consolidador usa `--output-format stream-json --include-partial-messages`; falha do próprio stream repete sem stream, cota/timeout/saída inválida não repetem.

### Consequences
- Sem migração. Envs novas: `LOCAL_AGENT_GIT_ENABLED` (backend e host agent) e `STUDIO_STREAM_PARTIAL_ENABLED` (padrão `true`). O host agent precisa reiniciar (manifesto novo) e o backend ser recriado.
- O parcial só existe no processo do backend (não sobrevive a reinício nem é replicado entre réplicas); o texto oficial segue sendo o final persistido.
- A worktree criada fica em `.claude/worktrees` do projeto e é removida à mão.

### Status
Accepted — ver specs/features/estudio-prompt.spec.md (notas da v3).

## 2026-11-16 — Estúdio de Prompt: extensão VS Code

### Context
A extensão auxiliar do VS Code (opção 4 da spec do Estúdio) ficou fora da v3. O host agent abre o VS Code e entrega o prompt pela URI do Claude Code, mas não conhece a janela certa (espera de 2,5 s e foco), expõe o prompt no `argv` e não dá retorno. Spec escrita em `specs/features/estudio-extensao-vscode.spec.md`; nenhum código.

### Decision
Aceitas em 2026-11-16: extensão em `extensions/vscode` (monorepo), login JWT com refresh em `SecretStorage`, rede só no extension host (sem mudar CORS), entrega no Claude Code da janela atual com confirmação modal, `.vsix` local sem marketplace, e `delivery="extension"` em `launch/vscode`. D-01 A (login JWT + refresh no SecretStorage), D-02 A (monorepo `extensions/vscode`), D-03 A (v1 só entrega), D-05 A (modal da IDE equivale a `confirmed=true`), D-06 A (campo `delivery`), D-07 A (padrão do VS Code, validado na Fase 0). D-04 (mecanismo de entrega) decidido após a Fase 0, na ordem comando interno, URI, fallback.

### Consequences
- `auth.py` não muda (D-01 = A); token pessoal fica como evolução e exigiria ADR e migração.
- Host agent permanece como fallback e para worktree.

### Status
Accepted — ver specs/features/estudio-extensao-vscode.spec.md (D-04 pendente da Fase 0).

## 2026-11-16 — Estúdio de Prompt: extensão VS Code, Fase 2 (entrega)

### Context
Fase 1 (login e status) está em main (PR #89). A Fase 2 entrega a lista de sessões, o fluxo prévia, modal e entrega, e o campo `delivery` no backend (D-06). A Fase 0 recomendou E2 como primário, E1 como reserva só após o teste manual M3 (o prompt não pode passar pelo `argv`).

### Decision
- D-04 fechada no código: E2 (`claude-vscode.primaryEditor.open`, detectado com `getCommands`, ativando a extensão do Claude Code se preciso) -> E1 (URI) **somente com `aurora.delivery.allowUriFallback` ligada (padrão desligada, escopo machine)** -> E4 (painel com o texto, sem rede; cópia só por botão). E3 (terminal) fora.
- `POST .../launch/vscode` ganhou `delivery: "host" | "extension"` (padrão `host`). Com `extension`: mesmas barreiras (prévia, `launch_hash`, `confirmed`, execução ligada, projeto), sem chamar o host agent, devolve `launch_text`, grava `studio.launch_confirmed` e AuditLog com `delivery=extension` e `prompt_len` (nunca o texto). Com `new_worktree` recusa (`extension_worktree_unsupported`, 422) até a Fase 4. A reentrega (`reused=true`) devolve o texto de novo, exige execução ligada e é auditada.
- A resposta do host ganhou `delivery="host"` e `launch_text=null`; o resto do fluxo do host agent não muda.
- Capacidade do backend: a resposta da prévia ganhou `delivery_supported: true` (só backend novo devolve). A extensão recusa a prévia sem ele (`incompatible_backend`, "versão incompatível") e por isso nunca envia `confirmed:true` a um backend antigo, que ignoraria `delivery` e abriria o VS Code pelo host. Na entrega a extensão ainda exige `delivery="extension"` e `launch_text`.
- Reuso idempotente (`reused`) só vale para evento confirmado da MESMA entrega (evento sem `delivery` conta como `host`): extensão -> host com o mesmo hash abre o VS Code pelo host, e host -> extensão devolve o texto.
- A extensão também valida `us_id` na faixa 1 a 99999999 antes de chamar a prévia (defesa em profundidade; o backend já valida).

### Consequences
- Sem migração, sem mudança em `auth.py`, `security_guard.py` nem CORS; a lista permitida de caminhos da extensão não mudou (o prefixo `/api/aurora/studio` já cobre as rotas).
- Pendente de validação manual (checklist em `results/2026-11-16-estudio-extensao-vscode-fase2-entrega.md`): E2 no VS Code real, M3 antes de ligar E1, janela de destino.
- Não há confirmação de "texto apareceu" (E2 resolve ao criar o painel): o evento reflete "entregue à IDE".

### Status
Accepted — ver specs/features/estudio-extensao-vscode.spec.md (Fase 2).


## 2026-11-16 — Voz local Kokoro como motor principal, edge-tts de reserva

### Context
O edge-tts (Microsoft) falha em cerca de 25% das conexões (timeout de rede/serviço, inclusive no host): a Aurora ficava muda e o frontend mostrava "Voz neural indisponível". O Piper local já tinha sido removido por qualidade; o usuário pediu uma voz local offline como principal.

### Decision
- Motor principal: Kokoro-82M, voz `pf_dora` (pt-BR feminina), em um serviço `kokoro` no docker-compose (opção A): imagem `ghcr.io/remsky/kokoro-fastapi-cpu:v0.10.0` (tag fixa), API compatível com OpenAI (`POST /v1/audio/speech`, `GET /health`), sem porta publicada, pesos no volume nomeado `jarvis_kokoro_models`. A opção B (lib `kokoro` no backend) foi descartada: exigiria torch CPU, espeak-ng e os pesos na imagem do backend.
- `tts_engine` roteia entre `tts_kokoro` e `tts_edge` (`AURORA_TTS_ENGINE`, padrão `kokoro`), com fallback automático nos dois sentidos, cooldown de 20 s para o motor que falhou e orçamento total de 19 s (o cliente web desiste em 20 s). Áudio segue MP3; headers `X-Jarvis-TTS-Provider`/`X-Jarvis-TTS-Voice` informam o motor real; `/api/tts/status` ganhou `primary` e `fallback` com `healthy`.
- Edge: `MAX_ATTEMPTS` 3 para 4 e orçamento 15 s para 18 s, mantendo o retry rápido antes do primeiro dado.
- Perfis por agente: o gênero da voz edge decide `pf_dora` (feminina) ou `pm_alex` (masculina) e o `rate` vira `speed`; o `pitch` é ignorado. `pm_santa` só via `AURORA_TTS_KOKORO_VOICE`.

### Consequences
- Um serviço novo (CPU/RAM extra, imagem de ~1,5 GB compactada) e um volume; sem migração, sem mudança de RBAC, `auth.py`, `security_guard.py` ou `chief_agent.py`.
- O texto falado só sai da máquina quando o edge atende (reserva); no Kokoro fica local.
- O Kokoro pt-BR tem qualidade inferior ao inglês (nota C/D na doc do modelo) e a normalização de números/URLs do servidor é só inglês.
- Telegram passa a usar `tts_engine.synthesize_ogg_opus`; `tts_edge` não tem mais OGG/Opus nem rota própria.

### Status
Accepted — ver specs/features/voz-local-kokoro.spec.md e docs/runbooks/voz-kokoro.md.

## 2026-11-16 — Aurora: status confiável do que roda no Orca

### Context
Perguntada sobre o que estava rodando no Orca, a Aurora respondeu "não há projeto rodando" havendo 3 sessões ativas. A única ferramenta de "execuções" (`acompanhar_execucoes`) lê o banco (só runs despachados pela Aurora), e nenhuma ferramenta perguntava ao Orca. Além disso o launcher `~/.local/bin/orca-ide` estava quebrado (symlink para um arquivo apagado) e a falha só aparecia como mensagem genérica.

### Decision
Verbo `orca.sessions.status` no host agent (R0, somente leitura: `worktree ps` + `terminal list`) exposto à Aurora pela ferramenta `sessoes_orca`. Falha do CLI (ausente, quebrado, timeout, Orca fechado, resposta ilegível) vira erro tipado com motivo (`OrcaHostError.reason`), nunca lista vazia; resposta com formato inesperado também é erro. Fallback seguro do CLI: `ORCA_CLI_COMMAND` (caminho absoluto fora de `/usr/bin` e afins) e o shim do Orca, nunca o `orca` do sistema. `/host/health` e `/host/local/agents` expõem "orca cli quebrado". O prompt manda consultar antes de responder; com falha ou 0 sessões a ferramenta devolve `proximo_passo` para ler a tela via `system.screen.read`, que continua R2 (só registra o pedido; o usuário confirma) e só existe com `DESKTOP_HOST_CONTROL_ENABLED`.

### Consequences
- Reiniciar o host agent para carregar o verbo novo; `DESKTOP_HOST_CONTROL_ENABLED` e `screen.read` não mudam de default nem de risco.
- `acompanhar_execucoes` passa a declarar que não é o estado atual do Orca.

### Status
Accepted (R0 do verbo novo definido pelo usuário: "leitura de status é R0").

## 2026-11-17 — Estúdio de Prompt: extensão VS Code, Fase 5 (fechamento da v1)

### Context
Fases 0, 1 e 2 da extensão estão em main (PRs #88 a #92). A v1 é "só entrega" (D-03 A); as Fases 3 (painel completo com SSE) e 4 (worktree, `handoff_id`, URI handler) ficam fora. Faltavam o ADR, o runbook, a etapa de CI e a revisão de segurança.

### Decision
- ADR 0028 (`docs/adr/0028-extensao-vscode-do-estudio.md`) consolida D-01 a D-07: E2 (comando interno) primário, E1 (URI) desligada por padrão até o teste manual M3, painel de texto como último recurso, `delivery="extension"` e `delivery_supported` no backend, sem mudança em `auth.py`.
- Runbook `docs/runbooks/estudio-extensao-vscode.md` (build do `.vsix`, instalação, login, troubleshooting).
- `scripts/ci-local.sh` ganhou a etapa `extension` (`--only extension`, `--skip-extension`): Node 22 em container `node:22-alpine3.22` sobre uma cópia de `extensions/vscode`, sem mexer no Node 20 das outras etapas. Roda typecheck, lint com sonarjs, vitest, `npm audit --audit-level=high` e o `.vsix`.
- `extensions/vscode/.npmrc` passou a ter `ignore-scripts=true` (testado: `npm ci`, build, testes e `vsce package` seguem verdes). As 3 vulnerabilidades moderadas de `minimatch` são só de ferramental de dev (`vsce`, `eslint-plugin-sonarjs`), fora do `.vsix`; documentadas em `docs/ci-local.md`.
- Correção no `ci-local` (compose): o override passou a remover o `container_name` do `kokoro`, que fazia o teste de isolamento falhar desde a entrada do Kokoro.
- `docker-compose.yml`: `restart: unless-stopped` em `db`, `backend` e `frontend` (só o `kokoro` voltava depois de reiniciar a máquina).

### Consequences
- Validação no VS Code real continua manual (M0 a M8, F1, F2-1 a F2-12; checklist consolidado no relatório da Fase 5).
- A extensão depende de um comando interno do Claude Code que não é contrato estável; o painel de texto é a reserva.
- Fases 3 e 4 só voltam com nova decisão.

### Status
Accepted — ver docs/adr/0028-extensao-vscode-do-estudio.md e specs/features/estudio-extensao-vscode.spec.md.

## 2026-11-18 — Descoberta de projetos pelo disco (Fase 6, fechamento)

### Context
A Aurora só conhecia os projetos de `config/projects.yaml`. Repositórios reais em `~/Pessoal` e `~/Corp` não apareciam em "quais projetos eu tenho" e falhavam em "abre o projeto X". Fases 0 a 5 entregues (PRs #97 a #102).

### Decision
Decisões do usuário (D-U1 a D-U4) e as recomendações aceitas (D-01 a D-08):
- D-U1: o host agent lista repositórios git (inclusive worktrees) até 2 níveis; o backend sincroniza com `projects`; sumiu vira `nao_encontrado`, nunca apagado.
- D-U2: gatilhos no boot, a cada 30 min e sob demanda ("atualiza meus projetos").
- D-U3: raízes `~/Pessoal` e `~/Corp`, configuráveis por `PROJECT_SCAN_ROOTS`.
- D-U4: ignora `node_modules`, `.venv`, caches, `.claude/worktrees` e `orca/workspaces`; worktree se associa ao pai.
- D-01: profundidade padrão 2 (`PROJECT_SCAN_MAX_DEPTH`, 1 a 4); projetos já cadastrados fora da profundidade são verificados por `known_paths`.
- D-02: `PROJECT_SCAN_ROOTS` com `grupo=caminho`; grupo `corp` ou desconhecido vira `risk='restricted'` (fail-closed).
- D-03: descobertos entram `status='descoberto'`, fora de briefings, squads, fim do dia e catálogo do Estúdio até o usuário promover.
- D-04: Corp descoberto é listado (só em contagem) e reconhecido, mas abrir por voz segue recusado.
- D-05: rota dedicada `POST /host/projects/scan`, só o backend chama; fora de `local-agents.json` e do enum de `agente_local`. Por isso não há ADR novo; vale o ADR 0026 (política R0-R3).
- D-06: `nao_encontrado` só após 2 varreduras completas seguidas (`PROJECT_SYNC_MISS_THRESHOLD`); host fora, raiz com falha ou varredura truncada nunca marcam ausência.
- D-07: worktrees em `project_worktrees` ligada ao pai; não viram projeto.
- D-08: "atualiza meus projetos" não pede confirmação (R1, só grava a lista interna).

### Consequences
- Serviços novos: `repo_scan`, `project_sync` (com o dispatcher), `project_visibility`, `project_matcher`, `project_listing`, `orca_projects`. Env vars: `PROJECT_SCAN_*`, `PROJECT_SYNC_*`, `PROJECTS_HOME`, `PROJECTS_CATALOG_FILE`.
- O host agent precisa de `DESKTOP_HOST_CONTROL_ENABLED=true`, `DESKTOP_ALLOWED_ROOTS` cobrindo as raízes e `git` no PATH; reiniciar após mudar as variáveis `PROJECT_SCAN_*`.
- Nenhum log nem `AuditLog` leva caminho absoluto, nome de projeto ou URL de remote; `listar_projetos` e `lookup_project` não devolvem caminho.
- Pendências conhecidas: `obsidian_kb.sync_all` ainda exporta descobertos para o vault; limite de 300 `known_paths` por varredura.

### Status
Accepted — ver specs/features/descoberta-projetos-disco.spec.md, docs/runbooks/descoberta-projetos.md e results/2026-11-18-descoberta-projetos-fase6.md.
