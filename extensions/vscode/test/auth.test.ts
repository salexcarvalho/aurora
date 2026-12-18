import { describe, expect, it, vi } from "vitest";
import { AuthError, REFRESH_COOKIE_NAME, REFRESH_SECRET_KEY, extractRefreshCookie } from "../src/auth";
import { BASE, FakeBackend, MemorySecrets, jsonResponse, makeRig, tokenBody } from "./helpers";
import type { FetchLike } from "../src/http";

const SENHA = "correct-horse";

function storedToken(secrets: MemorySecrets): string {
  return (JSON.parse(secrets.map.get(REFRESH_SECRET_KEY) ?? "{}") as { token: string }).token;
}

async function signedIn(): Promise<{ backend: FakeBackend; secrets: MemorySecrets; rig: ReturnType<typeof makeRig> }> {
  const backend = new FakeBackend();
  const secrets = new MemorySecrets();
  const rig = makeRig(backend, secrets);
  await rig.auth.login("s@example.com", SENHA);
  return { backend, secrets, rig };
}

describe("extractRefreshCookie", () => {
  it("lê o valor do cookie de refresh e ignora atributos", () => {
    const cookie = `${REFRESH_COOKIE_NAME}=abcdefghijklmnopqrstuvwx_-; HttpOnly; Path=/api/auth`;
    expect(extractRefreshCookie(["outro=1", cookie])).toBe("abcdefghijklmnopqrstuvwx_-");
  });

  it.each([[[]], [["outro=valor-longo-o-bastante-123456"]], [[`${REFRESH_COOKIE_NAME}=; Max-Age=0`]], [[`${REFRESH_COOKIE_NAME}=curto`]]])(
    "devolve undefined quando ausente, apagado ou malformado: %j",
    (entries) => {
      expect(extractRefreshCookie(entries)).toBeUndefined();
    },
  );
});

describe("login", () => {
  it("guarda só o refresh no SecretStorage (com a origem) e a sessão em memória", async () => {
    const { backend, secrets, rig } = await signedIn();
    expect(rig.auth.user?.name).toBe("Usuário");
    expect([...secrets.map.keys()]).toEqual([REFRESH_SECRET_KEY]);
    const record = JSON.parse(secrets.map.get(REFRESH_SECRET_KEY)!) as Record<string, unknown>;
    expect(record).toMatchObject({ v: 1, origin: BASE });
    expect(backend.valid.has(record["token"] as string)).toBe(true);
    expect(secrets.map.get(REFRESH_SECRET_KEY)).not.toContain(SENHA);
  });

  it("não registra senha, token ou e-mail no log", async () => {
    const { secrets, rig } = await signedIn();
    const text = rig.logs.join("\n");
    expect(text).toContain("auth.login.ok");
    expect(text).not.toContain(SENHA);
    expect(text).not.toContain("s@example.com");
    expect(text).not.toContain(storedToken(secrets));
  });

  it("credencial inválida: 401 vira invalid_credentials e nada é guardado", async () => {
    const backend = new FakeBackend();
    const secrets = new MemorySecrets();
    const rig = makeRig(backend, secrets);
    await expect(rig.auth.login("s@example.com", "errada")).rejects.toMatchObject({ code: "invalid_credentials" });
    expect(secrets.map.size).toBe(0);
    expect(rig.auth.user).toBeUndefined();
  });

  it("sem cookie de refresh na resposta: bad_response e nada é guardado", async () => {
    const fetchImpl: FetchLike = async () => jsonResponse(tokenBody());
    const secrets = new MemorySecrets();
    const rig = makeRig(new FakeBackend(), secrets, { fetchImpl });
    await expect(rig.auth.login("a@b.c", "x")).rejects.toBeInstanceOf(AuthError);
    expect(secrets.map.size).toBe(0);
  });

  it.each([{}, { access_token: "t", expires_in: 0, user: { name: "n", email: "e" } }, { access_token: "t", expires_in: 10 }])(
    "corpo inesperado %j vira bad_response",
    async (body) => {
      const fetchImpl: FetchLike = async () => jsonResponse(body, { cookie: "x".repeat(32) });
      const rig = makeRig(new FakeBackend(), new MemorySecrets(), { fetchImpl });
      await expect(rig.auth.login("a@b.c", "x")).rejects.toMatchObject({ code: "bad_response" });
    },
  );

  it("erro 500 do backend vira server_error", async () => {
    const fetchImpl: FetchLike = async () => jsonResponse({ detail: "boom" }, { status: 500 });
    const rig = makeRig(new FakeBackend(), new MemorySecrets(), { fetchImpl });
    await expect(rig.auth.login("a@b.c", "x")).rejects.toMatchObject({ code: "server_error" });
  });
});

