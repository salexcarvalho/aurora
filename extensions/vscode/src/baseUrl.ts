// Validação da URL base do backend. Função pura, sem dependência do VS Code.

const LOOPBACK_HOSTS: ReadonlySet<string> = new Set(["127.0.0.1", "localhost", "[::1]"]);

export class BaseUrlError extends Error {
  constructor(readonly reason: string) {
    super(`aurora.baseUrl inválida: ${reason}`);
    this.name = "BaseUrlError";
  }
}

function parse(raw: string): URL {
  try {
    return new URL(raw.trim());
  } catch {
    throw new BaseUrlError("não é uma URL");
  }
}

function assertProtocolAndHost(url: URL): void {
  if (url.protocol === "https:") {
    return;
  }
  if (url.protocol === "http:" && LOOPBACK_HOSTS.has(url.hostname)) {
    return;
  }
  throw new BaseUrlError("use https, ou http apenas em 127.0.0.1, localhost ou [::1]");
}

function assertOriginOnly(url: URL): void {
  if (url.username !== "" || url.password !== "") {
    throw new BaseUrlError("não pode conter usuário ou senha");
  }
  if (url.search !== "" || url.hash !== "" || url.pathname !== "/") {
    throw new BaseUrlError("informe só o endereço (esquema, host e porta), sem caminho, query ou fragmento");
  }
}

/** Devolve a origem normalizada (sem barra final) ou lança BaseUrlError. */
export function parseBaseUrl(raw: string): URL {
  const url = parse(raw);
  assertProtocolAndHost(url);
  assertOriginOnly(url);
  return url;
}

export function originOf(raw: string): string {
  return parseBaseUrl(raw).origin;
}
