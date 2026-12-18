/**
 * Detector de interrupção por voz ("barge-in").
 *
 * Enquanto o Aurora fala, o usuário deve poder cortá-lo simplesmente falando —
 * como Alexa e Siri. O sinal é o nível do microfone, já medido pelo analisador
 * de áudio do `useVoice`.
 *
 * O cuidado central é não confundir a própria voz do Aurora, vazando do
 * alto-falante para o microfone, com fala do usuário. Duas defesas:
 *
 * 1. **Limiar alto.** O eco do alto-falante chega bem mais fraco que a voz de
 *    quem está perto do microfone.
 * 2. **Persistência.** Exige o nível sustentado por várias amostras seguidas.
 *    Um pico isolado (tosse, batida na mesa, sílaba do próprio TTS) não corta.
 *
 * Uma amostra abaixo do limiar zera a contagem: só fala contínua interrompe.
 */
export const BARGE_IN_LEVEL = 0.55;
export const BARGE_IN_SAMPLES = 4;

export class BargeInDetector {
  private streak = 0;

  constructor(
    private readonly level: number = BARGE_IN_LEVEL,
    private readonly samples: number = BARGE_IN_SAMPLES
  ) {}

  /** Alimenta uma amostra. `true` quando deve interromper a fala. */
  feed(level: number): boolean {
    if (level < this.level) {
      this.streak = 0;
      return false;
    }
    this.streak += 1;
    if (this.streak >= this.samples) {
      // Consumiu a decisão: a próxima interrupção exige nova sequência.
      this.streak = 0;
      return true;
    }
    return false;
  }

  /** Zera o estado — ao começar ou parar de falar. */
  reset(): void {
    this.streak = 0;
  }
}
