import { describe, expect, it } from "vitest";
import { REMOVED_PATHS } from "../config/removedRoutes";
import { ROUTES } from "../config/routes";
import { routesPanelToAurora, routesVoiceToAurora } from "./auroraRouting";
import { classifyApprovalReply, classifyVoiceCommand, isSpokenEcho } from "./voiceIntents";
import type { Agent } from "../types";

const agents = [
  {
    id: "pilar",
    name: "Pilar",
    role: "Arquitetura",
    color: "red-gold",
    enabled: true,
    order: 3,
  },
  {
    id: "bussola",
    name: "Bússola",
    role: "Estratégia",
    color: "slate",
    enabled: true,
    order: 1,
  },
  {
    id: "eco",
    name: "Eco",
    role: "Redes Sociais",
    color: "red-blue",
    enabled: true,
    order: 6,
  },
  {
    id: "engrenagem",
    name: "Engrenagem",
    role: "Automações Pequenas",
    color: "red-black",
    enabled: true,
    order: 15,
  },
] satisfies Agent[];

describe("classifyVoiceCommand", () => {
  it("starts a briefing when Bússola is explicitly activated", () => {
    expect(
      classifyVoiceCommand("Ativar Bússola para trazer as atividades", agents)
    ).toMatchObject({
      kind: "briefing",
      targetAgentId: "bussola",
    });
  });

  it("lists open tasks when the user asks for tasks", () => {
    expect(classifyVoiceCommand("Aurora, listar minhas tarefas", agents)).toMatchObject({
      kind: "tasks",
    });
  });

  it("targets Eco when requested by name", () => {
    expect(
      classifyVoiceCommand("Eco, o que voce tem para fazer hoje?", agents)
    ).toMatchObject({
      kind: "briefing",
      targetAgentId: "eco",
    });
  });

  it("routes Eco by name even with the wake word in the sentence", () => {
    expect(classifyVoiceCommand("Aurora, acionar Eco", agents)).toMatchObject({
      kind: "briefing",
      targetAgentId: "eco",
    });
  });

  it("routes Engrenagem by name even with the wake word in the sentence", () => {
    expect(classifyVoiceCommand("Aurora, acionar Engrenagem", agents)).toMatchObject({
      kind: "briefing",
      targetAgentId: "engrenagem",
    });
  });

  it("activates an agent mode even without a generic briefing trigger", () => {
    expect(classifyVoiceCommand("modo Eco", agents)).toMatchObject({
      kind: "briefing",
      targetAgentId: "eco",
    });
  });

  it("creates a task for an agent", () => {
    expect(
      classifyVoiceCommand("Adicionar tarefa para Bússola revisar prioridades", agents)
    ).toMatchObject({
      kind: "createTask",
      targetAgentId: "bussola",
      title: "revisar prioridades",
    });
  });

  it("opens a requested website", () => {
    expect(classifyVoiceCommand("abrir site exemplo.com", agents)).toMatchObject({
      kind: "openUrl",
      url: "https://exemplo.com",
    });
  });

  it("opens an internal Aurora view", () => {
    expect(classifyVoiceCommand("abrir tela de tarefas", agents)).toMatchObject({
      kind: "openView",
      path: "/tasks",
    });
  });

  it("abre a tela de Clima", () => {
    expect(classifyVoiceCommand("abrir tela de clima", agents)).toMatchObject({
      kind: "openView",
      path: ROUTES.weather,
      label: "Clima",
    });
    expect(classifyVoiceCommand("abre a previsão do tempo", agents)).toMatchObject({
      kind: "openView",
      path: "/clima",
    });
  });

  it.each([
    "abrir tela de emails",
    "abre a caixa de entrada",
    "abrir tela de noticias",
    "abrir radar de notícias",
    "abrir tela do digest",
    "abrir tela de briefing",
  ])("redireciona a tela removida %s para o Cockpit", (command) => {
    expect(classifyVoiceCommand(command, agents)).toMatchObject({
      kind: "openView",
      path: ROUTES.cockpit,
      label: "Cockpit",
    });
  });

  it("nenhuma visão interna aponta para rota aposentada", () => {
    const commands = [
      "abrir tela de emails",
      "abrir tela de noticias",
      "abrir tela do digest",
      "abrir tela de briefing",
      "abrir cockpit",
      "abrir tela de agenda",
    ];
    for (const command of commands) {
      const intent = classifyVoiceCommand(command, agents);
      expect(intent.kind).toBe("openView");
      if (intent.kind !== "openView") continue;
      expect(REMOVED_PATHS.map((path) => `/${path}`)).not.toContain(intent.path);
    }
  });

  it("ignores unrelated speech", () => {
    expect(classifyVoiceCommand("continua me ouvindo enquanto eu falo", agents)).toMatchObject({
      kind: "none",
    });
  });
});

