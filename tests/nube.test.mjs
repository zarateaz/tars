// Pruebas del núcleo en modo nube contra el servidor de producción ya compilado.
//   npm run build && npm test
// Corre en una carpeta temporal y con un modelo simulado: no toca tus datos ni gasta saldo.
import test, { before, after } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import http from "node:http";
import net from "node:net";
import { spawn } from "node:child_process";

const REPO = path.resolve(import.meta.dirname, "..");
const TOKEN = "token-de-prueba-0123456789abcdef";
const freePort = () => new Promise((ok) => {
  const s = net.createServer().listen(0, "127.0.0.1", () => { const { port } = s.address(); s.close(() => ok(port)); });
});
let dir, data, base, server, model, log = "";
const modelCalls = [];
let modelScript = [];

const api = async (url, body, token = TOKEN) => {
  const r = await fetch(base + url, {
    method: body ? "POST" : "GET",
    headers: { "Content-Type": "application/json", ...(token ? { "x-stark-token": token } : {}) },
    body: body ? JSON.stringify(body) : undefined,
    signal: AbortSignal.timeout(20000),
  });
  return { status: r.status, json: await r.json() };
};
const say = (text) => api("/api/command", { text, voiceOutput: false, origin: "mobile" }).then((r) => r.json);
const drain = () => api("/api/satellite").then((r) => r.json.commands);
const online = () => api("/api/satellite", { telemetry: { cpuPct: 7, ramFreeMb: 4000, ramTotalMb: 8000, batteryPct: 81, tvConnected: true } });
const offline = () => fs.writeFileSync(path.join(data, "satellite_status.json"), JSON.stringify({ lastHeartbeat: new Date(Date.now() - 60000).toISOString() }));

before(async () => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), "jearvis-test-"));
  data = path.join(dir, "data");
  fs.mkdirSync(data);
  for (const f of ["node_modules", "public", "package.json", "next.config.mjs"]) fs.symlinkSync(path.join(REPO, f), path.join(dir, f));
  fs.cpSync(path.join(REPO, ".next"), path.join(dir, ".next"), { recursive: true, filter: (f) => !f.includes(`${path.sep}.next${path.sep}cache`) });
  // Igual que en Docker: los estados son enlaces al volumen
  for (const f of ["memory_store.json", "satellite_status.json", "satellite_commands.json", "reminders.json"]) fs.symlinkSync(path.join(data, f), path.join(dir, f));

  model = http.createServer((req, res) => {
    let b = ""; req.on("data", (c) => (b += c)).on("end", () => {
      modelCalls.push(JSON.parse(b));
      const next = modelScript.shift() ?? { content: "Entendido, señor." };
      if (next.status) { res.writeHead(next.status).end("caído"); return; }
      res.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify({ choices: [{ message: next }] }));
    });
  });
  await new Promise((ok) => model.listen(0, "127.0.0.1", ok));
  const port = await freePort();
  base = `http://127.0.0.1:${port}`;
  server = spawn(process.execPath, [path.join(REPO, "node_modules/next/dist/bin/next"), "start", "-H", "127.0.0.1", "-p", String(port)], {
    cwd: dir,
    env: { PATH: process.env.PATH, HOME: dir, NODE_ENV: "production", NEXT_TELEMETRY_DISABLED: "1", JARVIS_MODE: "cloud", JARVIS_ALLOW_CLI: "false",
      TZ: "America/Lima", STARK_AUTH_TOKEN: TOKEN, DEEPSEEK_API_KEY: "falsa", DEEPSEEK_BASE_URL: `http://127.0.0.1:${model.address().port}`,
      TARS_WORKSPACE: path.join(data, "workspace"), JARVIS_TTS_SERVER: "http://127.0.0.1:9" },
  });
  server.stdout.on("data", (d) => (log += d)); server.stderr.on("data", (d) => (log += d));
  const limit = Date.now() + 30000;
  for (;;) {
    if (server.exitCode !== null || Date.now() > limit) throw new Error("el servidor no arrancó:\n" + log);
    try { if ((await fetch(base + "/api/health")).ok) break; } catch { await new Promise((r) => setTimeout(r, 100)); }
  }
});
after(async () => {
  if (server && server.exitCode === null) { const gone = new Promise((r) => server.once("exit", r)); server.kill(); await gone; }
  model?.close();
  fs.rmSync(dir, { recursive: true, force: true });
});

