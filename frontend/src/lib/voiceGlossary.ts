export interface VoiceGlossaryEntry {
  canonical: string;
  variants: string[];
}

export interface VoiceEntity {
  type: "product" | "person" | "provider" | "protocol";
  canonical: string;
  matched: string;
}

export interface NormalizedVoiceInput {
  original: string;
  normalized: string;
  entities: VoiceEntity[];
}

const STORAGE_KEY = "aurora.voice_glossary.v1";

export const DEFAULT_VOICE_GLOSSARY: VoiceGlossaryEntry[] = [
  {
    canonical: "aurora",
    variants: ["hervis", "jervis", "jarves", "jardes", "javis", "ja vis", "jardins"],
  },
  { canonical: "obra.i", variants: ["obra i", "obra ai", "obra ia", "obra ponto i", "obra aí"] },
  {
    canonical: "claude code",
    variants: ["clode code", "cloude code", "claudio code", "claude cold", "claude code"],
  },
  { canonical: "cloud code", variants: ["claud code", "cloudcode", "cloud code do google"] },
  { canonical: "codex", variants: ["code x", "codex cli", "códex"] },
  { canonical: "openrouter", variants: ["open router", "open rauter", "open route"] },
  {
    canonical: "personal command center",
    variants: ["personal comando center", "personal command centre"],
  },
  {
    canonical: "morning digest",
    variants: ["morning dijest", "morning daigest", "resumo matinal"],
  },
  {
    canonical: "conselho diario",
    variants: ["conselho diário", "concelho diario", "conselho do dia"],
  },
  {
    canonical: "carrossel",
    variants: [
      "carousel",
      "carrosel",
      "carrocel",
      "carro ceu",
      "cara o ceu",
      "carrousel",
      "carrossel de cards",
    ],
  },
];

function basicNormalize(value: string) {
  return value
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^\p{L}\p{N}\s.]/gu, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function escapeRegExp(value: string) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function customEntries(): VoiceGlossaryEntry[] {
  if (typeof window === "undefined") return [];
  try {
    const parsed = JSON.parse(window.localStorage.getItem(STORAGE_KEY) ?? "[]") as unknown;
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter(
        (entry): entry is VoiceGlossaryEntry =>
          typeof entry === "object" &&
          entry !== null &&
          typeof (entry as VoiceGlossaryEntry).canonical === "string" &&
          Array.isArray((entry as VoiceGlossaryEntry).variants)
      )
      .map((entry) => ({
        canonical: entry.canonical.trim().slice(0, 80),
        variants: entry.variants
          .filter((variant): variant is string => typeof variant === "string")
          .map((variant) => variant.trim().slice(0, 80))
          .filter(Boolean)
          .slice(0, 20),
      }))
      .filter((entry) => entry.canonical && entry.variants.length)
      .slice(0, 100);
  } catch {
    return [];
  }
}

export function getVoiceGlossary() {
  return [...DEFAULT_VOICE_GLOSSARY, ...customEntries()];
}

export function getCustomVoiceGlossary() {
  return customEntries();
}

export function saveCustomVoiceGlossary(entries: VoiceGlossaryEntry[]) {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(STORAGE_KEY, JSON.stringify(entries.slice(0, 100)));
}

function entityType(canonical: string): VoiceEntity["type"] {
  if (["openrouter"].includes(canonical)) return "provider";
  if (["morning digest", "conselho diario"].includes(canonical)) return "protocol";
  if (["aurora"].includes(canonical)) return "person";
  return "product";
}

/**
 * Normaliza somente para interpretação. O texto original nunca é sobrescrito e
 * continua disponível para edição, auditoria e exibição ao usuário.
 */
export function normalizeVoiceInput(value: string): NormalizedVoiceInput {
  const original = value.trim();
  let normalized = basicNormalize(original);
  const entities: VoiceEntity[] = [];

  // O faster-whisper pode flexionar o imperativo curto como primeira pessoa.
  // A correção fica restrita ao início do comando (com ou sem wake word), sem
  // alterar frases como "eu abro o projeto" nem o texto original auditável.
  normalized = normalized
    .replace(
      /^(?:abro|abeiro)\s+(?=(?:o|a|uma?|codex|claude|cloud|visual|vs|vscode|navegador|terminal|agenda|gmail|outlook|projeto|ferramenta)\b)/,
      "abra "
    )
    .replace(
      /^(aurora\s+)(?:abro|abeiro)\s+(?=(?:o|a|uma?|codex|claude|cloud|visual|vs|vscode|navegador|terminal|agenda|gmail|outlook|projeto|ferramenta)\b)/,
      "$1abra "
    );

  // Em pt-BR, "Claude Code" e "Cloud Code" podem convergir para a mesma
  // transcrição. Quando ambos foram claramente enumerados, a repetição não é
  // uma ordem útil; desambiguamos somente o primeiro item da dupla.
  normalized = normalized.replace(/\bcloud code\s+e\s+cloud code\b/, "claude code e cloud code");

  for (const entry of getVoiceGlossary()) {
    const canonical = basicNormalize(entry.canonical);
    const candidates = [
      ...new Set([entry.canonical, ...entry.variants].map(basicNormalize).filter(Boolean)),
    ].sort((a, b) => b.length - a.length);
    for (const candidate of candidates) {
      const pattern = new RegExp(`(^|\\s)${escapeRegExp(candidate)}(?=\\s|\\.|$)`, "g");
      if (!pattern.test(normalized)) continue;
      entities.push({
        type: entityType(canonical),
        canonical: entry.canonical,
        matched: candidate,
      });
      normalized = normalized.replace(pattern, (_match, prefix: string) => `${prefix}${canonical}`);
    }
  }

  return { original, normalized: normalized.replace(/\s+/g, " ").trim(), entities };
}

export function normalizeVoiceText(value: string) {
  return normalizeVoiceInput(value).normalized;
}