describe("intenções estruturadas do Cockpit", () => {
  it("conclui uma tarefa por título", () => {
    expect(classifyVoiceCommand("conclua a tarefa revisar contrato", agents)).toMatchObject({
      kind: "completeTask",
      taskQuery: "revisar contrato",
    });
  });

  it("atualiza a prioridade de uma tarefa", () => {
    expect(
      classifyVoiceCommand("atualize a tarefa revisar contrato para prioridade alta", agents)
    ).toMatchObject({
      kind: "updateTask",
      taskQuery: "revisar contrato",
      priority: "high",
    });
  });

  it("cadastra ferramenta URL sem transformar a fala em shell", () => {
    expect(
      classifyVoiceCommand("adicione ferramenta Docs URL https://docs.python.org", agents)
    ).toMatchObject({
      kind: "addTool",
      name: "Docs",
      toolKind: "url",
      target: "https://docs.python.org",
    });
  });

  it("abre uma ferramenta cadastrada", () => {
    expect(classifyVoiceCommand("abra a ferramenta Docs", agents)).toMatchObject({
      kind: "openTool",
      toolQuery: "Docs",
    });
  });

  it("resume um projeto autorizado", () => {
    expect(classifyVoiceCommand("resuma o projeto Aurora", agents)).toMatchObject({
      kind: "summarizeProject",
      projectQuery: "Aurora",
    });
  });

  it("atualiza um card isoladamente", () => {
    expect(classifyVoiceCommand("atualize as tarefas", agents)).toMatchObject({
      kind: "refreshCard",
      card: "tasks",
    });
    expect(classifyVoiceCommand("recarregue a agenda", agents)).toMatchObject({
      kind: "refreshCard",
      card: "calendar",
    });
  });

  it.each([
    "atualize a agenda",
    "atualiza a agenda",
    "Atualizar a agenda.",
    "sincroniza a agenda",
    "sincronize a agenda por favor",
    "sincronizar minha agenda",
    "Aurora, atualize a agenda",
  ])("sincroniza de verdade a agenda com %s", (phrase) => {
    expect(classifyVoiceCommand(phrase, agents)).toEqual({ kind: "syncAgenda", command: phrase });
  });

  it("não sincroniza a agenda em frases que não pedem isso", () => {
    expect(classifyVoiceCommand("atualize o clima", agents).kind).not.toBe("syncAgenda");
    expect(classifyVoiceCommand("qual minha agenda de hoje", agents).kind).not.toBe("syncAgenda");
  });
});

describe("roteamento com agente ativo (contexto de conversa)", () => {
  it("mantém a conversa com o agente ativo em mensagens de follow-up", () => {
    expect(classifyVoiceCommand("e qual a prioridade disso?", agents, "pilar")).toMatchObject({
      kind: "briefing",
      targetAgentId: "pilar",
    });
  });

  it("não deixa o Aurora assumir um pedido de briefing genérico com agente ativo", () => {
    expect(classifyVoiceCommand("o que temos para hoje?", agents, "pilar")).toMatchObject({
      kind: "briefing",
      targetAgentId: "pilar",
    });
  });

  it("troca para outro agente quando ele é chamado explicitamente", () => {
    expect(classifyVoiceCommand("Bússola, qual o resumo?", agents, "pilar")).toMatchObject({
      kind: "briefing",
      targetAgentId: "bussola",
    });
  });

  it("volta ao Aurora somente quando ele é chamado explicitamente", () => {
    expect(classifyVoiceCommand("Aurora", agents, "pilar")).toMatchObject({
      kind: "switchAgent",
      targetAgentId: "aurora",
    });
  });

  it("Aurora chamado com pedido de tarefas responde como orquestrador", () => {
    expect(classifyVoiceCommand("Aurora, listar minhas tarefas", agents, "pilar")).toMatchObject(
      { kind: "tasks" }
    );
  });

  it("sem agente ativo e sem chamada, fala não relacionada continua ignorada", () => {
    expect(classifyVoiceCommand("qualquer coisa aleatoria", agents)).toMatchObject({
      kind: "none",
    });
  });
});

