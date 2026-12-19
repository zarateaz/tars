// La interfaz de la app en Chrome sin ventana, contra un servidor simulado.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import http from "node:http";
import { spawn } from "node:child_process";

const REPO = path.resolve(import.meta.dirname, "..");
const chrome = ["google-chrome-stable", "chromium"].flatMap((b) => (process.env.PATH || "").split(":").map((d) => path.join(d, b))).find((f) => fs.existsSync(f));

async function open(laptopStats, status = 200) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "jearvis-hud-"));
  let done; const synced = new Promise((ok) => (done = ok));
  const srv = http.createServer((req, res) => {
    if (req.url === "/dom") { let b = ""; req.on("data", (c) => (b += c)).on("end", () => { res.writeHead(204, { "Access-Control-Allow-Origin": "*" }).end(); done(JSON.parse(b)); }); return; }
    const h = { "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "*, content-type, x-stark-token", "Content-Type": "application/json" };
    if (req.method === "OPTIONS") return res.writeHead(204, h).end();
    if (req.url === "/api/health") return res.writeHead(200, h).end('{"ok":true}');
    if (req.url === "/api/mobile-sync") return res.writeHead(status, h).end(JSON.stringify({ success: true, laptopStats, satellite: { online: laptopStats.online } }));
    res.writeHead(404, h).end("{}");
  });
  await new Promise((ok) => srv.listen(0, "127.0.0.1", ok));
  const base = `http://127.0.0.1:${srv.address().port}`;
  const probe = `<script>setTimeout(async () => { const t = (i) => document.getElementById(i).innerText; const r = { tries: 0 };
    while (r.tries++ < 80 && document.getElementById("pcCpu").innerText.includes("--")) await new Promise((k) => setTimeout(k, 50));
    runDualDiag(); r.cpu = document.getElementById("pcCpu").textContent; r.sync = document.getElementById("syncText").textContent; r.url = document.getElementById("serverUrlInput").value || document.getElementById("lanUrlInput").value; // una IP privada pasa a "casa"
   
    r.modal = document.getElementById("memModal").classList.contains("open"); r.text = document.body.textContent;
    toggleHologram(true); r.holo = document.getElementById("holoLayer").style.display; r.back = window.onNativeBack();
    fetch("${base}/dom", { method: "POST", body: JSON.stringify(r) }); }, 900)</script></body>`;
  const hud = fs.readFileSync(path.join(REPO, "android-apk/assets/hud.html"), "utf-8").replace("__SERVER_URL__", base);
  const i = hud.lastIndexOf("</body>");
  fs.writeFileSync(path.join(dir, "hud.html"), hud.slice(0, i) + probe + hud.slice(i + 7));
  fs.copyFileSync(path.join(REPO, "public/nucleo.js"), path.join(dir, "nucleo.js"));
  const p = spawn(chrome, ["--headless=new", "--disable-gpu", "--mute-audio", "--no-first-run", `--user-data-dir=${dir}/perfil`, "--window-size=412,915", "--allow-file-access-from-files", `file://${dir}/hud.html`], { stdio: "ignore" });
  const gone = new Promise((ok) => p.once("exit", ok));
  let timer;
  try { return { base, ...(await Promise.race([synced, new Promise((_, no) => (timer = setTimeout(() => no(new Error("la interfaz no respondió")), 25000)))])) }; }
  finally { clearTimeout(timer); p.kill(); await gone; srv.closeAllConnections(); srv.close(); fs.rmSync(dir, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 }); }
}

const opts = { skip: chrome ? false : "no hay Chrome" };
test("app nueva: URL puesta, pide solo el token y dice que la laptop está apagada", opts, async () => {
  const r = await open({ cpuPercent: 0, ramPercent: 0, ramUsedGb: 0, online: false });
  assert.equal(r.url, r.base); assert.ok(r.modal); assert.match(r.text, /Solo falta el token/);
  assert.equal(r.cpu, "APAGADA"); assert.match(r.text, /la laptop está apagada o suspendida/);
  assert.equal(r.holo, "block"); assert.equal(r.back, true);
});
test("app con la laptop encendida", opts, async () => {
  const r = await open({ cpuPercent: 12, ramPercent: 50, ramUsedGb: 3.7, online: true });
  assert.equal(r.cpu, "CPU 12%"); assert.match(r.text, /Laptop en línea con CPU 12%/);
});
test("app con token malo: no muestra datos de la laptop", opts, async () => {
  const r = await open({ online: true }, 401);
  assert.equal(r.sync, "TOKEN INVÁLIDO"); assert.equal(r.cpu, "SIN DATOS");
});
