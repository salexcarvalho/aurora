// Bundle único da extensão: dist/extension.js (CommonJS, plataforma node).
// `vscode` é fornecido pelo host e nunca entra no bundle.
import { build } from "esbuild";

const producao = process.argv.includes("--watch") === false;

await build({
  entryPoints: ["src/extension.ts"],
  outfile: "dist/extension.js",
  bundle: true,
  platform: "node",
  format: "cjs",
  target: "node22",
  external: ["vscode"],
  sourcemap: false,
  minify: producao,
  legalComments: "none",
  logLevel: "info",
});
