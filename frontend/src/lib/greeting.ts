/**
 * Saudação e rotina de ativação da Aurora.
 *
 * Regra: a rotina automática (som de abertura + resumo falado) acontece só na
 * PRIMEIRA ativação do dia. As seguintes apenas cumprimentam pela hora e abrem
 * o microfone. A fonte de verdade é o backend (`acknowledged_at`, por
 * usuário/data); o localStorage por usuário+data é só o cache/fallback.
 *
 * Causa da repetição que existia: o antigo `shouldGreetToday` só controlava a
 * frase "Olá, Usuário"; o check-in falado (`POST /aurora/checkin`) e o som de
 * ativação rodavam em TODA ativação, e o botão da esfera nem consultava a
 * marca do dia.
 */
import type { AuroraPeriod } from "../types/aurora";

const STORAGE_PREFIX = "aurora:aurora-ack:";
const ANONYMOUS = "anon";
const NOON = 12;
const EVENING = 18;

const GREETING_BY_PERIOD: Record<AuroraPeriod, string> = {
  morning: "Bom dia",
  afternoon: "Boa tarde",
  night: "Boa noite",
};

export function todayKey(now: Date = new Date()): string {
  // Chave por dia local: o corte é a meia-noite do usuário, não UTC.
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${now.getFullYear()}-${month}-${day}`;
}

/** Período pela hora local: manhã < 12h, tarde 12–18h, noite ≥ 18h. */
export function periodOf(now: Date = new Date()): AuroraPeriod {
  const hour = now.getHours();
  if (hour < NOON) return "morning";
  return hour < EVENING ? "afternoon" : "night";
}

export function firstName(fullName?: string | null): string {
  return fullName?.trim().split(/\s+/)[0] ?? "";
}

/** "Bom dia, Usuário. Como posso te ajudar?" — a hora real decide, não a frase dita. */
export function shortGreeting(name?: string | null, now: Date = new Date()): string {
  const who = firstName(name);
  const salutation = GREETING_BY_PERIOD[periodOf(now)];
  return `${salutation}${who ? `, ${who}` : ""}. Como posso te ajudar?`;
}

function storageKey(userId?: string | null): string {
  return `${STORAGE_PREFIX}${userId || ANONYMOUS}`;
}

/** O dia já teve a rotina automática neste navegador? */
export function isAcknowledgedLocally(userId?: string | null, now: Date = new Date()): boolean {
  try {
    return localStorage.getItem(storageKey(userId)) === todayKey(now);
  } catch {
    // Sem localStorage (aba anônima, storage bloqueado): o backend decide.
    return false;
  }
}

export function markAcknowledgedLocally(userId?: string | null, now: Date = new Date()): void {
  try {
    localStorage.setItem(storageKey(userId), todayKey(now));
  } catch {
    // Cache é só conveniência; falha de storage não pode derrubar a ativação.
    return;
  }
}

/** Só para testes e para um "recomeçar" explícito. */
export function resetAcknowledgement(userId?: string | null): void {
  try {
    localStorage.removeItem(storageKey(userId));
  } catch {
    return;
  }
}
