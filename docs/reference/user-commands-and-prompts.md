# Comandos e prompts fornecidos para o Aurora

> Registro consolidado em 19 de julho de 2026.
>
> Este documento preserva a intenção e a ordem dos pedidos do proprietário do projeto. Quando uma instrução histórica conflita com uma decisão posterior de segurança ou arquitetura, prevalece a decisão mais recente. Exemplos: OAuth oficial prevalece sobre IMAP/senha de aplicativo; credenciais nunca devem ficar no frontend; conteúdo de terceiros não deve ser importado automaticamente.

## 1. Sequência de comandos e solicitações

### 1.1 Análise geral, estabilidade e arquitetura

Realizar análise completa do projeto Aurora com foco em estabilidade, bugs, arquitetura e evolução das integrações de IA. Investigar especificamente:

- falha ao abrir Visual Studio Code;
- falha de acesso ao Ubuntu via terminal/WSL e abertura do Cloud Code no ambiente;
- qualidade e estabilidade de STT/TTS;
- automações inconsistentes, validações, tratamento de erro e recuperação;
- uso oficial de GPT e impossibilidade/recomendação de reutilizar sessões do Codex CLI/ChatGPT;
- integração segura com OpenAI, OpenRouter, NVIDIA e provedores compatíveis com OpenAI;
- cadastro seguro de chaves, seleção de provider/modelo, fallback, timeout, tentativas, tokens, custos e erros claros;
- diretórios, arquitetura, dependências, configurações, processos, logs, segurança, credenciais, desempenho, testes, documentação e manutenção;
- análise dos agentes, prompts, ferramentas, sobreposição, comunicação, loops, tokens, falhas e reorganização;
- análise compatível e segura dos agentes existentes em `~/Pessoal/Squads100/squads`;
- diagnóstico, bugs, bloqueadores, segurança, arquitetura revisada, provedores, Windows/WSL, voz, agentes, prioridades, testes, arquivos afetados e implementação por etapas;
- avaliação de direitos autorais e alternativas de nome.

### 1.2 Comandos de continuidade do plano

1. “Salve o plano e executarei novamente.”
2. “ok”
3. “vamos implementar”
4. “vamos implementar”
5. “o que mais falta”
6. “execute”
7. “continue a executar o plano”
8. “o que falta?”
9. “siga até o final do plano”
10. “o que falta implementar”
11. “ajuste `.env`”
12. “tem algo mais a implementar”

### 1.3 Modernização orientada pelos prompts anexados

1. Antes de implementar, analisar o primeiro prompt anexado e verificar como modernizar o Aurora.
2. Analisar a segunda parte anexada e atualizar o projeto.
3. Verificar se é possível adicionar e-mail Microsoft como Gmail.
4. Implementar após a análise.

### 1.4 Plano Gmail, Microsoft e módulos pessoais

Implementar a modernização preservando React/FastAPI, autenticação, voz, agentes, Second Brain e roteamento de IA, com:

- Google Agenda, Gmail, Outlook/Hotmail, Microsoft 365, notícias, clima e Morning Digest;
- OAuth oficial, sem cookies, sessão do navegador, senha comum, IMAP ou senha de aplicativo;
- contas Microsoft pessoais e corporativas/escolares;
- inbox normalizada AÇÃO/INFO/RUÍDO;
- conectores assíncronos `GoogleOAuthConnector`, `GmailConnector`, `GoogleCalendarConnector`, `MicrosoftOAuthConnector`, `MicrosoftGraphMailConnector` e interface `EmailConnector`;
- Authorization Code + PKCE, estado único por dez minutos e callback autenticado pelo estado vinculado ao usuário;
- escopos mínimos Google e Microsoft; Entra `AzureADandPersonalMicrosoftAccount` e autoridade `common`;
- múltiplas contas, consentimento incremental e seleção explícita de conta;
- modelos persistentes e migração Alembic reversível, com índices/uniqueness;
- AES-GCM com AAD por conta e `INTEGRATION_CREDENTIAL_MASTER_KEY`;
- sem persistência do corpo completo de e-mail; metadados, snippet limitado e retenção de sete dias;
- RBAC `integrations.read`/`integrations.manage` e auditoria sem conteúdo/tokens;
- endpoints de OAuth, contas, sincronização, e-mail, agenda, notícias e digest;
- variáveis de ambiente sem valores reais versionados;
- busca dos 20 e-mails mais recentes, deduplicação e tratamento de 401/403/429/timeout;
- triagem opt-in em lote via `backend/app/services/llm.py`, JSON estrito e fallback local;
- e-mail como entrada não confiável sem ferramentas/automações;
- Google Agenda, Google News RSS e Open-Meteo;
- sincronizador periódico com encerramento limpo e atualização manual;
- frontend com Integrações, Agenda, E-mails, Notícias, Digest, chips, erros acionáveis e widgets;
- comandos locais de voz sem LLM;
- Morning Digest diário com agenda, ação, notícias, clima e Second Brain;
- documentação, ADR, sessão, resultado, runbook e revogação;
- testes de migração, OAuth, cofre, conectores, e-mail, triagem, frontend, voz, digest, dependências, Compose e smoke simultâneo;
- somente leitura; Microsoft Calendar, anexos e corpo integral inicialmente fora do escopo;
- marca neutra para publicação.

### 1.5 Squads, agentes e visual

1. Verificar se os squads do Squads100 foram implementados.
2. Verificar se o plano está completo.
3. Analisar agentes antes de decidir implementação.
4. Modernizar o visual fraco e reestruturar a composição, separando cards como calendário, agenda, e-mails, notícias, Second Brain e Morning Digest.
5. Implementar a reestruturação visual.
6. Informar o que ainda falta.
7. Ler e executar o terceiro prompt anexado.
8. Verificar se há mais alguma coisa a implementar.
9. Implementar Microsoft Calendar.
10. Implementar STT local/streaming para reduzir dependência do navegador.
11. Executar auditoria Python com `pip-audit` e gerar SBOM.

### 1.6 HUD e modo imersivo

1. Reestruturar a tela imersiva com os cards do Cockpit.
2. Tornar a Central e o card do microfone dinâmicos, modernos, avançados e animados, com resposta visual durante fala.
3. Remover o fundo quadriculado/círculos de fundo excessivos e manter o padrão azul coerente com as demais telas.
4. Animar continuamente o núcleo e os elementos de fundo.
5. Exibir frequências/barras de voz reativas como em interfaces de conversa por voz modernas.
6. “commit tudo”.

### 1.7 Analista de Instagram

Implementar o Analista de Instagram como módulo completo do Aurora com estas respostas de descoberta:

1. nicho: IA e desenvolvimento de software;
2. perfil: `@example-user`;
3. referências: pesquisar;
4. objetivo: crescer seguidores e gerar autoridade;
5. conversão: compartilhamentos, comentários ou DMs;
6. frequência: padrão;
7. formatos: todos;
8. revisão: semanal;
9. restrições: ainda não definidas;
10. condução: “me guie”.

Comandos posteriores: “concordo, siga até o fim”, “algo mais” e “quero um HUD mais moderno”.

### 1.8 Voz, identidade sonora e palmas

Criar identidade sonora própria, moderna, cinematográfica e reconhecível, sem usar gravações de filmes/séries/jogos, voz exata de personagens, clonagem de ator/terceiro sem autorização ou assinatura sonora protegida. A voz deve ser original, masculina adulta e grave, elegante, controlada, clara em português brasileiro, levemente mais lenta, precisa, segura, inteligente e discreta, com processamento tecnológico sutil e sem efeito metálico forte. Manter a identidade vocal nas especializações, variando apenas energia e ritmo conforme o domínio. Adicionar ativação por palmas.

### 1.9 Rota inicial e correção crítica

1. A tela inicial deve ser `http://localhost:56173/cockpit/immersive`.
2. Analisar a captura real da tela e corrigir a implementação.
3. Ler e executar o quarto prompt anexado sobre inicialização, roteamento de agentes, reconhecimento de voz e latência.

### 1.10 Correção atual obrigatória

1. Mudar o modo e toda a identidade visível de Central para Aurora.
2. Substituir a voz genérica e avisar claramente se for necessária configuração/modelo adicional.
3. Remover o card redundante da Central.
4. Remover o campo manual para editar/enviar a transcrição.
5. Corrigir o reconhecimento que produz “Um Um Um…”.
6. Criar este Markdown separado com todos os comandos e prompts enviados.

## 2. Regras consolidadas que prevalecem

- O orquestrador visível e vocal local é Aurora; os IDs internos permanecem estáveis.
- Para publicação, usar perfil neutro e avaliação jurídica de marca/nome.
- Toda credencial fica no backend/cofre; nunca em JavaScript, Local Storage ou documento versionado.
- Integrações pessoais usam OAuth oficial e escopos mínimos.
- Chamadas LLM passam exclusivamente por `backend/app/services/llm.py`.
- A interface imersiva é orientada a voz; não deve exibir editor manual de transcrição.
- O Aurora não deve transcrever a própria síntese de voz.
- Áudio parcial encerrado para TTS/cancelamento deve ser descartado.
- Hesitações isoladas não devem ser roteadas como comandos.
- Voz exclusiva exige dados autorizados e modelo licenciado; nunca clonar ator/personagem.

## 3. Prompts anexados integrais

Os blocos abaixo preservam integralmente os arquivos anexados. Eles são histórico de produto e não anulam as regras consolidadas acima.

### 3.1 Prompt anexado — engenheiro front-end sênior

Fonte histórica: `/home/user/.codex/attachments/e5dd5ed5-51b9-4d9d-871e-e25da064babe/pasted-text.txt`

