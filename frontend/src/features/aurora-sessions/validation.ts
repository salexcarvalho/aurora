/** Limites espelhados dos schemas Pydantic (`backend/app/schemas/aurora_session.py`). */
export const LIMITS = {
  role: 60,
  text: 8000,
  line: 1000,
  steps: 30,
  label: 200,
  uri: 1000,
  note: 2000,
} as const;

/** Divide por linhas, apara e descarta vazias (mesma limpeza do backend). */
export function splitLines(value: string): string[] {
  return value
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

/** Campo de texto obrigatório com tamanho máximo; devolve a mensagem de erro ou null. */
export function checkText(label: string, value: string, max: number): string | null {
  const size = value.trim().length;
  if (size === 0) return `${label}: informe um valor.`;
  if (size > max) return `${label}: no máximo ${max} caracteres (atual: ${size}).`;
  return null;
}

/** Lista de linhas opcional: até `maxItems` itens de até `LIMITS.line` caracteres. */
export function checkLines(label: string, value: string, maxItems: number): string | null {
  const items = splitLines(value);
  if (items.length > maxItems)
    return `${label}: no máximo ${maxItems} itens (atual: ${items.length}).`;
  if (items.some((item) => item.length > LIMITS.line)) {
    return `${label}: cada item aceita no máximo ${LIMITS.line} caracteres.`;
  }
  return null;
}

export type FieldErrors<T extends string> = Partial<Record<T, string>>;

/** Remove as entradas sem erro; vazio significa formulário válido. */
export function compactErrors<T extends string>(errors: Record<T, string | null>): FieldErrors<T> {
  const entries = Object.entries<string | null>(errors).filter(([, message]) => message !== null);
  return Object.fromEntries(entries) as FieldErrors<T>;
}
