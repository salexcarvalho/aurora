// Logger que nunca registra conteúdo: só códigos de evento e campos escalares
// seguros (números, booleanos e identificadores curtos). Qualquer outra coisa
// vira "[omitido]". O destino (OutputChannel) é injetado para permitir teste.

export interface LogSink {
  appendLine(line: string): void;
}

export type LogFields = Readonly<Record<string, string | number | boolean | undefined>>;

const SAFE_WORD = /^[A-Za-z0-9_-]{1,32}$/;
const SAFE_VERSION = /^\d{1,4}(\.\d{1,4}){0,3}$/;
const OMITTED = "[omitido]";

function safeValue(value: string | number | boolean): string {
  if (typeof value === "number") {
    return Number.isFinite(value) ? String(Math.trunc(value)) : OMITTED;
  }
  if (typeof value === "boolean") {
    return value ? "true" : "false";
  }
  return SAFE_WORD.test(value) || SAFE_VERSION.test(value) ? value : OMITTED;
}

function formatFields(fields: LogFields | undefined): string {
  if (!fields) {
    return "";
  }
  const parts: string[] = [];
  for (const [key, value] of Object.entries(fields)) {
    if (value !== undefined && SAFE_WORD.test(key)) {
      parts.push(`${key}=${safeValue(value)}`);
    }
  }
  return parts.length > 0 ? ` ${parts.join(" ")}` : "";
}

export class SafeLogger {
  constructor(
    private readonly sink: LogSink,
    private readonly now: () => Date = () => new Date(),
  ) {}

  /** `event` é um código fixo (ex.: "auth.login.ok"), nunca texto livre. */
  info(event: string, fields?: LogFields): void {
    const code = SAFE_WORD.test(event.replaceAll(".", "_")) ? event : OMITTED;
    this.sink.appendLine(`${this.now().toISOString()} ${code}${formatFields(fields)}`);
  }
}
