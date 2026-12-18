import { beforeEach, describe, expect, it } from "vitest";
import {
  firstName,
  isAcknowledgedLocally,
  markAcknowledgedLocally,
  periodOf,
  resetAcknowledgement,
  shortGreeting,
  todayKey,
} from "./greeting";

const at = (hour: number, day = 15) => new Date(2026, 10, day, hour, 0, 0);

describe("periodOf", () => {
  it.each([
    [0, "morning"],
    [11, "morning"],
    [12, "afternoon"],
    [17, "afternoon"],
    [18, "night"],
    [23, "night"],
  ])("%ih → %s", (hour, period) => {
    expect(periodOf(at(hour))).toBe(period);
  });
});

describe("shortGreeting", () => {
  it("cumprimenta pela hora real e usa o primeiro nome do usuário logado", () => {
    expect(shortGreeting("Maria da Silva", at(9))).toBe("Bom dia, Maria. Como posso te ajudar?");
    expect(shortGreeting("Maria da Silva", at(15))).toBe("Boa tarde, Maria. Como posso te ajudar?");
    expect(shortGreeting("Maria da Silva", at(21))).toBe("Boa noite, Maria. Como posso te ajudar?");
  });

  it("sem nome, não inventa um", () => {
    expect(shortGreeting(undefined, at(9))).toBe("Bom dia. Como posso te ajudar?");
    expect(firstName("  ")).toBe("");
  });
});

describe("marca local do dia", () => {
  beforeEach(() => window.localStorage.clear());

  it("vale só para o mesmo usuário e a mesma data", () => {
    markAcknowledgedLocally("u1", at(8));
    expect(isAcknowledgedLocally("u1", at(20))).toBe(true);
    expect(isAcknowledgedLocally("u2", at(20))).toBe(false);
    expect(isAcknowledgedLocally("u1", at(8, 16))).toBe(false);
    expect(todayKey(at(8))).toBe("2026-11-15");
  });

  it("resetAcknowledgement limpa a marca", () => {
    markAcknowledgedLocally("u1", at(8));
    resetAcknowledgement("u1");
    expect(isAcknowledgedLocally("u1", at(9))).toBe(false);
  });

  it("storage bloqueado não derruba a ativação", () => {
    const original = Storage.prototype.getItem;
    Storage.prototype.getItem = () => {
      throw new Error("bloqueado");
    };
    try {
      expect(isAcknowledgedLocally("u1", at(9))).toBe(false);
    } finally {
      Storage.prototype.getItem = original;
    }
  });
});