const OTHER_BASE = "https://aurora.example.com";

function storedRecord(secrets: MemorySecrets): { origin: string; token: string } {
  return JSON.parse(secrets.map.get(REFRESH_SECRET_KEY) ?? "{}") as { origin: string; token: string };
}

/** Rig cujo aurora.baseUrl muda assim que `flip.armed` é ligado e a próxima resposta chega. */
function flippingRig(backend: FakeBackend, secrets: MemorySecrets): { rig: ReturnType<typeof makeRig>; flip: { armed: boolean } } {
  const base = { value: BASE };
  const flip = { armed: false };
  const fetchImpl: FetchLike = async (input, init) => {
    const response = await backend.fetch(input, init);
    if (flip.armed) {
      base.value = OTHER_BASE;
    }
    return response;
  };
  return { rig: makeRig(backend, secrets, { getBaseUrl: () => base.value, fetchImpl }), flip };
}

describe("baseUrl muda com login/refresh em voo (M1)", () => {
  it("login: resultado descartado, nada gravado e erro origin_mismatch", async () => {
    const backend = new FakeBackend();
    const secrets = new MemorySecrets();
    const { rig, flip } = flippingRig(backend, secrets);
    flip.armed = true;
    await expect(rig.auth.login("s@example.com", SENHA)).rejects.toMatchObject({ code: "origin_mismatch" });
    expect(secrets.map.size).toBe(0);
    expect(rig.auth.user).toBeUndefined();
    expect(rig.logs.join("\n")).toContain("auth.login.origin_changed");
  });

  it("refresh: resultado descartado e o segredo não é reetiquetado com a origem nova", async () => {
    const backend = new FakeBackend();
    const secrets = new MemorySecrets();
    const { rig, flip } = flippingRig(backend, secrets);
    await rig.auth.login("s@example.com", SENHA);
    const before = storedRecord(secrets);
    rig.clock.now += 1800 * 1000;
    flip.armed = true;
    await expect(rig.auth.ensureAccessToken()).rejects.toMatchObject({ code: "origin_mismatch" });
    expect(storedRecord(secrets)).toEqual(before);
    expect(storedRecord(secrets).origin).toBe(BASE);
    expect(rig.logs.join("\n")).toContain("auth.refresh.origin_changed");
  });

  it("login recusa, sem rede, quando a origem mostrada no prompt já não é a atual", async () => {
    const backend = new FakeBackend();
    const rig = makeRig(backend, new MemorySecrets());
    await expect(rig.auth.login("s@example.com", SENHA, OTHER_BASE)).rejects.toMatchObject({ code: "origin_mismatch" });
    expect(backend.calls).toHaveLength(0);
  });

  it("login com a origem esperada igual à atual funciona", async () => {
    const rig = makeRig(new FakeBackend(), new MemorySecrets());
    await expect(rig.auth.login("s@example.com", SENHA, BASE)).resolves.toMatchObject({ name: "Usuário" });
  });
});

