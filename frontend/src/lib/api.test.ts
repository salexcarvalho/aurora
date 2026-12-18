import { beforeEach, describe, expect, it, vi } from "vitest";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("API authentication", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.resetModules();
    window.localStorage.clear();
  });

  it("keeps the access token in memory and removes legacy storage", async () => {
    window.localStorage.setItem("aurora.access_token", "legacy-access");
    window.localStorage.setItem("aurora.refresh_token", "legacy-refresh");

    const authApi = await import("./api");
    authApi.setAccessToken("memory-only");

    expect(authApi.getAccessToken()).toBe("memory-only");
    expect(window.localStorage.getItem("aurora.access_token")).toBeNull();
    expect(window.localStorage.getItem("aurora.refresh_token")).toBeNull();
  });

  it("refreshes once on 401 and retries with the new access token", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse({ detail: "Token expirado" }, 401))
      .mockResolvedValueOnce(
        jsonResponse({
          access_token: "fresh-token",
          token_type: "bearer",
          expires_in: 1800,
          user: { id: "u1", email: "u@example.com", name: "U", active: true, permissions: ["*"] },
        })
      )
      .mockResolvedValueOnce(jsonResponse([]));
    vi.stubGlobal("fetch", fetchMock);

    const authApi = await import("./api");
    await authApi.api.listProjects();

    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(fetchMock.mock.calls[1][0]).toBe("/api/auth/refresh");
    expect(fetchMock.mock.calls[2][1]?.headers).toMatchObject({
      Authorization: "Bearer fresh-token",
    });
  });
});
