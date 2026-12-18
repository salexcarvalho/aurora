import { useCallback, useMemo, useState } from "react";
import { ROUTES } from "./routes";

export type CockpitCardId =
  | "tasks"
  | "radar-ia"
  | "briefing"
  | "calendar"
  | "agenda-outlook"
  | "weather"
  | "health"
  | "morning-briefing"
  | "agora";

export interface CockpitCardDefinition {
  id: CockpitCardId;
  title: string;
  route: string | null;
  defaultHighlighted: boolean;
  defaultOrder: number;
}

export const COCKPIT_CARDS: readonly CockpitCardDefinition[] = [
  { id: "tasks", title: "Tarefas", route: "/tasks", defaultHighlighted: true, defaultOrder: 0 },
  {
    id: "radar-ia",
    title: "Radar IA",
    route: ROUTES.radarIa,
    defaultHighlighted: true,
    defaultOrder: 1,
  },
  {
    id: "briefing",
    title: "Briefing",
    route: null,
    defaultHighlighted: true,
    defaultOrder: 2,
  },
  {
    id: "calendar",
    title: "Agenda",
    route: ROUTES.calendar,
    defaultHighlighted: true,
    defaultOrder: 3,
  },
  {
    id: "agenda-outlook",
    title: "Agenda Outlook",
    route: ROUTES.calendar,
    defaultHighlighted: false,
    defaultOrder: 4,
  },
  {
    id: "weather",
    title: "Clima",
    route: ROUTES.weather,
    defaultHighlighted: false,
    defaultOrder: 5,
  },
  {
    id: "health",
    title: "Saúde",
    route: null,
    defaultHighlighted: false,
    defaultOrder: 6,
  },
  {
    id: "morning-briefing",
    title: "Bom dia",
    route: null,
    defaultHighlighted: false,
    defaultOrder: 7,
  },
  {
    id: "agora",
    title: "Agora",
    route: null,
    defaultHighlighted: false,
    defaultOrder: 8,
  },
] as const;

export interface CockpitPreferences {
  order: CockpitCardId[];
  highlighted: CockpitCardId[];
}

const STORAGE_KEY = "aurora.cockpit.cards.v1";
const MAX_HIGHLIGHTED = 4;
const validIds = new Set<string>(COCKPIT_CARDS.map((card) => card.id));

function defaults(): CockpitPreferences {
  return {
    order: [...COCKPIT_CARDS]
      .sort((a, b) => a.defaultOrder - b.defaultOrder)
      .map((card) => card.id),
    highlighted: COCKPIT_CARDS.filter((card) => card.defaultHighlighted).map((card) => card.id),
  };
}

/** Mantém só ids conhecidos, sem repetir, preservando a ordem guardada. */
function knownIds(value: unknown): CockpitCardId[] {
  if (!Array.isArray(value)) return [];
  const result: CockpitCardId[] = [];
  for (const id of value) {
    if (typeof id === "string" && validIds.has(id) && !result.includes(id as CockpitCardId)) {
      result.push(id as CockpitCardId);
    }
  }
  return result;
}

/** Coloca um card novo logo depois do card que o antecede na ordem padrão. */
function insertAtDefaultPosition(
  order: CockpitCardId[],
  id: CockpitCardId,
  defaultOrder: readonly CockpitCardId[]
) {
  const predecessor = defaultOrder[defaultOrder.indexOf(id) - 1];
  order.splice(predecessor ? order.indexOf(predecessor) + 1 : 0, 0, id);
}

function parseStored(raw: string | null): Partial<CockpitPreferences> | null {
  if (raw === null) return null;
  try {
    const parsed: unknown = JSON.parse(raw);
    return parsed !== null && typeof parsed === "object"
      ? (parsed as Partial<CockpitPreferences>)
      : null;
  } catch {
    // JSON corrompido: cai nas preferências padrão, sem quebrar o Cockpit.
    return null;
  }
}

/**
 * Migra preferências antigas: descarta ids removidos, acrescenta cards novos na
 * posição padrão (destacando os que nascem destacados) e nunca duplica ids.
 */
export function sanitizePreferences(raw: string | null): CockpitPreferences {
  const base = defaults();
  const parsed = parseStored(raw);
  if (!parsed) return base;

  const order = knownIds(parsed.order);
  const missing = base.order.filter((id) => !order.includes(id));
  for (const id of missing) insertAtDefaultPosition(order, id, base.order);

  const stored = knownIds(parsed.highlighted);
  if (stored.length === 0) return { order, highlighted: base.highlighted };
  const introduced = missing.filter((id) => base.highlighted.includes(id) && !stored.includes(id));
  return { order, highlighted: [...stored, ...introduced].slice(0, MAX_HIGHLIGHTED) };
}

function loadPreferences(): CockpitPreferences {
  if (typeof window === "undefined") return defaults();
  try {
    return sanitizePreferences(window.localStorage.getItem(STORAGE_KEY));
  } catch {
    // localStorage indisponível (modo privado, política do navegador): usa o padrão.
    return defaults();
  }
}

export function useCockpitCards() {
  const [preferences, setPreferences] = useState<CockpitPreferences>(loadPreferences);

  const persist = useCallback((next: CockpitPreferences) => {
    setPreferences(next);
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
  }, []);

  const toggleHighlight = useCallback(
    (id: CockpitCardId) => {
      const selected = preferences.highlighted.includes(id);
      if (selected) return false;
      const currentByOrder = preferences.order.filter((item) =>
        preferences.highlighted.includes(item)
      );
      persist({
        ...preferences,
        highlighted: [...currentByOrder.slice(0, MAX_HIGHLIGHTED - 1), id],
      });
      return true;
    },
    [persist, preferences]
  );

  const move = useCallback(
    (id: CockpitCardId, offset: -1 | 1) => {
      const index = preferences.order.indexOf(id);
      const nextIndex = index + offset;
      if (index < 0 || nextIndex < 0 || nextIndex >= preferences.order.length) return;
      const order = [...preferences.order];
      [order[index], order[nextIndex]] = [order[nextIndex], order[index]];
      persist({ ...preferences, order });
    },
    [persist, preferences]
  );

  const reset = useCallback(() => persist(defaults()), [persist]);
  const orderById = useMemo(
    () =>
      Object.fromEntries(preferences.order.map((id, index) => [id, index])) as Record<
        CockpitCardId,
        number
      >,
    [preferences.order]
  );

  return {
    cards: COCKPIT_CARDS,
    preferences,
    orderById,
    toggleHighlight,
    move,
    reset,
  };
}
