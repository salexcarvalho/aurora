import type { VoiceIntent } from "./voiceIntents";

const AURORA_TARGET = "aurora";

/**
 * Voz global: o que não é ação local nem briefing/conselho explícito vira
 * conversa com a Aurora (agenda, tarefas, memórias, ferramentas). Chamada
 * direcionada a um especialista e protocolos de briefing seguem no Aurora.
 */
export function routesVoiceToAurora(intent: VoiceIntent): boolean {
  if (intent.kind === "none") return true;
  // localAgent/approvalReply são tratados pelo despachante, nunca pelo chat.
  if (intent.kind !== "briefing") return false;
  const target = intent.targetAgentId;
  return intent.flavor === "chat" && (!target || target === AURORA_TARGET);
}

/**
 * Painel/pill da Aurora: só vai ao chat o que não é ação local. Ações
 * (abrir navegador/app/URL, tarefas, navegação...) executam primeiro no
 * despachante local; briefing e frases sem padrão seguem para a Aurora.
 */
export function routesPanelToAurora(intent: VoiceIntent): boolean {
  return intent.kind === "none" || intent.kind === "briefing";
}
