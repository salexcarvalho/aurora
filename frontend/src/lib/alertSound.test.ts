import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { playAlertSound, resetAlertSoundForTests } from "./alertSound";

function installAudioContext(state: AudioContextState = "running") {
  const oscillators: { start: ReturnType<typeof vi.fn> }[] = [];
  class FakeAudioContext {
    state = state;
    currentTime = 0;
    destination = {};
    resume = vi.fn(async () => {
      this.state = "running";
    });
    createOscillator() {
      const osc = {
        type: "",
        frequency: { value: 0 },
        connect: vi.fn(),
        start: vi.fn(),
        stop: vi.fn(),
      };
      oscillators.push(osc);
      return osc;
    }
    createGain() {
      return {
        gain: { setValueAtTime: vi.fn(), exponentialRampToValueAtTime: vi.fn() },
        connect: vi.fn(),
      };
    }
  }
  vi.stubGlobal("AudioContext", FakeAudioContext);
  return oscillators;
}

describe("playAlertSound", () => {
  beforeEach(() => resetAlertSoundForTests());
  afterEach(() => vi.unstubAllGlobals());

  it("importante toca 1 bipe e urgente toca 2", async () => {
    const oscillators = installAudioContext();
    await playAlertSound("importante");
    expect(oscillators).toHaveLength(1);
    await playAlertSound("urgente");
    expect(oscillators).toHaveLength(3);
  });

  it("info não toca", async () => {
    const oscillators = installAudioContext();
    await playAlertSound("info");
    expect(oscillators).toHaveLength(0);
  });

  it("retoma contexto suspenso antes de tocar", async () => {
    const oscillators = installAudioContext("suspended");
    await playAlertSound("importante");
    expect(oscillators).toHaveLength(1);
  });

  it("não lança sem AudioContext nem quando o construtor falha", async () => {
    vi.stubGlobal("AudioContext", undefined);
    await expect(playAlertSound("urgente")).resolves.toBeUndefined();
    vi.stubGlobal(
      "AudioContext",
      class {
        constructor() {
          throw new Error("bloqueado");
        }
      }
    );
    await expect(playAlertSound("urgente")).resolves.toBeUndefined();
  });
});