describe("clearIfUnchanged (B1)", () => {
  // Leituras do segredo num refresh recusado: 1 inicial + 4 de espera por rotação
  // + 1 do clearIfUnchanged + 1 releitura imediatamente antes do delete.
  const RECHECK_READ = 7;

  it("não apaga o segredo se outra janela o trocou entre a leitura e o delete", async () => {
    const { backend, secrets, rig } = await signedIn();
    backend.valid.clear();
    rig.clock.now += 1800 * 1000;
    const newer = JSON.stringify({ v: 1, origin: BASE, token: backend.newToken() });
    const original = secrets.get.bind(secrets);
    let reads = 0;
    secrets.get = async (key) => {
      reads += 1;
      if (reads === RECHECK_READ) {
        secrets.map.set(key, newer);
      }
      return original(key);
    };
    await expect(rig.auth.ensureAccessToken()).rejects.toMatchObject({ code: "session_expired" });
    expect(reads).toBe(RECHECK_READ);
    expect(secrets.map.get(REFRESH_SECRET_KEY)).toBe(newer);
  });

  it("não apaga um segredo que já era de outro token na primeira leitura", async () => {
    const { backend, secrets, rig } = await signedIn();
    backend.valid.clear();
    rig.clock.now += 1800 * 1000;
    const newer = JSON.stringify({ v: 1, origin: BASE, token: backend.newToken() });
    const original = secrets.get.bind(secrets);
    let reads = 0;
    secrets.get = async (key) => {
      reads += 1;
      if (reads === RECHECK_READ - 1) {
        secrets.map.set(key, newer);
      }
      return original(key);
    };
    await expect(rig.auth.ensureAccessToken()).rejects.toMatchObject({ code: "session_expired" });
    expect(secrets.map.get(REFRESH_SECRET_KEY)).toBe(newer);
  });
});

describe("refresh", () => {
  it("usa o access token em memória enquanto válido e renova perto de expirar, gravando o novo refresh", async () => {
    const { backend, secrets, rig } = await signedIn();
    const first = storedToken(secrets);
    const token1 = await rig.auth.ensureAccessToken();
    expect(backend.calls.filter((c) => c.url.endsWith("/refresh"))).toHaveLength(0);

    rig.clock.now += 1800 * 1000 - 30_000; // dentro da folga de 60 s
    const token2 = await rig.auth.ensureAccessToken();
    expect(token2).not.toBe(token1);
    const second = storedToken(secrets);
    expect(second).not.toBe(first);
    expect(backend.valid.has(first)).toBe(false);
    expect(backend.valid.has(second)).toBe(true);
  });

  it("restaura a sessão de um segredo existente (nova janela / reinício)", async () => {
    const { backend, secrets } = await signedIn();
    const rig2 = makeRig(backend, secrets);
    const user = await rig2.auth.restore();
    expect(user.name).toBe("Usuário");
  });

  it("chamadas simultâneas na mesma janela fazem uma única renovação", async () => {
    const { backend, rig } = await signedIn();
    rig.clock.now += 1800 * 1000;
    await Promise.all([rig.auth.ensureAccessToken(), rig.auth.ensureAccessToken(), rig.auth.ensureAccessToken()]);
    expect(backend.calls.filter((c) => c.url.endsWith("/refresh"))).toHaveLength(1);
  });

  it("refresh recusado e segredo inalterado: sessão expirada, segredo apagado", async () => {
    const { backend, secrets, rig } = await signedIn();
    backend.valid.clear();
    rig.clock.now += 1800 * 1000;
    await expect(rig.auth.ensureAccessToken()).rejects.toMatchObject({ code: "session_expired" });
    expect(secrets.map.size).toBe(0);
    expect(rig.auth.user).toBeUndefined();
  });

  it("sem segredo: signed_out", async () => {
    const rig = makeRig(new FakeBackend(), new MemorySecrets());
    await expect(rig.auth.restore()).rejects.toMatchObject({ code: "signed_out" });
  });

  it("falha de rede mantém o segredo", async () => {
    const { secrets, rig } = await signedIn();
    const rigOffline = makeRig(new FakeBackend(), secrets, {
      fetchImpl: async () => {
        throw new TypeError("fetch failed");
      },
    });
    await expect(rigOffline.auth.restore()).rejects.toMatchObject({ code: "network" });
    expect(secrets.map.has(REFRESH_SECRET_KEY)).toBe(true);
    expect(rig.auth.user).toBeDefined();
  });

  it("outra janela rotacionou o segredo: relê e tenta de novo uma vez (sem derrubar a sessão)", async () => {
    const { backend, secrets, rig } = await signedIn();
    const old = storedToken(secrets);
    // Simula a outra janela: consome o antigo e grava o novo no segredo compartilhado.
    backend.valid.delete(old);
    const fresh = backend.newToken();
    rig.clock.now += 1800 * 1000;
    const original = secrets.get.bind(secrets);
    let reads = 0;
    secrets.get = async (key) => {
      reads += 1;
      if (reads === 2) {
        secrets.map.set(key, JSON.stringify({ v: 1, origin: BASE, token: fresh }));
      }
      return original(key);
    };
    await expect(rig.auth.ensureAccessToken()).resolves.toBeTypeOf("string");
    expect(storedToken(secrets)).not.toBe(old);
    expect(storedToken(secrets)).not.toBe(fresh);
    expect(backend.valid.has(storedToken(secrets))).toBe(true);
    expect(rig.logs.join("\n")).toContain("auth.refresh.rotated_elsewhere");
  });

  it("duas janelas disputando o mesmo segredo: ambas terminam conectadas e o segredo final é válido", async () => {
    const { backend, secrets } = await signedIn();
    const a = makeRig(backend, secrets);
    const b = makeRig(backend, secrets);
    const results = await Promise.allSettled([a.auth.restore(), b.auth.restore()]);
    expect(results.map((r) => r.status)).toEqual(["fulfilled", "fulfilled"]);
    expect(backend.valid.size).toBe(1);
    expect(backend.valid.has(storedToken(secrets))).toBe(true);
  });

  it("segredo de outra origem nunca é enviado (origin_mismatch, sem chamada de rede)", async () => {
    const { backend, secrets } = await signedIn();
    const callsBefore = backend.calls.length;
    const other = makeRig(backend, secrets, { baseUrl: "https://aurora.example.com" });
    await expect(other.auth.restore()).rejects.toMatchObject({ code: "origin_mismatch" });
    expect(backend.calls).toHaveLength(callsBefore);
  });

  it("não registra token no log ao renovar", async () => {
    const { secrets, rig } = await signedIn();
    rig.clock.now += 1800 * 1000;
    await rig.auth.ensureAccessToken();
    expect(rig.logs.join("\n")).not.toContain(storedToken(secrets));
  });
});