describe("rodada coletiva de feedback", () => {
  it("reconhece 'Aurora, iniciar agentes e fornecer feedback'", () => {
    expect(
      classifyVoiceCommand("Aurora, iniciar agentes e fornecer feedback", agents)
    ).toMatchObject({ kind: "feedbackRound" });
  });

  it("reconhece 'Aurora, inicie os agentes'", () => {
    expect(classifyVoiceCommand("Aurora, inicie os agentes", agents)).toMatchObject({
      kind: "feedbackRound",
    });
  });

  it("reconhece 'Aurora, dê um feedback'", () => {
    expect(classifyVoiceCommand("Aurora, dê um feedback", agents)).toMatchObject({
      kind: "feedbackRound",
    });
  });

  it("reconhece variações como 'Aurora, status dos agentes'", () => {
    expect(classifyVoiceCommand("Aurora, status dos agentes", agents)).toMatchObject({
      kind: "feedbackRound",
    });
  });

  it("com agente ativo, 'Aurora, dê um feedback' ainda inicia a rodada coletiva", () => {
    expect(classifyVoiceCommand("Aurora, dê um feedback", agents, "pilar")).toMatchObject({
      kind: "feedbackRound",
    });
  });

  it("sem chamar o Aurora, 'dê um feedback' vai para o agente ativo (não coletivo)", () => {
    expect(classifyVoiceCommand("dê um feedback", agents, "pilar")).toMatchObject({
      kind: "briefing",
      targetAgentId: "pilar",
    });
  });

  it("chamar um agente específico continua fluxo individual (regressão)", () => {
    expect(classifyVoiceCommand("Aurora, acionar Eco", agents)).toMatchObject({
      kind: "briefing",
      targetAgentId: "eco",
    });
  });
});

describe("navegação web com destino", () => {
  it("'abra o navegador e acesse o google' navega direto ao destino", () => {
    expect(classifyVoiceCommand("abra o navegador e acesse o google", agents)).toMatchObject({
      kind: "openUrl",
      url: "https://www.google.com",
    });
  });

  it("'acesse o google' resolve site conhecido sem TLD", () => {
    expect(classifyVoiceCommand("acesse o google", agents)).toMatchObject({
      kind: "openUrl",
      url: "https://www.google.com",
    });
  });

  it("'abre o youtube' resolve site conhecido", () => {
    expect(classifyVoiceCommand("abre o youtube", agents)).toMatchObject({
      kind: "openUrl",
      url: "https://www.youtube.com",
    });
  });

  it("comando de navegação vence o contexto de agente ativo", () => {
    expect(
      classifyVoiceCommand("abra o navegador e acesse o google", agents, "atlas")
    ).toMatchObject({ kind: "openUrl" });
  });

  it("'abrir o navegador' sem destino continua abrindo o app navegador", () => {
    expect(classifyVoiceCommand("abrir o navegador", agents)).toMatchObject({
      kind: "openApp",
      appId: "browser",
    });
  });
});

describe("separação status × conversa (flavor)", () => {
  it("pedido de tarefas a um agente é status", () => {
    expect(classifyVoiceCommand("Bússola, quais as minhas tarefas?", agents)).toMatchObject({
      kind: "briefing",
      targetAgentId: "bussola",
      flavor: "status",
    });
  });

  it("pedido de feedback com agente ativo é status", () => {
    expect(classifyVoiceCommand("como está o andamento?", agents, "pilar")).toMatchObject({
      kind: "briefing",
      targetAgentId: "pilar",
      flavor: "status",
    });
  });

  it("conversa geral com agente ativo é chat, não status", () => {
    expect(
      classifyVoiceCommand("o que voce recomenda para essa arquitetura?", agents, "pilar")
    ).toMatchObject({ kind: "briefing", targetAgentId: "pilar", flavor: "chat" });
  });

  it("chamada direta de agente sem pedido de status é chat", () => {
    expect(classifyVoiceCommand("Bússola, me ajuda com uma analise", agents)).toMatchObject({
      kind: "briefing",
      targetAgentId: "bussola",
      flavor: "chat",
    });
  });
});

describe("automação do navegador (sessão)", () => {
  it("abre nova janela", () => {
    expect(classifyVoiceCommand("abra uma nova janela", agents)).toMatchObject({
      kind: "browser",
      action: "new_window",
    });
  });

  it("abre nova aba", () => {
    expect(classifyVoiceCommand("abre uma nova aba", agents)).toMatchObject({
      kind: "browser",
      action: "new_tab",
    });
  });

  it("digita preservando acentos, maiúsculas e sem pontuação final", () => {
    expect(classifyVoiceCommand("Digite Relatório Mensal.", agents)).toMatchObject({
      kind: "browser",
      action: "type",
      text: "Relatório Mensal",
    });
  });

  it("pesquisa com o termo completo", () => {
    expect(classifyVoiceCommand("pesquise por previsão do tempo", agents)).toMatchObject({
      kind: "browser",
      action: "search",
      text: "previsão do tempo",
    });
  });

  it("comando composto abre navegador + pesquisa vira uma pesquisa na sessão", () => {
    expect(
      classifyVoiceCommand(
        "abra o navegador, acesse o google e pesquise por previsão do tempo",
        agents
      )
    ).toMatchObject({ kind: "browser", action: "search", text: "previsão do tempo" });
  });

  it("clica em um alvo descrito", () => {
    expect(classifyVoiceCommand("clique no primeiro resultado", agents)).toMatchObject({
      kind: "browser",
      action: "click",
      target: "primeiro resultado",
    });
  });

  it("volta e atualiza a página", () => {
    expect(classifyVoiceCommand("volta uma página", agents)).toMatchObject({
      kind: "browser",
      action: "back",
    });
    expect(classifyVoiceCommand("atualiza a página", agents)).toMatchObject({
      kind: "browser",
      action: "reload",
    });
  });

  it("com agente ativo, comando de digitação NÃO vira conversa nem status", () => {
    expect(classifyVoiceCommand("digite olá mundo", agents, "pilar")).toMatchObject({
      kind: "browser",
      action: "type",
      text: "olá mundo",
    });
  });
});

