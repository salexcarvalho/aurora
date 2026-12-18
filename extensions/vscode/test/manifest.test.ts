import { existsSync, readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

interface Manifest {
  activationEvents?: string[];
  scripts?: Record<string, string>;
  capabilities?: { untrustedWorkspaces?: { supported?: unknown; restrictedConfigurations?: string[] } };
  contributes?: {
    configuration?: { properties?: Record<string, { scope?: string; default?: unknown }> };
    commands?: Array<{ command: string; enablement?: string }>;
    views?: Record<string, Array<{ id: string }>>;
    viewsContainers?: { activitybar?: Array<{ id: string; icon: string }> };
    viewsWelcome?: Array<{ view: string; when?: string }>;
    menus?: Record<string, Array<{ command: string; when?: string }>>;
  };
}

const manifest = JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8")) as Manifest;

describe("manifesto (package.json)", () => {
  it("aurora.baseUrl tem escopo machine (um repositório não a define)", () => {
    expect(manifest.contributes?.configuration?.properties?.["aurora.baseUrl"]?.scope).toBe("machine");
  });

  it("declara suporte limitado a workspace não confiável e restringe aurora.baseUrl", () => {
    const untrusted = manifest.capabilities?.untrustedWorkspaces;
    expect(untrusted).toBeDefined();
    expect(untrusted?.supported).toBe("limited");
    expect(untrusted?.restrictedConfigurations).toContain("aurora.baseUrl");
  });

  it("ativa só em onStartupFinished", () => {
    expect(manifest.activationEvents).toEqual(["onStartupFinished"]);
  });

  it.each(["preinstall", "install", "postinstall"])("não tem o script de ciclo de vida %s", (name) => {
    expect(Object.keys(manifest.scripts ?? {})).not.toContain(name);
  });

  it("a URI de reserva (E1) é opt-in, escopo machine e restrita em workspace não confiável", () => {
    const property = manifest.contributes?.configuration?.properties?.["aurora.delivery.allowUriFallback"];
    expect(property).toMatchObject({ scope: "machine", default: false });
    expect(manifest.capabilities?.untrustedWorkspaces?.restrictedConfigurations).toContain("aurora.delivery.allowUriFallback");
  });

  it("entregar exige workspace confiável e sessão conectada (AC9)", () => {
    const deliver = manifest.contributes?.commands?.find((item) => item.command === "aurora.deliver");
    expect(deliver?.enablement).toContain("isWorkspaceTrusted");
    expect(deliver?.enablement).toContain("aurora.connected");
  });

  it("a view de sessões existe, tem ícone e boas-vindas para desconectado e vazio", () => {
    const container = manifest.contributes?.viewsContainers?.activitybar?.[0];
    expect(container?.icon).toBe("media/aurora.svg");
    expect(manifest.contributes?.views?.[container?.id ?? ""]?.map((view) => view.id)).toEqual(["aurora.sessions"]);
    expect(manifest.contributes?.viewsWelcome?.map((item) => item.when)).toEqual(["!aurora.connected", "aurora.connected"]);
  });

  it("o botão de entregar aparece só em sessão aprovada", () => {
    const inline = manifest.contributes?.menus?.["view/item/context"] ?? [];
    expect(inline).toHaveLength(1);
    expect(inline[0]?.when).toContain("viewItem == aurora.session.approved");
  });

  it("o ícone da view entra no .vsix", () => {
    const ignore = readFileSync(new URL("../.vscodeignore", import.meta.url), "utf8");
    expect(ignore).toContain("!media/aurora.svg");
    expect(existsSync(new URL("../media/aurora.svg", import.meta.url))).toBe(true);
  });
});
