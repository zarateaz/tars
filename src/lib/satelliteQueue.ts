/**
 * J.E.A.R.V.I.S. // GROUND SATELLITE QUEUE
 * Bridges cloud VPS central intelligence with local hardware (Laptop Hyprland, Audio & Smart TV LAN).
 */
import fs from "fs";
import path from "path";

const ROOT = process.cwd();
const SATELLITE_QUEUE_FILE = path.join(ROOT, "satellite_commands.json");
const SATELLITE_STATUS_FILE = path.join(ROOT, "satellite_status.json");

export interface SatelliteCommand {
  id: string;
  action: string;
  payload?: Record<string, any>;
  createdAt: string;
}

export interface SatelliteTelemetry {
  nodeName: string;
  hostname: string;
  ip: string;
  os: string;
  desktop: string;
  cpuPct: number;
  ramFreeMb: number;
  ramTotalMb: number;
  batteryPct?: number;
  tvConnected: boolean;
  /** on | standby | off | unauthorized | no_adb | unknown */
  tvState?: string;
  lanUrl?: string;
  lastHeartbeat: string;
}

function readJson<T>(file: string, fallback: T): T {
  try {
    if (fs.existsSync(file)) return JSON.parse(fs.readFileSync(file, "utf-8")) as T;
  } catch {
    /* ignore */
  }
  return fallback;
}

function writeJson(file: string, data: unknown): void {
  try {
    fs.writeFileSync(file, JSON.stringify(data, null, 2), "utf-8");
  } catch {
    /* ignore */
  }
}

export function enqueueSatelliteCommand(action: string, payload?: Record<string, any>): SatelliteCommand {
  const queue = readJson<SatelliteCommand[]>(SATELLITE_QUEUE_FILE, []);
  // Movimientos de trackpad seguidos se suman en uno (evita colas de cientos de eventos)
  const last = queue[queue.length - 1];
  if (
    action === "input" && payload?.action === "move" &&
    last && last.action === "input" && last.payload?.action === "move" && last.payload?.target === payload?.target
  ) {
    last.payload.dx = Number(last.payload.dx || 0) + Number(payload.dx || 0);
    last.payload.dy = Number(last.payload.dy || 0) + Number(payload.dy || 0);
    writeJson(SATELLITE_QUEUE_FILE, queue);
    return last;
  }
  const cmd: SatelliteCommand = {
    id: `sat-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    action,
    payload,
    createdAt: new Date().toISOString(),
  };
  queue.push(cmd);
  writeJson(SATELLITE_QUEUE_FILE, queue.slice(-80));
  return cmd;
}

/** Antigüedad máxima de una orden: si la laptop estuvo apagada, un "apaga la TV" de hace
 *  horas no debe ejecutarse al volver. */
const COMMAND_TTL_MS = 2 * 60 * 1000;

export function drainSatelliteCommands(): SatelliteCommand[] {
  const queue = readJson<SatelliteCommand[]>(SATELLITE_QUEUE_FILE, []);
  if (queue.length === 0) return [];
  writeJson(SATELLITE_QUEUE_FILE, []);
  const limit = Date.now() - COMMAND_TTL_MS;
  return queue.filter((c) => new Date(c.createdAt).getTime() >= limit);
}

/* ---------- Avisos satélite → teléfono (p. ej. "no pude prender la TV") ---------- */
const SATELLITE_NOTICES_FILE = path.join(ROOT, "satellite_notices.json");

export interface SatelliteNotice {
  id: string;
  text: string;
  ok: boolean;
  createdAt: string;
}

export function pushSatelliteNotice(text: string, ok: boolean): void {
  const list = readJson<SatelliteNotice[]>(SATELLITE_NOTICES_FILE, []);
  list.push({
    id: `ntc-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    text: text.slice(0, 300),
    ok,
    createdAt: new Date().toISOString(),
  });
  writeJson(SATELLITE_NOTICES_FILE, list.slice(-10));
}

/** Avisos de los últimos 5 minutos; se vacían al entregarlos al teléfono. */
export function drainSatelliteNotices(): SatelliteNotice[] {
  const list = readJson<SatelliteNotice[]>(SATELLITE_NOTICES_FILE, []);
  if (list.length === 0) return [];
  writeJson(SATELLITE_NOTICES_FILE, []);
  const limit = Date.now() - 5 * 60 * 1000;
  return list.filter((n) => new Date(n.createdAt).getTime() >= limit);
}

export function saveSatelliteTelemetry(telemetry: SatelliteTelemetry): void {
  writeJson(SATELLITE_STATUS_FILE, telemetry);
}

export function getSatelliteTelemetry(): SatelliteTelemetry | null {
  return readJson<SatelliteTelemetry | null>(SATELLITE_STATUS_FILE, null);
}