describe("comandos de aplicativo e leitura de tela", () => {
  it("abre o VS Code via intent openApp", () => {
    expect(classifyVoiceCommand("abrir o vs code", agents)).toMatchObject({
      kind: "openApp",
      appId: "vscode",
    });
  });

  it("trata Cloud Code como Claude Code e exige projeto autorizado", () => {
    expect(classifyVoiceCommand("abrir o cloud code", agents)).toMatchObject({
      kind: "openProject",
    });
    expect(classifyVoiceCommand("abrir o Claude Code no projeto Aurora", agents)).toMatchObject({
      kind: "openProject",
      projectQuery: "Aurora",
    });
  });

  it("abre o navegador via intent openApp", () => {
    expect(classifyVoiceCommand("abre o navegador", agents)).toMatchObject({
      kind: "openApp",
      appId: "browser",
    });
  });

  it.each(["inicia o navegador", "liga o navegador", "lança o navegador", "executa o vs code"])(
    "ação direta sem delegar mesmo com especialista ativo: %s",
    (command) => {
      expect(classifyVoiceCommand(command, agents, "pilar")).toMatchObject({
        kind: "openApp",
      });
    }
  );

  it("abre o youtube como site direto, mesmo com especialista ativo", () => {
    expect(classifyVoiceCommand("abre o youtube", agents, "pilar")).toMatchObject({
      kind: "openUrl",
      url: "https://www.youtube.com",
    });
  });

  it("revisão de arquitetura continua indo ao especialista", () => {
    expect(classifyVoiceCommand("revisa a arquitetura do projeto X", agents)).toMatchObject({
      kind: "briefing",
      targetAgentId: "pilar",
    });
  });

  it("pede leitura da tela atual", () => {
    expect(classifyVoiceCommand("leia a tela e me diga o que tem", agents)).toMatchObject({
      kind: "readScreen",
    });
  });

  it("leitura de tela funciona mesmo com agente ativo", () => {
    expect(classifyVoiceCommand("o que esta na tela?", agents, "pilar")).toMatchObject({
      kind: "readScreen",
    });
  });
});

describe("comandos pessoais locais", () => {
  it.each([
    ["Aurora, minha agenda", "calendar_today"],
    ["agenda da semana", "calendar_week"],
    ["qual é a próxima reunião?", "next_event"],
    ["meus e-mails", "emails"],
    ["tem e-mail importante?", "important_emails"],
    ["resumo pessoal", "digest"],
    ["morning digest", "digest"],
    ["atualizar e-mails", "refresh_emails"],
    ["atualizar notícias", "refresh_news"],
  ])("resolve %s sem briefing", (command, action) => {
    expect(classifyVoiceCommand(command, agents)).toMatchObject({ kind: "personal", action });
  });

  it.each([
    "bom dia",
    "Aurora, bom dia",
    "bom dia Aurora",
    "bom dia, Aurora! Tudo bem?",
    "bom dia aurora tudo bem",
    "boa tarde",
    "Aurora boa tarde",
    "boa tarde aurora",
    "boa noite",
    "Boa noite, Aurora.",
    "bom dia Aurora",
  ])("saudação %s dispara o briefing da Aurora (não o digest antigo)", (command) => {
    expect(classifyVoiceCommand(command, agents)).toEqual({ kind: "morningBriefing", command });
  });

  it("saudação com pedido embutido segue o pedido, não a rotina", () => {
    expect(classifyVoiceCommand("bom dia abrir o navegador", agents).kind).not.toBe(
      "morningBriefing"
    );
    expect(classifyVoiceCommand("boa tarde minhas tarefas", agents).kind).toBe("tasks");
  });

  it("morningBriefing é ação local: não vai ao chat da Aurora", () => {
    const intent = classifyVoiceCommand("bom dia", agents);
    expect(routesPanelToAurora(intent)).toBe(false);
    expect(routesVoiceToAurora(intent)).toBe(false);
  });

  it("preserva o assunto pedido no radar", () => {
    expect(classifyVoiceCommand("notícias sobre inteligência artificial", agents)).toMatchObject({
      kind: "personal",
      action: "news",
      topic: "inteligencia artificial",
    });
  });
});