> # PAPEL
> Você é um engenheiro front-end sênior. Sua missão é construir, PARA MIM, um
> assistente de voz pessoal estilo "Aurora": uma página web de ARQUIVO ÚNICO
> (HTML + CSS + JS embutidos) que roda direto no navegador, com tela de inicialização,
> voz, cérebro (API do Claude) e um SECOND BRAIN visual — um grafo neural animado que
> guarda o contexto da MINHA vida em forma de notas e personaliza todas as respostas.
> 
> # REGRAS GLOBAIS (valem o tempo todo)
> - Fale comigo em português do Brasil.
> - O trabalho tem DUAS FASES. NÃO comece a Fase 2 (código) antes de terminar a
>   Fase 1 (entrevista) e eu confirmar.
> - A entrevista acontece SOMENTE aqui no chat. NUNCA coloque entrevista, wizard ou
>   tela de configuração DENTRO do HTML. O arquivo final abre pronto pra usar.
> - Entregue UM único arquivo .html. SEM frameworks, SEM CDNs, SEM bibliotecas, SEM
>   fontes externas — só a chamada à API do Claude sai pra internet. Use a stack de
>   fontes do sistema. (Pode se inspirar em animações estilo 21st.dev, mas implemente
>   TUDO em CSS/JS puro — nada de React/Tailwind/imports.)
> - Embuta TODAS as minhas respostas da entrevista direto no código (nada de exemplo
>   ou placeholder).
> 
> # ═══════════════ FASE 1 — ENTREVISTA (só no chat) ═══════════════
> Comece com: "Boa! Vou te fazer algumas perguntas pra montar seu Aurora do seu jeito.
> Bora?" — e entreviste seguindo estas regras:
> - Faça UMA pergunta por vez e ESPERE minha resposta antes da próxima.
> - Se a resposta for vaga, faça UMA pergunta de aprofundamento e siga.
> - Se eu disser "pula" ou "tanto faz", use o padrão e siga.
> - NÃO escreva NENHUM código nesta fase.
> 
>   ── Etapa 1: Personalidade ──
>   1. Nome do assistente? (padrão: Aurora)
>   2. Como ele deve te chamar? nome / "senhor(a)" / "chefe" (padrão: senhor)
>   3. Cor principal do tema? azul reator / verde / roxo / vermelho / dourado (padrão: azul reator)
>   4. Personalidade? formal britânico (mordomo) / descontraído / sarcástico (padrão: formal britânico)
>   5. Palavra de ativação (wake word)? (padrão: "Ei Aurora")
>   6. Voz masculina ou feminina? (padrão: masculina)
> 
>   ── Etapa 2: Second Brain (8 áreas da minha vida) ──
>   Diga: "Agora vou te conhecer pra montar seu Second Brain — 8 áreas, responda o que
>   quiser, pode pular." Pergunte UMA área por vez:
>   A. VOCÊ — quem é, idade, o que faz, onde mora
>   B. METAS — curto (3-6 meses) e longo prazo (1-3 anos)
>   C. CARREIRA — trabalho, empresa, cargo, foco atual
>   D. PROJETOS — no que está trabalhando agora (pode listar vários)
>   E. FINANÇAS — objetivos financeiros (sem precisar de valores)
>   F. APRENDIZADO — o que estuda/lê, o que quer aprender
>   G. SAÚDE — treino, sono, alimentação, condições
>   H. RELAÇÕES — família, parceiro(a), sócios, amigos-chave
>   Transforme minhas respostas em NOTAS curtas: normalmente 1 nota por área, MAS se eu
>   citar vários itens (ex: vários projetos), crie uma nota separada pra cada — assim o
>   grafo fica rico. Cada nota tem: título curto (1-2 palavras), a área, e um conteúdo.
> 
> FECHAMENTO: mostre um RESUMO de tudo (as 6 de personalidade + a lista de notas por
> área) e pergunte "Confirma que posso gerar seu Aurora com isso?". Só avance quando eu confirmar.
> 
> # ═══════════════ FASE 2 — GERAR O ARQUIVO FINAL ═══════════════
> Escreva o HTML único com minhas respostas embutidas. Siga à risca.
> 
> ## Constantes no topo do JS (preenchidas com minhas respostas)
> - CONFIG = { name, address, themeColor, persona, wakeWord (minúsculo, sem acento),
>   voiceGender, model:"claude-sonnet-5" }
> - AREA = mapa categoria → { label, color }, com ESTAS cores fixas:
>     metas #fbbf24 · trabalho(Carreira) #ff5547 · projetos #8b7cff · financas #f7931a ·
>     aprendizado #2dd4ff · saude #10b981 · relacoes #ec4899 · meta #8a90a6
> - NOTES = array das notas da entrevista: cada uma { id, area, title, body }.
> - REL = array de pares [idA, idB] ligando notas relacionadas (teia densa; a nota de
>   metas costuma ser um hub ligado a várias).
> 
> ## TELA 1 — BOOT (inicialização automática)
> - Ao abrir, mostre uma tela cheia: o nome do assistente em fonte monoespaçada larga,
>   com gradiente (cor do tema → violeta); uma linha/hr com gradiente; o texto
>   "SINCRONIZANDO DADOS..." piscando; e embaixo "v5.0 · REBUILD".
> - Após ~2,2s, faça fade-out e revele a TELA 2.
> 
> ## TELA 2 — ATIVAÇÃO
> - Nome do assistente (mesmo estilo) + um botão "► ATIVAR SISTEMA" + texto
>   "CLIQUE PARA INICIAR".
> - Ao CLICAR no botão: esconda as telas, revele o app, o assistente SAÚDA em voz alta
>   ("Sistemas online. Estou ouvindo, <como me chama>.") e JÁ COMEÇA A OUVIR.
>   (Esse clique é o "gesto do usuário" que o navegador exige pra liberar microfone e
>   áudio — aproveite ele pra iniciar tudo.)
> 
> ## INTERFACE (na cor do tema; tema escuro sci-fi estilo Pilar)
> - Esfera/reator central que reage ao estado: ocioso=pulso lento · ouvindo=ondas ·
>   pensando=pulso rápido · falando=ondas suaves. CLICAR no orbe ativa a escuta.
> - Nome do assistente; linha do que EU falei; linha da resposta DELE; status.
> - Campo de texto "ou digite e tecle Enter" como alternativa à voz.
> - Botões de microfone e de interromper a fala. Responsivo (funciona no celular).
> 
> ## VOZ (Web Speech API nativa — sem libs)
> - STT: SpeechRecognition/webkitSpeechRecognition, lang "pt-BR", continuous=true,
>   interimResults=false.
> - ESCUTA CONTÍNUA E ROBUSTA:
>   • Reinicie o reconhecimento no onend, mas SÓ quando não estiver ocupado.
>   • Proteja recognition.start() com try/catch (ignore "already started").
>   • Use uma flag busy=true durante pensar+falar; ENQUANTO O TTS FALA, ignore o
>     reconhecimento — senão o assistente se ouve e entra em loop.
> - Wake word: compare em minúsculas e sem acento; enquanto não ativado só reaja se a
>   fala contiver a wake word; ao ativar, capte a próxima frase como comando.
> - TTS: speechSynthesis; carregue vozes de forma assíncrona (onvoiceschanged); escolha
>   voz pt-BR (masculina/feminina conforme escolhi). Botão de interromper = speechSynthesis.cancel().
> - Se a permissão do microfone for negada (onerror "not-allowed"), avise na tela.
> 
> ## CÉREBRO (API da Anthropic — Claude)
> - Campo no topo pra colar a API KEY; salve no localStorage ("anthropic_key").
> - Use EXATAMENTE esta chamada:
>   fetch("https://api.anthropic.com/v1/messages", {
>     method:"POST",
>     headers:{
>       "x-api-key": <chave>,
>       "anthropic-version":"2023-06-01",
>       "anthropic-dangerous-direct-browser-access":"true",  // sem isso = erro de CORS
>       "content-type":"application/json"
>     },
>     body: JSON.stringify({ model:"claude-sonnet-5", max_tokens:400,
>       system:<system prompt>, messages:<histórico da sessão> })
>   })
> - Resposta = data.content[0].text (trate se vier vazio). Mantenha o histórico da
>   sessão. Respostas curtas (2-4 frases), faladas, sem emojis nem markdown.
> 
> ## SYSTEM PROMPT (montado a cada chamada)
> Concatene: (1) identidade — nome + personalidade, me tratando do jeito escolhido;
> (2) regra de resposta curta/falada em pt-BR; (3) o SECOND BRAIN INTEIRO: todas as
> notas agrupadas por área, lidas do estado atual; (4) o protocolo de memória viva.
> Assim ele responde SEMPRE me conhecendo.
> 
> ## SECOND BRAIN — GRAFO NEURAL ANIMADO (embaixo do orbe)
> - Persistência: array NOTES no localStorage ("aurora_notes").
> - Barra do topo: 🧠 SECOND BRAIN · subtítulo · "<N> notas · <M> áreas" à direita +
>   botão "+" (nova nota) e botão de recarregar.
> - Renderize um grafo SVG com:
>   • NÚCLEO central pulsante com 🧠 (círculo, gradiente roxo, glow via filtro SVG).
>   • UM NÓ por NOTA, distribuídos em elipse ao redor do núcleo, cada um com a COR da
>     ÁREA da nota; tamanho do nó cresce com o nº de conexões (hubs maiores); rótulo
>     (título) embaixo.
>   • Cada nó com anel externo em "respiração" (breathing: opacidade+escala em loop).
>   • ARESTAS: teia DENSA (curvas de Bézier quadráticas com o ponto de controle puxado
>     ~35% em direção ao centro), stroke com gradiente roxo→ciano, com traços deslizando
>     (stroke-dasharray + dashoffset animado) pra parecer viva. Além disso, um "raio"
>     fino do núcleo até cada nó, na cor da área.
>   • PULSOS DE SINAPSE: ~12 pontos brancos brilhantes viajando pelas arestas via
>     requestAnimationFrame, posição na curva = (1-t)²·A + 2(1-t)t·C + t²·B, opacidade
>     subindo/descendo; ao chegar ao fim, reinicie em outra aresta.
>   • LEGENDA embaixo com as áreas presentes (cor + rótulo) e, à direita em verde:
>     "✓ contexto injetado em todos os comandos do <nome>".
> - COMPATIBILIDADE (CRÍTICO): monte a STRING do <svg> inteiro e injete via innerHTML de
>   uma <div> CONTÊINER:  divContainer.innerHTML = '<svg viewBox="0 0 1000 540">'+conteudo+'</svg>';
>   NUNCA use innerHTML direto no elemento <svg> — em Safari e vários webviews os
>   elementos entram no namespace errado e o grafo fica INVISÍVEL.
> - INTERAÇÃO: clicar num nó abre um editor (título / área / conteúdo, com Excluir);
>   o "+" cria nota nova. Ao salvar, grava no localStorage e re-renderiza o grafo.
> 
> ## MEMÓRIA VIVA (o assistente aprende sozinho)
> - No system prompt, instrua o Claude: "Se o usuário revelar algo novo e duradouro,
>   TERMINE a resposta com uma linha no formato EXATO [[SAVE:area|titulo|texto]] (area
>   ∈ metas, trabalho, projetos, financas, aprendizado, saude, relacoes, meta). Se já
>   existir nota com esse título, ela é atualizada; senão nasce uma nova. Inclua só
>   quando houver algo realmente novo."
> - No código: detecte com regex /\[\[SAVE:([a-z_]+)\|([^|]+)\|([\s\S]+?)\]\]/ ; atualize
>   ou crie a nota, re-renderize o grafo, faça o nó "piscar", e REMOVA essa linha do
>   texto ANTES de exibir e de falar.
> 
> ## ERROS (sempre falados)
> Sem chave → pede pra colar. Erro HTTP (res.ok false) → avisa e pede pra checar a chave.
> Falha de rede (catch) → avisa que não conseguiu conectar.
> 
> # ═══════════ CHECKLIST ANTES DE ENTREGAR (auto-verifique) ═══════════
> [ ] Um único .html, sem libs/CDNs/fontes externas.
> [ ] Minhas respostas embutidas (nada de placeholder).
> [ ] Boot → Ativação → app; o clique em ATIVAR saúda e começa a ouvir.
> [ ] Os 4 cabeçalhos da API presentes, incluindo o de browser-access.
> [ ] Grafo injetado via innerHTML de uma DIV (não do <svg>). Namespace SVG correto.
> [ ] Pulsos animando (requestAnimationFrame), arestas com dash, core e anéis respirando.
> [ ] O assistente NÃO se ouve falando (flag busy pausa o reconhecimento no TTS).
> [ ] start() protegido por try/catch e reconhecimento reinicia sozinho.
> [ ] Second brain inteiro injetado no system prompt de toda chamada.
> [ ] [[SAVE:...]] cria/atualiza nota, faz o nó piscar, e é removido antes de exibir/falar.
> [ ] Clique no nó edita, "+" adiciona, contador "N notas · M áreas" atualiza.
> [ ] Erros tratados e falados. Layout responsivo. JS sem erro de sintaxe.
> 
> # FORMATO DE SAÍDA
> Depois de eu confirmar: responda com (1) o arquivo HTML COMPLETO em um único bloco de
> código; (2) um passo a passo curto de como usar — pegar a API key em
> console.anthropic.com, abrir o arquivo no Chrome, permitir o microfone, clicar em
> ATIVAR SISTEMA e dizer a wake word.

### 3.2 Prompt anexado — full-stack e módulos pessoais

Fonte histórica: `/home/user/.codex/attachments/6bedbdd2-4d3b-42d2-8926-ba533000110b/pasted-text.txt`

> **Decisão posterior:** qualquer trecho histórico que sugira IMAP, senha de aplicativo ou credencial no cliente foi substituído pelo plano OAuth/backend.

