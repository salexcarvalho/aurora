# ADR 0018 — Inicialização explícita, roteamento híbrido e streaming real

**Status:** Aceito  
**Data:** 2026-07-19

## Contexto

O modo imersivo iniciava fluxos de alto custo durante o boot, confundia a
identidade visível do Aurora com a do especialista selecionado e podia ficar em
silêncio quando uma intenção não era reconhecida. O SSE entregava progresso do
job, mas o texto do provedor só aparecia depois de a geração terminar. STT,
roteamento, ferramentas e TTS também não compartilhavam um prazo total nem uma
linha do tempo correlacionada.

## Decisão

1. O boot apenas verifica Core, STT, TTS e capacidade de microfone. Clique ou
   barra de espaço ativa o canal e produz a saudação curta “Aurora online. Como
   posso ajudar?”. Conselho Diário e Morning Digest exigem intenção explícita.
2. O roteamento é híbrido: regras locais de alta confiança primeiro; roteador
   semântico compacto e com JSON estrito somente para baixa confiança; Aurora
   como fallback final. Conversa genérica não aciona todos os especialistas.
3. O especialista permanece interno ao plano. A identidade visual e vocal
   pública continua Aurora, com o agente interno exposto somente no diagnóstico.
4. Provedores OpenAI-compatible usam streaming SSE real. `first_token_ms`,
   duração, tokens, tentativas, fallback, status HTTP e estratégia são
   propagados e persistidos sem conteúdo sensível.
5. Cada interação recebe correlação e estados explícitos. Os limites padrão são
   microfone 5 s, STT 15 s, roteamento 5 s, primeiro token 12 s, ferramenta
   20 s, TTS 10 s e parede total 120 s. O usuário pode cancelar frontend e job
   backend; a interface volta a `idle` depois de sucesso, erro ou cancelamento.
6. O glossário fonético é editável e normaliza somente para interpretação. A
   transcrição original permanece intacta. Ambiguidades ainda não resolvidas
   geram pergunta de esclarecimento, nunca execução especulativa.
7. A estratégia de voz é `low-latency`; operações comuns continuam em
   `balanced`. Todo acesso a modelo segue por `services/llm.py` e pelo cofre
   multi-provider existente.
8. O STT local usa segmentos guiados por atividade de voz, com teto de seis
   segundos e fechamento após silêncio. Segmentos interrompidos para TTS ou
   cancelamento são descartados; hesitações isoladas como “um/hum/ahn” não são
   roteadas como comandos.
9. O perfil local `aurora` separa a identidade do orquestrador do perfil de
   publicação `neutral`. A voz principal usa o modelo Piper Cadu instalado,
   sem alegar exclusividade ou clonagem.

## Segurança e privacidade

- Nenhuma sessão de navegador, cookie ou credencial de CLI é reutilizada.
- Logs e eventos contêm IDs, métricas e erros saneados, nunca tokens, prompts
  completos ou áudio.
- Texto reconhecido não vira shell nem ferramenta sem passar pelos contratos e
  confirmações existentes.
- O modo diagnóstico é opt-in e não altera a política de autorização.

## Consequências

- A ativação é previsível e não consome LLM sem ordem do usuário.
- O usuário vê texto parcial antes do fim da resposta e consegue cancelar jobs.
- O roteador semântico adiciona uma chamada curta apenas quando as regras locais
  não possuem confiança suficiente.
- Latências de rede continuam variáveis, mas agora são visíveis, limitadas e
  atribuídas ao estágio correto.
- O fallback de voz do navegador continua dependente de suporte e permissão do
  sistema operacional, porém deixa de ser silencioso.
- A tela imersiva não contém editor manual de transcrição nem cards redundantes
  da identidade; comandos de texto permanecem disponíveis no Cockpit completo.