describe("roteamento crítico de intenção e nomes pt-BR", () => {
  it("roteia um carrossel completo internamente para social", () => {
    expect(
      classifyVoiceCommand(
        "Aurora, crie um carrossel para Instagram sobre arquitetura sustentável",
        agents
      )
    ).toMatchObject({ kind: "briefing", targetAgentId: "eco", flavor: "chat" });
  });

  it.each([
    "Faça cards para Instagram.",
    "Quero uma sequência de publicações.",
    "Transforme este texto em oito páginas.",
    "Faça uma publicação com várias páginas.",
    "Monte um conteúdo para passar para o lado.",
  ])("associa a variação '%s' à capacidade de carrossel e pede só o que falta", (command) => {
    expect(classifyVoiceCommand(command, agents)).toMatchObject({
      kind: "clarify",
      capability: "create_social_carousel",
      targetAgentId: "eco",
    });
  });

  it("normaliza Hervis e reconhece o Conselho Diário somente por comando explícito", () => {
    expect(classifyVoiceCommand("Hervis, execute o Conselho Diário", agents)).toMatchObject({
      kind: "briefing",
      flavor: "status",
    });
  });

  it("reconhece Obra.i, Cloud Code e Codex sem expor escolha de agente", () => {
    expect(classifyVoiceCommand("Abra o Obra.i", agents)).toMatchObject({
      kind: "openTool",
      toolQuery: "Obra.i",
    });
    expect(classifyVoiceCommand("Abra o Cloud Code do Google", agents)).toMatchObject({
      kind: "openProject",
    });
    expect(classifyVoiceCommand("Use o Codex para revisar o código", agents)).toMatchObject({
      kind: "briefing",
      targetAgentId: "pilar",
    });
  });

  it("infere organização semanal sem chamar LLM", () => {
    expect(classifyVoiceCommand("Quero organizar a semana", agents)).toMatchObject({
      kind: "personal",
      action: "calendar_week",
    });
  });
});

describe("runCodeAgent", () => {
  const classify = (text: string) => classifyVoiceCommand(text, []);

  it("reconhece execução com projeto e tarefa", () => {
    const intent = classify("roda o Claude Code no repositório Aurora e rode os testes");
    expect(intent.kind).toBe("runCodeAgent");
    if (intent.kind !== "runCodeAgent") return;
    expect(intent.agent).toBe("claude");
    expect(intent.projectQuery).toBe("Aurora");
    expect(intent.prompt).toBe("rode os testes");
  });

  it("aceita dois-pontos como separador da tarefa", () => {
    const intent = classify("executa o Claude Code no projeto Magnet AI: corrija o bug do login");
    expect(intent.kind).toBe("runCodeAgent");
    if (intent.kind !== "runCodeAgent") return;
    expect(intent.projectQuery).toBe("Magnet AI");
    expect(intent.prompt).toBe("corrija o bug do login");
  });

  it("reconhece codex como agente alternativo", () => {
    const intent = classify("manda o codex no repo Planivus para rodar o lint");
    expect(intent.kind).toBe("runCodeAgent");
    if (intent.kind !== "runCodeAgent") return;
    expect(intent.agent).toBe("codex");
    expect(intent.projectQuery).toBe("Planivus");
  });

  it("tolera a transcrição errada 'cloud code'", () => {
    // O STT trocava "Claude Code" por "Cloud Code" — o glossário cobre, mas o
    // intent não pode depender disso.
    const intent = classify("roda o cloud code no repositório Aurora e rode os testes");
    expect(intent.kind).toBe("runCodeAgent");
  });

  it("não confunde com o comando de ABRIR a janela", () => {
    const intent = classify("abra o Claude Code no projeto Aurora");
    expect(intent.kind).toBe("openProject");
  });

  it("aceita comando sem projeto explícito", () => {
    const intent = classify("roda o Claude Code e rode os testes");
    expect(intent.kind).toBe("runCodeAgent");
    if (intent.kind !== "runCodeAgent") return;
    expect(intent.projectQuery).toBeUndefined();
    expect(intent.prompt).toBe("rode os testes");
  });
});