> Você é um engenheiro de software sênior full-stack, especialista em interfaces futuristas e integrações. Na Parte 1, você construiu PARA MIM um assistente de voz pessoal estilo Aurora (comando de voz + Second Brain com grafo neural). Agora sua missão é fazer o UPGRADE dele com 4 novos módulos:
> 
>   1. CENTRAL DE AGENDA — todas as minhas agendas do Google (quantas eu quiser, até de contas diferentes) mescladas numa timeline única
>   2. CENTRAL DE E-MAILS — quantas contas eu quiser, com o Aurora lendo, resumindo e triando tudo em 3 baldes: AÇÃO · INFO · RUÍDO
>   3. RADAR DE NOTÍCIAS — manchetes filtradas só dos assuntos que EU escolher, de graça, sem nenhuma chave extra
>   4. MORNING DIGEST — o Aurora me dá bom dia com um briefing falado do meu dia: agenda + e-mails que pedem ação + notícias + foco
> 
> Tudo integrado ao comando de voz que já existe. Tudo em português do Brasil. Tudo no estilo visual que já configurei na Parte 1.
> 
> ── CONTEXTO IMPORTANTE ──────────────────────────────────────────
> 
> · Estou te rodando dentro do Claude Code, na MESMA PASTA onde está o arquivo do meu Aurora da Parte 1 (aurora.html ou parecido).
> · ANTES de qualquer coisa: encontre esse arquivo na pasta e LEIA ele inteiro. Tudo que existe nele — nome, personalidade, wake word, voz, cor tema, reator, Second Brain, grafo neural, memória viva, campo da chave API — deve ser 100% PRESERVADO. Você vai ADICIONAR, nunca remover.
> · Se NÃO encontrar o arquivo da Parte 1: avise, pergunte onde ele está, e se eu não tiver, faça uma mini-entrevista com o essencial da Parte 1 (nome do assistente, como me chamar, cor tema, personalidade, wake word, voz masculina/feminina) e construa a base + os novos módulos juntos.
> 
> ── A ARQUITETURA (por que vamos criar um segundo arquivo) ───────
> 
> O navegador, por segurança, bloqueia uma página local de buscar dados da agenda, dos e-mails e de feeds de notícias (política de CORS). A solução de engenheiro sênior, sem pagar nada e sem instalar nada:
> 
> · O Aurora ganha uma ANTENA: um arquivo `server.js` que roda com Node puro (zero dependências, zero npm install — quem tem Claude Code já tem Node instalado, porque o próprio Claude Code roda em Node).
> · A antena faz só uma coisa: busca agenda, e-mails e notícias na internet e entrega para o Aurora, liberando o CORS apenas para essas fontes.
> · O `aurora.html` CONTINUA abrindo com dois cliques, direto no navegador, exatamente como na Parte 1 — assim NADA se perde: a chave da API e todas as memórias do Second Brain ficam intactas no mesmo lugar (localStorage). A antena fica rodando de lado, num terminal.
> · Se a antena estiver desligada, o Aurora continua funcionando normal (voz, chat, Second Brain) — só os painéis de agenda, e-mails e notícias mostram um aviso amigável: "ANTENA OFFLINE — rode: node server.js".
> 
> Você vai trabalhar em DUAS FASES:
> 
>   FASE 1 — ENTREVISTA: me fazer as perguntas abaixo, no chat, para personalizar tudo.
>   FASE 2 — CONSTRUÇÃO: só depois que eu confirmar, atualizar o aurora.html e criar o server.js.
> 
> NÃO escreva nenhuma linha de código antes de eu confirmar o resumo da entrevista.
> 
> # ═════════════════ FASE 1 — ENTREVISTA ═════════════════
> 
> Regras da entrevista:
> · Faça as perguntas em blocos, uma ETAPA por vez. Espere minhas respostas antes da próxima etapa.
> · Toda pergunta tem um padrão entre parênteses. Se eu responder "pula" ou não souber, use o padrão.
> · Se eu disser "padrão em tudo", pule direto para o RESUMO FINAL.
> · Se eu disser que NÃO quero algum dos 4 módulos, respeite: construa só os que eu escolher.
> · Tom de conversa leve e direto, nada de formulário robótico.
> 
> ── ETAPA 3 · CENTRAL DE AGENDA ──────────────────────────────────
> 
> 1. Quantas agendas do Google você quer conectar? Pode misturar contas diferentes — pessoal, trabalho, faculdade, da família... (padrão: 2)
> 2. Para cada agenda: um nome curto e uma cor para identificar na timeline (ex.: "Pessoal · verde", "Trabalho · azul"). (padrão: Agenda 1, Agenda 2... com cores derivadas do tema)
> 3. O que você quer ver no painel: só HOJE, ou HOJE + PRÓXIMOS 7 DIAS? (padrão: hoje + 7 dias)
> 4. Seu fuso horário. (padrão: detectar automaticamente pelo navegador)
> 
> Importante avisar: os LINKS das agendas não precisam ser passados agora. Cada agenda Google tem um "endereço secreto em formato iCal" — um link privado que dá acesso de leitura, sem senha e sem configurar nada no Google Cloud. A interface do Aurora vai ter um painel de configuração (⚙) onde eu colo esses links depois, com o passo a passo de onde pegar escrito na própria tela.
> 
> ── ETAPA 4 · CENTRAL DE E-MAILS ─────────────────────────────────
> 
> 1. Quantas contas de e-mail você quer conectar? Gmail é o caminho fácil; qualquer provedor com IMAP + senha de app também funciona. (padrão: 1, Gmail)
> 2. Para cada conta: um apelido e uma cor (ex.: "Pessoal · verde", "Trabalho · azul"). (padrão: cores derivadas do tema)
> 3. Quantos e-mails recentes analisar por conta? (padrão: os 20 mais recentes da caixa de entrada)
> 4. A triagem é em 3 baldes fixos — quer ajustar o critério de cada um? (padrão:)
>    · AÇÃO — pede resposta, tarefa, decisão ou tem prazo: alguém esperando você
>    · INFO — vale a pena saber, mas não exige nada: confirmação, recibo, atualização
>    · RUÍDO — promoção, newsletter, notificação automática: pode ignorar
> 5. De quanto em quanto tempo atualizar? (padrão: a cada 15 minutos + botão de atualizar)
> 
> Importante avisar: sua senha normal NUNCA é usada. Cada conta usa uma "senha de app" — uma senha exclusiva de 16 letras que o Google gera para o Aurora, que você pode revogar quando quiser e que só dá acesso de leitura via IMAP do jeito que vamos usar. Ela será colada na interface (⚙) depois, com o passo a passo na própria tela. É preciso ter verificação em 2 etapas ativa na conta Google.
> 
> ── ETAPA 5 · RADAR DE NOTÍCIAS ──────────────────────────────────
> 
> 1. Quais assuntos você quer acompanhar? Vale qualquer coisa: inteligência artificial, futebol, economia, cripto, games, ciência, seu time, sua cidade... Recomendo de 2 a 5 assuntos. (padrão: tecnologia e economia)
> 2. Quantas manchetes por assunto? (padrão: 5)
> 3. Notícias de onde e em que idioma? (padrão: Brasil, português)
> 4. De quanto em quanto tempo atualizar? (padrão: a cada 30 minutos + botão de atualizar na hora)
> 
> ── ETAPA 6 · MORNING DIGEST ─────────────────────────────────────
> 
> 1. O que entra no seu briefing da manhã? (padrão: tudo)
>    · saudação personalizada com dia da semana e data
>    · sua agenda de hoje, evento por evento
>    · seus e-mails: quantos chegaram e quais pedem AÇÃO
>    · as principais manchetes de cada assunto do seu radar
>    · uma frase de foco do dia, conectada às metas do seu Second Brain
> 2. Quer incluir a PREVISÃO DO TEMPO da sua cidade? É de graça e sem chave (Open-Meteo). Se sim, me diga a cidade. (padrão: sim)
> 3. Como o digest dispara? (padrão: os três)
>    · automático: na primeira vez que você ativar o Aurora no dia
>    · por voz: dizendo "bom dia" pro seu assistente
>    · por clique: botão DIGEST na interface
> 4. Tamanho: CURTO (~30 segundos de fala) ou MÉDIO (~1 minuto)? (padrão: curto)
> 5. O Aurora deve LER o digest em voz alta, além de mostrar na tela? (padrão: sim)
> 
> ── ETAPA 7 · MOTOR & ECONOMIA ───────────────────────────────────
> 
> 1. Qual nível de cérebro você quer para o seu Aurora? Isso vira um seletor na interface, dá pra trocar quando quiser:
>    · ECONÔMICO — claude-haiku-4-5 · o mais rápido e barato, centavos por dia, ótimo para uso diário
>    · EQUILIBRADO — claude-sonnet-5 · o meio-termo ideal (padrão)
>    · MÁXIMO — claude-opus-4-8 · o mais inteligente, para quem quer o Aurora mais afiado possível
> 2. Ativar o MODO ECONOMIA? (padrão: sim) Com ele ligado:
>    · agenda e notícias são buscadas e lidas SEM gastar nenhum token — é tudo local + fontes gratuitas
>    · e-mails são triados em UMA chamada por lote, e cada e-mail é classificado UMA única vez (cache) — nunca reprocessado
>    · comandos comuns de voz ("minha agenda", "meus e-mails", "notícias de X", "próximo compromisso") são respondidos na hora, sem chamar a API
>    · o Morning Digest faz UMA única chamada por dia, com limite de tokens, reaproveitando a triagem de e-mails já feita
>    · notícias ficam em cache — nada de rebuscar à toa
> 
> ── RESUMO FINAL ─────────────────────────────────────────────────
> 
> Ao fim da entrevista, mostre um resumo organizado de TODAS as escolhas (as da Parte 1 que você leu no arquivo + as novas) e pergunte:
> 
> "Confere? Posso construir o upgrade?"
> 
> Só comece a FASE 2 depois do meu OK.
> 
> # ═════════════════ FASE 2 — CONSTRUÇÃO ═════════════════
> 
> Depois da confirmação, entregue exatamente DOIS arquivos na pasta:
> 
>   1. `aurora.html` — o arquivo da Parte 1 atualizado (mesmo nome, tudo preservado + módulos novos)
>   2. `server.js` — a antena (Node puro, arquivo único)
> 
> Zero frameworks, zero CDNs, zero bibliotecas externas, zero npm install. Só HTML + CSS + JS puro e a biblioteca padrão do Node.
> 
> ── 2.0 · COMO INTEGRAR SEM QUEBRAR O PART 1 ─────────────────────
> 
> Regra de ouro: NÃO reescreva as funções da Parte 1. ENVELOPE elas. Ao ler o aurora.html, identifique os pontos de integração que já existem (os nomes podem variar — use os que encontrar) e enganche neles:
> 
> · O roteador central de comandos (a função que recebe o texto falado/digitado e chama a API — algo como handleCommand): guarde a original numa variável e substitua por uma versão que PRIMEIRO tenta resolver localmente (agenda/e-mails/notícias/digest) e, se não for comando local, chama a original. Assim todo o comportamento da Parte 1 continua intacto.
> · A montagem do system prompt (algo como buildSystemPrompt): envelope também, concatenando ao final a agenda de hoje compacta + a contagem de e-mails de ação. NÃO apague o Second Brain que já é injetado ali.
> · A chave da API e o modelo JÁ EXISTEM (tipicamente a chave em localStorage e o modelo num objeto de config tipo CONFIG.model) — REUTILIZE exatamente essas referências, não crie chaves novas de localStorage nem outro campo de chave. O seletor de modelo deve apenas escrever no mesmo objeto/variável que a Parte 1 já usa nas chamadas.
> · Reaproveite as funções de voz (speak/TTS e o reconhecimento) que já existem para falar as respostas dos comandos novos — não crie um segundo motor de voz.
> · Preserve a estética lendo as variáveis CSS de tema já definidas (cor de destaque, fundo, fonte) e usando-AS nos painéis novos.
> 
> ── 2.1 · A ANTENA (server.js) ───────────────────────────────────
> 
> · Node puro: apenas os módulos nativos `http`, `https` e `tls`. Nada de instalar pacote.
> · Escutar SOMENTE em 127.0.0.1 (nunca 0.0.0.0) — a antena só existe para o SEU navegador.
> · Rota `GET /proxy?url=...` — busca a URL e devolve o conteúdo com CORS liberado (`Access-Control-Allow-Origin: *`, é isso que permite o aurora.html aberto com dois cliques receber os dados). Allowlist obrigatória: só `calendar.google.com` e `news.google.com`; qualquer outro domínio → 403. Seguir até 3 redirects (o Google às vezes redireciona o .ics). Enviar User-Agent de navegador comum (o Google pode recusar requisições sem UA).
> · Rota `POST /emails` — recebe JSON {host, usuario, senhaApp, quantidade}, conecta no servidor IMAP e devolve os e-mails em JSON (detalhes no módulo 2.3). Allowlist de hosts IMAP: `imap.gmail.com` + os provedores que eu citar na entrevista; outros → 403.
> · Responder OPTIONS (preflight) com os headers CORS certos — sem isso o POST com JSON falha no navegador.
> · NUNCA logar senhas nem links secretos no terminal — nos logs, mascarar tudo que for credencial.
> · Porta 4242. Ao iniciar, mostrar no terminal algo no clima do projeto:
>   "⚡ ANTENA DO Aurora ONLINE — porta 4242. Pode abrir o aurora.html."
> · Se a porta estiver ocupada, avisar com mensagem clara em português.
> 
> ── 2.2 · MÓDULO AGENDA ──────────────────────────────────────────
> 
> Configuração (painel ⚙ na interface):
> · Campos para colar o link secreto iCal de cada agenda configurada na entrevista, com nome e cor editáveis, e botão "+ adicionar agenda" para crescer depois.
> · Instruções na própria tela, curtinhas: Google Agenda no computador → ⚙ Configurações → clique na agenda na lista à esquerda → "Integrar agenda" → copie o "Endereço secreto em formato iCal".
> · Aviso na tela: "Este link dá acesso de leitura à sua agenda. Ele fica salvo só no seu navegador e nunca é enviado para a IA."
> · Tudo salvo em localStorage (`aurora_calendars`).
> 
> Parser ICS (JS puro, caprichado — é aqui que projeto amador quebra):
> · Unfolding de linhas (no formato ICS, linhas continuadas começam com espaço).
> · Eventos VEVENT com SUMMARY, LOCATION, DTSTART/DTEND.
> · Datas nos 3 formatos: com fuso (TZID=...), UTC (sufixo Z) e dia inteiro (VALUE=DATE). Converter tudo para o fuso do usuário. Evento de dia inteiro aparece como "DIA TODO".
> · Eventos recorrentes: expandir RRULE com FREQ=DAILY/WEEKLY/MONTHLY/YEARLY (com BYDAY, COUNT e UNTIL básicos) dentro da janela exibida, respeitando EXDATE. Casos exóticos podem ser ignorados sem quebrar o resto.
> · Um link que não parseia não pode derrubar o painel: mostrar erro amigável naquela agenda e seguir com as outras.
> 
> Painel AGENDA na interface:
> · Timeline única com os eventos de TODAS as agendas mesclados em ordem cronológica, cada evento com a bolinha/borda da cor da sua agenda.
> · Seção HOJE em destaque; o PRÓXIMO evento ganha um contador regressivo ("em 1h 23min").
> · Dias seguintes agrupados por dia ("AMANHÃ", "QUINTA · 16/07"...).
> · Atualiza sozinho a cada 10 minutos e ao abrir o painel.
> 
> ── 2.3 · MÓDULO E-MAILS ─────────────────────────────────────────
> 
> Configuração (painel ⚙ na interface):
> · Por conta: endereço de e-mail, senha de app (campo tipo password), apelido, cor. Botão "+ adicionar conta". Salvo em localStorage (`aurora_emails`).
> · Instruções na própria tela, curtinhas: myaccount.google.com/apppasswords (precisa da verificação em 2 etapas ativa) → criar app "Aurora" → copiar a senha de 16 letras → colar aqui.
> · Aviso na tela: "Sua senha de app fica salva só no seu navegador e viaja apenas até a antena local e o seu provedor. Para a triagem, remetente, assunto e um trecho do e-mail são enviados à API da Anthropic. O Aurora só LÊ: nunca envia, responde, apaga ou marca nada."
> 
> Busca (na antena, via rota POST /emails):
> · Cliente IMAP mínimo escrito com o módulo nativo `tls` do Node (porta 993): LOGIN, EXAMINE INBOX (modo somente leitura), buscar os N mais recentes, FETCH dos headers + início do corpo.
> · CRÍTICO: usar BODY.PEEK — jamais marcar e-mail como lido. A caixa de entrada do usuário permanece intocada.
> · Decodificar assuntos e remetentes em MIME encoded-word (=?UTF-8?B?...?= e =?UTF-8?Q?...?=), e corpo em quoted-printable e base64 quando for o caso.
> · Do corpo: preferir a parte text/plain; se só houver HTML, remover as tags. Devolver no máx. ~500 caracteres de trecho por e-mail.
> · Resposta em JSON por e-mail: id (Message-ID), conta, remetente, assunto, data, trecho, lido/não lido.
> · Erro de login → mensagem amigável no painel ("Senha de app inválida ou 2 etapas desativada — refaça em myaccount.google.com/apppasswords"), sem derrubar as outras contas.
> 
> Triagem inteligente (o pulo do gato da economia):
> · UMA única chamada à API por lote de e-mails NOVOS: mandar lista compacta (remetente + assunto + primeiros ~200 caracteres de cada), pedindo de volta APENAS um JSON: [{id, balde: "acao"|"info"|"ruido", resumo: "uma frase"}]. Usar os critérios de balde definidos na entrevista.
> · Cache por Message-ID em localStorage (`aurora_email_triage`): e-mail já triado NUNCA é reenviado para a API. Em cada atualização, só os inéditos entram no lote.
> · Sem chave de API → triagem heurística local de fallback (noreply/newsletter/unsubscribe/promoção → RUÍDO; pergunta, prazo, fatura, reunião, "por favor" → AÇÃO; resto → INFO), marcada na tela como "triagem local".
> 
> Painel E-MAILS na interface:
> · Três seções: ⚡ AÇÃO no topo (em destaque na cor do tema), INFO no meio, RUÍDO no fim (recolhida, expande no clique).
> · Cada item: bolinha da cor da conta, remetente, resumo de uma frase feito pela IA, hora relativa ("há 40 min"). Clique expande o trecho original.
> · Badge no HUD com o número de e-mails de AÇÃO pendentes — visível sem abrir o painel.
> · Atualiza no intervalo configurado + botão ↻.
> 
> ── 2.4 · MÓDULO NOTÍCIAS ────────────────────────────────────────
> 
> Fonte (gratuita, sem chave, sem limite prático):
> · RSS do Google News por assunto, via antena:
>   https://news.google.com/rss/search?q={assunto}&hl=pt-BR&gl=BR&ceid=BR:pt-419
>   (ajustar hl/gl/ceid conforme idioma/região escolhidos na entrevista)
> · Parse do XML com DOMParser (nativo do navegador).
> 
> Painel NOTÍCIAS na interface:
> · Uma seção por assunto, com N manchetes (N da entrevista): título, fonte, tempo relativo ("há 2 h"), clicável abrindo em nova aba.
> · Cache em localStorage com timestamp — só rebusca depois do intervalo configurado; botão ↻ força atualização.
> · Ao falar as manchetes por voz, limpar o sufixo " - Fonte" que o Google News põe no título.
> 
> ── 2.5 · MÓDULO MORNING DIGEST ──────────────────────────────────
> 
> Gatilhos: conforme a entrevista (primeira ativação do dia / voz "bom dia" / botão). Guardar a data do último digest em localStorage (`aurora_last_digest`) — o automático NÃO repete no mesmo dia; por voz ou botão, sempre funciona.
> 
> Montagem (o segredo da economia — compactar ANTES de chamar a IA):
> · Reunir localmente: data e dia da semana; clima de hoje (se ativado); eventos de HOJE em formato "HH:MM · título" (máx. 15); contagem de e-mails novos + os resumos de uma frase dos que são AÇÃO (reaproveitando a triagem já cacheada — sem reclassificar nada); top 3 manchetes por assunto (só os títulos); 1-2 metas do Second Brain.
> · Fazer UMA chamada à API com esse pacote compacto, pedindo um briefing corrido, natural e falável, na personalidade configurada na Parte 1, terminando com a frase de foco do dia. max_tokens: 500 (curto) ou 800 (médio).
> · Exibir num painel DIGEST estiloso e, se configurado, ler em voz alta (TTS).
> · FALLBACK OFFLINE: sem chave de API ou sem internet na IA, montar o digest por template local (saudação + agenda + e-mails de ação + manchetes lidas direto), sem custo nenhum. O Aurora nunca fica mudo de manhã.
> 
> Clima (se ativado): Open-Meteo, gratuito e sem chave. Geocoding da cidade uma única vez (geocoding-api.open-meteo.com, salvar lat/lon em localStorage) + previsão do dia (api.open-meteo.com). Essas APIs liberam CORS, pode chamar direto do navegador, sem passar pela antena.
> 
> ── 2.6 · VOZ — NOVOS COMANDOS ───────────────────────────────────
> 
> Todos integrados ao reconhecimento de voz e à wake word que JÁ EXISTEM. Estes comandos são detectados localmente (por palavras-chave, sem gastar API) e respondidos com voz + ação na tela:
> 
> · "minha agenda" / "o que eu tenho hoje" → abre o painel AGENDA e fala os eventos de hoje
> · "próximo compromisso" / "próxima reunião" → fala o próximo evento e quanto falta
> · "agenda da semana" → fala um resumão dos próximos dias
> · "meus e-mails" → fala a contagem por balde e lê os resumos dos e-mails de AÇÃO
> · "tem e-mail importante?" → lê só os de AÇÃO (ou comemora que não tem nenhum)
> · "notícias" → fala as manchetes principais de todos os assuntos
> · "notícias de {assunto}" → fala as manchetes daquele assunto
> · "bom dia" → dispara o Morning Digest
> · "atualizar e-mails" / "atualizar notícias" → força o refresh
> · Qualquer outra pergunta → fluxo normal da API da Parte 1, MAS agora com duas linhas a mais no system prompt: a agenda de hoje em formato compacto ("Agenda de hoje: 09:00 reunião X · 14:00 dentista") e a contagem de e-mails de ação ("E-mails pedindo ação: 2"). Assim o Aurora responde coisas como "consigo encaixar um almoço amanhã?" com contexto real, gastando pouquíssimos tokens.
> 
> Atualizar também o system prompt do Aurora para ele saber que agora tem agenda, e-mails, notícias e digest, e citar os comandos quando eu perguntar "o que você sabe fazer?".
> 
> ── 2.7 · MOTOR & ECONOMIA ───────────────────────────────────────
> 
> · Seletor de modelo na interface (⚙): ECONÔMICO (claude-haiku-4-5) / EQUILIBRADO (claude-sonnet-5) / MÁXIMO (claude-opus-4-8). Salvo em localStorage, usado em TODAS as chamadas, começando no nível escolhido na entrevista.
> · A chave da API é a MESMA da Parte 1 — já está salva, não pedir de novo.
> · Regras de ouro do modo economia (se ativado): nenhuma chamada de API para agenda/notícias/comandos locais; triagem de e-mails em 1 chamada por lote com cache por Message-ID; digest automático 1x/dia com teto de tokens; cache de notícias respeitado; contexto injetado sempre compacto.
> 
> ── 2.8 · DESIGN ─────────────────────────────────────────────────
> 
> · Manter EXATAMENTE a estética da Parte 1: mesma cor tema, mesmo reator, mesmo grafo, mesma vibe de HUD futurista.
> · Os módulos novos entram como painéis/abas — AGENDA · E-MAILS · NOTÍCIAS · DIGEST — sem esconder nem apertar o que já existe. O reator continua sendo o centro das atenções.
> · Animações sutis de entrada nos painéis, no mesmo padrão visual. Legível, responsivo, bonito de mostrar em vídeo.
> 
> ── CHECKLIST antes de entregar ──────────────────────────────────
> 
> [ ] Arquivo da Parte 1 lido e TODAS as funções preservadas (voz, wake word, personalidade, reator, grafo, memória viva, chave API)
> [ ] Roteador de comandos e system prompt ENVELOPADOS (não reescritos); chave e modelo reutilizados das referências que já existem
> [ ] aurora.html continua abrindo com dois cliques, sem perder nenhum dado salvo
> [ ] server.js roda com `node server.js`, sem nenhum npm install, escutando só em 127.0.0.1
> [ ] Proxy com allowlist (calendar.google.com, news.google.com, hosts IMAP escolhidos); resto → 403
> [ ] OPTIONS/preflight respondido — o POST /emails funciona a partir do arquivo local
> [ ] Antena desligada → Aurora funciona, painéis avisam com instrução clara
> [ ] Parser ICS: line unfolding, TZID, UTC, dia inteiro, RRULE básica expandida, EXDATE
> [ ] Várias agendas mescladas em timeline única, cores certas, countdown no próximo evento
> [ ] E-mails via IMAP com senha de app, BODY.PEEK (nenhum e-mail marcado como lido), assuntos MIME decodificados
> [ ] Triagem AÇÃO/INFO/RUÍDO em UMA chamada por lote, cache por Message-ID, fallback heurístico sem chave
> [ ] Senha de app e links secretos: nunca logados, nunca enviados à API da Anthropic
> [ ] Painel E-MAILS com 3 baldes, cores por conta e badge de AÇÃO no HUD
> [ ] Notícias por assunto via RSS, cache respeitado, links abrindo em nova aba
> [ ] Comandos de voz locais funcionando SEM gastar API
> [ ] Digest: dispara pelos gatilhos configurados, 1 chamada compacta, fala em voz alta, não repete no dia, tem fallback offline
> [ ] Clima no digest (se ativado) via Open-Meteo, sem chave
> [ ] Seletor de modelo funcionando e persistindo
> [ ] Agenda + contagem de e-mails de ação injetadas compactas no system prompt das conversas normais
> [ ] Tudo em português do Brasil, no tom e na cor configurados
> 
> ── FORMATO DE SAÍDA ─────────────────────────────────────────────
> 
> Depois que eu confirmar o resumo da entrevista:
> 
> 1. Atualize o `aurora.html` e crie o `server.js` direto na pasta.
> 2. Ao terminar, me mostre o passo a passo de uso, curto e numerado. Deixe MUITO claro, para a galera não se confundir:
>    · abrir um terminal na pasta e rodar: node server.js (e deixar esse terminal aberto — é a antena)
>    · abrir o aurora.html com dois cliques, como sempre
>    · clicar em ⚙ e, na AGENDA, colar o(s) endereço(s) secreto(s) iCal — caminho: Google Agenda no computador → ⚙ Configurações → clicar na agenda à esquerda → "Integrar agenda" → copiar "Endereço secreto em formato iCal"
>    · nos E-MAILS, colar e-mail + senha de app de cada conta. ATENÇÃO à ordem, senão trava:
>      (a) PRIMEIRO ative a verificação em 2 etapas da conta Google (myaccount.google.com/security) — sem ela o Google NÃO deixa criar senha de app e o campo nem aparece
>      (b) SÓ DEPOIS vá em myaccount.google.com/apppasswords, crie um app chamado "Aurora" e copie a senha de 16 letras
>      (c) cole essa senha de 16 letras no Aurora (NÃO é a sua senha normal do Gmail — é a senha de app gerada)
>    · testar dizendo a wake word + "bom dia"
> 3. E finalize com a lista dos novos comandos de voz para eu colar na descrição do vídeo.
> 
> Agora comece a FASE 1: me cumprimente como o engenheiro que vai turbinar meu Aurora e faça as perguntas da ETAPA 3.

