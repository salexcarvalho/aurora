import { afterEach, describe, expect, it } from "vitest";
import {
  DEFAULT_VOICE_PREFERENCES,
  isNaturalVoice,
  loadVoicePreferences,
  naturalPortugueseVoices,
  saveVoicePreferences,
  scoreBrazilianPortugueseVoice,
  VOICE_PREFERENCES_KEY,
} from "./voiceIdentity";

afterEach(() => window.localStorage.removeItem(VOICE_PREFERENCES_KEY));

describe("identidade vocal", () => {
  it("prioriza uma voz natural pt-BR compatível com o perfil grave", () => {
    const naturalMale = scoreBrazilianPortugueseVoice({
      name: "Microsoft Daniel Natural",
      lang: "pt-BR",
    });
    const compact = scoreBrazilianPortugueseVoice({ name: "eSpeak compact", lang: "pt-PT" });
    expect(naturalMale).toBeGreaterThan(compact);
  });

  it("persiste apenas preferências normalizadas", () => {
    saveVoicePreferences({
      soundCues: false,
      clapEnabled: true,
      clapSensitivity: 5,
      diagnosticEnabled: true,
    });
    expect(loadVoicePreferences()).toEqual({
      soundCues: false,
      clapEnabled: true,
      clapSensitivity: 1,
      diagnosticEnabled: true,
    });

    window.localStorage.setItem(VOICE_PREFERENCES_KEY, "json inválido");
    expect(loadVoicePreferences()).toEqual(DEFAULT_VOICE_PREFERENCES);
  });

  it("reconhece só vozes naturais (Natural, Neural, Online, Google)", () => {
    expect(isNaturalVoice({ name: "Microsoft Francisca Online (Natural)" })).toBe(true);
    expect(isNaturalVoice({ name: "pt-BR-ThalitaMultilingualNeural" })).toBe(true);
    expect(isNaturalVoice({ name: "Google português do Brasil" })).toBe(true);
    expect(isNaturalVoice({ name: "eSpeak compact" })).toBe(false);
    expect(isNaturalVoice({ name: "Microsoft Daniel Desktop" })).toBe(false);
  });

  it("naturalPortugueseVoices descarta robóticas e outros idiomas, melhor primeiro", () => {
    const voices = [
      { name: "eSpeak Portuguese", lang: "pt-BR" },
      { name: "Microsoft Jenny Online (Natural)", lang: "en-US" },
      { name: "Google português", lang: "pt-PT" },
      { name: "Microsoft Antonio Online (Natural)", lang: "pt-BR" },
    ];
    expect(naturalPortugueseVoices(voices).map((v) => v.name)).toEqual([
      "Microsoft Antonio Online (Natural)",
      "Google português",
    ]);
    expect(naturalPortugueseVoices([{ name: "espeak", lang: "pt-BR" }])).toEqual([]);
  });
});