describe("logout", () => {
  it("revoga no backend com Bearer + Cookie e apaga o segredo", async () => {
    const { backend, secrets, rig } = await signedIn();
    const token = storedToken(secrets);
    const result = await rig.auth.logout();
    expect(result.revoked).toBe(true);
    const call = backend.calls.find((c) => c.url.endsWith("/logout"))!;
    expect(call.headers.get("authorization")).toMatch(/^Bearer /);
    expect(call.headers.get("cookie")).toBe(`${REFRESH_COOKIE_NAME}=${token}`);
    expect(backend.valid.has(token)).toBe(false);
    expect(secrets.map.size).toBe(0);
    expect(rig.auth.user).toBeUndefined();
  });

  it("falha de revogação não impede apagar localmente", async () => {
    const { backend, secrets, rig } = await signedIn();
    backend.failLogout = true;
    await expect(rig.auth.logout()).resolves.toEqual({ revoked: false });
    expect(secrets.map.size).toBe(0);
  });

  it("backend fora do ar: apaga localmente", async () => {
    const { secrets } = await signedIn();
    const offline = vi.fn<FetchLike>(async () => {
      throw new TypeError("fetch failed");
    });
    const rig = makeRig(new FakeBackend(), secrets, { fetchImpl: offline });
    await expect(rig.auth.logout()).resolves.toEqual({ revoked: false });
    expect(secrets.map.size).toBe(0);
  });

  it("origin_mismatch: não envia nada ao backend e ainda apaga o segredo local", async () => {
    const { backend, secrets } = await signedIn();
    const callsBefore = backend.calls.length;
    const other = makeRig(backend, secrets, { baseUrl: OTHER_BASE });
    await expect(other.auth.logout()).resolves.toEqual({ revoked: false });
    expect(backend.calls).toHaveLength(callsBefore);
    expect(secrets.map.size).toBe(0);
  });

  it("notifica ouvintes ao mudar de estado", async () => {
    const { rig } = await signedIn();
    const listener = vi.fn();
    rig.auth.onDidChange(listener);
    await rig.auth.logout();
    expect(listener).toHaveBeenCalled();
  });
});