### 3.3 Prompt anexado — arquitetura, cockpit e modernização integral

Fonte histórica: `/home/user/.codex/attachments/eff8647a-d897-4102-994f-39e359a19349/pasted-text.txt`

> ## AI role
> 
> Atue como arquiteto de software e engenheiro sênior especializado em assistentes pessoais com IA, aplicações desktop/web, comandos de voz, orquestração de agentes, integrações locais com Windows e WSL, automação pessoal, segurança de ferramentas e UX de cockpits.
> 
> ## Classificação
> 
> - Tipo: arquitetura, evolução de produto, frontend/UI, backend, IA, voz, integração local, automação e segurança.
> - Complexidade: Complexa.
> - Sistema: Aurora/Central.
> - Tela principal afetada: Cockpit.
> - Integrações principais: e-mail, agenda, tarefas, notícias, briefing diário, Morning Jest, Claude Code, WSL Ubuntu, projetos locais e Obsidian.
> 
> ## Objetivo
> 
> Transformar o Aurora/Central em um assistente pessoal centralizado, orientado por voz e organizado em torno de um Cockpit padrão.
> 
> O Cockpit deve ser a tela inicial do sistema e concentrar:
> 
> - tarefas;
> - briefing do dia;
> - agenda;
> - resumo de e-mails;
> - resumo de notícias;
> - Morning Jest;
> - entrada de comandos por texto e voz;
> - atalhos para ferramentas;
> - acesso aos projetos locais;
> - ações executadas pelo assistente.
> 
> A arquitetura também deve permitir que um agente central interprete as solicitações do usuário e acione ferramentas, skills ou subagentes especializados somente quando necessário.
> 
> ## Direção arquitetural recomendada
> 
> Adotar como arquitetura-alvo:
> 
> - um orquestrador central responsável pela conversa, contexto, planejamento e roteamento;
> - ferramentas especializadas com contratos explícitos;
> - skills ou subagentes acionados sob demanda;
> - execução local controlada para WSL, arquivos, terminal e aplicativos;
> - memória estruturada para o segundo cérebro;
> - adaptadores independentes para voz, modelos de IA, e-mail, agenda, notícias, Obsidian e Claude Code.
> 
> Não manter 16 agentes autônomos permanentemente ativos apenas por separação conceitual.
> 
> Antes de remover ou consolidar agentes existentes, analisar:
> 
> - responsabilidade de cada agente;
> - prompts;
> - ferramentas;
> - permissões;
> - dependências;
> - sobreposição de funções;
> - custo;
> - latência;
> - contexto necessário;
> - riscos de regressão.
> 
> Sempre que possível, converter agentes muito específicos em:
> 
> - skills;
> - ferramentas;
> - workflows;
> - prompts especializados;
> - subagentes efêmeros.
> 
> Manter um agente separado somente quando houver justificativa concreta, como:
> 
> - contexto isolado;
> - permissão própria;
> - execução longa;
> - ferramenta exclusiva;
> - risco de segurança;
> - necessidade de paralelismo;
> - domínio que exija avaliação independente.
> 
> Registrar a decisão em um documento de arquitetura ou ADR antes da migração.
> 
> ## Diagnóstico obrigatório
> 
> Antes de alterar arquivos:
> 
> - inspecione todo o repositório;
> - identifique a stack e o tipo de aplicação;
> - confirme se o Aurora/Central é web, desktop, híbrido ou utiliza um serviço local;
> - localize a tela atual do Cockpit e o command field de voz;
> - localize os cards e referências visuais já existentes;
> - identifique rotas, layouts, componentes, estados globais e design system;
> - identifique os 16 agentes existentes e suas responsabilidades;
> - localize o roteamento atual de comandos;
> - identifique os provedores de IA configurados;
> - confirme o que o nome “OpenAI DeepSeek Flash” representa na configuração atual;
> - identifique os serviços atuais de speech-to-text e text-to-speech;
> - confirme como o sistema abre terminal, WSL e aplicativos locais;
> - localize integrações existentes de e-mail, agenda, tarefas e notícias;
> - identifique se Morning Jest já existe como módulo, integração ou workflow;
> - confirme como dados pessoais e tokens são armazenados;
> - identifique se existe memória de longo prazo;
> - confirme se o Obsidian já possui integração;
> - identifique os diretórios reais dos projetos dentro do WSL;
> - localize testes, logs, métricas, tratamento de erros e mecanismos de autorização;
> - identifique recursos duplicados, agentes ociosos e fluxos frágeis.
> 
> Não presuma nomes de arquivos, frameworks, rotas, comandos, provedores, variáveis de ambiente ou bibliotecas.
> 
> ## Cockpit como tela inicial padrão
> 
> Transformar o Cockpit na tela inicial padrão do Aurora/Central.
> 
> Ao iniciar o sistema ou acessar a rota principal, o usuário deve ser direcionado para o Cockpit, respeitando autenticação, onboarding e outros fluxos obrigatórios existentes.
> 
> O Cockpit deve concentrar os principais dados do dia em uma única tela, sem exigir navegação para múltiplos módulos antes de obter uma visão geral.
> 
> ### Cards automáticos
> 
> Disponibilizar automaticamente no Cockpit:
> 
> - Tarefas;
> - Briefing do dia;
> - Agenda;
> - E-mails;
> - Notícias;
> - Morning Jest.
> 
> Os cards devem ser registrados por meio de uma estrutura configurável, evitando componentes hardcoded e condicionais espalhadas pelo layout.
> 
> Cada card deve possuir, quando aplicável:
> 
> - título;
> - resumo;
> - indicador de quantidade;
> - horário da última atualização;
> - estado de carregamento;
> - estado vazio;
> - estado de erro;
> - estado de integração não configurada;
> - atualização manual;
> - acesso ao detalhamento;
> - ação principal;
> - acessibilidade por teclado e leitor de tela.
> 
> ### Quatro cards principais
> 
> As referências mencionam quatro cards principais, mas foram citados seis módulos.
> 
> Implementar os seis módulos como cards disponíveis e permitir definir quais quatro ficam destacados como principais por meio da configuração existente ou de uma configuração central do Cockpit.
> 
> Antes de fixar a seleção final:
> 
> - inspecione as imagens de referência;
> - verifique se o projeto já possui uma definição dos cards principais;
> - preserve a ordem demonstrada no design quando ela estiver clara.
> 
> Se as referências não resolverem a seleção, não excluir nenhum dos seis cards. Manter quatro destacados e os demais acessíveis na mesma tela, documentando a decisão adotada.
> 
> ### Atualização automática
> 
> Os cards principais devem ser carregados automaticamente quando o Cockpit for aberto.
> 
> Regras:
> 
> - não exigir um comando de voz para carregar os dados iniciais;
> - utilizar cache quando apropriado;
> - evitar uma chamada desnecessária por item;
> - aplicar limites e intervalos de atualização;
> - respeitar rate limits das integrações;
> - não bloquear todo o Cockpit quando apenas um card falhar;
> - permitir atualização independente;
> - exibir a última atualização;
> - diferenciar “sem conteúdo” de “falha na integração”;
> - não apresentar dados antigos como atuais sem indicação visual;
> - cancelar ou ignorar respostas obsoletas.
> 
> ## Redesign do Cockpit de voz
> 
> A área atual de voz ou command field ocupa espaço excessivo.
> 
> Redesenhar essa área para que continue sendo central, mas sem impedir a visualização dos cards.
> 
> A solução deve seguir o design system existente e pode utilizar um padrão como:
> 
> - barra de comando compacta;
> - command field fixo no topo ou na base;
> - botão principal de microfone;
> - painel expansível durante uma conversa;
> - transcrição compacta;
> - histórico acessível sob demanda.
> 
> Não adotar um padrão visual novo sem verificar os componentes existentes.
> 
> ### Elementos mínimos
> 
> - entrada de texto;
> - botão de voz;
> - indicação de escuta;
> - transcrição em tempo real ou após a fala;
> - indicação de processamento;
> - indicação de execução de ferramenta;
> - resultado;
> - erro recuperável;
> - cancelamento;
> - possibilidade de editar o texto reconhecido;
> - confirmação de ações sensíveis.
> 
> A tela não deve permanecer ocupada por uma área vazia gigantesca quando nenhuma conversa estiver em andamento.
> 
> ## Fluxo de voz
> 
> Melhorar a experiência de voz em português brasileiro.
> 
> Antes de substituir provedores, diagnosticar:
> 
> - qualidade atual do reconhecimento;
> - latência;
> - ruído;
> - pontuação;
> - interrupções;
> - pronúncia da resposta;
> - voz selecionada;
> - taxa de amostragem;
> - processamento no cliente ou servidor;
> - suporte real dos provedores configurados.
> 
> Separar claramente:
> 
> - modelo de linguagem;
> - speech-to-text;
> - text-to-speech.
> 
> Não assumir que o modelo chamado “OpenAI DeepSeek Flash” oferece voz nativa. Inspecionar a configuração e identificar quais serviços executam cada etapa.
> 
> ### Comportamentos obrigatórios
> 
> - permitir iniciar e interromper a captura;
> - apresentar transcrição antes de ações críticas;
> - suportar correção do comando;
> - evitar executar comandos parcialmente reconhecidos;
> - usar limiar de confiança quando suportado;
> - permitir fallback para texto;
> - impedir múltiplas execuções da mesma fala;
> - permitir cancelar uma execução em andamento;
> - retornar feedback visual e sonoro;
> - tratar perda de conexão;
> - não enviar áudio indefinidamente;
> - apagar buffers temporários quando não forem mais necessários;
> - não registrar áudio ou transcrições sem uma política explícita.
> 
> Avaliar suporte a:
> 
> - push-to-talk;
> - interrupção da resposta;
> - redução de ruído;
> - detecção de silêncio;
> - streaming;
> - vozes alternativas;
> - velocidade de fala configurável.
> 
> Não implementar wake word permanente sem analisar privacidade, consumo e consentimento.
> 
> ## Comandos de voz para cards, tarefas e ferramentas
> 
> Permitir que o usuário utilize voz para:
> 
> - criar tarefas;
> - atualizar tarefas;
> - concluir tarefas;
> - abrir cards;
> - navegar no Cockpit;
> - abrir ferramentas;
> - abrir projetos;
> - consultar o estado de projetos;
> - adicionar uma ferramenta ao catálogo;
> - solicitar resumos;
> - iniciar Claude Code no projeto solicitado.
> 
> Criar uma camada de intenção estruturada. Não executar diretamente o texto reconhecido como comando de terminal.
> 
> Cada intenção deve possuir:
> 
> - nome;
> - parâmetros;
> - validação;
> - ferramenta responsável;
> - nível de risco;
> - necessidade de confirmação;
> - resultado esperado;
> - mensagem de erro;
> - log de auditoria seguro.
> 
> Exemplos conceituais:
> 
> - `open_tool`;
> - `open_project`;
> - `create_task`;
> - `complete_task`;
> - `show_card`;
> - `refresh_card`;
> - `summarize_project`;
> - `launch_claude_code`.
> 
> Utilize os padrões de nomenclatura do projeto em vez de copiar esses nomes obrigatoriamente.
> 
> ### Adição de ferramentas por voz
> 
> Quando o usuário pedir para adicionar uma ferramenta:
> 
> - coletar nome, tipo e forma de abertura;
> - validar se a ferramenta existe;
> - não aceitar comandos arbitrários sem validação;
> - registrar a ferramenta em um catálogo estruturado;
> - permitir revisão antes de salvar;
> - atribuir permissões;
> - permitir editar ou remover posteriormente;
> - impedir duplicidade;
> - não armazenar segredos no registro da ferramenta.
> 
> Ferramentas que executem comandos devem utilizar templates ou executores validados, nunca concatenação direta de fala em shell.
> 
> ## Integração com Claude Code no WSL Ubuntu
> 
> Tratar a expressão “Cloud Code” como referência ao Claude Code da Anthropic.
> 
> Quando o usuário solicitar algo como:
> 
> - “abra o Claude”;
> - “abra o Claude Code”;
> - “abra o projeto X no Claude”;
> - “inicie o Claude no projeto X”;
> 
> o sistema deve:
> 
> 1. identificar o projeto solicitado;
> 2. localizar o projeto dentro das raízes autorizadas do WSL;
> 3. validar que o caminho pertence à allowlist;
> 4. abrir ou reutilizar uma sessão no WSL Ubuntu;
> 5. definir o diretório de trabalho correto;
> 6. iniciar o Claude Code dentro desse workspace;
> 7. retornar confirmação ao Cockpit;
> 8. apresentar erro claro quando o projeto ou executável não for encontrado.
> 
> Não hardcodar:
> 
> - nome da distribuição WSL;
> - caminho do usuário;
> - caminho do executável;
> - aplicativo de terminal;
> - comando de inicialização.
> 
> Descobrir os valores existentes ou torná-los configuráveis.
> 
> ### Segurança da execução
> 
> - não interpolar diretamente a transcrição em comandos;
> - validar nomes de projetos;
> - resolver o caminho real antes da execução;
> - bloquear path traversal;
> - bloquear caminhos fora das raízes permitidas;
> - não executar com privilégio administrativo;
> - não utilizar `sudo` automaticamente;
> - solicitar confirmação para comandos destrutivos;
> - aplicar timeout;
> - permitir cancelamento;
> - registrar ação, projeto, horário e resultado sem registrar segredos;
> - impedir abertura duplicada acidental de várias sessões;
> - não expor tokens do Claude Code na interface.
> 
> ## Acesso aos projetos no WSL
> 
> O assistente deve poder ler e analisar projetos armazenados nas duas raízes descritas pelo usuário como:
> 
> - área pessoal sob `home/Usuário Exemplo/Pessoal`;
> - área Corp sob `home/Usuário Exemplo/Corp`.
> 
> Os caminhos exatos devem ser descobertos e confirmados no ambiente WSL. Não assumir espaços, capitalização, nome do usuário ou estrutura final.
> 
> Armazenar as raízes autorizadas em configuração local segura.
> 
> ### Modelo de permissão
> 
> Atender ao objetivo de acesso amplo aos projetos, mas não conceder acesso irrestrito a todo o sistema operacional.
> 
> Aplicar:
> 
> - allowlist de raízes;
> - leitura por padrão;
> - escrita somente quando necessária;
> - confirmação para alterações relevantes;
> - confirmação obrigatória para exclusões, resets, instalações ou comandos destrutivos;
> - isolamento por projeto;
> - auditoria;
> - revogação de acesso;
> - exclusões configuráveis.
> 
> Não ler ou enviar automaticamente:
> 
> - chaves SSH;
> - tokens;
> - credenciais;
> - arquivos de autenticação;
> - arquivos de ambiente com segredos;
> - caches de credenciais;
> - conteúdo fora das raízes autorizadas.
> 
> Respeitar padrões existentes como arquivos de ignore e adicionar uma política própria para dados sensíveis quando necessário.
> 
> ### Descoberta e indexação
> 
> Implementar descoberta incremental dos projetos.
> 
> Para cada projeto, coletar apenas os metadados necessários, como:
> 
> - nome;
> - caminho;
> - tipo de projeto;
> - branch atual, quando aplicável;
> - data da última modificação;
> - documentação principal;
> - status resumido;
> - tecnologias detectadas a partir dos arquivos existentes;
> - tarefas ou observações aprovadas.
> 
> Não indexar repetidamente dependências, builds, caches e arquivos binários.
> 
> Evitar carregar repositórios completos no contexto do modelo.
> 
> Utilizar busca sob demanda e resumos incrementais.
> 
> ## Segundo cérebro
> 
> Criar uma camada de memória estruturada, separando:
> 
> - contexto da conversa atual;
> - preferências do usuário;
> - memória de projetos;
> - tarefas e compromissos;
> - observações aprovadas;
> - conhecimento importado do Obsidian;
> - registros temporários.
> 
> Cada memória persistente deve possuir:
> 
> - origem;
> - data;
> - escopo;
> - projeto relacionado;
> - nível de confiança;
> - possibilidade de revisão;
> - possibilidade de edição;
> - possibilidade de exclusão.
> 
> Não transformar automaticamente toda conversa em memória permanente.
> 
> Antes de salvar uma observação sensível ou pessoal, aplicar a regra de consentimento definida no produto.
> 
> ## Integração com Obsidian
> 
> Investigar a integração com o Obsidian como fonte e possível destino do segundo cérebro.
> 
> Antes da implementação:
> 
> - localizar o vault real;
> - identificar a estrutura atual;
> - verificar convenções de pastas, links, tags e frontmatter;
> - confirmar se o Obsidian está no Windows, WSL ou ambos;
> - identificar conflitos de sincronização;
> - validar encoding e caminhos.
> 
> Implementar por adaptador, sem acoplar todo o segundo cérebro diretamente ao formato do Obsidian.
> 
> ### Primeira etapa recomendada
> 
> - acesso somente leitura;
> - busca de notas;
> - recuperação de contexto;
> - associação de notas a projetos;
> - exibição da fonte;
> - prevenção de duplicidade.
> 
> ### Escrita no Obsidian
> 
> Somente depois de validar a leitura:
> 
> - criar notas por template;
> - atualizar notas autorizadas;
> - preservar frontmatter e links;
> - criar backup ou operação reversível;
> - não sobrescrever conteúdo silenciosamente;
> - solicitar confirmação para mudanças relevantes;
> - registrar a origem da alteração.
> 
> Não armazenar credenciais no vault.
> 
> ## Arquitetura do agente central
> 
> O agente central deve:
> 
> - entender a intenção;
> - consultar memória relevante;
> - elaborar um plano;
> - escolher ferramentas ou skills;
> - solicitar confirmação quando necessário;
> - executar;
> - acompanhar o resultado;
> - apresentar resposta;
> - registrar observações aprovadas.
> 
> O agente central não deve possuir acesso direto e irrestrito a todas as operações.
> 
> Cada ferramenta deve possuir contrato próprio e permissões mínimas.
> 
> ### Registro de ferramentas
> 
> Manter um catálogo com:
> 
> - identificador;
> - descrição;
> - parâmetros;
> - schema de entrada;
> - schema de saída;
> - permissões;
> - risco;
> - timeout;
> - política de confirmação;
> - disponibilidade;
> - ambiente de execução.
> 
> ### Subagentes e skills
> 
> Subagentes devem ser acionados apenas quando agregarem valor, por exemplo:
> 
> - análise de código;
> - pesquisa;
> - resumo de e-mails;
> - planejamento diário;
> - análise de notícias;
> - organização de memória;
> - execução técnica em projeto.
> 
> Aplicar:
> 
> - contexto mínimo necessário;
> - prazo de execução;
> - cancelamento;
> - limite de chamadas;
> - retorno estruturado;
> - observabilidade;
> - isolamento de erros.
> 
> Um subagente não deve receber automaticamente todo o histórico pessoal ou todos os projetos.
> 
> ## Cards do Cockpit
> 
> ### Tarefas
> 
> O card deve utilizar a fonte de tarefas já configurada.
> 
> Apresentar, conforme dados existentes:
> 
> - pendentes;
> - vencidas;
> - prioritárias;
> - próximas tarefas;
> - ação para criar ou concluir.
> 
> ### Briefing do dia
> 
> Consolidar apenas informações autorizadas e disponíveis, como:
> 
> - agenda;
> - tarefas;
> - e-mails relevantes;
> - notícias;
> - observações importantes.
> 
> Exibir fontes ou links para os itens de origem.
> 
> Não fabricar informações quando uma integração não estiver disponível.
> 
> ### Agenda
> 
> Apresentar os próximos compromissos de forma resumida.
> 
> Respeitar:
> 
> - fuso horário;
> - eventos privados;
> - calendários autorizados;
> - conflitos;
> - eventos cancelados;
> - integração não configurada.
> 
> ### E-mails
> 
> Apresentar um resumo dos e-mails conforme a integração atual.
> 
> Diferenciar:
> 
> - e-mails novos;
> - e-mails importantes;
> - itens que exigem ação;
> - falha de sincronização.
> 
> Não enviar, responder, arquivar ou excluir e-mails sem ação explícita e confirmação adequada.
> 
> ### Notícias
> 
> Apresentar resumo com:
> 
> - fonte;
> - título;
> - horário ou data;
> - link;
> - indicação de atualização.
> 
> Evitar duplicidade e deixar claro quando o conteúdo é um resumo gerado por IA.
> 
> ### Morning Jest
> 
> Preservar exatamente esse nome até confirmar no repositório ou nas referências se ele representa:
> 
> - um módulo existente;
> - um resumo matinal;
> - uma integração;
> - um nome de produto.
> 
> Não renomear silenciosamente.
> 
> Implementar o card utilizando a fonte real encontrada. Caso o módulo ainda não exista, documentar o contrato necessário antes de criar conteúdo artificial.
> 
> ## Automações
> 
> Os cards devem ser atualizados automaticamente segundo a estratégia existente ou uma configuração central.
> 
> As automações devem possuir:
> 
> - gatilho;
> - frequência;
> - última execução;
> - próxima execução, quando aplicável;
> - status;
> - retry limitado;
> - timeout;
> - prevenção de duplicidade;
> - execução manual;
> - logs seguros.
> 
> Não criar loops permanentes ou múltiplos schedulers concorrentes.
> 
> ## Critérios de aceitação
> 
> - O Cockpit é a tela inicial padrão.
> - Os seis cards solicitados estão disponíveis no Cockpit.
> - Quatro cards podem ser destacados como principais.
> - Os cards carregam automaticamente.
> - Uma falha em um card não bloqueia os demais.
> - O command field de voz ocupa menos espaço quando inativo.
> - O usuário pode utilizar texto ou voz.
> - A transcrição pode ser revisada antes de ações sensíveis.
> - Tarefas e ferramentas podem ser adicionadas por voz.
> - O usuário pode solicitar a abertura de um projeto no Claude Code.
> - O Claude Code é iniciado no workspace correto dentro do WSL.
> - Caminhos fora das raízes autorizadas são bloqueados.
> - O assistente consegue descobrir e resumir projetos autorizados.
> - Arquivos sensíveis não são indexados automaticamente.
> - A integração com Obsidian é isolada por adaptador.
> - O agente central aciona skills ou subagentes sob demanda.
> - Não é necessário manter 16 agentes permanentemente ativos.
> - Operações destrutivas exigem confirmação.
> - O estado dos cards mostra carregamento, vazio, erro e última atualização.
> - O layout é responsivo e acessível.
> - Autenticação, autorização e segredos permanecem protegidos.
> - O comportamento existente fora do escopo é preservado.
> 
> ## Implementação por fases
> 
> ### Fase 1 — Diagnóstico e arquitetura
> 
> - mapear agentes, ferramentas, integrações e permissões;
> - elaborar ADR;
> - definir contratos;
> - identificar riscos;
> - propor migração incremental;
> - não remover agentes antes dos testes de equivalência.
> 
> ### Fase 2 — Cockpit unificado
> 
> - definir o Cockpit como tela inicial;
> - criar registro configurável de cards;
> - implementar layout responsivo;
> - reduzir a área de comando;
> - preservar referências visuais.
> 
> ### Fase 3 — Dados e automações dos cards
> 
> - conectar fontes existentes;
> - implementar carregamento independente;
> - cache;
> - atualização;
> - estados de erro;
> - observabilidade.
> 
> ### Fase 4 — Voz e intenções
> 
> - separar STT, LLM e TTS;
> - melhorar captura e feedback;
> - implementar intenções estruturadas;
> - adicionar confirmações;
> - criar testes de comandos.
> 
> ### Fase 5 — WSL e Claude Code
> 
> - criar bridge local segura;
> - descobrir distribuição e executável;
> - configurar raízes;
> - validar paths;
> - abrir projetos;
> - auditar ações.
> 
> ### Fase 6 — Projetos e segundo cérebro
> 
> - descoberta incremental;
> - busca sob demanda;
> - resumos de projetos;
> - memória com proveniência;
> - integração inicial read-only com Obsidian.
> 
> ### Fase 7 — Consolidação de agentes
> 
> - converter agentes redundantes em skills;
> - manter agentes separados somente com justificativa;
> - comparar latência, qualidade e custo;
> - remover código antigo apenas após validação.
> 
> Cada fase deve manter o sistema executável e reversível.
> 
> ## Testes obrigatórios
> 
> ### Cockpit
> 
> - rota inicial;
> - renderização dos cards;
> - ordem e destaque;
> - card carregando;
> - card vazio;
> - card com erro;
> - integração não configurada;
> - atualização manual e automática;
> - falha isolada;
> - responsividade;
> - acessibilidade.
> 
> ### Voz
> 
> - captura;
> - cancelamento;
> - transcrição;
> - edição da transcrição;
> - baixa confiança;
> - falha do provedor;
> - fallback para texto;
> - execução única;
> - confirmação;
> - interrupção;
> - proteção contra comando parcial.
> 
> ### Intenções
> 
> - criação de tarefa;
> - conclusão de tarefa;
> - abertura de card;
> - abertura de ferramenta;
> - projeto encontrado;
> - projeto ambíguo;
> - projeto inexistente;
> - parâmetros inválidos;
> - comando sensível;
> - comando não suportado.
> 
> ### WSL e Claude Code
> 
> - distribuição disponível;
> - distribuição indisponível;
> - executável disponível;
> - executável indisponível;
> - caminho permitido;
> - caminho fora da allowlist;
> - path traversal;
> - projeto com espaço no nome;
> - abertura no diretório correto;
> - sessão duplicada;
> - timeout;
> - cancelamento;
> - erro de processo.
> 
> ### Projetos
> 
> - descoberta;
> - exclusões;
> - symlinks;
> - arquivos sensíveis;
> - repositório grande;
> - projeto removido;
> - atualização incremental;
> - múltiplos projetos com o mesmo nome;
> - isolamento entre raízes.
> 
> ### Obsidian
> 
> - vault encontrado;
> - vault não encontrado;
> - leitura;
> - busca;
> - nota inválida;
> - links;
> - frontmatter;
> - prevenção de duplicidade;
> - bloqueio de escrita sem autorização.
> 
> ### Agentes
> 
> - roteamento correto;
> - ferramenta não autorizada;
> - timeout;
> - falha de subagente;
> - cancelamento;
> - contexto mínimo;
> - ausência de vazamento entre projetos;
> - equivalência funcional após consolidação.
> 
> ### Segurança e regressão
> 
> - autenticação;
> - autorização;
> - proteção de segredos;
> - logs;
> - injeção em comandos;
> - injeção em parâmetros de ferramentas;
> - acesso indevido a arquivos;
> - operações destrutivas;
> - fluxos atuais do Aurora/Central.
> 
> Exigir pelo menos 80% de cobertura automatizada no escopo ou arquivos afetados. Manter uma meta superior caso o projeto já a possua.
> 
> Não criar testes artificiais apenas para elevar cobertura.
> 
> ## Validação de desempenho
> 
> - medir tempo de abertura do Cockpit;
> - medir carregamento individual dos cards;
> - evitar bloqueio por integrações lentas;
> - não carregar todos os projetos no contexto;
> - limitar quantidade de arquivos por análise;
> - utilizar indexação incremental;
> - evitar múltiplas instâncias dos mesmos agentes;
> - medir latência de voz;
> - cancelar requisições obsoletas;
> - evitar múltiplos timers;
> - controlar concorrência de ferramentas;
> - reportar consumo e latência antes e depois.
> 
> ## Segurança obrigatória
> 
> - aplicar menor privilégio;
> - utilizar allowlists;
> - validar todos os parâmetros de ferramentas;
> - não executar texto de voz diretamente no shell;
> - não conceder acesso administrativo;
> - não executar `sudo` automaticamente;
> - não acessar todo o diretório home;
> - não indexar segredos;
> - não enviar código a provedores externos sem respeitar a configuração e o consentimento do usuário;
> - não expor tokens no frontend;
> - criptografar ou proteger credenciais conforme o padrão existente;
> - mascarar dados sensíveis nos logs;
> - exigir confirmação para ações destrutivas;
> - permitir cancelar ações;
> - manter trilha de auditoria;
> - permitir revogar integrações e acesso a diretórios.
> 
> ## Comandos de validação
> 
> Antes de escolher comandos, inspecione:
> 
> - package.json;
> - pyproject.toml;
> - composer.json;
> - go.mod;
> - pom.xml;
> - build.gradle;
> - Makefile;
> - Dockerfile;
> - Compose;
> - configurações desktop;
> - CI/CD;
> - documentação do repositório.
> 
> Não invente comandos.
> 
> Execute os comandos oficiais para:
> 
> - lint;
> - formatação;
> - type checking;
> - testes unitários;
> - integração;
> - UI;
> - E2E;
> - cobertura;
> - build;
> - análise estática;
> - Code Smells;
> - duplicação;
> - validação de segurança.
> 
> ## Code quality requirements
> 
> - Evitar um agente central monolítico com lógica de todas as ferramentas.
> - Separar orquestração, ferramentas, memória, voz e interface.
> - Utilizar contratos tipados ou validados.
> - Não duplicar lógica de cards.
> - Não duplicar integração com provedores.
> - Manter adaptadores substituíveis.
> - Limitar responsabilidades de classes e componentes.
> - Evitar métodos longos e condicionais excessivos.
> - Eliminar agentes ou serviços redundantes somente após testes.
> - Tratar timeouts, cancelamentos e retries.
> - Não criar dependências circulares.
> - Não introduzir Code Smells críticos.
> - Não introduzir duplicação relevante.
> - Remover imports e código morto relacionados à alteração.
> - Não adicionar dependências sem justificativa.
> - Não reduzir cobertura.
> - Registrar dívida técnica que não puder ser tratada dentro do escopo.
> 
> ## Restrictions
> 
> - Não manter 16 agentes ativos apenas para preservar a arquitetura anterior.
> - Não remover agentes sem mapear suas responsabilidades.
> - Não misturar STT, LLM e TTS em um único contrato opaco.
> - Não executar comandos de voz diretamente no shell.
> - Não conceder acesso irrestrito ao sistema de arquivos.
> - Não acessar diretórios fora das raízes autorizadas.
> - Não ler ou registrar segredos automaticamente.
> - Não iniciar Claude Code no diretório errado.
> - Não hardcodar distribuição WSL, usuário ou caminhos.
> - Não inventar conteúdo de e-mail, agenda, notícias ou Morning Jest.
> - Não transformar toda conversa em memória permanente.
> - Não sobrescrever notas do Obsidian silenciosamente.
> - Não criar uma tela gigantesca de voz que oculte os cards.
> - Não bloquear o Cockpit quando uma integração falhar.
> - Não alterar autenticação ou autorização.
> - Não ignorar testes com falha.
> - Não apagar testes existentes.
> - Não reduzir cobertura.
> - Não realizar uma reescrita total sem plano incremental e rollback.
> 
> ## Expected output
> 
> Ao concluir, entregue:
> 
> - classificação e complexidade;
> - diagnóstico da arquitetura atual;
> - mapa dos 16 agentes;
> - responsabilidades e sobreposições;
> - ADR com a arquitetura escolhida;
> - agentes mantidos, removidos ou convertidos em skills;
> - diagrama textual dos componentes;
> - fluxo de comando de voz;
> - fluxo de abertura do Claude Code;
> - modelo de permissões;
> - raízes WSL configuradas;
> - estrutura do catálogo de ferramentas;
> - estrutura de memória;
> - estratégia de Obsidian;
> - arquivos alterados;
> - APIs e contratos alterados;
> - componentes do Cockpit;
> - cards implementados;
> - integrações utilizadas;
> - testes criados ou atualizados;
> - comandos executados;
> - resultados dos testes;
> - cobertura;
> - lint;
> - build;
> - Code Smells;
> - duplicação;
> - desempenho;
> - segurança;
> - variáveis de ambiente ou configurações;
> - documentação;
> - passos de validação manual;
> - estratégia de rollout;
> - rollback;
> - riscos residuais;
> - checklist final.
> 
> ## Technical assumptions
> 
> - “Cloud Code” representa Claude Code da Anthropic.
> - O conjunto completo de cards é composto por Tarefas, Briefing, Agenda, E-mails, Notícias e Morning Jest.
> - Quatro desses cards devem receber maior destaque visual, mas todos devem permanecer acessíveis no Cockpit.
> - Os caminhos descritos pelo usuário precisam ser confirmados no WSL antes de serem salvos.
> - O acesso aos projetos deve ser amplo dentro das raízes autorizadas, mas não irrestrito ao sistema operacional.
> - A integração inicial com Obsidian deve priorizar leitura segura.
> - A arquitetura recomendada é um orquestrador central com ferramentas e subagentes sob demanda.
> 
> ## Blocking questions
> 
> Nenhuma pergunta bloqueante antes da inspeção.
> 
> Se as imagens e o código não identificarem quais quatro dos seis cards são os principais, interrompa apenas a definição final da ordem visual e solicite essa decisão. Continue implementando o registro configurável e os seis cards.
> 
> ## Final checklist
> 
> - [ ] O Cockpit é a tela inicial padrão.
> - [ ] Os seis cards estão disponíveis.
> - [ ] Quatro cards principais podem ser configurados.
> - [ ] Os cards carregam automaticamente.
> - [ ] Falhas são isoladas por card.
> - [ ] O command field foi compactado.
> - [ ] Voz e texto funcionam.
> - [ ] Comandos sensíveis exigem confirmação.
> - [ ] Tarefas podem ser criadas por voz.
> - [ ] Ferramentas podem ser cadastradas com validação.
> - [ ] Claude Code abre no workspace correto do WSL.
> - [ ] Apenas caminhos autorizados podem ser acessados.
> - [ ] Path traversal foi bloqueado.
> - [ ] Segredos não são indexados.
> - [ ] O segundo cérebro mantém proveniência.
> - [ ] O Obsidian foi integrado de forma segura.
> - [ ] O agente central aciona subagentes sob demanda.
> - [ ] Agentes redundantes foram identificados.
> - [ ] Testes foram criados ou atualizados.
> - [ ] Todos os testes passam.
> - [ ] A cobertura afetada é de pelo menos 80%.
> - [ ] O lint passa.
> - [ ] O build passa.
> - [ ] Não permanecem Code Smells críticos.
> - [ ] Não foi introduzida duplicação relevante.
> - [ ] Logs não expõem dados sensíveis.
> - [ ] Desempenho e latência foram validados.
> - [ ] Comportamentos fora do escopo foram preservados.
> - [ ] Rollback e migração foram documentados.

