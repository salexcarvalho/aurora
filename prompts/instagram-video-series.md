# Série de 8 vídeos — construção do assistente pessoal de IA

Prompts preparados para o perfil `@example-user`, com foco em IA e
desenvolvimento de software, crescimento de audiência e autoridade. Eles podem
ser usados em geradores como CapCut, Pippit, Creatify ou Clipify. Como “Cupify”
não foi identificado com segurança, o texto não depende de uma ferramenta
específica.

## Arquivos individuais para compartilhamento

1. [`01-centro-de-comando-pessoal.md`](instagram-video-series/01-centro-de-comando-pessoal.md)
2. [`02-interface-de-voz.md`](instagram-video-series/02-interface-de-voz.md)
3. [`03-arquitetura-multiagente.md`](instagram-video-series/03-arquitetura-multiagente.md)
4. [`04-morning-digest.md`](instagram-video-series/04-morning-digest.md)
5. [`05-windows-wsl-vscode.md`](instagram-video-series/05-windows-wsl-vscode.md)
6. [`06-fallback-multimodelo.md`](instagram-video-series/06-fallback-multimodelo.md)
7. [`07-second-brain.md`](instagram-video-series/07-second-brain.md)
8. [`08-analista-instagram.md`](instagram-video-series/08-analista-instagram.md)

## Direção comum da série

- Formato vertical 9:16, 1080 × 1920, entre 25 e 35 segundos.
- Ritmo rápido, cortes a cada 1,5–2,5 segundos e legendas grandes em pt-BR.
- Usar capturas reais do projeto sempre que o prompt indicar a interface.
- Identidade visual original: azul profundo, ciano, verde de estado e detalhes
  âmbar; HUD sofisticado, sem personagens, armaduras, logos ou cenas de filmes.
- Trilha eletrônica original e discreta; narração com voz própria ou
  devidamente licenciada. Não imitar ator ou personagem protegido.
- Encerrar com `@example-user` e apenas uma ação principal por vídeo.

## 1. Eu construí meu próprio centro de comando

```text
Crie um Reel vertical 9:16 de 30 segundos, em português brasileiro, com estética
tecnológica cinematográfica original. Comece com tela preta e o gancho em letras
grandes: “E se o seu computador entendesse sua rotina inteira?”. Corte para uma
captura real do meu painel imersivo de assistente pessoal, mostrando o núcleo de
voz animado, tarefas e sinais do sistema. Mostre rapidamente três ações reais:
consultar agenda, resumir e-mails importantes e abrir uma ferramenta de
desenvolvimento. Narração: “Eu estou construindo um centro de comando pessoal
que reúne voz, inteligência artificial e automações em uma única interface. Ele
não é só um chatbot: entende contexto, escolhe ferramentas e acompanha o que
preciso fazer.” Use zooms suaves, linhas de HUD ciano e legendas sincronizadas.
Feche com: “Qual tarefa você delegaria primeiro?” e CTA visual “Comente aqui”.
Não invente funcionalidades e não use referências visuais ou sonoras de filmes.
```

## 2. A conversa começa por voz

```text
Produza um Reel vertical 9:16 de 25 segundos demonstrando o fluxo de voz do meu
assistente. Abra com o gancho: “Eu parei de clicar para começar a trabalhar”.
Mostre duas palmas, o núcleo luminoso despertando e a frase original na tela:
“Olá, Usuário. Como posso ajudar hoje?”. Em seguida, mostre a onda de áudio reagir
à minha voz e os estados “ouvindo”, “processando” e “respondendo”, um por vez.
Narração: “A ativação é local, a interface reage à frequência da voz e o sistema
impede que o próprio áudio volte para o microfone. Parece simples, mas resolver
eco, silêncio e latência foi a parte difícil.” Inclua uma comparação visual
rápida “antes: ruído e atrasos / agora: VAD, STT local e voz aquecida”. Feche com
“Quer que eu mostre como implementei?” e CTA “Envie ‘VOZ’ por DM”. Use somente
efeitos e voz licenciados; não imite personagens ou atores.
```

## 3. Um conselho de agentes, sem desperdício de tokens

```text
Crie um Reel vertical 9:16 de 30 segundos sobre arquitetura multiagente. Gancho:
“16 agentes pensando ao mesmo tempo seria genial — e caro.” Mostre um diagrama
animado original em que um orquestrador central recebe uma solicitação e aciona
apenas especialistas relevantes: estratégia, projetos, arquitetura, qualidade,
marketing, segurança, pesquisa e automação. Narração: “Eu reorganizei meus
agentes por responsabilidade, limite de chamadas e contrato de saída. O
orquestrador decide quem precisa participar; os demais continuam visíveis, mas
não gastam tokens sem necessidade.” Mostre selos “timeout”, “budget”, “fallback”
e “quality gate”. Termine com a pergunta “Você prefere um agente generalista ou
uma equipe especializada?” e CTA “Compartilhe com quem está criando agentes”.
Não use nomes, símbolos ou personagens de franquias; use funções profissionais.
```