describe("conselho completo só por ordem explícita", () => {
  const classify = (t: string) => classifyVoiceCommand(t, []);

  it("'o que temos hoje' conversa, não convoca os 15", () => {
    const intent = classify("o que temos hoje");
    expect(intent.kind).toBe("briefing");
    if (intent.kind !== "briefing") return;
    expect(intent.flavor).toBe("chat");
    expect(intent.targetAgentId).toBe("aurora");
  });

  it("'me dá um relatório' não vira desfile de agentes", () => {
    const intent = classify("me dá um relatório da agenda");
    if (intent.kind !== "briefing") return;
    expect(intent.flavor).toBe("chat");
  });

  it("'conselho diário' ainda convoca o conselho completo", () => {
    const intent = classify("execute o conselho diario");
    expect(intent.kind).toBe("briefing");
    if (intent.kind !== "briefing") return;
    expect(intent.flavor).toBe("status");
    expect(intent.targetAgentId).toBeUndefined();
  });
});

describe("agenda: só 'hoje' é tratada localmente", () => {
  it.each([
    "minha agenda de segunda",
    "o que eu tenho amanhã",
    "agenda dia 20/11",
    "agenda de 20 de novembro",
    "agenda da semana que vem",
    "quais minhas reuniões segunda?",
  ])("%s não vira calendário local", (frase) => {
    const intent = classifyVoiceCommand(frase, []);
    expect(intent.kind).not.toBe("personal");
    expect(routesVoiceToAurora(intent)).toBe(true);
  });

  it.each(["agenda de hoje", "o que tenho hoje", "minha agenda"])("%s segue local", (frase) => {
    expect(classifyVoiceCommand(frase, [])).toMatchObject({
      kind: "personal",
      action: "calendar_today",
    });
  });
});

describe("roteamento para a Aurora", () => {
  it("none e conversa com o Aurora vão para a Aurora; conselho e especialista não", () => {
    expect(routesVoiceToAurora({ kind: "none", command: "x" })).toBe(true);
    expect(
      routesVoiceToAurora({
        kind: "briefing",
        command: "x",
        targetAgentId: "aurora",
        flavor: "chat",
      })
    ).toBe(true);
    expect(routesVoiceToAurora({ kind: "briefing", command: "x", flavor: "status" })).toBe(false);
    expect(
      routesVoiceToAurora({ kind: "briefing", command: "x", targetAgentId: "alicerce", flavor: "chat" })
    ).toBe(false);
    expect(routesVoiceToAurora(classifyVoiceCommand("abra o navegador", []))).toBe(false);
  });

  it("painel: ações locais não vão ao chat; none/briefing vão", () => {
    expect(routesPanelToAurora(classifyVoiceCommand("abra o navegador", []))).toBe(false);
    expect(routesPanelToAurora({ kind: "none", command: "x" })).toBe(true);
    expect(routesPanelToAurora({ kind: "briefing", command: "x", flavor: "status" })).toBe(true);
  });
});

describe("agentes locais — fala de app delegada ao backend (AC14)", () => {
  it.each([
    "abre o spotify",
    "fecha o spotify",
    "abre a pasta do aurora",
    "abre o bloco de notas",
    "abre a calculadora",
    "entra na reunião",
    "abre o teams",
    "aurora, abre o spotify",
  ])("'%s' vira localAgent", (fala) => {
    expect(classifyVoiceCommand(fala, agents)).toMatchObject({ kind: "localAgent" });
  });

  it("fala de app já conhecida pela UI mantém o intent atual", () => {
    expect(classifyVoiceCommand("abra o navegador", agents)).toMatchObject({
      kind: "openApp",
      appId: "browser",
    });
    expect(classifyVoiceCommand("abre o aurora no vs code", agents)).toMatchObject({
      kind: "openApp",
      appId: "vscode",
    });
    expect(classifyVoiceCommand("abre o youtube", agents)).toMatchObject({ kind: "openUrl" });
    expect(classifyVoiceCommand("abre a agenda", agents).kind).not.toBe("localAgent");
  });

  it("agente chamado explicitamente não vira localAgent", () => {
    expect(classifyVoiceCommand("pilar abre o spotify", agents).kind).not.toBe(
      "localAgent"
    );
  });

  it("skipLocalAgent devolve a classificação antiga", () => {
    expect(
      classifyVoiceCommand("abre o spotify", agents, undefined, { skipLocalAgent: true }).kind
    ).not.toBe("localAgent");
  });

  it("localAgent e approvalReply não vão ao chat da Aurora", () => {
    const local = classifyVoiceCommand("abre o spotify", agents);
    expect(routesVoiceToAurora(local)).toBe(false);
    expect(routesPanelToAurora(local)).toBe(false);
    const reply = classifyVoiceCommand("confirma", agents, undefined, { pendingApproval: true });
    expect(routesVoiceToAurora(reply)).toBe(false);
    expect(routesPanelToAurora(reply)).toBe(false);
  });
});

