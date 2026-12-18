import { afterEach, describe, expect, it, vi } from "vitest";
import { createClientId } from "./id";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("createClientId", () => {
  it("gera identificadores distintos com Web Crypto", () => {
    expect(createClientId()).not.toBe(createClientId());
  });

  it("mantém um fallback quando randomUUID não está disponível", () => {
    vi.stubGlobal("crypto", {});
    const first = createClientId("test");
    const second = createClientId("test");
    expect(first).toMatch(/^test-/);
    expect(second).toMatch(/^test-/);
    expect(first).not.toBe(second);
  });
});
