# Plano de estabilização e evolução do Aurora

Data de aprovação: 2026-07-13

## Objetivo

Estabilizar o Aurora antes de ampliar suas integrações de IA, corrigindo os
fluxos de autenticação, automação nativa Windows/WSL, VS Code, voz e tratamento
de falhas. A evolução deve preservar os padrões atuais de FastAPI assíncrono,
SQLAlchemy, Pydantic v2, React e execução local via Docker Compose.

## Diagnóstico de referência

- O frontend de voz ainda usa o fluxo legado `vscode://` e não o endpoint
  nativo já existente.
- O host agent é iniciado manualmente, não possui supervisão e importa todo o
  `.env`, expondo ao processo mais segredos do que precisa.
- `desktop.launch_agent` declara confirmação obrigatória, mas a política de
  execução não a aplica.
- Access e refresh tokens são guardados no `localStorage`; o refresh não é
  acionado automaticamente, contrariando a decisão de usar cookie HTTP-only.
- O reconhecimento de voz ignora erros, pode reiniciar em loop e impede a
  repetição futura do mesmo comando.
- O Piper não recolhe corretamente o subprocesso após timeout e não limita
  concorrência.
- A integração LLM atual concentra provider, retry, cache e parsing em um
  único módulo, sem fallback entre provedores, circuit breaker ou erros
  classificados.
- Briefings longos dependem de `BackgroundTasks` e eventos em memória, sendo
  perdidos quando o backend reinicia.
- A auditoria inicial encontrou sete vulnerabilidades npm, ausência de lock
  Python e ausência de CI.
- Os 16 agentes possuem sobreposições; o seed aproveita apenas a seção de
  responsabilidades dos prompts e briefings amplos podem gerar chamadas
  desnecessárias.
- Squads100 contém conceitos de workflow úteis, mas não deve ser importado sem
  auditoria de proveniência, licença, ferramentas e permissões externas.

## Arquitetura alvo

1. **Autenticação segura**: access token apenas em memória, refresh token
   rotativo em cookie HTTP-only/SameSite, validação de Origin e falha segura
   quando o segredo JWT não estiver configurado.
2. **Host gateway confiável**: ações tipadas, confirmação central, IDs de ação,
   timeouts, evidência, health/readiness e serviço supervisionado no WSL.
3. **AI Router**: adaptadores para OpenAI, OpenRouter, NVIDIA, Anthropic e
   endpoints OpenAI-compatible; rotas ordenadas, fallback, retry seletivo,
   circuit breaker, uso real de tokens e controle de custos.
4. **Credenciais**: segredos cifrados no banco com chave-mestra externa; a API
   retorna somente estado e dica mascarada.
5. **Voz modular**: Web Speech/Piper estabilizados e interfaces para futuros
   provedores STT/TTS locais ou em nuvem.
6. **Briefing recuperável**: jobs e eventos persistidos no PostgreSQL, lease,
   retomada e resultados parciais.
7. **Agentes por capacidade**: os 16 agentes permanecem visíveis, porém somente
   especialistas relevantes consomem LLM; agentes sem contexto respondem de
   forma determinística.

## Etapas de implementação

### Etapa 1 — Estabilidade e segurança críticas

- Corrigir cookie de refresh, renovação automática e defaults JWT.
- Remover segredos desnecessários do ambiente do host agent.
- Corrigir confirmação de ferramentas e validações de entrada.
- Integrar voz/HUD ao endpoint nativo para VS Code e WSL.
- Supervisionar o host agent e adicionar diagnóstico de dependências.
- Corrigir loops de reconhecimento e limpeza do Piper.
- Atualizar dependências frontend vulneráveis de forma controlada.

### Etapa 2 — Múltiplos provedores de IA

- Criar contratos normalizados de provider e resultado.
- Implementar OpenAI, OpenRouter, NVIDIA, Anthropic e genérico compatível.
- Adicionar cadastro cifrado de credenciais e seleção dinâmica de modelos.
- Implementar rotas, fallback, retry seletivo, circuit breaker e orçamento.
- Integrar Codex local exclusivamente pela interface oficial do Codex, sem
  ler ou copiar sua credencial interna.

### Etapa 3 — Voz e automações

- Máquina de estados STT, backoff e erros acionáveis.
- Fila, cache, cancelamento, prewarm e concorrência no TTS.
- Ações nativas assíncronas com estado, recuperação e auditoria.

