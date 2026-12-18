import type {
  AuroraAgendaDay,
  AuroraAlert,
  AuroraAlertsPage,
  AuroraMorningBriefing,
  AuroraUptimeTarget,
  AuroraWeather,
} from "../types/aurora";

/** Agenda de exemplo (só testes): 1 conflito, 1 Tentative, 1 recorrente, 1 Teams. */
export function agendaFixture(overrides: Partial<AuroraAgendaDay> = {}): AuroraAgendaDay {
  const daily = {
    id: "e1",
    title: "Daily do time",
    start: "2026-11-13T09:00:00-03:00",
    end: "2026-11-13T09:30:00-03:00",
    all_day: false,
    organizer: "Ana Souza",
    status: "Busy",
    recurring: true,
    teams: true,
    conflict: false,
  };
  return {
    date: "2026-11-13",
    captured_at: "2026-11-13T08:00:00-03:00",
    events: [
      daily,
      {
        ...daily,
        id: "e2",
        title: "Revisão de arquitetura",
        start: "2026-11-13T10:00:00-03:00",
        end: "2026-11-13T11:00:00-03:00",
        recurring: false,
        teams: false,
        conflict: true,
      },
      {
        ...daily,
        id: "e3",
        title: "Almoço com cliente",
        start: "2026-11-13T10:30:00-03:00",
        end: "2026-11-13T11:30:00-03:00",
        status: "Tentative",
        recurring: false,
        teams: false,
        conflict: true,
        organizer: null,
      },
      {
        ...daily,
        id: "e4",
        title: "Planejamento semanal",
        start: "2026-11-13T14:00:00-03:00",
        end: "2026-11-13T15:00:00-03:00",
        status: "Tentative",
        recurring: false,
        teams: false,
      },
    ],
    conflicts: [
      {
        a_id: "e2",
        b_id: "e3",
        a_title: "Revisão de arquitetura",
        b_title: "Almoço com cliente",
        overlap_minutes: 30,
      },
    ],
    free_blocks: [
      { start: "2026-11-13T09:30:00-03:00", end: "2026-11-13T10:00:00-03:00", minutes: 30 },
      { start: "2026-11-13T11:30:00-03:00", end: "2026-11-13T14:00:00-03:00", minutes: 150 },
    ],
    busy_hours: 3.5,
    next_event: daily,
    ...overrides,
  };
}

export function weatherFixture(overrides: Partial<AuroraWeather> = {}): AuroraWeather {
  return {
    location: { name: "Curitiba", uf: "PR", ibge: "4106902", lat: -25.43, lon: -49.27 },
    updated_at: "2026-11-13T08:00:00-03:00",
    current: {
      time: "2026-11-13T08:00",
      temperature_c: 22.4,
      apparent_c: 21.6,
      humidity: 70,
      precipitation_mm: 0,
      wind_kmh: 12,
      weather_code: 3,
      description: "Nublado",
    },
    hourly: Array.from({ length: 12 }, (_, index) => ({
      time: `2026-11-13T${String(9 + index).padStart(2, "0")}:00`,
      temperature_c: 22 + index,
      precipitation_probability: index * 5,
      precipitation_mm: 0,
      weather_code: 61,
    })),
    daily: [0, 1, 2].map((index) => ({
      date: `2026-11-${13 + index}`,
      t_min: 15 + index,
      t_max: 26 + index,
      precipitation_sum_mm: 1.5,
      precipitation_probability_max: 40,
      weather_code: 80,
      description: `Pancadas de chuva ${index + 1}`,
    })),
    alerts: [
      {
        id: 1,
        source: "inmet",
        event: "Tempestade",
        severity: "Perigo",
        color: "orange",
        starts_at: "2026-11-13T12:00:00-03:00",
        ends_at: "2026-11-14T12:00:00-03:00",
        area: "Curitiba e região",
        description: "Chuva intensa com rajadas de vento.",
        instruction: "Evite áreas alagadas.",
        url: "https://alertas2.inmet.gov.br/1",
      },
      {
        id: 2,
        source: "idap",
        event: "Baixa umidade",
        severity: "Atenção",
        color: "yellow",
        starts_at: null,
        ends_at: null,
        area: null,
        description: null,
        instruction: null,
        url: "javascript:alert(1)",
      },
    ],
    ...overrides,
  };
}

