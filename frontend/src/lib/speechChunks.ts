// Divide a fala em frases para a síntese neural em pipeline: a 1ª frase (curta) sai
// rápido e as próximas são pré-buscadas enquanto a anterior toca.

/** Trechos de até ~120 caracteres: com o Kokoro em CPU, 84 caracteres levam de 5 a 21 s (2 a 8 CPUs). */
export const MAX_CHUNK_CHARS = 120;
/** O 1º trecho é curto: a primeira frase toca logo enquanto as seguintes são sintetizadas. */
export const FIRST_CHUNK_CHARS = 60;
const MIN_CHUNK_CHARS = 24;
const SENTENCE_BOUNDARY = /(?<=[.!?;…])\s+/;
const SOFT_BREAK = /[,:\s]/;

function splitLong(sentence: string, maxChars: number): string[] {
  const parts: string[] = [];
  let rest = sentence.trim();
  while (rest.length > maxChars) {
    let cut = -1;
    for (let i = maxChars; i > maxChars / 2; i -= 1) {
      if (SOFT_BREAK.test(rest[i - 1] ?? "")) {
        cut = i;
        break;
      }
    }
    if (cut < 0) cut = maxChars;
    parts.push(rest.slice(0, cut).trim());
    rest = rest.slice(cut).trim();
  }
  if (rest) parts.push(rest);
  return parts;
}

/** Junta frases muito curtas ("Dr.", "Ok.") à seguinte para não quebrar a prosódia. */
function mergeShort(parts: string[], maxChars: number): string[] {
  const merged: string[] = [];
  let carry = "";
  for (const part of parts) {
    const candidate = carry ? `${carry} ${part}` : part;
    if (candidate.length < MIN_CHUNK_CHARS && candidate.length < maxChars) {
      carry = candidate;
    } else {
      merged.push(candidate);
      carry = "";
    }
  }
  if (carry) {
    if (merged.length && merged[merged.length - 1].length + carry.length < maxChars) {
      merged[merged.length - 1] = `${merged[merged.length - 1]} ${carry}`;
    } else {
      merged.push(carry);
    }
  }
  return merged;
}

export function splitSpeechChunks(text: string, maxChars = MAX_CHUNK_CHARS): string[] {
  const normalized = text.replace(/\s+/g, " ").trim();
  if (!normalized) return [];
  const sentences = normalized
    .split(SENTENCE_BOUNDARY)
    .flatMap((sentence) => splitLong(sentence, maxChars));
  const merged = mergeShort(sentences, maxChars);
  if (merged.length === 0 || merged[0].length <= FIRST_CHUNK_CHARS) return merged;
  return [...splitLong(merged[0], FIRST_CHUNK_CHARS), ...merged.slice(1)];
}