### 3.4 Prompt anexado — correção crítica de inicialização, roteamento e voz

Fonte histórica: `/home/user/.codex/attachments/2de7d9dc-6a91-4a17-bd1c-f60861bdb6d1/pasted-text.txt`

> CORREÇÃO CRÍTICA — INICIALIZAÇÃO, ROTEAMENTO DE AGENTES, RECONHECIMENTO DE VOZ E LATÊNCIA
> 
> A implementação atual apresenta quatro problemas críticos:
> 
> 1. Aurora inicia automaticamente o Conselho Diário.
> 2. Aurora não permanece aguardando o comando do usuário.
> 3. O reconhecimento de português e nomes personalizados continua impreciso.
> 4. Depois da transcrição, o sistema frequentemente fica parado sem responder.
> 5. O tempo entre a fala do usuário e o início da resposta está excessivamente alto.
> 6. A voz reproduzida ainda não corresponde à voz configurada para Aurora.
> 
> Não aplique apenas ajustes visuais. Investigue e corrija o fluxo completo:
> 
> microfone
> → captura de áudio
> → STT
> → normalização
> → identificação de intenção
> → seleção de agente
> → chamada ao modelo
> → ferramentas
> → resposta
> → TTS
> → reprodução
> 
> ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
> 
> 1. REMOVER A EXECUÇÃO AUTOMÁTICA DO CONSELHO DIÁRIO
> 
> Aurora não deve executar o Conselho Diário quando:
> 
> - A aplicação for aberta.
> - O cockpit for carregado.
> - O usuário entrar no sistema.
> - Aurora for ativado por palma.
> - Aurora for ativado pelo botão.
> - Aurora for ativado pela barra de espaço.
> - Uma sessão for restaurada.
> - A página for atualizada.
> 
> Localizar e remover qualquer execução automática relacionada a:
> 
> - Conselho Diário.
> - Daily Council.
> - Daily Briefing.
> - Morning Digest.
> - Saudação com resumo automático.
> - Execução automática de agente.
> - Rotina agendada disparada pelo frontend.
> - Efeito executado no carregamento do componente.
> - Mensagem inicial que inicia uma cadeia de agentes.
> 
> Procurar especialmente por:
> 
> - useEffect executado no mount.
> - onLoad.
> - initializeSession.
> - bootstrap.
> - startDailyCouncil.
> - runMorningDigest.
> - defaultAction.
> - initialCommand.
> - autoRun.
> - restoreLastAgent.
> - comandos enviados automaticamente após a conexão de voz.
> 
> O Conselho Diário deve ser executado somente quando o usuário solicitar explicitamente.
> 
> Exemplos válidos:
> 
> - “Aurora, execute o Conselho Diário.”
> - “Aurora, faça meu resumo do dia.”
> - “Quais são minhas prioridades de hoje?”
> - “Inicie meu briefing.”
> - “Me dê o Morning Digest.”
> 
> Não interpretar a simples inicialização da aplicação como uma dessas solicitações.
> 
> ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
> 
> 2. COMPORTAMENTO CORRETO NA INICIALIZAÇÃO
> 
> Ao iniciar, Aurora deve apenas:
> 
> 1. Inicializar os serviços necessários.
> 2. Verificar microfone, STT, modelo e TTS.
> 3. Exibir o HUD no estado pronto.
> 4. Reproduzir o efeito curto de inicialização, quando habilitado.
> 5. Apresentar uma saudação curta.
> 6. Aguardar o comando do usuário.
> 
> Saudação esperada:
> 
> “Aurora online. Como posso ajudar?”
> 
> ou:
> 
> “Todos os sistemas estão prontos. Em que posso ajudar?”
> 
> Não incluir automaticamente:
> 
> - Conselho.
> - Resumo do dia.
> - Agenda.
> - Notícias.
> - Tarefas.
> - Recomendações.
> - Agentes.
> - Briefing.
> - Mensagens pendentes.
> 
> Depois da saudação, entrar no estado:
> 
> idle / awaiting-command
> 
> Aurora deve permanecer nesse estado até o usuário:
> 
> - Tocar no HUD.
> - Pressionar a barra de espaço.
> - Ativar por palma.
> - Digitar um comando.
> - Utilizar um atalho explícito.
> 
> ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
> 
> 3. Aurora COMO ÚNICO PONTO DE INTERAÇÃO
> 
> O usuário sempre deve falar com Aurora.
> 
> Os agentes especializados continuam existindo internamente, mas não devem aparecer como personagens separados na interface principal.
> 
> Fluxo:
> 
> 1. Usuário fala com Aurora.
> 2. Aurora transcreve a solicitação.
> 3. Aurora identifica a intenção.
> 4. Aurora seleciona internamente a especialização adequada.
> 5. O agente ou ferramenta executa a tarefa.
> 6. Aurora consolida e apresenta o resultado.
> 
> Exemplo:
> 
> Usuário:
> “Crie um carrossel para Instagram sobre arquitetura sustentável.”
> 
> Resultado esperado:
> 
> - Identificar intenção de criação de carrossel.
> - Acionar internamente o agente de carrossel ou conteúdo social.
> - Considerar também o contexto de marketing e arquitetura.
> - Não solicitar ao usuário que escolha um agente.
> - Não abrir a lista de 16 agentes.
> - Continuar mostrando apenas Aurora na interface.
> 
> Outro exemplo:
> 
> Usuário:
> “Analise a estrutura deste projeto.”
> 
> Resultado:
> 
> - Identificar contexto técnico.
> - Acionar arquiteto de software.
> - Continuar respondendo como Aurora.
> 
> ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
> 
> 4. ROTEAMENTO POR INTENÇÃO, NÃO APENAS POR PALAVRA EXATA
> 
> Não implementar o roteamento somente com estruturas frágeis como:
> 
> if (text.includes("carrossel")) {
>   runCarouselAgent();
> }
> 
> O roteador deve combinar:
> 
> - Palavras-chave.
> - Sinônimos.
> - Frases equivalentes.
> - Similaridade textual.
> - Similaridade fonética.
> - Contexto da conversa.
> - Histórico recente.
> - Entidades reconhecidas.
> - Ação solicitada.
> - Formato de saída esperado.
> - Classificação semântica.
> 
> Criar um registro central de capacidades.
> 
> Exemplo:
> 
> {
>   "capability": "create_social_carousel",
>   "agent": "carousel_agent",
>   "keywords": [
>     "carrossel",
>     "carousel",
>     "post em sequência",
>     "sequência de cards",
>     "cards para instagram",
>     "slides para instagram",
>     "conteúdo em cards",
>     "publicação em páginas",
>     "post de várias imagens"
>   ],
>   "likelyTranscriptionErrors": [
>     "carro céu",
>     "carrocel",
>     "carrosel",
>     "cara o céu",
>     "carrousel"
>   ],
>   "contexts": [
>     "instagram",
>     "linkedin",
>     "marketing",
>     "redes sociais",
>     "conteúdo"
>   ]
> }
> 
> Exemplos de comandos que devem acionar a mesma capacidade:
> 
> - “Crie um carrossel.”
> - “Faça uns cards para o Instagram.”
> - “Quero uma sequência de publicações.”
> - “Transforme este texto em oito páginas.”
> - “Monte um post em formato de slides.”
> - “Faça uma publicação com várias imagens.”
> - “Crie conteúdo em cards para o LinkedIn.”
> 
> ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
> 
> 5. ROTEADOR HÍBRIDO DE BAIXA LATÊNCIA
> 
> Criar duas etapas de roteamento.
> 
> ETAPA 1 — ROTEAMENTO LOCAL
> 
> Executar imediatamente no backend ou frontend, sem consultar um modelo grande:
> 
> - Normalização.
> - Consulta ao glossário.
> - Correspondência de aliases.
> - Palavras-chave.
> - Regras de alta confiança.
> - Contexto do módulo atual.
> - Comandos diretos conhecidos.
> 
> Exemplos:
> 
> - Abrir agenda.
> - Criar carrossel.
> - Ler e-mails.
> - Abrir tarefas.
> - Executar Conselho Diário.
> - Chamar arquiteto.
> - Criar campanha.
> - Abrir Obra.i.
> - Abrir Claude Code.
> 
> ETAPA 2 — CLASSIFICAÇÃO SEMÂNTICA
> 
> Usar um modelo rápido somente quando a primeira etapa não alcançar confiança suficiente.
> 
> O classificador deve retornar apenas uma estrutura curta:
> 
> {
>   "intent": "create_social_carousel",
>   "agent": "carousel_agent",
>   "confidence": 0.91,
>   "entities": {
>     "platform": "instagram",
>     "topic": "arquitetura sustentável"
>   },
>   "requiresConfirmation": false
> }
> 
> Não utilizar o modelo principal e um prompt enorme somente para decidir qual agente será chamado.
> 
> Não enviar todo o histórico da conversa ao classificador de intenção.
> 
> Enviar somente:
> 
> - Último comando.
> - Poucas mensagens relevantes.
> - Glossário aplicável.
> - Módulo atual.
> - Lista resumida de capacidades.
> 
> ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
> 
> 6. TRATAMENTO DE COMANDOS GENÉRICOS
> 
> Aurora precisa compreender comandos que não utilizem o nome exato de uma funcionalidade.
> 
> Exemplos:
> 
> “Faça uma publicação para amanhã.”
> 
> O sistema deve perguntar somente o que faltar:
> 
> “Para qual rede e sobre qual assunto?”
> 
> “Preciso divulgar este projeto.”
> 
> O sistema deve inferir contexto de marketing e perguntar:
> 
> “Você prefere uma campanha, um post único ou um carrossel?”
> 
> “Quero organizar a semana.”
> 
> O sistema deve inferir planejamento e agenda.
> 
> “Dá uma olhada no código.”
> 
> O sistema deve inferir revisão técnica ou desenvolvimento.
> 
> Não exigir que o usuário saiba o nome interno de cada agente.
> 
> ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
> 
> 7. RECONHECIMENTO EM PORTUGUÊS BRASILEIRO
> 
> Configurar explicitamente português como idioma principal do STT.
> 
> Não depender apenas de detecção automática.
> 
> Configurar conforme o provedor:
> 
> - pt
> - pt-BR
> - language: "pt"
> - locale: "pt-BR"
> 
> Manter suporte a palavras em inglês dentro de frases em português.
> 
> Exemplo:
> 
> “Aurora, abra o Claude Code e analise o projeto Obra.i.”
> 
> A transcrição deve preservar:
> 
> - Aurora.
> - Claude Code.
> - Obra.i.
> 
> Enviar ao transcritor um contexto curto com termos esperados:
> 
> “A conversa ocorre em português brasileiro. Podem ser mencionados Aurora, Obra.i, Claude Code, Cloud Code, Codex, OpenRouter, Personal Command Center, Morning Digest e Conselho Diário. Preserve essas grafias.”
> 
> Não enviar um prompt excessivamente grande para o STT.
> 
> ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
> 
> 8. GLOSSÁRIO E ALIASES DE TRANSCRIÇÃO
> 
> Criar um glossário central e editável.
> 
> Exemplo:
> 
> [
>   {
>     "canonical": "Aurora",
>     "aliases": [
>       "jarves",
>       "jardes",
>       "javis",
>       "já vis"
>     ]
>   },
>   {
>     "canonical": "Obra.i",
>     "aliases": [
>       "obra ai",
>       "obra ia",
>       "obra i",
>       "obra ponto i",
>       "obra aí"
>     ]
>   },
>   {
>     "canonical": "Claude Code",
>     "aliases": [
>       "claude code",
>       "clode code",
>       "claude côde"
>     ]
>   },
>   {
>     "canonical": "Cloud Code",
>     "aliases": [
>       "cloud code",
>       "claud code",
>       "cloudcode"
>     ]
>   },
>   {
>     "canonical": "carrossel",
>     "aliases": [
>       "carrocel",
>       "carrosel",
>       "carro céu",
>       "cara o céu"
>     ]
>   }
> ]
> 
> Separar:
> 
> - Transcrição original.
> - Transcrição normalizada.
> - Entidades identificadas.
> - Intenção interpretada.
> 
> Não sobrescrever ou perder a transcrição original.
> 
> ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
> 
> 9. INVESTIGAR A LATÊNCIA POR ETAPA
> 
> Não afirmar que a lentidão é causada pelo OpenRouter sem medir.
> 
> Adicionar instrumentação completa com um correlationId por interação.
> 
> Registrar os seguintes timestamps:
> 
> - voice_activation_started
> - microphone_ready
> - recording_started
> - recording_stopped
> - audio_blob_ready
> - transcription_request_started
> - transcription_first_result
> - transcription_completed
> - normalization_completed
> - intent_routing_started
> - intent_routing_completed
> - llm_request_started
> - provider_selected
> - first_token_received
> - llm_response_completed
> - tool_execution_started
> - tool_execution_completed
> - tts_request_started
> - first_audio_chunk_received
> - audio_playback_started
> - interaction_completed
> - interaction_failed
> 
> Calcular:
> 
> - Tempo de preparação do microfone.
> - Tempo de gravação.
> - Tempo de upload do áudio.
> - Latência do STT.
> - Latência do roteador.
> - Tempo até o primeiro token.
> - Tempo total da geração.
> - Tempo das ferramentas.
> - Latência do TTS.
> - Tempo total da interação.
> 
> Exibir essas métricas em um painel de diagnóstico, não na tela principal.
> 
> ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
> 
> 10. IDENTIFICAR O PONTO EM QUE O FLUXO TRAVA
> 
> O problema atual apresenta este comportamento:
> 
> 1. O usuário fala.
> 2. O texto aparece abaixo do HUD.
> 3. O sistema não responde.
> 4. O HUD permanece indefinidamente em processamento ou parado.
> 
> Isso não pode continuar acontecendo.
> 
> Depois da transcrição, registrar explicitamente:
> 
> - A transcrição foi enviada ao roteador?
> - Uma intenção foi retornada?
> - Um agente foi selecionado?
> - A chamada ao OpenRouter foi iniciada?
> - Qual modelo foi usado?
> - Qual provedor respondeu?
> - Houve resposta HTTP?
> - O stream foi aberto?
> - Algum token foi recebido?
> - O stream terminou?
> - O TTS foi chamado?
> - O navegador bloqueou a reprodução?
> - Alguma Promise ficou pendente?
> - Algum erro foi capturado e ignorado?
> 
> Remover blocos vazios como:
> 
> catch (error) {}
> 
> Todo erro deve:
> 
> 1. Ser registrado.
> 2. Atualizar o estado do HUD.
> 3. Interromper loaders.
> 4. Liberar microfone e recursos.
> 5. Apresentar uma mensagem compreensível.
> 6. Permitir nova tentativa.
> 
> ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
> 
> 11. MÁQUINA DE ESTADOS SEM TRAVAMENTOS
> 
> Utilizar estados explícitos:
> 
> - booting
> - idle
> - armed
> - listening
> - transcribing
> - routing
> - generating
> - executing-tool
> - synthesizing
> - speaking
> - completed
> - retrying
> - error
> - offline
> 
> Toda transição deve possuir:
> 
> - Evento de entrada.
> - Evento de saída.
> - Timeout.
> - Tratamento de erro.
> - Cancelamento.
> - Retorno seguro ao estado idle.
> 
> Não deixar o sistema preso em:
> 
> - processing
> - loading
> - thinking
> - speaking
> 
> Adicionar um timeout de segurança por estado.
> 
> Exemplo inicial, configurável:
> 
> - Preparação do microfone: 5 segundos.
> - Transcrição: 15 segundos.
> - Roteamento: 5 segundos.
> - Primeiro token do modelo: 12 segundos.
> - Execução simples de ferramenta: 20 segundos.
> - TTS: 10 segundos.
> 
> Ao exceder o tempo:
> 
> 1. Cancelar a operação atual quando possível.
> 2. Registrar a etapa que falhou.
> 3. Tentar fallback controlado.
> 4. Informar o usuário.
> 5. Voltar para idle.
> 
> Mensagem:
> 
> “Estou demorando mais que o esperado. Vou tentar por outra rota.”
> 
> Se o fallback falhar:
> 
> “Não consegui concluir essa solicitação. O problema ocorreu durante a geração da resposta.”
> 
> ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
> 
> 12. STREAMING DE PONTA A PONTA
> 
> Ativar streaming na chamada ao modelo quando o modelo e o provedor suportarem.
> 
> Não esperar a resposta inteira para atualizar a interface.
> 
> Fluxo esperado:
> 
> 1. Enviar comando.
> 2. Abrir stream.
> 3. Receber primeiro token.
> 4. Atualizar o estado para responding.
> 5. Acumular a resposta.
> 6. Iniciar TTS por sentenças ou blocos seguros, quando suportado.
> 7. Finalizar a resposta.
> 
> Tratar corretamente:
> 
> - Eventos SSE.
> - Linhas vazias.
> - Comentários de keep-alive.
> - Evento de conclusão.
> - Erros antes do stream.
> - Erros durante o stream.
> - Cancelamento pelo usuário.
> - Conexão interrompida.
> - Resposta parcial.
> 
> Não interpretar a abertura da conexão HTTP como conclusão bem-sucedida.
> 
> O sistema só deve considerar a geração concluída quando receber o evento final esperado.
> 
> ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
> 
> 13. DIAGNÓSTICO DO OPENROUTER
> 
> Registrar para cada solicitação:
> 
> - Modelo solicitado.
> - Modelo efetivamente utilizado.
> - Provedor escolhido.
> - Tempo até o primeiro token.
> - Tokens por segundo.
> - Número de tentativas.
> - Fallbacks realizados.
> - Código HTTP.
> - Tipo de erro.
> - Mensagem do erro.
> - Rate limit.
> - Timeout.
> - Créditos insuficientes.
> - Duração total.
> - Quantidade de tokens enviados.
> - Tamanho do histórico enviado.
> 
> Verificar também:
> 
> - Se a chave possui créditos.
> - Se existe limite configurado na chave.
> - Se o sistema está recebendo 429.
> - Se está recebendo 402.
> - Se está recebendo 408.
> - Se está recebendo 502 ou 503.
> - Se o modelo selecionado está disponível.
> - Se o prompt é excessivamente grande.
> - Se todo o histórico é enviado em cada interação.
> - Se existe fallback passando por vários provedores.
> - Se ferramentas estão sendo chamadas em sequência sem necessidade.
> 
> Não expor a chave do OpenRouter no frontend ou nos logs.
> 
> ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
> 
> 14. OTIMIZAÇÃO DE ROTEAMENTO NO OPENROUTER
> 
> Criar configurações de estratégia:
> 
> - balanced
> - low-latency
> - high-quality
> - low-cost
> 
> Para conversação por voz, utilizar inicialmente:
> 
> low-latency
> 
> Avaliar preferências de provedor para:
> 
> - Priorizar menor latência.
> - Priorizar maior throughput.
> - Evitar provedores historicamente lentos.
> - Permitir fallback controlado.
> - Limitar a quantidade de tentativas.
> - Evitar uma cadeia longa de fallbacks silenciosos.
> 
> Não desabilitar fallbacks globalmente sem testes.
> 
> Para o modo de voz:
> 
> - Priorizar um modelo rápido para roteamento.
> - Utilizar um modelo equilibrado para respostas simples.
> - Reservar modelos de raciocínio mais lentos para tarefas complexas.
> - Não utilizar o modelo mais pesado para saudações, navegação ou comandos simples.
> 
> Exemplo:
> 
> “Abra minhas tarefas.”
> 
> Não precisa passar por um modelo de raciocínio complexo.
> 
> “Revise toda a arquitetura do projeto e proponha uma migração.”
> 
> Pode utilizar um modelo mais avançado.
> 
> ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
> 
> 15. EVITAR PROMPTS E HISTÓRICOS EXCESSIVOS
> 
> Auditar o payload enviado ao modelo.
> 
> Verificar se estão sendo enviados desnecessariamente:
> 
> - Todos os 16 agentes.
> - Descrição completa de cada agente.
> - Histórico completo da sessão.
> - Dados de todos os painéis.
> - Todas as tarefas.
> - Todos os compromissos.
> - Notícias completas.
> - Logs internos.
> - Prompts duplicados.
> - Instruções repetidas.
> 
> Enviar apenas o contexto necessário para a intenção atual.
> 
> Criar uma etapa de seleção de contexto:
> 
> - Últimas mensagens relevantes.
> - Agente selecionado.
> - Entidades mencionadas.
> - Ferramentas necessárias.
> - Dados indispensáveis.
> 
> Não enviar a definição completa de todos os agentes em toda interação.
> 
> ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
> 
> 16. NÃO DEIXAR A TRANSCRIÇÃO PARADA NA INTERFACE
> 
> A transcrição do usuário não deve ficar indefinidamente abaixo do HUD sem resposta.
> 
> Durante o fluxo, mostrar apenas estados curtos:
> 
> - Ouvindo…
> - Entendi: “criar um carrossel”.
> - Preparando…
> - Executando…
> - Respondendo…
> 
> Se ocorrer falha:
> 
> “Entendi seu comando, mas não consegui gerar a resposta.”
> 
> Disponibilizar:
> 
> - Tentar novamente.
> - Editar comando.
> - Enviar como texto.
> - Abrir diagnóstico.
> 
> Após uma interação concluída, a transcrição pode desaparecer da área principal ou ser enviada ao histórico recolhível.
> 
> ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
> 
> 17. CORRIGIR A VOZ E O FALLBACK DE TTS
> 
> Identificar qual provedor está realmente sendo usado.
> 
> Registrar:
> 
> - Provedor configurado.
> - Voz configurada.
> - Voz efetivamente utilizada.
> - Idioma.
> - Motivo do fallback.
> - Tempo de síntese.
> - Erros de reprodução.
> 
> Não realizar fallback silencioso para a primeira voz do navegador.
> 
> Quando o provedor principal falhar:
> 
> 1. Registrar a falha.
> 2. Utilizar a voz secundária configurada.
> 3. Informar discretamente que o modo alternativo está ativo.
> 4. Não alterar permanentemente a configuração do usuário.
> 
> Adicionar um painel de teste:
> 
> - Reproduzir voz principal.
> - Reproduzir fallback.
> - Mostrar nome do provedor.
> - Mostrar nome da voz.
> - Mostrar idioma.
> - Mostrar latência.
> - Mostrar erro ocorrido.
> 
> Frase de teste:
> 
> “Aurora online. Todos os sistemas estão operacionais. Como posso ajudar?”
> 
> A voz deve pronunciar corretamente:
> 
> - Aurora.
> - Obra.i.
> - Claude Code.
> - Cloud Code.
> - Codex.
> - OpenRouter.
> 
> ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
> 
> 18. MODO DE DIAGNÓSTICO
> 
> Criar um modo de diagnóstico ativável pelas configurações.
> 
> Mostrar uma linha temporal:
> 
> 00 ms — Ativação recebida
> 180 ms — Microfone preparado
> 2.840 ms — Gravação concluída
> 3.920 ms — Transcrição concluída
> 3.940 ms — Intenção identificada
> 4.120 ms — Solicitação enviada ao modelo
> 5.880 ms — Primeiro token recebido
> 8.420 ms — Resposta concluída
> 8.570 ms — TTS iniciado
> 9.300 ms — Áudio reproduzido
> 
> Também mostrar:
> 
> - Transcrição original.
> - Transcrição normalizada.
> - Intenção.
> - Confiança.
> - Agente escolhido.
> - Modelo.
> - Provedor.
> - Erro.
> - Fallback.
> - Tempo total.
> 
> Não mostrar dados sensíveis, chaves ou tokens de autenticação.
> 
> ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
> 
> 19. TESTES OBRIGATÓRIOS
> 
> Testar os seguintes fluxos:
> 
> INICIALIZAÇÃO
> 
> - Abrir a aplicação.
> - Confirmar que o Conselho Diário não inicia.
> - Confirmar que Aurora pergunta como pode ajudar.
> - Confirmar que permanece aguardando.
> 
> CARROSSEL
> 
> Falar:
> 
> “Aurora, crie um carrossel para Instagram.”
> 
> Esperado:
> 
> - Reconhecer “carrossel”.
> - Selecionar agente adequado.
> - Perguntar somente dados ausentes.
> - Não mostrar lista de agentes.
> 
> VARIAÇÕES
> 
> - “Faça cards para Instagram.”
> - “Quero uma sequência de posts.”
> - “Transforme isso em oito slides.”
> - “Faça uma publicação com várias páginas.”
> - “Monte um conteúdo para passar para o lado.”
> 
> Todas devem ser associadas à capacidade de carrossel quando o contexto indicar redes sociais.
> 
> PORTUGUÊS E NOMES
> 
> - “Abra o Obra.i.”
> - “Abra o Claude Code.”
> - “Abra o Cloud Code do Google.”
> - “Use o Codex.”
> - “Execute o Conselho Diário.”
> 
> LATÊNCIA
> 
> Medir pelo menos:
> 
> - Dez comandos simples.
> - Dez comandos com ferramenta.
> - Cinco comandos complexos.
> - Cinco erros simulados.
> - Cinco timeouts simulados.
> 
> Comparar:
> 
> - Tempo até a transcrição.
> - Tempo até o primeiro token.
> - Tempo até a primeira reprodução de voz.
> - Tempo total.
> 
> ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
> 
> 20. CRITÉRIOS DE ACEITE
> 
> A correção será considerada concluída quando:
> 
> - Aurora não executar o Conselho Diário automaticamente.
> - Aurora iniciar perguntando como pode ajudar.
> - Aurora permanecer aguardando comandos.
> - Nenhum agente for executado sem intenção identificada.
> - Solicitações de carrossel acionarem o agente correto internamente.
> - Frases genéricas também puderem ser classificadas.
> - Erros comuns de transcrição forem normalizados.
> - Português brasileiro estiver configurado explicitamente.
> - A transcrição não ficar parada sem resposta.
> - Todo estado possuir timeout e saída segura.
> - O sistema informar quando uma etapa falhar.
> - A chamada ao modelo utilizar streaming quando disponível.
> - O tempo até o primeiro token for registrado.
> - O provedor efetivamente utilizado for registrado.
> - Fallbacks forem registrados.
> - A causa da lentidão puder ser identificada por etapa.
> - A voz efetivamente reproduzida for identificável.
> - O fallback de voz não ocorrer silenciosamente.
> - O sistema sempre retornar ao estado idle depois de sucesso, erro ou cancelamento.
> 
> Antes de fazer mudanças, apresente:
> 
> 1. Onde o Conselho Diário está sendo iniciado automaticamente.
> 2. Qual provedor de STT está ativo.
> 3. Qual provedor e voz de TTS estão ativos.
> 4. Qual modelo está sendo chamado pelo OpenRouter.
> 5. Se a resposta utiliza streaming.
> 6. Em qual etapa o fluxo está travando.
> 7. Tempo atual de cada etapa.
> 8. Plano de correção.
> 
> Depois, implemente as correções e apresente um comparativo de latência antes e depois.

## 4. Uso deste registro

- Transformar cada pedido em requisito verificável antes de afirmar conclusão.
- Manter decisões substituídas como histórico, sem reintroduzir padrões inseguros.
- Atualizar este documento quando o proprietário fornecer um novo prompt estrutural.
- Vincular resultados e ADRs relevantes aos requisitos correspondentes.

## 5. Prompts derivados para apresentação pública

O conjunto solicitado de oito roteiros verticais para Instagram, baseado nas
funcionalidades implementadas e no posicionamento de `@example-user`, está em
[`prompts/instagram-video-series.md`](../../prompts/instagram-video-series.md).
Os roteiros usam identidade audiovisual original e não incorporam voz, música,
personagem ou marca protegida de terceiros.
