import { describe, expect, it } from "vitest";
import { CLAUDE_OPEN_COMMAND, deliverToClaudeCode, type DeliveryPorts } from "../src/deliver";

interface Spy {
  readonly ports: DeliveryPorts;
  readonly ran: Array<{ id: string; args: readonly unknown[] }>;
  readonly uris: string[];
  activations: number;
}

function spy(over: { commands?: string[]; installed?: boolean; commandFails?: boolean; uriResult?: boolean | Error; allowUri?: boolean } = {}): Spy {
  const state: Spy = { ran: [], uris: [], activations: 0, ports: undefined as never };
  const commands = new Set(over.commands ?? [CLAUDE_OPEN_COMMAND]);
  const ports: DeliveryPorts = {
    allowUriFallback: over.allowUri ?? false,
    hasCommand: async (id) => commands.has(id),
    async activateClaudeCode() {
      state.activations += 1;
      if (over.installed) {
        commands.add(CLAUDE_OPEN_COMMAND);
      }
      return over.installed ?? false;
    },
    async runCommand(id, args) {
      state.ran.push({ id, args });
      if (over.commandFails) {
        throw new Error("falha com o texto TEXTO-SENSIVEL");
      }
    },
    async openUri(text) {
      state.uris.push(text);
      if (over.uriResult instanceof Error) {
        throw over.uriResult;
      }
      return over.uriResult ?? true;
    },
  };
  return Object.assign(state, { ports });
}

describe("deliverToClaudeCode (D-04)", () => {
  it("E2: usa o comando interno com sessionId indefinido e o texto só como argumento", async () => {
    const s = spy();
    const result = await deliverToClaudeCode("TEXTO", s.ports);
    expect(result).toEqual({ mechanism: "command", reason: "none" });
    expect(s.ran).toEqual([{ id: CLAUDE_OPEN_COMMAND, args: [undefined, "TEXTO"] }]);
    expect(s.uris).toHaveLength(0);
    expect(s.activations).toBe(0);
  });

  it("E2 mesmo que o comando ainda não esteja registrado: ativa o Claude Code e confere de novo", async () => {
    const s = spy({ commands: [], installed: true });
    expect((await deliverToClaudeCode("T", s.ports)).mechanism).toBe("command");
    expect(s.activations).toBe(1);
  });

  it("sem o Claude Code instalado: mostra o texto (E4) e nunca usa a URI por padrão", async () => {
    const s = spy({ commands: [], installed: false, allowUri: false });
    expect(await deliverToClaudeCode("T", s.ports)).toEqual({ mechanism: "show_text", reason: "claude_missing" });
    expect(s.ran).toHaveLength(0);
    expect(s.uris).toHaveLength(0);
  });

  it("comando que falha sem a URI habilitada: mostra o texto", async () => {
    const s = spy({ commandFails: true });
    expect(await deliverToClaudeCode("T", s.ports)).toEqual({ mechanism: "show_text", reason: "command_failed" });
  });

  it("E1 só entra depois de E2 e só com a opção ligada", async () => {
    const s = spy({ commandFails: true, allowUri: true });
    expect(await deliverToClaudeCode("T", s.ports)).toEqual({ mechanism: "uri", reason: "command_failed" });
    expect(s.uris).toEqual(["T"]);
    const ok = spy({ allowUri: true });
    expect((await deliverToClaudeCode("T", ok.ports)).mechanism).toBe("command");
    expect(ok.uris).toHaveLength(0);
  });

  it.each([[false], [new Error("x")]])("E1 que falha (%s) cai no painel de texto", async (uriResult) => {
    const s = spy({ commands: [], allowUri: true, uriResult });
    expect(await deliverToClaudeCode("T", s.ports)).toEqual({ mechanism: "show_text", reason: "uri_failed" });
  });

  it("o resultado não carrega o texto nem a mensagem de erro do comando", async () => {
    const s = spy({ commandFails: true });
    expect(JSON.stringify(await deliverToClaudeCode("TEXTO-SENSIVEL", s.ports))).not.toContain("SENSIVEL");
  });
});
