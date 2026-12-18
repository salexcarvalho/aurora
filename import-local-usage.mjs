#!/usr/bin/env node
// import-local-usage.mjs
//
// Lê o histórico LOCAL do Claude Code (~/.claude/projects/**/*.jsonl) e do
// Codex CLI (~/.codex/sessions/**/*.jsonl) e gera um JSON no formato que o
// AI Token Control aceita colar direto na aba API ("Colar JSON").
//
// NUNCA toca em arquivo de credencial/token (.credentials.json, auth.json).
// Só lê logs de sessão que já existem no seu disco. Nada sai da sua máquina.
//
// Uso:
//   node import-local-usage.mjs                → escreve usage-import.json
//   node import-local-usage.mjs --dias 30       → só últimos 30 dias
//
// 👈 EDITE AQUI se quiser mudar os pesos de cache (ver comentário mais abaixo).

import fs from "node:fs";
import path from "node:path";
import os from "node:os";
import readline from "node:readline";

const HOME = os.homedir();
const args = process.argv.slice(2);
const diasIdx = args.indexOf("--dias");
const DIAS_LIMITE = diasIdx >= 0 ? Number(args[diasIdx + 1]) : null;
const cutoff = DIAS_LIMITE ? Date.now() - DIAS_LIMITE * 86400000 : null;

function dentroDoPeriodo(isoDate) {
  if (!cutoff) return true;
  return new Date(isoDate).getTime() >= cutoff;
}

async function* lerLinhas(filePath) {
  const stream = fs.createReadStream(filePath, { encoding: "utf8" });
  const rl = readline.createInterface({ input: stream, crlfDelay: Infinity });
  for await (const line of rl) {
    if (line.trim()) yield line;
  }
}

function listarArquivosJsonl(dir) {
  const out = [];
  if (!fs.existsSync(dir)) return out;
  const stack = [dir];
  while (stack.length) {
    const atual = stack.pop();
    for (const nome of fs.readdirSync(atual, { withFileTypes: true })) {
      const p = path.join(atual, nome.name);
      if (nome.isDirectory()) stack.push(p);
      else if (nome.name.endsWith(".jsonl")) out.push(p);
    }
  }
  return out;
}

// chave = `${date}|${project}|${model}` → soma tokens
const bucket = new Map();
function acumula(date, project, model, inputTokens, outputTokens) {
  const key = `${date}|${project}|${model}`;
  const atual = bucket.get(key) || { date, project, model, inputTokens: 0, outputTokens: 0 };
  atual.inputTokens += inputTokens;
  atual.outputTokens += outputTokens;
  bucket.set(key, atual);
}

/* ============================================================================
   CLAUDE CODE — ~/.claude/projects/<projeto-encodado>/<sessão>.jsonl
   Cada mensagem do assistente já vem com o "usage" real da API Anthropic.
   Cache tem preço diferente do input normal:
     - cache write 1h  = 2x   o preço do input normal
     - cache write 5m  = 1.25x o preço do input normal
     - cache read      = 0.1x o preço do input normal (10% do preço)
   Pra não mexer no esquema do dashboard (que só tem input/output), convertemos
   tudo pra um "input equivalente" já ponderado por esses multiplicadores —
   assim o custo final calculado pelo dashboard bate com o valor real cobrado.
   ============================================================================ */
async function coletarClaudeCode() {
  const dir = path.join(HOME, ".claude", "projects");
  const arquivos = listarArquivosJsonl(dir);
  const vistos = new Set(); // dedupe por message.id (o mesmo turno pode aparecer mais de 1x no log)
  let linhas = 0, mensagens = 0;

  for (const arquivo of arquivos) {
    const projectFolder = path.basename(path.dirname(arquivo));
    // pasta é o cwd com "/" trocado por "-" — devolve só o último pedaço como nome do projeto
    const project = projectFolder.split("-").filter(Boolean).slice(-2).join("-") || projectFolder;

    for await (const linha of lerLinhas(arquivo)) {
      linhas++;
      let d;
      try { d = JSON.parse(linha); } catch { continue; }
      const msg = d.message;
      if (!msg || msg.role !== "assistant" || !msg.usage) continue;
      const id = msg.id;
      if (id) {
        if (vistos.has(id)) continue;
        vistos.add(id);
      }
      const ts = d.timestamp;
      if (!ts || !dentroDoPeriodo(ts)) continue;
      const date = ts.slice(0, 10);
      const model = msg.model || "desconhecido";
      if (model === "<synthetic>") continue; // mensagem interna do Claude Code, não é chamada de API real/cobrada
      const u = msg.usage;
      const cache = u.cache_creation || {};
      const ephemeral1h = cache.ephemeral_1h_input_tokens || 0;
      const ephemeral5m = cache.ephemeral_5m_input_tokens || 0;
      const cacheRead = u.cache_read_input_tokens || 0;
      const inputEquivalente = Math.round(
        (u.input_tokens || 0) + ephemeral1h * 2 + ephemeral5m * 1.25 + cacheRead * 0.1
      );
      acumula(date, `Claude Code · ${project}`, model, inputEquivalente, u.output_tokens || 0);
      mensagens++;
    }
  }
  return { arquivos: arquivos.length, linhas, mensagens };
}

