// Fonte única de verdade para o agente ativo e o agente respondente.
// Regras (ver pedido de correção de roteamento):
// - Agente chamado explicitamente se torna o agente ativo (inclusive o Aurora).
// - Sem chamada explícita, o agente ativo permanece o mesmo.
// - O respondente deve ser sempre o agente ativo; divergência é registrada
//   para diagnóstico (nunca silenciosa).

export const AURORA_ID = "aurora";

/** Resolve o próximo agente ativo a partir de uma chamada (ou ausência dela). */
export function nextActiveAgent(current: string | null, calledAgentId?: string | null): string {
  if (calledAgentId) return calledAgentId;
  return current ?? AURORA_ID;
}

export interface ResponderResolution {
  agentId: string;
  mismatch: boolean;
}

/**
 * Valida que quem vai responder é o agente ativo.
 * `requestedAgentId` é quem o fluxo pediu para falar; se divergir do ativo,
 * a resposta é atribuída ao agente real (requested) e a divergência é sinalizada.
 */
export function resolveResponder(
  activeAgentId: string,
  requestedAgentId?: string | null
): ResponderResolution {
  const agentId = requestedAgentId ?? activeAgentId;
  return { agentId, mismatch: agentId !== activeAgentId };
}

/**
 * Log estruturado e seguro para diagnóstico de roteamento de agentes.
 * Só registra identificadores e rótulos — nunca conteúdo de tela, comandos
 * privados ou dados sensíveis.
 */
export function logAgentEvent(
  event: string,
  data: Record<string, string | number | boolean | null | undefined>
): void {
  console.info(`[agent-session] ${event}`, data);
}