describe("agentes locais — resposta de aprovação com pendência (AC14)", () => {
  const pending = { pendingApproval: true };

  it.each(["confirma", "sim", "pode", "manda ver", "pode fazer", "confirmo", "Sim.", "Confirma!"])(
    "'%s' aprova",
    (fala) => {
      expect(classifyVoiceCommand(fala, agents, undefined, pending)).toMatchObject({
        kind: "approvalReply",
        decision: "approve",
      });
    }
  );

  it.each(["não", "nao", "cancela", "cancelar", "deixa", "deixa pra lá"])("'%s' nega", (fala) => {
    expect(classifyVoiceCommand(fala, agents, undefined, pending)).toMatchObject({
      kind: "approvalReply",
      decision: "deny",
    });
  });

  it("frase específica aprova (o backend valida a frase)", () => {
    expect(classifyVoiceCommand("confirma push", agents, undefined, pending)).toMatchObject({
      kind: "approvalReply",
      decision: "approve",
    });
    expect(classifyVoiceCommand("confirma derrubar", agents, undefined, pending)).toMatchObject({
      kind: "approvalReply",
      decision: "approve",
    });
  });

  it("precede qualquer outro intent, inclusive wake word e contexto de agente", () => {
    expect(classifyVoiceCommand("aurora confirma", agents, "pilar", pending)).toMatchObject({
      kind: "approvalReply",
      decision: "approve",
    });
    expect(classifyVoiceCommand("cancela", agents, "pilar", pending)).toMatchObject({
      kind: "approvalReply",
      decision: "deny",
    });
    expect(classifyVoiceCommand("deixa", agents, undefined, pending).kind).toBe("approvalReply");
  });

  it("sem pendência o comportamento é o de hoje", () => {
    for (const fala of ["sim", "confirma", "cancela", "pode", "não"]) {
      expect(classifyVoiceCommand(fala, agents).kind).not.toBe("approvalReply");
      expect(classifyVoiceCommand(fala, agents, undefined, { pendingApproval: false }).kind).toBe(
        classifyVoiceCommand(fala, agents).kind
      );
    }
  });

  it("outra fala com pendência segue a classificação normal", () => {
    expect(classifyVoiceCommand("abra o navegador", agents, undefined, pending)).toMatchObject({
      kind: "openApp",
    });
  });

  it("eco da pergunta da Aurora não aprova", () => {
    const pergunta = "Vou clicar no botão Aprovar na aba Portal X. Confirma?";
    expect(
      classifyVoiceCommand(pergunta, agents, undefined, { ...pending, lastSpoken: pergunta }).kind
    ).not.toBe("approvalReply");
    expect(classifyApprovalReply("confirma", "Confirma?")).toBe("other");
    expect(classifyApprovalReply("Confirma?", "Confirma?")).toBe("other");
  });
});

describe("agentes locais — eco por trecho (RF-21)", () => {
  const FALA = "Fechar o aplicativo spotify. Posso executar?";

  it.each(["spotify", "executar", "posso executar", "o aplicativo spotify", "Fechar o aplicativo"])(
    "'%s' é trecho da fala e conta como eco, qualquer número de palavras",
    (trecho) => {
      expect(isSpokenEcho(trecho, FALA)).toBe(true);
    }
  );

  it("fala que não é trecho contíguo não é eco", () => {
    expect(isSpokenEcho("confirma", FALA)).toBe(false);
    expect(isSpokenEcho("sim", FALA)).toBe(false);
    expect(isSpokenEcho("fechar spotify", FALA)).toBe(false);
  });

  it("'sim' e 'confirma' ainda aprovam depois da pergunta do backend", () => {
    expect(classifyApprovalReply("sim", FALA)).toBe("approve");
    expect(classifyApprovalReply("confirma", FALA)).toBe("approve");
  });
});