### Etapa 4 — Agentes e briefings

- Manifestos de capacidade, exclusões, ferramentas e formato de saída.
- Seleção determinística de especialistas e limite de custo/chamadas.
- Structured outputs e quality gate.
- Fila PostgreSQL e SSE retomável.
- Reaproveitamento manual dos padrões compatíveis de Squads100.

Progresso em 2026-07-13: fila PostgreSQL, lease, checkpoint, SSE retomável,
ledger idempotente, manifestos, structured outputs, quality gate, limite de
chamadas e auditoria manual do Squads100 concluídos.

### Etapa 5 — Manutenção, documentação e identidade

- Lock Python com hashes, `npm ci`, CI e auditoria de dependências.
- Logs estruturados, correlation IDs e sanitização.
- Code splitting e lifespan FastAPI.
- ADRs, decisões, runbooks e relatórios de validação.
- Rebranding neutro antes de publicação, licença, NOTICE e inventário de
  terceiros.

## Estratégia de agentes

Os agentes ficam organizados em seis grupos de capacidade: planejamento,
engenharia, growth, confiabilidade, inteligência e operações. Aurora continua
como orquestrador; Crivo atua como quality gate. Não serão criados novos agentes
permanentes de custo ou saúde, pois essas responsabilidades serão serviços
determinísticos.

## Direito autoral e identidade

O código original possui proteção autoral independentemente de registro, mas
o projeto ainda precisa de licença, NOTICE e inventário de proveniência. O uso
público/comercial de nomes e identidade visual associados a Aurora
deve ser substituído por identidade original antes de publicação. Nomes de
trabalho incluem Nexo Central, Farol IA, Central Aurora, Prisma Ops e Órbita
Local, todos sujeitos a pesquisa de marca e domínio.

Base oficial consultada: o art. 2º, § 3º, da
[Lei 9.609/1998](https://www.planalto.gov.br/ccivil_03/leis/l9609.htm)
estabelece que a proteção do programa independe de registro. Isso não concede
automaticamente exclusividade sobre o nome do produto. O
[guia de marcas do INPI](https://www.gov.br/inpi/pt-br/servicos/marcas/guia-basico/guia-basico)
recomenda busca prévia e registro para proteger nome e identidade. Antes de
lançamento comercial, a escolha final deve passar por busca nas classes
aplicáveis e revisão jurídica; esta análise técnica não substitui parecer legal.

## Validação mínima por etapa

- Backend e frontend completos, incluindo build.
- Testes de autenticação, RBAC, confirmação e ausência de segredos em logs.
- Integração opt-in real Windows/WSL/VS Code.
- Falhas de provider: 400, 401, 403, 429, 5xx, timeout e cancelamento.
- Fallback, circuit breaker, tokens, custo e orçamento.
- Voz: permissão negada, erro de captura, repetição, cancelamento e timeout.
- Migrações com upgrade e downgrade.
- Briefing parcial e retomada após reinício.

## Restrições

- Não importar automaticamente conteúdo de Squads100.
- Não ler, copiar ou expor caches de autenticação do Codex/ChatGPT.
- Não remover agentes ou arquivos sem autorização explícita.
- Alterações críticas serão pequenas, testadas e registradas em decisões e
  resultados antes da próxima etapa.

## Situação de execução

Atualizado em 2026-07-14:

- [x] Etapa 1 — autenticação, host gateway, VS Code/WSL, voz e dependências críticas.
- [x] Etapa 2 — OpenAI, OpenRouter, NVIDIA, Anthropic, compatível, cofre e fallback.
- [x] Etapa 3 — estados de voz, controle de subprocesso e automações recuperáveis.
- [x] Etapa 4 — jobs duráveis, manifests, seleção, orçamento, saída e quality gate.
- [x] Etapa 5 — locks, CI, logs/correlação, code splitting, ADRs, perfil neutro e notices.

O plano de código está concluído. A máquina atual abriu e verificou o VS Code no
WSL Ubuntu; o Cloud Code depende da instalação externa da extensão remota
`GoogleCloudTools.cloudcode`. Permanecem como gates externos, e não como
implementação pendente: ampliar o teste para uma matriz de Windows/WSL, instalar
e habilitar o host service no perfil do usuário, escolher e pesquisar
juridicamente o nome definitivo, persistir o perfil neutro no ambiente de
publicação e monitorar custo/qualidade com providers reais.
