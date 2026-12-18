import { renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { ROUTES } from "./routes";
import { COCKPIT_CARDS, sanitizePreferences, useCockpitCards } from "./cockpitCards";

const STORAGE_KEY = "aurora.cockpit.cards.v1";
const DEFAULT_ORDER = [
  "tasks",
  "radar-ia",
  "briefing",
  "calendar",
  "agenda-outlook",
  "weather",
  "health",
  "morning-briefing",
  "agora",
];
const DEFAULT_HIGHLIGHTED = ["tasks", "radar-ia", "briefing", "calendar"];

describe("cockpitCards — preferências guardadas", () => {
  beforeEach(() => window.localStorage.clear());

  it("define radar-ia logo depois de tarefas e destacado por padrão", () => {
    const radar = COCKPIT_CARDS.find((card) => card.id === "radar-ia");
    const tasks = COCKPIT_CARDS.find((card) => card.id === "tasks");
    expect(radar?.defaultHighlighted).toBe(true);
    expect(radar?.defaultOrder).toBe((tasks?.defaultOrder ?? -1) + 1);
    expect(sanitizePreferences(null).order).toEqual(DEFAULT_ORDER);
  });

  it("registra agenda-outlook e weather logo depois de calendar, sem destaque", () => {
    const ids = COCKPIT_CARDS.map((card) => card.id);
    expect(ids).toEqual(DEFAULT_ORDER);
    for (const id of ["agenda-outlook", "weather"]) {
      expect(COCKPIT_CARDS.find((card) => card.id === id)?.defaultHighlighted).toBe(false);
    }
    expect(COCKPIT_CARDS.find((card) => card.id === "weather")?.route).toBe(ROUTES.weather);
  });

  it("registra health (Saúde) sem destaque e sem rota própria", () => {
    const health = COCKPIT_CARDS.find((card) => card.id === "health");
    expect(health).toMatchObject({ title: "Saúde", route: null, defaultHighlighted: false });
  });

  it("registra morning-briefing (Bom dia) sem destaque e sem rota própria", () => {
    const morning = COCKPIT_CARDS.find((card) => card.id === "morning-briefing");
    expect(morning).toMatchObject({ title: "Bom dia", route: null, defaultHighlighted: false });
  });

  it("registra agora (Agora) por último, sem destaque e sem rota própria", () => {
    const agora = COCKPIT_CARDS.find((card) => card.id === "agora");
    expect(COCKPIT_CARDS[COCKPIT_CARDS.length - 1]).toBe(agora);
    expect(agora).toMatchObject({ title: "Agora", route: null, defaultHighlighted: false });
  });

  it("mantém exatamente quatro cards destacados por padrão", () => {
    expect(COCKPIT_CARDS.filter((card) => card.defaultHighlighted)).toHaveLength(4);
    expect(sanitizePreferences(null).highlighted).toEqual(DEFAULT_HIGHLIGHTED);
  });

  it("não promove os cards novos em preferências antigas com quatro destaques", () => {
    const stored = JSON.stringify({
      order: ["tasks", "radar-ia", "briefing", "calendar"],
      highlighted: ["tasks", "radar-ia", "briefing", "calendar"],
    });
    expect(sanitizePreferences(stored)).toEqual({
      order: DEFAULT_ORDER,
      highlighted: DEFAULT_HIGHLIGHTED,
    });
  });

  it("preserva a escolha de quem destacou um card novo e nunca passa de quatro", () => {
    const stored = JSON.stringify({
      order: DEFAULT_ORDER,
      highlighted: ["tasks", "radar-ia", "briefing", "weather"],
    });
    expect(sanitizePreferences(stored).highlighted).toEqual([
      "tasks",
      "radar-ia",
      "briefing",
      "weather",
    ]);
    const excess = JSON.stringify({
      order: DEFAULT_ORDER,
      highlighted: ["tasks", "radar-ia", "briefing", "calendar", "weather", "agenda-outlook"],
    });
    expect(sanitizePreferences(excess).highlighted).toHaveLength(4);
  });

  it("descarta ids removidos de preferências antigas e acrescenta radar-ia", () => {
    const legacy = JSON.stringify({
      order: ["emails", "news", "morning-jest", "tasks", "briefing", "calendar"],
      highlighted: ["tasks", "briefing", "calendar", "emails"],
    });
    const result = sanitizePreferences(legacy);
    expect(result.order).toEqual(DEFAULT_ORDER);
    expect(result.highlighted).toEqual(expect.arrayContaining(DEFAULT_HIGHLIGHTED));
    expect(result.highlighted).toHaveLength(4);
    expect([...result.order, ...result.highlighted]).not.toContain("emails");
    expect([...result.order, ...result.highlighted]).not.toContain("morning-jest");
  });

  it("insere radar-ia depois de tarefas, mesmo com ordem personalizada, sem duplicar", () => {
    const stored = JSON.stringify({
      order: ["calendar", "briefing", "tasks", "tasks", "digest"],
      highlighted: ["calendar", "tasks", "tasks"],
    });
    const result = sanitizePreferences(stored);
    expect(result.order).toEqual([
      "calendar",
      "agenda-outlook",
      "weather",
      "health",
      "morning-briefing",
      "agora",
      "briefing",
      "tasks",
      "radar-ia",
    ]);
    expect(new Set(result.order).size).toBe(result.order.length);
    expect(result.highlighted).toEqual(["calendar", "tasks", "radar-ia"]);
  });

  it("preserva preferências válidas que já contêm radar-ia", () => {
    const stored = JSON.stringify({
      order: ["briefing", "radar-ia", "tasks", "calendar"],
      highlighted: ["briefing", "radar-ia"],
    });
    expect(sanitizePreferences(stored)).toEqual({
      order: [
        "briefing",
        "radar-ia",
        "tasks",
        "calendar",
        "agenda-outlook",
        "weather",
        "health",
        "morning-briefing",
        "agora",
      ],
      highlighted: ["briefing", "radar-ia"],
    });
  });

  it.each(["{not json", "null", "42", '"texto"', "[]", '{"order":"x","highlighted":7}'])(
    "volta ao padrão com valor inválido %s",
    (raw) => {
      const result = sanitizePreferences(raw);
      expect(result.order).toEqual(DEFAULT_ORDER);
      expect(result.highlighted).toEqual(DEFAULT_HIGHLIGHTED);
    }
  );

  it("o hook lê o localStorage legado e não quebra com JSON inválido", () => {
    window.localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({ order: ["news", "emails", "tasks"], highlighted: ["news"] })
    );
    const legacy = renderHook(() => useCockpitCards());
    expect(legacy.result.current.preferences.order).toEqual(DEFAULT_ORDER);
    expect(legacy.result.current.orderById["radar-ia"]).toBe(1);

    window.localStorage.setItem(STORAGE_KEY, "{quebrado");
    const broken = renderHook(() => useCockpitCards());
    expect(broken.result.current.preferences.order).toEqual(DEFAULT_ORDER);
  });
});
