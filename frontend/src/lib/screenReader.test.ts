import { afterEach, describe, expect, it, vi } from "vitest";
import { captureScreenFrame, readScreenWithAgent, ScreenCaptureError } from "./screenReader";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function stubGetDisplayMedia(impl: () => Promise<MediaStream>) {
  vi.stubGlobal("navigator", {
    ...navigator,
    mediaDevices: { getDisplayMedia: impl },
  });
}

describe("captureScreenFrame — permissões do sistema/navegador", () => {
  it("informa claramente quando o navegador não suporta captura", async () => {
    vi.stubGlobal("navigator", { ...navigator, mediaDevices: undefined });
    await expect(captureScreenFrame()).rejects.toMatchObject({
      name: "ScreenCaptureError",
      code: "unsupported",
    });
  });

  it("informa claramente quando a permissão é negada", async () => {
    stubGetDisplayMedia(() => Promise.reject(new DOMException("denied", "NotAllowedError")));
    const err = await captureScreenFrame().catch((e) => e);
    expect(err).toBeInstanceOf(ScreenCaptureError);
    expect(err.code).toBe("permission-denied");
    expect(err.message).toMatch(/permiss[ãa]o/i);
  });

  it("mapeia falhas genéricas para capture-failed", async () => {
    stubGetDisplayMedia(() => Promise.reject(new Error("boom")));
    const err = await captureScreenFrame().catch((e) => e);
    expect(err).toBeInstanceOf(ScreenCaptureError);
    expect(err.code).toBe("capture-failed");
  });
});

describe("readScreenWithAgent — leitura via agente ativo", () => {
  it("envia a captura ao backend e devolve a descrição do agente", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: () =>
        Promise.resolve({ description: "Navegador aberto na documentação.", agent_id: "acervo" }),
    });
    vi.stubGlobal("fetch", fetchMock);

    const capture = vi.fn().mockResolvedValue("ZmFrZS1pbWFnZQ==");
    const description = await readScreenWithAgent("acervo", "o que vê?", capture);

    expect(description).toBe("Navegador aberto na documentação.");
    expect(capture).toHaveBeenCalledOnce();
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/automations/screen/describe");
    const body = JSON.parse((init as RequestInit).body as string);
    expect(body.agent_id).toBe("acervo");
    expect(body.image_base64).toBe("ZmFrZS1pbWFnZQ==");
  });

  it("propaga erro de permissão sem chamar o backend", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const capture = vi
      .fn()
      .mockRejectedValue(new ScreenCaptureError("permission-denied", "Permissão negada."));

    await expect(readScreenWithAgent("acervo", undefined, capture)).rejects.toMatchObject({
      code: "permission-denied",
    });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("falha com mensagem clara quando a captura vem vazia", async () => {
    const capture = vi.fn().mockResolvedValue("");
    await expect(readScreenWithAgent("aurora", undefined, capture)).rejects.toMatchObject({
      code: "capture-failed",
    });
  });
});
