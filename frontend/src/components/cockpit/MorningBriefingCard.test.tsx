import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { morningBriefingFixture } from "../../test/auroraFixture";
import { MorningBriefingCard } from "./MorningBriefingCard";

const getMorningBriefing = vi.fn();

vi.mock("../../lib/auroraApi", () => ({
  auroraApi: { getMorningBriefing: () => getMorningBriefing() },
}));

function renderCard() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MorningBriefingCard />
    </QueryClientProvider>
  );
}

function meeting(
  title: string,
  hour: string,
  kind: "daily" | "retro" | "regular",
  extra: { online: boolean; recording: boolean | null }
) {
  return {
    id: `${title}-${hour}`,
    title,
    start: `2026-11-16T${hour}:00-03:00`,
    kind,
    matched: extra.recording,
    ...extra,
  };
}

function tile(label: string): HTMLElement {
  const heading = screen.getByText(label);
  return heading.parentElement as HTMLElement;
}

describe("MorningBriefingCard", () => {
  beforeEach(() => {
    getMorningBriefing.mockReset();
  });

  it("mostra abertura, reuniões, horas, primeira reunião, clima, incidentes, radar e tarefas", async () => {
    getMorningBriefing.mockResolvedValue(morningBriefingFixture());
    renderCard();

    expect(await screen.findByText(/Hoje são 3 reuniões/)).toBeInTheDocument();
    expect(tile("Reuniões")).toHaveTextContent("3");
    expect(tile("Reuniões")).toHaveTextContent("1 conflito");
    expect(tile("Horas ocupadas")).toHaveTextContent("2,5 h");
    expect(tile("Primeira reunião")).toHaveTextContent("09:00");
    expect(tile("Primeira reunião")).toHaveTextContent("Reuniao Alfa");
    expect(tile("Clima")).toHaveTextContent("Parcialmente nublado, 22,5 °C");
    expect(tile("Clima")).toHaveTextContent("17–29 °C");
    expect(tile("Clima")).toHaveTextContent("1 alerta ativo: Chuvas intensas");
    expect(tile("Incidentes")).toHaveTextContent("API Aurora · desde 16/11 06:00");
    expect(tile("Tarefas abertas")).toHaveTextContent("4");
    expect(tile("Tarefas abertas")).toHaveTextContent("1 atrasada");
    const radar = within(screen.getByRole("list", { name: "Top 3 do Radar IA" }));
    expect(radar.getAllByRole("listitem").map((item) => item.textContent)).toEqual([
      "Notícia 1",
      "Notícia 2",
      "Notícia 3",
    ]);
    expect(screen.getByText("Gerado às 07:10")).toBeInTheDocument();
  });

  it("marca como indisponível só a seção que falhou", async () => {
    getMorningBriefing.mockResolvedValue(
      morningBriefingFixture({
        unavailable: ["radar", "uptime"],
        sections: {
          ...morningBriefingFixture().sections,
          radar: { available: false },
          uptime: { available: false },
        },
      })
    );
    renderCard();

    await screen.findByText(/Hoje são 3 reuniões/);
    expect(tile("Radar IA")).toHaveTextContent("Indisponível");
    expect(tile("Incidentes")).toHaveTextContent("Indisponível");
    expect(tile("Reuniões")).toHaveTextContent("3");
    expect(screen.queryByRole("list", { name: "Top 3 do Radar IA" })).not.toBeInTheDocument();
  });

  it("mostra estados vazios: sem reuniões, sem incidentes e radar de outro dia", async () => {
    const base = morningBriefingFixture();
    getMorningBriefing.mockResolvedValue(
      morningBriefingFixture({
        sections: {
          ...base.sections,
          agenda: {
            available: true,
            total: 0,
            busy_hours: 0,
            conflicts: 0,
            conflict_pairs: [],
            first_meeting: null,
          },
          uptime: { available: true, targets: 2, open_incidents: [] },
          radar: {
            available: true,
            date: "2026-11-13",
            is_today: false,
            headline: "Sexta",
            top: [{ title: "Antiga", why_it_matters: "" }],
          },
        },
      })
    );
    renderCard();

    await screen.findByText(/Hoje são 3 reuniões/);
    expect(tile("Primeira reunião")).toHaveTextContent("Sem reuniões");
    expect(tile("Incidentes")).toHaveTextContent("Nenhum aberto");
    expect(tile("Radar IA")).toHaveTextContent("Último relatório: 13/11");
  });

  it("mostra o erro da API sem quebrar o cockpit", async () => {
    getMorningBriefing.mockRejectedValue(new Error("Permissão negada"));
    renderCard();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Não foi possível carregar o Bom dia. Permissão negada"
    );
  });

  it("mostra o carregamento enquanto a requisição está pendente", () => {
    getMorningBriefing.mockReturnValue(new Promise(() => undefined));
    renderCard();
    expect(screen.getByLabelText("Carregando bom dia")).toBeInTheDocument();
  });

  it("mostra clima com alerta amarelo e períodos de chuva", async () => {
    const base = morningBriefingFixture();
    getMorningBriefing.mockResolvedValue(
      morningBriefingFixture({
        sections: {
          ...base.sections,
          weather: {
            ...(base.sections.weather as Extract<
              typeof base.sections.weather,
              { available: true }
            >),
            has_yellow_alert: true,
            rain: { will_rain: true, prob_max: 80, periods: ["tarde", "noite"] },
          },
        },
      })
    );
    renderCard();

    await screen.findByText(/Hoje são 3 reuniões/);
    expect(screen.getByTestId("yellow-alert")).toHaveTextContent("Alerta amarelo");
    expect(tile("Clima")).toHaveTextContent("Chuva prevista (até 80%): tarde, noite");
  });

  it("avisa 'não vai gravar' só para reunião comum, nunca para daily/retro", async () => {
    const base = morningBriefingFixture();
    getMorningBriefing.mockResolvedValue(
      morningBriefingFixture({
        sections: {
          ...base.sections,
          meetings: {
            available: true,
            total: 4,
            recording_count: 1,
            missing_recording: [
              { title: "Alinhamento cliente", start: "2026-11-16T11:00:00-03:00" },
            ],
            meetings: [
              meeting("Daily time", "09:00", "daily", { online: true, recording: false }),
              meeting("Retro sprint", "10:00", "retro", { online: true, recording: false }),
              meeting("Alinhamento cliente", "11:00", "regular", {
                online: true,
                recording: false,
              }),
              meeting("Planejamento", "14:00", "regular", { online: true, recording: true }),
            ],
          },
        },
      })
    );
    renderCard();

    await screen.findByText(/Hoje são 3 reuniões/);
    const list = within(screen.getByRole("list", { name: "Reuniões e gravação" }));
    const rows = list.getAllByRole("listitem");
    expect(rows[0]).not.toHaveTextContent("não vai gravar");
    expect(rows[1]).not.toHaveTextContent("não vai gravar");
    expect(rows[2]).toHaveTextContent("Alinhamento cliente");
    expect(rows[2]).toHaveTextContent("não vai gravar");
    expect(rows[3]).toHaveTextContent("vai gravar");
    expect(rows[3]).not.toHaveTextContent("não vai gravar");
    expect(screen.getByRole("status")).toHaveTextContent("1 reunião não vai gravar");
  });

  it("lista itens do Azure, sugestões de projetos e estados vazios/erro", async () => {
    const base = morningBriefingFixture();
    getMorningBriefing.mockResolvedValue(
      morningBriefingFixture({
        sections: {
          ...base.sections,
          azure_devops: {
            available: true,
            configured: true,
            count: 1,
            items: [
              {
                id: 123,
                title: "Corrigir login",
                state: "Active",
                type: "Bug",
                project: "Alfa",
                iteration: "Sprint 4",
                due: null,
                url: "https://dev.azure.com/org/Alfa/_workitems/edit/123",
              },
            ],
          },
          projects: {
            available: true,
            total: 1,
            top: [
              {
                name: "Aurora",
                last_activity: null,
                next_action: null,
                suggestion: "Retomar o PR do clima",
              },
            ],
          },
        },
      })
    );
    renderCard();

    await screen.findByText(/Hoje são 3 reuniões/);
    expect(screen.getByRole("link", { name: "Corrigir login" })).toHaveAttribute(
      "href",
      "https://dev.azure.com/org/Alfa/_workitems/edit/123"
    );
    expect(tile("Projetos")).toHaveTextContent("Aurora · Retomar o PR do clima");
  });

  it("Azure não configurado ou com erro e título de amanhã à noite", async () => {
    const base = morningBriefingFixture();
    getMorningBriefing.mockResolvedValue(
      morningBriefingFixture({
        period: "night",
        scope: "tomorrow",
        sections: {
          ...base.sections,
          azure_devops: { available: true, configured: false, count: 0, items: [] },
        },
      })
    );
    renderCard();

    await screen.findByText(/Hoje são 3 reuniões/);
    expect(tile("Azure DevOps")).toHaveTextContent("Não configurado");
    expect(screen.getByText("Boa noite · amanhã")).toBeInTheDocument();
  });

  it.each(["javascript:alert(1)", "data:text/html,<script>alert(1)</script>", "not a url"])(
    "URL insegura %s do Azure não vira link, só texto",
    async (url) => {
      const base = morningBriefingFixture();
      getMorningBriefing.mockResolvedValue(
        morningBriefingFixture({
          sections: {
            ...base.sections,
            azure_devops: {
              available: true,
              configured: true,
              count: 1,
              items: [
                {
                  id: 9,
                  title: "Item suspeito",
                  state: "New",
                  type: "Task",
                  project: "Alfa",
                  iteration: null,
                  due: null,
                  url,
                },
              ],
            },
          },
        })
      );
      renderCard();

      await screen.findByText(/Hoje são 3 reuniões/);
      expect(screen.getByText("Item suspeito")).toBeInTheDocument();
      expect(screen.queryByRole("link", { name: "Item suspeito" })).not.toBeInTheDocument();
    }
  );

  it("meeting-bot indisponível: lista as reuniões, mostra o motivo e não avisa 'não vai gravar'", async () => {
    const base = morningBriefingFixture();
    getMorningBriefing.mockResolvedValue(
      morningBriefingFixture({
        sections: {
          ...base.sections,
          meetings: {
            available: false,
            reason: "Meetbot inacessível",
            total: 1,
            missing_recording: [],
            meetings: [
              {
                ...meeting("Alinhamento cliente", "11:00", "regular", {
                  online: true,
                  recording: null,
                }),
                matched: null,
              },
            ],
          },
        },
      })
    );
    renderCard();

    await screen.findByText(/Hoje são 3 reuniões/);
    expect(tile("Gravação das reuniões")).toHaveTextContent(
      "meeting-bot indisponível: Meetbot inacessível"
    );
    expect(tile("Gravação das reuniões")).toHaveTextContent("Alinhamento cliente");
    expect(tile("Gravação das reuniões")).not.toHaveTextContent("não vai gravar");
  });

  it("reunião sem link (offline) com recording false não gera aviso", async () => {
    const base = morningBriefingFixture();
    getMorningBriefing.mockResolvedValue(
      morningBriefingFixture({
        sections: {
          ...base.sections,
          meetings: {
            available: true,
            total: 1,
            missing_recording: [],
            meetings: [meeting("Café", "15:00", "regular", { online: false, recording: false })],
          },
        },
      })
    );
    renderCard();

    await screen.findByText(/Hoje são 3 reuniões/);
    expect(tile("Gravação das reuniões")).not.toHaveTextContent("não vai gravar");
  });

  it("seções novas com falha da fonte (available: false) viram Indisponível", async () => {
    const base = morningBriefingFixture();
    getMorningBriefing.mockResolvedValue(
      morningBriefingFixture({
        sections: {
          ...base.sections,
          meetings: { available: false },
          azure_devops: { available: false },
          projects: { available: false },
        },
      })
    );
    renderCard();

    await screen.findByText(/Hoje são 3 reuniões/);
    expect(tile("Gravação das reuniões")).toHaveTextContent("Indisponível");
    expect(tile("Azure DevOps")).toHaveTextContent("Indisponível");
    expect(tile("Projetos")).toHaveTextContent("Indisponível");
  });

  it("à noite mostra a previsão de amanhã mesmo sem leitura atual", async () => {
    const base = morningBriefingFixture();
    const weather = base.sections.weather as Extract<
      typeof base.sections.weather,
      { available: true }
    >;
    getMorningBriefing.mockResolvedValue(
      morningBriefingFixture({
        period: "night",
        scope: "tomorrow",
        sections: { ...base.sections, weather: { ...weather, current: null } },
      })
    );
    renderCard();

    await screen.findByText(/Hoje são 3 reuniões/);
    expect(tile("Clima")).toHaveTextContent("Pancadas de chuva");
    expect(tile("Clima")).toHaveTextContent("17–29 °C");
  });

  describe("métricas de negócio", () => {
    const source = (overrides = {}) => ({
      id: "magnetus",
      name: "Magnetus IA",
      as_of: "2026-11-15T21:00:00-03:00",
      stale: false,
      metrics: [
        {
          key: "assinaturas_novas",
          label: "novas assinaturas",
          value: 3,
          unit: "count" as const,
          delta_pct: 50,
        },
        {
          key: "vendas_valor",
          label: "vendas",
          value: 1234.5,
          unit: "BRL" as const,
          delta_pct: -2.5,
        },
        { key: "mrr", label: "MRR", value: 900, unit: "BRL" as const, delta_pct: null },
      ],
      warnings: ["Stripe fora do ar"],
      error: null,
      ...overrides,
    });

    function withBusiness(business: unknown) {
      const base = morningBriefingFixture();
      getMorningBriefing.mockResolvedValue(
        morningBriefingFixture({
          sections: { ...base.sections, business } as typeof base.sections,
        })
      );
      renderCard();
    }

    it("mostra fonte, valores em BRL e contagens, variação e avisos", async () => {
      withBusiness({ available: true, sources: [source()] });

      await screen.findByText(/Hoje são 3 reuniões/);
      const negocio = within(tile("Negócio"));
      expect(negocio.getByText("Magnetus IA")).toBeInTheDocument();
      const metricas = within(negocio.getByRole("list", { name: "Métricas de Magnetus IA" }));
      const itens = metricas.getAllByRole("listitem").map((item) => item.textContent);
      expect(itens[0]).toMatch(/novas assinaturas: 3\+50%/);
      expect(itens[1]).toMatch(/vendas: R\$\s1\.234,50-2,5%/);
      expect(itens[2]).toMatch(/MRR: R\$\s900,00$/);
      expect(metricas.getByLabelText("variação de +50%")).toBeInTheDocument();
      expect(negocio.getByText("Aviso: Stripe fora do ar")).toBeInTheDocument();
      expect(negocio.getByText(/dados de 15\/11 21:00/)).toBeInTheDocument();
      expect(negocio.queryByText("dado desatualizado")).not.toBeInTheDocument();
    });

    it("marca dado desatualizado e erro de fonte sem derrubar as demais", async () => {
      withBusiness({
        available: true,
        sources: [
          source({ stale: true }),
          source({
            id: "scout",
            name: "ScoutManager",
            metrics: [],
            warnings: [],
            as_of: null,
            error: "A fonte respondeu HTTP 500",
          }),
        ],
      });

      await screen.findByText(/Hoje são 3 reuniões/);
      const negocio = within(tile("Negócio"));
      expect(negocio.getByText("dado desatualizado")).toBeInTheDocument();
      expect(negocio.getByText("ScoutManager")).toBeInTheDocument();
      expect(negocio.getByText("Indisponível: A fonte respondeu HTTP 500")).toBeInTheDocument();
    });

    it("sem fontes e seção indisponível têm texto próprio", async () => {
      withBusiness({ available: true, reason: "not_configured", sources: [] });
      await screen.findByText(/Hoje são 3 reuniões/);
      expect(tile("Negócio")).toHaveTextContent("Nenhuma fonte configurada");
    });

    it("seção business indisponível mostra Indisponível", async () => {
      withBusiness({ available: false });
      await screen.findByText(/Hoje são 3 reuniões/);
      expect(tile("Negócio")).toHaveTextContent("Indisponível");
    });

    it("briefing antigo sem a seção business não mostra o bloco", async () => {
      getMorningBriefing.mockResolvedValue(morningBriefingFixture());
      renderCard();
      await screen.findByText(/Hoje são 3 reuniões/);
      expect(screen.queryByText("Negócio")).not.toBeInTheDocument();
    });
  });

  describe("deploy e CI falhando nos projetos", () => {
    function withProjects(top: unknown[]) {
      const base = morningBriefingFixture();
      getMorningBriefing.mockResolvedValue(
        morningBriefingFixture({
          sections: {
            ...base.sections,
            projects: { available: true, total: top.length, ci_configured: true, top },
          } as typeof base.sections,
        })
      );
      renderCard();
    }

    it("avisa deploy e CI com link seguro para a execução", async () => {
      withProjects([
        {
          name: "Magnetus",
          last_activity: null,
          next_action: null,
          suggestion: "Avance",
          ci_alerts: [
            {
              kind: "deploy",
              workflow: "Deploy",
              failures: 3,
              url: "https://github.com/dono/magnetus/actions/runs/1",
            },
            { kind: "ci", workflow: "CI", failures: 2, url: "javascript:alert(1)" },
          ],
        },
      ]);

      await screen.findByText(/Hoje são 3 reuniões/);
      const link = screen.getByRole("link", {
        name: 'Deploy "Deploy" falhou nas 3 últimas execuções',
      });
      expect(link).toHaveAttribute("href", "https://github.com/dono/magnetus/actions/runs/1");
      expect(link).toHaveAttribute("rel", "noopener noreferrer");
      expect(tile("Projetos")).toHaveTextContent('CI "CI" falhou nas 2 últimas execuções');
      expect(screen.queryByRole("link", { name: /CI "CI"/ })).not.toBeInTheDocument();
    });

    it("projeto sem alertas não mostra aviso e erro do GitHub vira nota discreta", async () => {
      withProjects([
        { name: "Aurora", last_activity: null, next_action: null, suggestion: "Retomar" },
        {
          name: "Scout",
          last_activity: null,
          next_action: null,
          suggestion: "Ver",
          ci_error: "GitHub recusou o token",
        },
      ]);

      await screen.findByText(/Hoje são 3 reuniões/);
      expect(tile("Projetos")).not.toHaveTextContent("falhou nas");
      expect(tile("Projetos")).toHaveTextContent("CI indisponível");
      expect(tile("Projetos")).not.toHaveTextContent("recusou");
    });
  });
});