test("sin token no entra nadie", async () => {
  assert.equal((await api("/api/command", { text: "hola" }, "")).status, 401);
  assert.equal((await api("/api/satellite", null, "malo")).status, 401);
});

test("laptop apagada: ninguna orden física se da por hecha", async () => {
  offline();
  for (const t of ["enciende la tv", "apaga la tele", "abre chrome", "sube el volumen", "bloquea la pantalla", "arriba en la tv", "siguiente canción", "captura de pantalla"]) {
    const r = await say(t);
    assert.equal(r.action, "laptop_offline", `${t} → ${JSON.stringify(r)}`);
    assert.match(r.reply, /apagada o suspendida/);
  }
  for (const [u, b] of [["/api/remote-input", { action: "click" }], ["/api/media-deck", { action: "mute" }], ["/api/protocol", { protocol: "fiesta" }]]) {
    const r = await api(u, b);
    assert.equal(r.status, 503, u);
    assert.equal(r.json.laptopOffline, true, u);
  }
  assert.deepEqual(await drain(), []);
});

test("laptop apagada: conversación, hora y diagnóstico siguen funcionando", async () => {
  offline();
  assert.match((await say("háblame de los agujeros negros")).reply, /Entendido/);
  const lima = new Date().toLocaleTimeString("es-PE", { hour: "numeric", hour12: true, timeZone: "America/Lima" }).match(/\d+/)[0];
  assert.match((await say("qué hora es")).reply, new RegExp(`las 0?${lima}:`));
  assert.match((await say("diagnóstico")).reply, /laptop está apagada/);
});

test("laptop en línea: las órdenes llegan al satélite", async () => {
  await online();
  assert.match((await say("enciende la tv")).reply, /Encendiendo/);
  await say("arriba en la tv");
  await say("baja el volumen 10%");
  const c = await drain();
  assert.deepEqual(c.map((x) => x.action), ["tv_power", "tv_adb", "volume_delta"]);
  assert.equal(c[1].payload.command, "shell input keyevent 19"); // antes mandaba 23 (OK)
  assert.equal(c[2].payload.delta, -10);
  assert.match((await say("diagnóstico")).reply, /Procesador al 7 .*memoria al 50 .*batería al 81/);
});

test("el modelo se entera cuando una herramienta falla", async () => {
  offline(); modelCalls.length = 0;
  modelScript = [{ content: null, tool_calls: [{ id: "1", type: "function", function: { name: "open_app", arguments: '{"name":"spotify"}' } }] }, { content: "No pude abrirlo, señor." }];
  assert.match((await say("quisiera tener spotify funcionando")).reply, /No pude/);
  const tool = modelCalls[1].messages.find((m) => m.role === "tool");
  assert.equal(JSON.parse(tool.content).success, false);
});

test("argumentos cortados no ejecutan la herramienta; un 503 se reintenta", async () => {
  await online(); modelCalls.length = 0;
  modelScript = [{ status: 503 }, { content: null, tool_calls: [{ id: "1", type: "function", function: { name: "set_volume", arguments: '{"perc' } }] }, { content: "Hubo un problema, señor." }];
  assert.match((await say("quisiera algo distinto en el ambiente")).reply, /problema/);
  assert.equal(modelCalls.length, 3);
  assert.deepEqual(await drain(), []);
});

