import { describe, expect, it } from "vitest";
import { alertFixture } from "../test/auroraFixture";
import {
  highestLevel,
  isQuietHours,
  latestAlertAt,
  pickNewAlerts,
  relativeTimeLabel,
  shouldNotify,
  unreadLabel,
} from "./alertNotify";

const at = (hour: number, minute = 0) => new Date(2026, 10, 13, hour, minute);

describe("isQuietHours", () => {
  it.each([
    [22, 0, true],
    [23, 30, true],
    [0, 0, true],
    [3, 0, true],
    [6, 59, true],
    [7, 0, false],
    [12, 0, false],
    [21, 59, false],
  ])("%i:%i -> %s", (hour, minute, expected) => {
    expect(isQuietHours(at(hour, minute))).toBe(expected);
  });
});

describe("shouldNotify", () => {
  it("info nunca notifica", () => {
    for (const hour of [3, 12, 23]) expect(shouldNotify("info", at(hour))).toBe(false);
  });

  it("importante só fora do horário silencioso", () => {
    expect(shouldNotify("importante", at(7, 0))).toBe(true);
    expect(shouldNotify("importante", at(21, 59))).toBe(true);
    for (const [h, m] of [
      [22, 0],
      [23, 0],
      [3, 0],
      [6, 59],
    ]) {
      expect(shouldNotify("importante", at(h, m))).toBe(false);
    }
  });

  it("urgente sempre notifica", () => {
    for (const hour of [0, 3, 6, 7, 12, 22, 23])
      expect(shouldNotify("urgente", at(hour))).toBe(true);
  });
});

describe("pickNewAlerts", () => {
  it("devolve só ids ainda não vistos e não lidos", () => {
    const items = [
      alertFixture({ id: "novo" }),
      alertFixture({ id: "velho" }),
      alertFixture({ id: "lido", seen: true }),
    ];
    expect(pickNewAlerts(new Set(["velho"]), items).map((item) => item.id)).toEqual(["novo"]);
  });

  it("highestLevel prioriza urgente > importante > info", () => {
    expect(highestLevel([])).toBeNull();
    expect(highestLevel([alertFixture({ level: "info" })])).toBe("info");
    expect(
      highestLevel([alertFixture({ level: "importante" }), alertFixture({ level: "urgente" })])
    ).toBe("urgente");
  });
});

describe("formatação", () => {
  it("relativeTimeLabel usa pt-BR", () => {
    const now = new Date("2026-11-13T12:00:00-03:00");
    expect(relativeTimeLabel("2026-11-13T11:59:40-03:00", now)).toBe("agora");
    expect(relativeTimeLabel("2026-11-13T11:55:00-03:00", now)).toBe("há 5 minutos");
    expect(relativeTimeLabel("2026-11-13T09:00:00-03:00", now)).toBe("há 3 horas");
    expect(relativeTimeLabel("2026-11-12T12:00:00-03:00", now)).toBe("ontem");
    expect(relativeTimeLabel("lixo", now)).toBe("lixo");
  });

  it("latestAlertAt e unreadLabel", () => {
    expect(latestAlertAt([])).toBeNull();
    expect(
      latestAlertAt([
        alertFixture({ at: "2026-11-13T10:00:00-03:00" }),
        alertFixture({ at: "2026-11-13T12:00:00-03:00" }),
      ])
    ).toBe("2026-11-13T12:00:00-03:00");
    expect(unreadLabel(1)).toBe("1 não lido");
    expect(unreadLabel(0)).toBe("0 não lidos");
    expect(unreadLabel(5)).toBe("5 não lidos");
  });
});
