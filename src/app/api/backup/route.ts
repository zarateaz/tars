/**
 * Copia de seguridad: GET entrega los datos, POST los restaura.
 * La laptop la descarga cada día (local/respaldo.py), así la copia queda FUERA del VPS.
 * No incluye .env (claves) ni las colas de órdenes: restaurar una cola vieja ejecutaría órdenes viejas.
 */
import fs from "fs";
import path from "path";
import { NextResponse } from "next/server";
import { verifyStarkAuth } from "@/lib/config";
import { readJson, writeJsonAtomic } from "@/lib/jsonStore";

export const dynamic = "force-dynamic";

const STATE_FILES = [
  "memory_store.json",
  "reminders.json",
  "reminders_announced.json",
  "financial_ledger.json",
  "inbox_notifications.json",
  "notif_announced.json",
  "home_welcome_state.json",
  "autonomous_triggers.json",
];
const MAX_FILE = 5 * 1024 * 1024;
const MAX_TOTAL = 40 * 1024 * 1024;

const unauthorized = () => NextResponse.json({ success: false, error: "Unauthorized" }, { status: 401 });

/** Documentos creados por Jarvis. Lo que no entra se informa en `skipped`, nunca se omite en silencio. */
function readWorkspace(): { workspace: Record<string, string>; skipped: string[] } {
  const root = process.env.TARS_WORKSPACE;
  const workspace: Record<string, string> = {};
  const skipped: string[] = [];
  let total = 0;
  const walk = (dir: string) => {
    for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, e.name);
      const rel = path.relative(root!, full);
      if (e.isDirectory()) {
        if (e.name === "node_modules" || e.name === ".git") skipped.push(rel + "/");
        else walk(full);
      } else if (e.isFile()) {
        const { size } = fs.statSync(full);
        if (size > MAX_FILE || total + size > MAX_TOTAL) { skipped.push(rel); continue; }
        total += size;
        workspace[rel] = fs.readFileSync(full).toString("base64");
      } else skipped.push(rel);
    }
  };
  if (root && fs.existsSync(root)) walk(root);
  return { workspace, skipped };
}

export async function GET(req: Request) {
  if (!verifyStarkAuth(req)) return unauthorized();
  try {
    const files: Record<string, string> = {};
    for (const name of STATE_FILES) {
      try {
        files[name] = fs.readFileSync(path.join(process.cwd(), name), "utf-8");
      } catch (e) {
        if ((e as NodeJS.ErrnoException).code !== "ENOENT") throw e; // ENOENT: aún no se ha creado
      }
    }
    return NextResponse.json(
      { success: true, version: 1, createdAt: new Date().toISOString(), files, ...readWorkspace() },
      { headers: { "Cache-Control": "no-store" } }
    );
  } catch (err) {
    return NextResponse.json({ success: false, error: `Copia incompleta: ${String(err)}` }, { status: 500 });
  }
}

export async function POST(req: Request) {
  if (!verifyStarkAuth(req)) return unauthorized();
  // Se valida todo antes de escribir nada: o entra la copia entera o no se toca ningún dato
  const parsed: Array<[string, unknown]> = [];
  try {
    const { files } = await req.json();
    for (const [name, raw] of Object.entries(files as Record<string, string>)) {
      if (!STATE_FILES.includes(name)) throw new Error(`archivo no permitido: ${name}`);
      parsed.push([name, JSON.parse(raw)]);
    }
    if (!parsed.length) throw new Error("la copia está vacía");
  } catch (err) {
    return NextResponse.json({ success: false, error: `Copia no válida: ${String(err)}` }, { status: 400 });
  }
  for (const [name, data] of parsed) {
    const file = path.join(process.cwd(), name);
    writeJsonAtomic(file, data);
    if (JSON.stringify(readJson<unknown>(file, undefined)) !== JSON.stringify(data)) {
      return NextResponse.json({ success: false, error: `No se pudo guardar ${name}` }, { status: 500 });
    }
  }
  return NextResponse.json({ success: true, restored: parsed.map(([n]) => n) });
}
