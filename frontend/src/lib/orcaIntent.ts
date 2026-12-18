/**
 * Pergunta sobre o que está rodando no Orca (projetos, worktrees, sessões, CLI).
 *
 * Quem responde é a Aurora (ferramenta `sessoes_orca`, que consulta o Orca de verdade pelo host agent).
 * Um especialista sem ferramentas só tem o contexto estático e dizia "não há projetos". Por isso estas
 * frases vencem o agente em foco e o casamento do nome do agente ("projetos" é o nome de um deles).
 *
 * Recebe o texto já normalizado (minúsculas, sem acento, sem pontuação). O STT erra o nome ("Orcas",
 * "horca", "orka"), então aceitamos as variações mais comuns. Os padrões usam janelas limitadas
 * (sem backtracking em entrada longa).
 */

const ORCA_NAME = /\b(?:h?orcas?|orkas?)\b/;
const WORKTREE = /\bwork ?trees?\b/;
const RUN_STATE = String.raw`(?:rodando|executando|em execucao|ativos?|ativas?|abertos?|abertas?)`;
const WORK_UNIT = String.raw`(?:projetos?|sessoes|sessao|worktrees?)`;
const UNIT_THEN_STATE = new RegExp(String.raw`\b${WORK_UNIT}\b[^.]{0,40}\b${RUN_STATE}\b`);
const STATE_THEN_UNIT = new RegExp(String.raw`\b${RUN_STATE}\b[^.]{0,40}\b${WORK_UNIT}\b`);
const SELF_RUNNING = /\b(?:estou|estamos)\s+(?:executando|rodando)\b/;

export function isOrcaQuery(normalized: string): boolean {
  return (
    ORCA_NAME.test(normalized) ||
    WORKTREE.test(normalized) ||
    UNIT_THEN_STATE.test(normalized) ||
    STATE_THEN_UNIT.test(normalized) ||
    SELF_RUNNING.test(normalized)
  );
}
