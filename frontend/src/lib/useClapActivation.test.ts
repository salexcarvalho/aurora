import { describe, expect, it } from "vitest";
import { DoubleClapDetector } from "./useClapActivation";

const quiet = (at: number) => ({ peak: 0.02, rms: 0.01, at });
const clap = (at: number) => ({ peak: 0.72, rms: 0.19, at });
const softClap = (at: number) => ({ peak: 0.23, rms: 0.07, at });

describe("DoubleClapDetector", () => {
  it("ativa somente depois de duas palmas separadas por uma liberação", () => {
    const detector = new DoubleClapDetector(0.68);
    expect(detector.process(quiet(0))).toBeNull();
    expect(detector.process(clap(100))).toBe("candidate");
    expect(detector.process(quiet(240))).toBeNull();
    expect(detector.process(clap(470))).toBe("activated");
  });

  it("não confunde sinal alto sustentado com duas palmas", () => {
    const detector = new DoubleClapDetector(0.68);
    expect(detector.process(clap(100))).toBe("candidate");
    expect(detector.process(clap(350))).toBeNull();
    expect(detector.process(clap(650))).toBeNull();
  });

  it("reconhece duas palmas moderadas capturadas por microfone distante", () => {
    const detector = new DoubleClapDetector(0.68);
    expect(detector.process(softClap(100))).toBe("candidate");
    expect(detector.process(quiet(260))).toBeNull();
    expect(detector.process(softClap(520))).toBe("activated");
  });

  it("descarta uma palma antiga e impõe cooldown após ativação", () => {
    const detector = new DoubleClapDetector(0.68);
    expect(detector.process(clap(100))).toBe("candidate");
    detector.process(quiet(220));
    expect(detector.process(clap(1_300))).toBe("candidate");
    detector.process(quiet(1_450));
    expect(detector.process(clap(1_700))).toBe("activated");
    detector.process(quiet(1_900));
    expect(detector.process(clap(2_200))).toBeNull();
    detector.process(quiet(5_300));
    expect(detector.process(clap(5_400))).toBe("candidate");
  });
});
