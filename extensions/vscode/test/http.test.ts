import { describe, expect, it, vi } from "vitest";
import { CLIENT_HEADER, HttpClient, HttpError, isAllowedPath, type FetchLike } from "../src/http";
import { BASE, jsonResponse } from "./helpers";

function client(fetchImpl: FetchLike, baseUrl = BASE): HttpClient {
  return new HttpClient({ getBaseUrl: () => baseUrl, clientVersion: "0.1.0", fetchImpl });
}

function okFetch(): ReturnType<typeof vi.fn<FetchLike>> {
  return vi.fn<FetchLike>(async () => jsonResponse({ ok: true }));
}

describe("isAllowedPath", () => {
  it.each([
    "/api/auth/login",
    "/api/auth/refresh",
    "/api/auth/logout",
    "/api/auth/me",
    "/api/aurora/studio",
    "/api/aurora/studio/sessions",
    "/api/aurora/studio/sessions/abc/events",
  ])("permite %s", (path) => {
    expect(isAllowedPath(path)).toBe(true);
  });

  it.each(["/", "/api/health", "/api/auth/bootstrap", "/api/auth/me/x", "/api/aurora/studiox", "/api/aurora"])(
    "recusa %s",
    (path) => {
      expect(isAllowedPath(path)).toBe(false);
    },
  );
});