## 4. Meu resumo diário em menos de um minuto

```text
Gere um Reel 9:16 de 30 segundos apresentando o Morning Digest do meu assistente
pessoal. Gancho: “Antes de abrir cinco aplicativos, eu recebo isto.” Mostre cards
separados e legíveis de agenda, e-mails de ação, notícias, clima e foco do Second
Brain. Use dados fictícios claramente marcados como demonstração ou capture
dados reais com informações pessoais ocultadas. Narração: “O sistema consolida
minha agenda, separa e-mails em ação, informação e ruído, seleciona manchetes e
combina tudo com meu foco atual. Se a IA falhar, ainda existe um resumo local.”
Anime os cards entrando na ordem da narração e mostre o botão de ouvir. Final:
“O que não poderia faltar no seu resumo da manhã?” com CTA “Salve para montar o
seu”. Não reproduza conteúdo integral de notícias nem dados confidenciais.
```

## 5. Abrindo VS Code no Windows e trabalhando no Ubuntu

```text
Crie um Reel técnico vertical 9:16 de 35 segundos. Comece com: “Windows de um
lado, Ubuntu do outro — e uma ordem por voz.” Mostre um comando falado para abrir
um projeto, uma confirmação de segurança, o Windows Terminal iniciando o WSL e o
VS Code conectado ao ambiente Ubuntu. Depois mostre a ferramenta de nuvem sendo
aberta dentro do contexto correto. Narração: “O desafio não era chamar um
executável. Era resolver caminhos Windows e Linux, escolher a distribuição,
controlar processos e recuperar quando um comando falha. Por isso criei uma
camada de execução com allowlist, timeout, confirmação e logs sanitizados.” Use
legendas com os termos “PowerShell”, “WSL”, “Ubuntu” e “VS Code”. Termine com
“Quer o diagrama desse fluxo?” e CTA “Comente ‘WSL’”. Não exiba tokens, caminhos
pessoais, e-mails ou segredos na gravação.
```

## 6. Uma IA caiu; o sistema continuou

```text
Produza um Reel vertical 9:16 de 28 segundos sobre roteamento de modelos. Gancho:
“Seu aplicativo para quando uma API fica fora do ar?”. Mostre um painel original
com provedor principal, modelo alternativo, timeout e limite de custo. Simule uma
falha 429 no provedor principal e anime o roteador seguindo para o fallback até
receber resposta. Narração: “Meu assistente não conhece uma única IA. Ele usa um
contrato compatível para alternar entre provedores, respeita tentativas, tokens,
latência e orçamento, e mostra a causa da falha sem revelar credenciais.” Exiba
nomes de provedores apenas como texto de compatibilidade, sem logos. Finalize com
“Resiliência também faz parte da experiência de IA” e CTA “Compartilhe com um
desenvolvedor que ainda depende de um único modelo”.
```

## 7. O Second Brain que não vira depósito de notas

```text
Crie um Reel 9:16 de 30 segundos com o gancho: “Guardar tudo não é ter memória.”
Mostre uma captura real e anonimizada do grafo do Second Brain, com projetos,
decisões, tarefas e aprendizados se conectando ao núcleo. Narração: “Eu separei
memória de trabalho, memória de curto prazo e conhecimento permanente. Cada
agente recebe só o contexto necessário, com limites claros, e as decisões
importantes ficam documentadas para a próxima sessão.” Faça a câmera percorrer
três conexões do grafo e transforme-as em uma resposta contextual do assistente.
Inclua os selos “contexto relevante”, “menos tokens” e “histórico preservado”.
Feche com: “Seu sistema lembra ou apenas acumula?” e CTA “Salve este conceito”.
Não mostrar notas pessoais, credenciais ou conteúdo confidencial.
```

## 8. O analista que avalia meus próprios Reels

```text
Gere um Reel vertical 9:16 de 35 segundos encerrando a série. Gancho: “Este vídeo
vai alimentar o sistema que escolhe o meu próximo vídeo.” Mostre o módulo de
análise de Instagram recebendo métricas reais inseridas por mim, comparando
formatos por mediana e criando um relatório semanal. Narração: “Em vez de raspar
o Instagram ou perseguir métricas de vaidade, eu registro alcance, retenção,
compartilhamentos, comentários e DMs. O sistema compara conteúdos equivalentes
e indica quais temas geram autoridade e conversa de verdade.” Mostre os quatro
indicadores principais e uma recomendação de pauta, sem prometer viralização.
Termine em efeito de loop voltando ao primeiro frame: “Qual dos oito bastidores
você quer ver completo?” CTA principal: “Mande o número por DM”. Exiba
`@example-user` e preserve dados de seguidores e mensagens privadas.
```
