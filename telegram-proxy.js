// telegram-proxy.js
//
// Mini proxy pro AI Token Control mandar alertas via Telegram sem nunca
// expor o bot token no navegador. Roda local, só na sua máquina.
// Precisa de Node 18+ (usa fetch e http nativos, zero "npm install").
//
// Como usar:
//   1. Crie um bot com @BotFather no Telegram, guarde o token.
//   2. Mande "oi" pro bot, depois abra no navegador:
//        https://api.telegram.org/bot<TOKEN>/getUpdates
//      e pegue o "chat":{"id": ...} da resposta — esse é seu CHAT_ID.
//   3. Rode:
//        TELEGRAM_BOT_TOKEN=xxxx TELEGRAM_CHAT_ID=yyyy node telegram-proxy.js
//   4. No painel (aba ⚙️ Config → Alertas por Telegram), aponte a URL do
//      proxy pra http://localhost:8787/alert e ative.
//
// 👈 EDITE AQUI se quiser mudar a porta:
const PORT = process.env.PORT || 8787;

const BOT_TOKEN = process.env.TELEGRAM_BOT_TOKEN;
const CHAT_ID = process.env.TELEGRAM_CHAT_ID;

if (!BOT_TOKEN || !CHAT_ID) {
  console.error("Faltam variáveis de ambiente TELEGRAM_BOT_TOKEN e/ou TELEGRAM_CHAT_ID.");
  console.error("Exemplo: TELEGRAM_BOT_TOKEN=xxx TELEGRAM_CHAT_ID=yyy node telegram-proxy.js");
  process.exit(1);
}

const http = require("http");

const server = http.createServer(async (req, res) => {
  // CORS liberado — isto roda só na sua máquina, atendendo só o seu painel local.
  res.setHeader("Access-Control-Allow-Origin", "*");
  res.setHeader("Access-Control-Allow-Methods", "POST, OPTIONS");
  res.setHeader("Access-Control-Allow-Headers", "Content-Type");

  if (req.method === "OPTIONS") { res.writeHead(204); res.end(); return; }

  if (req.method !== "POST" || req.url !== "/alert") {
    res.writeHead(404, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ error: "use POST /alert" }));
    return;
  }

  let raw = "";
  req.on("data", chunk => { raw += chunk; });
  req.on("end", async () => {
    try {
      const { title, body } = JSON.parse(raw || "{}");
      const text = `${title || "Alerta"}\n${body || ""}`.trim();

      const tgRes = await fetch(`https://api.telegram.org/bot${BOT_TOKEN}/sendMessage`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ chat_id: CHAT_ID, text })
      });

      if (!tgRes.ok) {
        const errBody = await tgRes.text();
        console.error("Telegram recusou a mensagem:", tgRes.status, errBody);
        res.writeHead(502, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ error: "telegram recusou", status: tgRes.status }));
        return;
      }

      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ ok: true }));
    } catch (e) {
      console.error("Erro processando alerta:", e.message);
      res.writeHead(400, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ error: "corpo inválido, esperado JSON {title, body}" }));
    }
  });
});

server.listen(PORT, () => {
  console.log(`telegram-proxy rodando em http://localhost:${PORT}/alert`);
});
