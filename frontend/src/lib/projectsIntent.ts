/**
 * Pergunta ou pedido sobre a lista de projetos que a Aurora conhece (descoberta pelo disco).
 *
 * Quem responde é a Aurora (ferramentas `listar_projetos` e `atualizar_projetos`). Sem este desvio o nome
 * do agente "Projetos" casava dentro de "meus projetos" e a pergunta caía em "Projetos e entregas".
 *
 * Recebe o texto já normalizado (minúsculas, sem acento, sem pontuação). "Projetos" sozinho NÃO casa
 * (continua sendo a chamada ao especialista). Quando a frase também fala do Orca ("projetos rodando no
 * Orca"), a intenção do Orca vence: este detector devolve falso. Os padrões usam janelas curtas de
 * palavras (`{0,3}`), sem repetição aninhada, então não há backtracking em entrada longa.
 */

import { isOrcaQuery } from "./orcaIntent";

const WORDS_BETWEEN = String.raw`(?:\s+[a-z]+){0,3}`;
const HOW_MANY = /\b(?:quais|que|quantos)\s+projetos\b(?:\s+[a-z]+){0,3}\s+(?:tenho|temos|existem|existe|ha)\b/;
const WHICH_ARE_MINE = /\bquais\s+(?:sao|serao)\s+(?:os\s+)?(?:meus|nossos)\s+projetos\b/;
const LIST_VERB = new RegExp(
  String.raw`\b(?:lista|listar|liste|mostra|mostrar|mostre|exibe|exibir|exiba)${WORDS_BETWEEN}\s+(?:meus|nossos)\s+projetos\b`
);
const UPDATE_VERB = new RegExp(
  String.raw`\b(?:atualiza|atualizar|atualize|sincroniza|sincronizar|sincronize|rescaneia|rescanear|escaneia|escanear|varre|varrer)${WORDS_BETWEEN}\s+projetos\b`
);

const PROJECTS_PATTERNS = [HOW_MANY, WHICH_ARE_MINE, LIST_VERB, UPDATE_VERB];

export function isProjectsQuery(normalized: string): boolean {
  if (isOrcaQuery(normalized)) return false;
  return PROJECTS_PATTERNS.some((pattern) => pattern.test(normalized));
}
