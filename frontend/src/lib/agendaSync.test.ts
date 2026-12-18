import { QueryClient } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi, type MockInstance } from "vitest";

vi.mock("./auroraApi", () => ({ auroraApi: { syncAgenda: vi.fn() } }));

import { AGENDA_SYNC_FAIL_MESSAGE, AGENDA_SYNC_OK_MESSAGE, syncAgenda } from "./agendaSync";
import { auroraApi } from "./auroraApi";

describe("syncAgenda", () => {
  let client: QueryClient;
  let invalidate: MockInstance<QueryClient["invalidateQueries"]>;

  beforeEach(() => {
    vi.clearAllMocks();
    client = new QueryClient();
    invalidate = vi.spyOn(client, "invalidateQueries");
  });

  it("recarrega os cards de agenda só depois de sincronizar", async () => {
    vi.mocked(auroraApi.syncAgenda).mockResolvedValue({ sincronizado: true });

    const outcome = await syncAgenda(client);

    expect(outcome).toEqual({ synced: true, message: AGENDA_SYNC_OK_MESSAGE });
    const keys = invalidate.mock.calls.map(([filters]) => filters?.queryKey);
    expect(keys).toEqual([["aurora", "agenda"], ["personal-calendar"]]);
  });

  it("usa a fala do backend quando existe", async () => {
    vi.mocked(auroraApi.syncAgenda).mockResolvedValue({
      sincronizado: true,
      fala: "Agenda sincronizada às 10:00.",
    });

    expect((await syncAgenda(client)).message).toBe("Agenda sincronizada às 10:00.");
  });

  it("devolve o motivo e não recarrega quando o Hermes não sincronizou", async () => {
    vi.mocked(auroraApi.syncAgenda).mockResolvedValue({
      sincronizado: false,
      motivo: "O gateway do Hermes está parado.",
    });

    const outcome = await syncAgenda(client);

    expect(outcome).toEqual({ synced: false, message: "O gateway do Hermes está parado." });
    expect(invalidate).not.toHaveBeenCalled();
  });

  it("devolve mensagem amigável em erro de rede ou HTTP", async () => {
    vi.mocked(auroraApi.syncAgenda).mockRejectedValue(new Error("boom"));

    expect(await syncAgenda(client)).toEqual({ synced: false, message: AGENDA_SYNC_FAIL_MESSAGE });
    expect(invalidate).not.toHaveBeenCalled();
  });

  it("não dispara duas sincronizações ao mesmo tempo", async () => {
    vi.mocked(auroraApi.syncAgenda).mockResolvedValue({ sincronizado: true });

    await Promise.all([syncAgenda(client), syncAgenda(client)]);

    expect(auroraApi.syncAgenda).toHaveBeenCalledTimes(1);
  });
});
