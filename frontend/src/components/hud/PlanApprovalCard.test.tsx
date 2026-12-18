import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AuroraPlanCard } from "../../types/aurora";
import { PlanApprovalCard, type PlanApprovalCardProps } from "./PlanApprovalCard";

vi.mock("../../lib/auroraApi", async () => {
  const actual = await vi.importActual<typeof import("../../lib/auroraApi")>("../../lib/auroraApi");
  return { ...actual, auroraApi: { decidePlan: vi.fn() } };
});

import { AuroraApiError, auroraApi } from "../../lib/auroraApi";

const decidePlan = auroraApi.decidePlan as unknown as ReturnType<typeof vi.fn>;

const PLAN: AuroraPlanCard = {
  id: "12",
  titulo: "Implementa a tela de login",
  projeto: "scoutmanager",
  status: "pending_approval",
  restricted: false,
  passos: ["Ler o código atual", "Criar a tela", "Rodar os testes"],
  expires_at: null,
  expired: false,
};

function setup(plan: Partial<AuroraPlanCard> = {}, props: Partial<PlanApprovalCardProps> = {}) {
  const handlers = { onAdjust: vi.fn(), onDecided: vi.fn(), ...props };
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <PlanApprovalCard plan={{ ...PLAN, ...plan }} {...handlers} />
    </QueryClientProvider>
  );
  return handlers;
}

const approveBtn = () => screen.queryByRole("button", { name: "Aprovar e executar" });

describe("PlanApprovalCard", () => {
  beforeEach(() => {
    decidePlan.mockReset();
  });
  afterEach(() => vi.useRealTimers());

  it("mostra título, projeto, passos e os três botões", () => {
    setup();
    expect(screen.getByRole("heading", { name: "Implementa a tela de login" })).toBeInTheDocument();
    expect(screen.getByText(/scoutmanager/)).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(3);
    expect(approveBtn()).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ajustar" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Recusar" })).toBeInTheDocument();
  });

  it("aprovar chama decidePlan e mostra a execução em andamento", async () => {
    decidePlan.mockResolvedValue({
      id: "12",
      status: "approved",
      run_id: "7",
      run_state: "dispatched",
    });
    const { onDecided } = setup();
    fireEvent.click(approveBtn()!);
    expect(await screen.findByText(/Executando \(run #7\)/)).toBeInTheDocument();
    expect(decidePlan).toHaveBeenCalledWith("12", "approved");
    expect(onDecided).toHaveBeenCalledWith("approved", expect.objectContaining({ run_id: "7" }));
    expect(approveBtn()).toBeNull();
  });

  it("aprovar sem run despachado avisa que nada foi executado", async () => {
    decidePlan.mockResolvedValue({ id: "12", status: "approved" });
    setup();
    fireEvent.click(approveBtn()!);
    expect(await screen.findByText(/nenhuma execução foi despachada/)).toBeInTheDocument();
  });

  it("desabilita os botões durante a requisição", async () => {
    let resolve: (v: unknown) => void = () => undefined;
    decidePlan.mockReturnValue(new Promise((r) => (resolve = r)));
    setup();
    fireEvent.click(approveBtn()!);
    await waitFor(() => expect(approveBtn()).toBeDisabled());
    expect(screen.getByRole("button", { name: "Recusar" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Ajustar" })).toBeDisabled();
    await act(async () => resolve({ id: "12", status: "approved", run_id: "1" }));
  });

  it("recusar chama decidePlan rejected e mostra Recusado", async () => {
    decidePlan.mockResolvedValue({ id: "12", status: "rejected" });
    setup();
    fireEvent.click(screen.getByRole("button", { name: "Recusar" }));
    expect(await screen.findByText("Recusado.")).toBeInTheDocument();
    expect(decidePlan).toHaveBeenCalledWith("12", "rejected");
  });

  it("plano restrito: avisa somente leitura e não oferece Aprovar", () => {
    setup({ restricted: true });
    expect(screen.getByText(/somente leitura nesta fase/)).toBeInTheDocument();
    expect(approveBtn()).toBeNull();
    expect(screen.getByRole("button", { name: "Recusar" })).toBeInTheDocument();
  });

  it("plano expirado: mostra o texto e nenhum botão", () => {
    setup({ expired: true });
    expect(screen.getByText(/expirado, peça de novo/)).toBeInTheDocument();
    expect(screen.queryAllByRole("button")).toHaveLength(0);
  });

  it("expires_at no passado conta como expirado", () => {
    setup({ expires_at: "2020-01-01T00:00:00Z" });
    expect(screen.getByText(/expirado, peça de novo/)).toBeInTheDocument();
    expect(screen.queryAllByRole("button")).toHaveLength(0);
  });

  it("expira sozinho quando expires_at é atingido", () => {
    vi.useFakeTimers();
    setup({ expires_at: new Date(Date.now() + 60_000).toISOString() });
    expect(approveBtn()).toBeInTheDocument();
    act(() => {
      vi.advanceTimersByTime(61_000);
    });
    expect(screen.getByText(/expirado, peça de novo/)).toBeInTheDocument();
    expect(approveBtn()).toBeNull();
  });

  it("410 do backend vira expirado, sem botões", async () => {
    decidePlan.mockRejectedValue(new AuroraApiError("decisao_expirada", 410));
    setup();
    fireEvent.click(approveBtn()!);
    expect(await screen.findByText(/expirado, peça de novo/)).toBeInTheDocument();
    expect(screen.queryAllByRole("button")).toHaveLength(0);
  });

  it("outro erro mostra alerta e mantém os botões para tentar de novo", async () => {
    decidePlan.mockRejectedValue(new AuroraApiError("Falha interna", 500));
    const { onDecided } = setup();
    fireEvent.click(approveBtn()!);
    expect(await screen.findByRole("alert")).toHaveTextContent("Falha interna");
    expect(onDecided).not.toHaveBeenCalled();
    await waitFor(() => expect(approveBtn()).toBeEnabled());
  });

  it("Ajustar chama o callback com o id do plano", () => {
    const { onAdjust } = setup();
    fireEvent.click(screen.getByRole("button", { name: "Ajustar" }));
    expect(onAdjust).toHaveBeenCalledWith("12");
    expect(decidePlan).not.toHaveBeenCalled();
  });
});