/** Alerta de exemplo (só testes). */
export function alertFixture(overrides: Partial<AuroraAlert> = {}): AuroraAlert {
  return {
    id: "a1",
    at: "2026-11-13T12:00:00-03:00",
    level: "importante",
    title: "Latência alta",
    body: "O serviço api respondeu acima de 2 s.",
    source: "uptime",
    seen: false,
    ...overrides,
  };
}

export function alertsPageFixture(
  items: AuroraAlert[],
  overrides: Partial<AuroraAlertsPage> = {}
): AuroraAlertsPage {
  return {
    items,
    total: items.length,
    unread_count: items.filter((item) => !item.seen).length,
    limit: 50,
    offset: 0,
    ...overrides,
  };
}

/** Alvo monitorado de exemplo (só testes): no ar, 99,9% em 24 h, p50 120 ms. */
export function uptimeTargetFixture(
  overrides: Partial<AuroraUptimeTarget> = {}
): AuroraUptimeTarget {
  return {
    id: "t1",
    name: "API Aurora",
    url: "https://api.example.test/health",
    criticality: "alta",
    status: "up",
    last_checked_at: "2026-11-13T12:00:00-03:00",
    last_latency_ms: 118,
    last_status_code: 200,
    last_error: null,
    uptime_24h: 99.9,
    uptime_7d: 99.5,
    p50_ms: 120,
    p95_ms: 300,
    tls_expires_at: "2027-03-01T00:00:00Z",
    tls_days_left: 90,
    incident_open: false,
    incident_started_at: null,
    ...overrides,
  };
}

/** Bom dia de exemplo (só testes): todas as seções disponíveis. */
export function morningBriefingFixture(
  overrides: Partial<AuroraMorningBriefing> = {}
): AuroraMorningBriefing {
  return {
    date: "2026-11-16",
    generated_at: "2026-11-16T07:10:00-03:00",
    title: "Bom dia — 3 reuniões, 2 alertas",
    meetings: 3,
    alerts: 2,
    opening: "Bom dia. Hoje são 3 reuniões (2,5 h ocupadas), a primeira às 09:00.",
    opening_source: "deterministic",
    unavailable: [],
    sections: {
      agenda: {
        available: true,
        total: 3,
        busy_hours: 2.5,
        conflicts: 1,
        conflict_pairs: [["Reuniao Alfa", "Reuniao Beta"]],
        first_meeting: { title: "Reuniao Alfa", start: "2026-11-16T09:00:00-03:00" },
      },
      weather: {
        available: true,
        location: "São Paulo",
        current: { temperature_c: 22.5, description: "Parcialmente nublado" },
        today: {
          t_min: 17,
          t_max: 29,
          precipitation_probability_max: 40,
          description: "Pancadas de chuva",
        },
        alerts: [{ event: "Chuvas intensas", color: "orange", severity: "Perigo" }],
      },
      uptime: {
        available: true,
        targets: 2,
        open_incidents: [{ name: "API Aurora", started_at: "2026-11-16T06:00:00-03:00" }],
      },
      radar: {
        available: true,
        date: "2026-11-16",
        is_today: true,
        headline: "Dia de IA",
        top: [
          { title: "Notícia 1", why_it_matters: "Porque 1" },
          { title: "Notícia 2", why_it_matters: "Porque 2" },
          { title: "Notícia 3", why_it_matters: "Porque 3" },
        ],
      },
      tasks: {
        available: true,
        open: 4,
        overdue: 1,
        top: [{ title: "Atrasada", priority: "high", end_date: "2026-11-12", project: null }],
      },
    },
    ...overrides,
  };
}
