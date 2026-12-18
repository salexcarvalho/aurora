export type BrandProfileKey = "neutral" | "aurora";

/** Rótulos curtos dos indicadores de status exibidos na tela de boot. */
export interface BrandStatusLabels {
  core: string;
  voice: string;
  runs: string;
  security: string;
}

export interface BrandProfile {
  profile: BrandProfileKey;
  appName: string;
  shortName: string;
  stylizedName: string;
  orchestratorName: string;
  protocolName: string;
  wakeWord: string;
  /** Subtítulo curto exibido sob o nome da marca. */
  subtitle: string;
  statusLabels: BrandStatusLabels;
}

const PROTOCOLO_DIARIO = "Conselho Diário";

const DEFAULT_SUBTITLE = "Central de comando pessoal";

const DEFAULT_STATUS_LABELS: BrandStatusLabels = {
  core: "Núcleo",
  voice: "Voz",
  runs: "Execuções",
  security: "Segurança",
};

const PROFILES: Record<BrandProfileKey, BrandProfile> = {
  neutral: {
    profile: "neutral",
    appName: "Personal Command Center",
    shortName: "CENTRAL",
    stylizedName: "CENTRAL",
    orchestratorName: "Central",
    protocolName: PROTOCOLO_DIARIO,
    wakeWord: "Central",
    subtitle: DEFAULT_SUBTITLE,
    statusLabels: DEFAULT_STATUS_LABELS,
  },
  aurora: {
    profile: "aurora",
    appName: "Aurora",
    shortName: "AURORA",
    stylizedName: "AURORA",
    orchestratorName: "Aurora",
    protocolName: PROTOCOLO_DIARIO,
    wakeWord: "Aurora",
    subtitle: "Assistente operacional do usuário",
    statusLabels: DEFAULT_STATUS_LABELS,
  },
};

function resolveProfile(raw: string | undefined): BrandProfileKey {
  const key = (raw || "aurora").toLowerCase();
  return key in PROFILES ? (key as BrandProfileKey) : "aurora";
}

export const BRAND: BrandProfile = PROFILES[resolveProfile(import.meta.env.VITE_BRAND_PROFILE)];