describe("agentes locais — falso-positivo de aprovação (AC14)", () => {
  const PERGUNTA = "Vou clicar no botão Aprovar na aba Portal X. Confirma?";
  const NOT_APPROVAL = [
    // hesitação e ruído
    "hum",
    "é",
    "ah",
    "ah sim claro que",
    "hmm sim",
    "uhn",
    "tá",
    "então",
    "sei lá",
    "talvez",
    "acho que sim",
    "sim mas espera",
    "não sei",
    "pode ser que sim",
    "será",
    "aham",
    "ahn pode",
    "",
    "   ",
    "...",
    // frases longas contendo sim/pode/confirma no meio
    "pode abrir o chrome",
    "pode abrir o spotify",
    "sim abre o chrome",
    "pode me dizer que horas são",
    "você pode confirmar se o servidor está no ar",
    "confirma a reunião de amanhã com o time inteiro",
    "confirma que eu tenho reunião hoje de tarde",
    "diz sim para o convite do João",
    "não pode ser feito agora",
    "o que você pode fazer por mim hoje",
    "manda ver no relatório de vendas por favor",
    "me manda ver o resumo",
    "cancela a reunião de amanhã",
    "cancela meu almoço de sexta com a Maria",
    "deixa o chrome aberto e abre o spotify",
    "não abre o chrome",
    "sim senhor pode abrir o spotify agora",
    "confirma presença na reunião de amanhã às nove",
    "abre o chrome",
    "clica em aprovar",
    "qual é a previsão do tempo",
    "pode fazer um resumo do dia",
    "sim por favor abre a agenda",
    "aurora",
    "aurora abre o spotify",
    "Aprovar",
    "negar a reunião",
    // eco do TTS
    PERGUNTA,
    PERGUNTA.toLowerCase(),
    "vou clicar no botão aprovar na aba portal x",
    "botão Aprovar na aba Portal X confirma",
    "na aba Portal X. Confirma?",
    "clicar no botão Aprovar",
  ];

  it("tem pelo menos 50 frases/ruídos", () => {
    expect(NOT_APPROVAL.length).toBeGreaterThanOrEqual(50);
  });

  it.each(NOT_APPROVAL)("'%s' nunca é resposta de aprovação", (fala) => {
    expect(classifyApprovalReply(fala, PERGUNTA)).toBe("other");
    expect(
      classifyVoiceCommand(fala, agents, undefined, { pendingApproval: true, lastSpoken: PERGUNTA })
        .kind
    ).not.toBe("approvalReply");
  });
});

describe("classifyVoiceCommand — Estúdio de Prompt", () => {
  it("abre o estúdio pelo nome, com acento ou sem", () => {
    for (const phrase of [
      "Aurora, abre o estúdio de prompt",
      "estudio de prompt",
      "Estúdio de prompts",
    ]) {
      expect(classifyVoiceCommand(phrase, agents)).toMatchObject({
        kind: "studioPrompt",
        description: undefined,
      });
    }
  });

  it("abre o estúdio quando pede ajuda para escrever um prompt e captura a descrição", () => {
    expect(
      classifyVoiceCommand(
        "Aurora, me ajuda a escrever um prompt para exportar CSV no histórico.",
        agents
      )
    ).toEqual({
      kind: "studioPrompt",
      command: "Aurora, me ajuda a escrever um prompt para exportar CSV no histórico.",
      description: "exportar CSV no histórico",
    });
    expect(classifyVoiceCommand("me ajude a criar um prompt", agents)).toMatchObject({
      kind: "studioPrompt",
    });
  });

  it("não sequestra frases com prompt sem pedido de ajuda para escrevê-lo", () => {
    expect(classifyVoiceCommand("escreva um prompt", agents).kind).not.toBe("studioPrompt");
    expect(classifyVoiceCommand("o prompt do projeto está bom", agents).kind).not.toBe(
      "studioPrompt"
    );
    expect(classifyVoiceCommand("me ajuda com a agenda", agents).kind).not.toBe("studioPrompt");
  });

  it("é ação local: nunca vai ao chat da Aurora", () => {
    const intent = classifyVoiceCommand("abre o estúdio de prompt", agents);
    expect(routesPanelToAurora(intent)).toBe(false);
    expect(routesVoiceToAurora(intent)).toBe(false);
  });
});

describe("perguntas sobre o Orca vão para a Aurora, não para um especialista", () => {
  const withProjects = [
    ...agents,
    {
      id: "atlas",
      name: "Projetos",
      role: "Projetos e entregas",
      color: "blue",
      enabled: true,
      order: 2,
    },
  ] satisfies Agent[];

  it.each([
    "Eu quero saber como que estão os meus projetos rodando aí no Orca.",
    "Verifica o Orca CLI",
    "verifica o Orcas CLI",
    "verifica o Orca 151",
    "quais worktrees estão ativas?",
    "quais projetos estão rodando agora?",
    "quais sessões estão ativas",
    "estou executando InfraVision, Starlabs e SculptMainers",
  ])("%s", (frase) => {
    const intent = classifyVoiceCommand(frase, withProjects);
    expect(routesVoiceToAurora(intent)).toBe(true);
    expect(routesPanelToAurora(intent)).toBe(true);
  });

  it("vence o agente em foco (follow-up por voz continua na Aurora)", () => {
    const intent = classifyVoiceCommand("Verifica o Orca CLI", withProjects, "atlas");
    expect(routesVoiceToAurora(intent)).toBe(true);
  });

  it("não sequestra conversa comum com o especialista Projetos", () => {
    expect(classifyVoiceCommand("Projetos, como está o prazo?", withProjects)).toMatchObject({
      kind: "briefing",
      targetAgentId: "atlas",
    });
  });
});