test("memoria dañada: se aparta una copia y el enlace al volumen sobrevive", async () => {
  const file = path.join(data, "memory_store.json");
  fs.writeFileSync(file, '{"memories":[{"fact":"dato imp');
  await say("háblame del mar");
  const copy = fs.readdirSync(data).find((f) => f.startsWith("memory_store.json.roto-"));
  assert.ok(copy, "falta la copia de rescate");
  assert.match(fs.readFileSync(path.join(data, copy), "utf-8"), /dato imp/);
  assert.ok(fs.lstatSync(path.join(dir, "memory_store.json")).isSymbolicLink());
  assert.ok(JSON.parse(fs.readFileSync(file, "utf-8")).conversationHistory.length >= 2);
});

test("rutinas: una frase lanza las acciones en orden", async () => {
  await online();
  for (const [t, vol] of [["modo cine", 30], ["Oye Jarvis, pon el modo cine al 20%", 20], ["activa modo película con volumen 15", 15]]) {
    const r = await say(t);
    assert.equal(r.action, "routine_cinema", t);
    const c = await drain();
    assert.deepEqual(c.map((x) => x.action), ["tv_power", "tv_set_volume", "tv_adb"], t);
    assert.equal(c[0].payload.state, "on");
    assert.equal(c[1].payload.level, vol);
    assert.match(c[2].payload.command, /youtube/);
  }
  for (const t of ["buenas noches", "Buenas noches, Jarvis.", "Jarvis, me voy a dormir"]) {
    assert.equal((await say(t)).action, "routine_night", t);
    const c = await drain();
    assert.deepEqual(c.map((x) => [x.action, x.payload.state]), [["lock_screen", undefined], ["tv_power", "off"]], t);
  }
});

test("rutinas: un saludo no apaga nada y sin laptop no se finge", async () => {
  await online();
  for (const t of ["hola, buenas noches", "hola", "buenas tardes", "desactiva el modo cine", "qué es el modo cine"]) {
    assert.doesNotMatch((await say(t)).action, /^routine_/, t);
    assert.deepEqual(await drain(), [], t);
  }
  offline();
  assert.equal((await say("modo cine")).action, "laptop_offline");
  assert.match((await say("buenas noches")).reply, /no he podido apagar/);
  assert.deepEqual(await drain(), []);
});

test("copia de seguridad: ida y vuelta, sin claves ni colas", async () => {
  assert.equal((await api("/api/backup", null, "")).status, 401);
  assert.equal((await api("/api/backup", { files: {} }, "malo")).status, 401);
  const rem = path.join(data, "reminders.json"), doc = path.join(data, "workspace", "sub", "nota.txt");
  const original = [{ id: "1", text: "pagar la luz", time: 5, done: false }];
  fs.writeFileSync(rem, JSON.stringify(original));
  fs.mkdirSync(path.dirname(doc), { recursive: true }); fs.writeFileSync(doc, "señal ✔");
  fs.symlinkSync("/etc/hostname", path.join(data, "workspace", "enlace"));
  const { json: b } = await api("/api/backup");
  assert.ok(b.files["memory_store.json"]);
  assert.deepEqual(Object.keys(b.files).filter((f) => /env|satellite|commands/.test(f)), []);
  assert.equal(Buffer.from(b.workspace["sub/nota.txt"], "base64").toString(), "señal ✔");
  assert.ok(b.skipped.includes("enlace"));

  fs.writeFileSync(rem, "[]");
  // Copia inválida: no se toca nada, ni siquiera la parte válida
  for (const bad of [{ "reminders.json": b.files["reminders.json"], "memory_store.json": "{roto" }, { "../.env": "{}" }, {}]) {
    assert.equal((await api("/api/backup", { files: bad })).status, 400);
    assert.equal(fs.readFileSync(rem, "utf-8"), "[]");
  }
  assert.equal((await api("/api/backup", { files: b.files })).json.success, true);
  assert.deepEqual(JSON.parse(fs.readFileSync(rem, "utf-8")), original);
  assert.ok(fs.lstatSync(path.join(dir, "reminders.json")).isSymbolicLink());
});
