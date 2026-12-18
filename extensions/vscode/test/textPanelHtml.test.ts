import { describe, expect, it } from "vitest";
import { escapeHtml, isCopyMessage, renderTextPanelHtml } from "../src/textPanelHtml";

const NONCE = "abcdefghijklmnop1234";
const SOURCE = "vscode-webview://abc123";

describe("renderTextPanelHtml (AC7)", () => {
  it("CSP default-src 'none', script e estilo só com nonce, sem fonte externa", () => {
    const html = renderTextPanelHtml({ text: "olá", nonce: NONCE, cspSource: SOURCE });
    expect(html).toContain("default-src 'none'");
    expect(html).toContain(`script-src 'nonce-${NONCE}'`);
    expect(html).toContain(`style-src ${SOURCE} 'nonce-${NONCE}'`);
    expect(html).not.toMatch(/https?:\/\//);
    expect(html).not.toContain("innerHTML");
  });

  it("escapa o texto do backend: nada vira marcação", () => {
    const hostile = `</pre><script>alert("x")</script><img src=x onerror='y'> & "q"`;
    const html = renderTextPanelHtml({ text: hostile, nonce: NONCE, cspSource: SOURCE });
    expect(html).not.toContain("<script>alert");
    expect(html).not.toContain("<img");
    expect(html).toContain("&lt;/pre&gt;&lt;script&gt;alert(&quot;x&quot;)");
    expect(html.match(/<script/g)).toHaveLength(1); // só o nosso, com nonce
  });

  it.each([
    ["", SOURCE],
    ["curto", SOURCE],
    [`${NONCE}"><script>`, SOURCE],
    [NONCE, "vscode-webview://x; script-src *"],
    [NONCE, ""],
  ])("recusa nonce ou origem de CSP inválidos (%s, %s)", (nonce, cspSource) => {
    expect(() => renderTextPanelHtml({ text: "t", nonce, cspSource })).toThrowError();
  });

  it("escapeHtml cobre & < > aspas", () => {
    expect(escapeHtml(`&<>"'`)).toBe("&amp;&lt;&gt;&quot;&#39;");
  });
});

describe("isCopyMessage", () => {
  it("aceita só { type: 'copy' } exato", () => {
    expect(isCopyMessage({ type: "copy" })).toBe(true);
    for (const bad of [null, undefined, "copy", [], { type: "copy", text: "x" }, { type: "other" }, { type: 1 }, {}]) {
      expect(isCopyMessage(bad)).toBe(false);
    }
  });
});