describe("HttpClient: lista permitida e host", () => {
  it.each([
    "/api/health",
    "/api/auth/bootstrap",
    "api/auth/me",
    "//evil.example/api/auth/me",
    "http://evil.example/api/auth/me",
    "/api/aurora/studio/../auth/bootstrap",
    "/api/aurora/studio/%2e%2e/auth/bootstrap",
    "/api/aurora/studio/%2E%2E/x",
    "/api/aurora/studio\\..\\x",
    "/api/aurora/studio/a%2fb",
    "/api/aurora/studio/a%5cb",
    "/api/aurora/studio/a%5Cb",
    "/api/aurora/studio/a%00b",
    "/api/aurora/studio/x/.\t./sessions",
    "/api/aurora/studio/x/.\n./sessions",
    "/api/auth/login/",
  ])("recusa %s antes de enviar", async (target) => {
    const fetchImpl = okFetch();
    await expect(client(fetchImpl).request(target, { accessToken: "segredo" })).rejects.toMatchObject({
      code: "path_not_allowed",
    });
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it.each(["/api/aurora/studio/sessions?x=/../", "/api/aurora/studio/sessions#/../"])(
    "permite ../ só na query ou no fragmento, sem alterar o caminho: %s",
    async (target) => {
      const fetchImpl = okFetch();
      await client(fetchImpl).request(target);
      expect(fetchImpl).toHaveBeenCalledTimes(1);
      expect(new URL(fetchImpl.mock.calls[0]![0]).pathname).toBe("/api/aurora/studio/sessions");
    },
  );

  it("envia ao host configurado com cabeçalho de cliente e sem Authorization quando não há token", async () => {
    const fetchImpl = okFetch();
    await client(fetchImpl).request("/api/aurora/studio/sessions?limit=20");
    const [url, init] = fetchImpl.mock.calls[0]!;
    expect(url).toBe(`${BASE}/api/aurora/studio/sessions?limit=20`);
    const headers = new Headers(init?.headers);
    expect(headers.get(CLIENT_HEADER)).toBe("vscode/0.1.0");
    expect(headers.get("authorization")).toBeNull();
    expect(init?.redirect).toBe("manual");
  });

  it("envia Bearer, Cookie e corpo JSON quando informados", async () => {
    const fetchImpl = okFetch();
    await client(fetchImpl).request("/api/auth/login", {
      method: "POST",
      accessToken: "tok",
      cookie: "aurora.refresh_token=abc",
      json: { a: 1 },
    });
    const init = fetchImpl.mock.calls[0]![1]!;
    const headers = new Headers(init.headers);
    expect(init.method).toBe("POST");
    expect(headers.get("authorization")).toBe("Bearer tok");
    expect(headers.get("cookie")).toBe("aurora.refresh_token=abc");
    expect(headers.get("content-type")).toBe("application/json");
    expect(init.body).toBe('{"a":1}');
  });

  it.each(["http://example.com", "not a url", "https://a.example/api"])("recusa baseUrl inválida %s", async (base) => {
    const fetchImpl = okFetch();
    await expect(client(fetchImpl, base).request("/api/auth/me")).rejects.toMatchObject({ code: "bad_base_url" });
    expect(fetchImpl).not.toHaveBeenCalled();
  });
});

describe("HttpClient: redirects", () => {
  function redirect(location: string, status = 302): Response {
    return new Response(null, { status, headers: { location } });
  }

  it("não segue redirect para outra origem e não reenvia o token", async () => {
    const fetchImpl = vi.fn<FetchLike>(async () => redirect("http://evil.example/api/auth/me"));
    await expect(client(fetchImpl).request("/api/auth/me", { accessToken: "tok" })).rejects.toMatchObject({
      code: "redirect_blocked",
    });
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });

  it("Cookie e Authorization nunca saem para outra origem num redirect", async () => {
    const fetchImpl = vi.fn<FetchLike>(async () => redirect("http://evil.example/api/auth/me"));
    await client(fetchImpl)
      .request("/api/auth/me", { accessToken: "tok", cookie: "aurora.refresh_token=abc" })
      .catch(() => undefined);
    const hosts = fetchImpl.mock.calls.map(([url]) => new URL(url).origin);
    expect(hosts).toEqual([BASE]);
    const toEvil = fetchImpl.mock.calls.filter(([url]) => new URL(url).hostname === "evil.example");
    expect(toEvil).toHaveLength(0);
  });

  it("não segue Location com ponto-ponto codificado (%2e%2e) que escapa da lista", async () => {
    const fetchImpl = vi.fn<FetchLike>(async () => redirect("/api/aurora/studio/%2e%2e/auth/bootstrap"));
    await expect(client(fetchImpl).request("/api/aurora/studio")).rejects.toMatchObject({ code: "redirect_blocked" });
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });

  it("não segue redirect para a mesma origem com caminho fora da lista", async () => {
    const fetchImpl = vi.fn<FetchLike>(async () => redirect("/api/health"));
    await expect(client(fetchImpl).request("/api/auth/me")).rejects.toMatchObject({ code: "redirect_blocked" });
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });

  it("não segue redirect de POST", async () => {
    const fetchImpl = vi.fn<FetchLike>(async () => redirect("/api/auth/login", 307));
    await expect(
      client(fetchImpl).request("/api/auth/login", { method: "POST", json: {} }),
    ).rejects.toMatchObject({ code: "redirect_blocked" });
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });

  it("segue redirect GET na mesma origem para caminho permitido", async () => {
    const fetchImpl = vi
      .fn<FetchLike>()
      .mockResolvedValueOnce(redirect("/api/aurora/studio/sessions"))
      .mockResolvedValueOnce(jsonResponse({ ok: true }));
    const response = await client(fetchImpl).request("/api/aurora/studio");
    expect(response.status).toBe(200);
    expect(fetchImpl.mock.calls[1]![0]).toBe(`${BASE}/api/aurora/studio/sessions`);
  });

  it("limita a cadeia de redirects", async () => {
    const fetchImpl = vi.fn<FetchLike>(async () => redirect("/api/aurora/studio"));
    await expect(client(fetchImpl).request("/api/aurora/studio")).rejects.toMatchObject({ code: "redirect_blocked" });
    expect(fetchImpl.mock.calls.length).toBeLessThanOrEqual(4);
  });
});

describe("HttpClient: falhas de rede", () => {
  it("mapeia erro de rede sem vazar a causa", async () => {
    const fetchImpl = vi.fn<FetchLike>(async () => {
      throw new TypeError("fetch failed: segredo-na-mensagem");
    });
    const error = await client(fetchImpl)
      .request("/api/auth/me")
      .catch((e: unknown) => e);
    expect(error).toBeInstanceOf(HttpError);
    expect((error as HttpError).code).toBe("network");
    expect((error as HttpError).message).not.toContain("segredo");
  });

  it("mapeia timeout", async () => {
    const fetchImpl = vi.fn<FetchLike>(async () => {
      throw new DOMException("t", "TimeoutError");
    });
    await expect(client(fetchImpl).request("/api/auth/me")).rejects.toMatchObject({ code: "timeout" });
  });
});
