import type { RadarReport } from "../types";

/** Relatório de exemplo usado só nos testes (nunca gravado em storage/). */
export function radarReportFixture(overrides: Partial<RadarReport> = {}): RadarReport {
  const items = Array.from({ length: 6 }, (_, index) => ({
    rank: index + 1,
    title: `Notícia ${index + 1}`,
    summary: `Resumo ${index + 1}`,
    why_it_matters: `Importa porque ${index + 1}`,
    category: index === 0 ? "lancamento" : "mercado",
    impact: index === 0 ? "alto" : "medio",
    companies: ["OpenAI"],
    relevance: ["StarLabs"],
    published_at: "2026-11-12",
    sources: [{ name: `Fonte ${index + 1}`, url: `https://example.com/${index + 1}` }],
  }));
  return {
    schema_version: "1.0",
    date: "2026-11-13",
    generated_at: "2026-11-13T07:15:00-03:00",
    headline: "Dia movimentado em IA",
    items,
    market_pulse: ["Startup X capta US$ 100 mi"],
    watchlist: ["Regulação europeia"],
    content_angle: "Post comparando lançamentos",
    ...overrides,
  };
}
