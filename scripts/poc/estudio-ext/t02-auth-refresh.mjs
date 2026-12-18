#!/usr/bin/env node
// T0.2: login e refresh via fetch do Node (Set-Cookie -> Cookie), rotacao de uso unico e disputa
// entre dois "clientes" com o mesmo refresh. Uso:
//   node t02-auth-refresh.mjs                       (so verificacoes sem credencial)
//   JARVIS_POC_USER=... JARVIS_POC_PASS=... node t02-auth-refresh.mjs
// Nunca imprime token, cookie ou senha (so tamanho, status e booleanos).
import { bases, credentials, createReport, describeAttrs, fakeCredentials, getJson, login, logout, post, refresh, out, COOKIE_NAME } from "./lib.mjs";

const ORIGIN_WEBVIEW = "vscode-webview://poc-sem-origem-real";

async function semCredenciais(report, base) {
  out(`\n## ${base} (sem credencial real)`);
  const noOrigin = await post(base, "/api/auth/login", { body: fakeCredentials() });
  report.check(noOrigin.res.status === 401, "login invalido sem Origin responde 401 (nao 403)", `status=${noOrigin.res.status}`);
  const webview = await post(base, "/api/auth/login", { body: fakeCredentials(), headers: { Origin: ORIGIN_WEBVIEW } });
  report.check(webview.res.status === 403, "login com Origin de webview e barrado (403)", `status=${webview.res.status}`);
  const noCookie = await post(base, "/api/auth/refresh");
  report.check(noCookie.res.status === 401, "refresh sem cookie responde 401", `status=${noCookie.res.status}`);
}

async function fluxoAutenticado(report, base, creds) {
  out(`\n## ${base} (com credenciais do ambiente)`);
  const first = await login(base, creds);
  report.check(first.status === 200 && Boolean(first.access), "login 200 com access_token", `status=${first.status} access_len=${first.access?.length ?? 0} expires_in=${first.expiresIn}`);
  if (!first.cookie) {
    report.check(false, `Set-Cookie ${COOKIE_NAME} legivel no fetch do Node`, "cookie ausente");
    return;
  }
  report.check(true, `Set-Cookie ${COOKIE_NAME} legivel no fetch do Node`, `value_len=${first.cookie.value.length} attrs=${JSON.stringify(describeAttrs(first.cookie.attrs))}`);
  const me = await getJson(base, "/api/auth/me", first.access);
  report.check(me.status === 200, "GET /api/auth/me com Bearer", `status=${me.status} permissoes=${me.json?.permissions?.length ?? 0}`);

  let current = first.cookie.value;
  try {
    current = await rotacao(report, base, current);
    current = await disputa(report, base, current);
  } finally {
    const code = await logout(base, current);
    report.check(code === 204, "logout revoga o refresh corrente (204)", `status=${code}`);
    const after = await refresh(base, current);
    report.check(after.status === 401, "refresh apos logout e recusado (401)", `status=${after.status}`);
  }
}

async function rotacao(report, base, oldValue) {
  const r1 = await refresh(base, oldValue);
  report.check(r1.status === 200 && Boolean(r1.cookie), "refresh com Cookie reenviado manualmente devolve novo access e novo refresh", `status=${r1.status} novo_refresh_len=${r1.cookie?.value.length ?? 0}`);
  report.check(Boolean(r1.cookie) && r1.cookie.value !== oldValue, "refresh rotaciona (valor novo difere do antigo)");
  const reuse = await refresh(base, oldValue);
  report.check(reuse.status === 401, "reuso do refresh antigo e recusado (uso unico)", `status=${reuse.status}`);
  const stillValid = await refresh(base, r1.cookie?.value ?? "");
  report.check(stillValid.status === 200, "reuso do antigo NAO revoga a cadeia (o novo continua valido)", `status=${stillValid.status}`);
  return stillValid.cookie?.value ?? r1.cookie?.value ?? oldValue;
}

async function disputa(report, base, sharedValue) {
  // Duas janelas do VS Code lendo o mesmo segredo e renovando ao mesmo tempo.
  const [a, b] = await Promise.all([refresh(base, sharedValue), refresh(base, sharedValue)]);
  const statuses = [a.status, b.status].sort((x, y) => x - y);
  report.check(statuses[0] === 200 && statuses[1] === 401, "disputa: exatamente um cliente vence (200) e o outro perde (401)", `statuses=${statuses.join(",")}`);
  const winner = a.status === 200 ? a : b;
  const next = winner.cookie?.value ?? sharedValue;
  // Mitigacao da spec: o perdedor relê o SecretStorage (ja com o valor do vencedor) e tenta de novo.
  const retry = await refresh(base, next);
  report.check(retry.status === 200, "mitigacao: o perdedor reler o segredo do vencedor e renovar com sucesso", `status=${retry.status}`);
  return retry.cookie?.value ?? next;
}

async function main() {
  const report = createReport("T0.2 login e refresh por fetch do Node");
  const creds = credentials();
  for (const base of bases()) {
    await semCredenciais(report, base);
    if (creds) await fluxoAutenticado(report, base, creds);
    else report.skip(`${base} fluxo autenticado`, "manual, rodar com JARVIS_POC_USER e JARVIS_POC_PASS");
  }
  process.exitCode = report.finish();
}

await main();