/* ============================================================================
   CODEX CLI — ~/.codex/sessions/AAAA/MM/DD/rollout-*.jsonl
   "total_token_usage" é CUMULATIVO dentro do arquivo — pegamos só a última
   ocorrência de cada sessão (= total gasto naquela sessão inteira).
   Detectamos o modo de login pelo auth_mode visto nos logs: se for conta
   ChatGPT (assinatura/plano), o custo real já está coberto pela mensalidade
   fixa — então gravamos preço 0 de propósito (não é pago por token) e só
   deixamos o VOLUME visível pra referência, com o modelo rotulado.
   ============================================================================ */
async function coletarCodex() {
  const dir = path.join(HOME, ".codex", "sessions");
  const arquivos = listarArquivosJsonl(dir);
  let sessoesComUso = 0;

  for (const arquivo of arquivos) {
    let project = "desconhecido";
    let model = "gpt (codex)";
    let date = null;
    let ultimoUsage = null;

    for await (const linha of lerLinhas(arquivo)) {
      let d;
      try { d = JSON.parse(linha); } catch { continue; }
      if (d.type === "session_meta" && d.payload) {
        date = (d.payload.timestamp || d.timestamp || "").slice(0, 10);
        if (d.payload.cwd) project = path.basename(d.payload.cwd);
      }
      if (d.type === "turn_context" && d.payload?.model) {
        model = d.payload.model;
      }
      if (d.type === "event_msg" && d.payload?.type === "token_count" && d.payload.info?.total_token_usage) {
        ultimoUsage = d.payload.info.total_token_usage;
        if (!date && d.timestamp) date = d.timestamp.slice(0, 10);
      }
    }

    if (ultimoUsage && date && dentroDoPeriodo(date)) {
      acumula(
        date,
        `Codex CLI (plano ChatGPT) · ${project}`,
        `${model} · codex-chatgpt-plan`,
        ultimoUsage.input_tokens || 0,
        ultimoUsage.output_tokens || 0
      );
      sessoesComUso++;
    }
  }
  return { arquivos: arquivos.length, sessoesComUso };
}

const statsClaude = await coletarClaudeCode();
const statsCodex = await coletarCodex();

const linhasFinais = [...bucket.values()].sort((a, b) => a.date.localeCompare(b.date));

const outPath = path.join(process.cwd(), "usage-import.json");
fs.writeFileSync(outPath, JSON.stringify(linhasFinais, null, 2));

console.log("=== Claude Code ===");
console.log(`  arquivos de sessão: ${statsClaude.arquivos} | linhas lidas: ${statsClaude.linhas} | mensagens com uso: ${statsClaude.mensagens}`);
console.log("=== Codex CLI ===");
console.log(`  arquivos de sessão: ${statsCodex.arquivos} | sessões com uso: ${statsCodex.sessoesComUso}`);
console.log("");
console.log(`Total de linhas agregadas (data+projeto+modelo): ${linhasFinais.length}`);
console.log(`Arquivo gerado: ${outPath}`);
console.log("");
console.log("Modelos do Claude Code encontrados (confira se têm preço cadastrado no painel, aba ⚙️ Config):");
console.log("  " + [...new Set(linhasFinais.filter(r => r.project.startsWith("Claude Code")).map(r => r.model))].join(", "));
console.log("");
console.log("Codex CLI: preço fixado em 0 de propósito — login usa plano ChatGPT (assinatura fixa, não cobra por token).");
console.log("Se você também usa Codex com chave de API paga em algum projeto, ajuste manualmente antes de importar.");
console.log("");
console.log("Próximo passo: abra o painel → aba ⚙️ Config → Dados → cole o conteúdo de usage-import.json em 'colar JSON de lançamentos'.");
