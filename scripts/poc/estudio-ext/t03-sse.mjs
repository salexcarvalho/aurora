#!/usr/bin/env node
// T0.3: SSE por fetch em stream, com Last-Event-ID e reconexao, em 127.0.0.1:8091 (direto) e
// localhost:56173 (nginx). Uso:
//   node t03-sse.mjs                                  (so verificacoes sem credencial)
//   JARVIS_POC_USER=... JARVIS_POC_PASS=... [JARVIS_POC_SESSION_ID=<id>] node t03-sse.mjs
// Nao cria sessao nem dispara rodada (sem custo de LLM): usa uma sessao existente com >= 3 eventos
// duraveis. Nunca imprime token nem conteudo de evento (so tipos, ids e contagens).
import { bases, credentials, createReport, getJson, login, logout, out, readSse, SSE_MIME } from "./lib.mjs";

const EVENTS_PATH = (id) => `/api/aurora/studio/sessions/${encodeURIComponent(id)}/events`;
const MIN_EVENTS = 3;

async function semCredenciais(report, base) {
  out(`\n## ${base} (sem credencial)`);
  const res = await fetch(`${base}${EVENTS_PATH("poc-inexistente")}`, { headers: { Accept: SSE_MIME } });
  report.check(res.status === 401, "SSE sem Authorization e recusado (401), rota alcancavel", `status=${res.status}`);
}

function durable(events) {
  return events.filter((e) => e.id !== null);
}

function ids(events) {
  return durable(events).map((e) => Number(e.id));
}

async function pickSession(base, access) {
  const forced = process.env.JARVIS_POC_SESSION_ID;
  if (forced) return forced;
  const list = await getJson(base, "/api/aurora/studio/sessions", access);
  if (list.status !== 200 || !Array.isArray(list.json)) return null;
  for (const item of list.json) {
    const probe = await readSse(`${base}${EVENTS_PATH(item.id)}`, { bearer: access, timeoutMs: 8000 });
    if (durable(probe.events).length >= MIN_EVENTS) return item.id;
  }
  return null;
}

function strictlyAscending(list) {
  return list.every((v, i) => i === 0 || v > list[i - 1]);
}

async function reconexao(report, base, access, sessionId) {
  const url = `${base}${EVENTS_PATH(sessionId)}`;
  const full = await readSse(url, { bearer: access });
  const fullIds = ids(full.events);
  report.check(full.status === 200 && (full.contentType ?? "").includes(SSE_MIME), "stream abre com 200 e content-type text/event-stream", `status=${full.status} ct=${full.contentType} primeiro_chunk_ms=${full.firstChunkMs}`);
  report.check(fullIds.length >= MIN_EVENTS && strictlyAscending(fullIds), "replay completo traz ids duraveis estritamente crescentes", `eventos_duraveis=${fullIds.length} sem_id=${full.events.length - fullIds.length} fim=${full.ended}`);
  if (fullIds.length < MIN_EVENTS) return;

  const cut = Math.max(1, Math.floor(fullIds.length / 2));
  const first = await readSse(url, { bearer: access, maxEvents: cut });
  const firstIds = ids(first.events);
  const last = firstIds.at(-1) ?? 0;
  report.check(firstIds.length === cut, "primeira conexao cortada pelo cliente (queda simulada) apos N eventos", `recebidos=${firstIds.length} fim=${first.ended}`);

  const second = await readSse(url, { bearer: access, lastEventId: last });
  const secondIds = ids(second.events);
  report.check(secondIds.every((id) => id > last), "reconexao com Last-Event-ID so traz ids maiores que o cursor", `cursor=${last} recebidos=${secondIds.length}`);
  const merged = [...firstIds, ...secondIds];
  report.check(merged.length === new Set(merged).size, "sem duplicados entre as duas conexoes");
  report.check(JSON.stringify(merged) === JSON.stringify(fullIds), "uniao das conexoes == replay completo (nada perdido)", `uniao=${merged.length} completo=${fullIds.length}`);

  const viaQuery = await readSse(`${url}?after=${last}`, { bearer: access });
  report.check(JSON.stringify(ids(viaQuery.events)) === JSON.stringify(secondIds), "?after=<id> equivale a Last-Event-ID");
  const partial = full.events.filter((e) => e.id === null && e.event.endsWith("partial_text"));
  report.info("eventos de texto parcial (sem id) no replay", `quantidade=${partial.length} (nao devem avancar o cursor)`);
  report.info("pings recebidos no replay", `quantidade=${full.pings} (stream encerra sozinho se nao ha rodada ativa; ping/ociosidade > 5 min e manual)`);
}

async function comCredenciais(report, base, creds) {
  out(`\n## ${base} (com credenciais do ambiente)`);
  const session = await login(base, creds);
  if (session.status !== 200 || !session.access) {
    report.check(false, "login para o teste de SSE", `status=${session.status}`);
    return;
  }
  try {
    const sessionId = await pickSession(base, session.access);
    if (!sessionId) {
      report.skip("reconexao SSE", `nenhuma sessao com >= ${MIN_EVENTS} eventos duraveis; informe JARVIS_POC_SESSION_ID de uma rodada concluida`);
      return;
    }
    await reconexao(report, base, session.access, sessionId);
  } finally {
    const code = session.cookie ? await logout(base, session.cookie.value) : null;
    report.info("logout da sessao da PoC", `status=${code}`);
  }
}

async function main() {
  const report = createReport("T0.3 SSE por fetch em stream com Last-Event-ID");
  const creds = credentials();
  for (const base of bases()) {
    await semCredenciais(report, base);
    if (creds) await comCredenciais(report, base, creds);
    else report.skip(`${base} stream autenticado`, "manual, rodar com JARVIS_POC_USER e JARVIS_POC_PASS");
  }
  process.exitCode = report.finish();
}

await main();
