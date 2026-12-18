import { describe, expect, it } from "vitest";
import { ROUTES } from "./routes";

describe("rotas principais", () => {
  it("mantém o modo imersivo como tela inicial autenticada", () => {
    expect(ROUTES.defaultAuthenticated).toBe("/cockpit/immersive");
    expect(ROUTES.cockpit).not.toBe(ROUTES.defaultAuthenticated);
  });

  it("expõe o Clima em /clima", () => {
    expect(ROUTES.weather).toBe("/clima");
  });
});
