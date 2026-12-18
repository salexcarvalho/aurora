import { describe, expect, it } from "vitest";
import { BaseUrlError, originOf, parseBaseUrl } from "../src/baseUrl";

// Esquema sem texto literal "http://" para hosts remotos: o teste verifica a recusa.
const CLEAR = "http:";

describe("parseBaseUrl", () => {
  it.each([
    "http://127.0.0.1:8091",
    "http://localhost:56173",
    "http://[::1]:8091",
    "https://aurora.example.com",
    "https://aurora.example.com:8443/",
    "  http://127.0.0.1:8091  ",
    "HTTP://LOCALHOST",
  ])("aceita %s", (raw) => {
    expect(() => parseBaseUrl(raw)).not.toThrow();
  });

  it.each([
    [`${CLEAR}//example.com`, "http fora de loopback"],
    [`${CLEAR}//intranet.local:8091`, "http em host de rede"],
    [`${CLEAR}//localhost.evil.com`, "host que só começa com localhost"],
    [`${CLEAR}//127.0.0.1.evil.com`, "host que só começa com 127.0.0.1"],
    [`${CLEAR}//localhost.`, "localhost com ponto final"],
    [`${CLEAR}//user@127.0.0.1:8091`, "usuário embutido em loopback"],
    [`${CLEAR}//127.0.0.1@evil.com`, "loopback como usuário, host real evil.com"],
    [`${CLEAR}//0.0.0.0`, "endereço não especificado"],
    [`${CLEAR}//[::ffff:127.0.0.1]`, "IPv6 mapeado para IPv4"],
    [`${CLEAR}//127.0.0.1\\@evil.com`, "barra invertida antes do @"],
    ["ftp://127.0.0.1", "esquema ftp"],
    ["file:///etc/passwd", "esquema file"],
    ["https://user:pass@aurora.example.com", "credenciais embutidas"],
    ["https://aurora.example.com/api", "caminho"],
    ["https://aurora.example.com/?a=1", "query"],
    ["https://aurora.example.com/#x", "fragmento"],
    ["não é url", "texto livre"],
    ["", "vazio"],
  ])("recusa %s (%s)", (raw) => {
    expect(() => parseBaseUrl(raw)).toThrow(BaseUrlError);
  });

  it("normaliza esquema e host em maiúsculas", () => {
    expect(originOf("HTTP://LOCALHOST")).toBe("http://localhost");
  });

  it("normaliza a origem sem barra final", () => {
    expect(originOf("http://localhost:56173/")).toBe("http://localhost:56173");
  });
});
