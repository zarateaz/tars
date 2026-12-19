/**
 * Estado en archivos JSON, a prueba de cortes.
 * Antes se escribía directo sobre el archivo: si el proceso moría a mitad, el JSON quedaba roto,
 * se cargaban los valores por defecto y el siguiente guardado borraba la memoria real.
 */
import fs from "fs";
import path from "path";

/** En Docker los archivos son enlaces hacia el volumen: hay que reemplazar el destino, no el enlace. */
function realTarget(file: string): string {
  try {
    return path.resolve(path.dirname(file), fs.readlinkSync(file));
  } catch {
    return file;
  }
}

export function writeJsonAtomic(file: string, data: unknown): void {
  const target = realTarget(file);
  const tmp = `${target}.${process.pid}.tmp`;
  try {
    fs.writeFileSync(tmp, JSON.stringify(data, null, 2), { encoding: "utf-8", mode: 0o600 });
    fs.renameSync(tmp, target);
  } catch (err) {
    console.error(`[estado] no se pudo guardar ${path.basename(file)}:`, err);
    try { fs.unlinkSync(tmp); } catch { /* no llegó a crearse */ }
  }
}

export function readJson<T>(file: string, fallback: T): T {
  let raw: string;
  try {
    raw = fs.readFileSync(file, "utf-8");
  } catch {
    return fallback; // todavía no existe
  }
  try {
    return JSON.parse(raw) as T;
  } catch {
    // Dañado: se aparta una copia para poder rescatarlo en vez de sobrescribirlo
    try { fs.copyFileSync(file, `${realTarget(file)}.roto-${Date.now()}`); } catch { /* ignore */ }
    console.error(`[estado] ${path.basename(file)} estaba dañado; se guardó una copia.`);
    return fallback;
  }
}
