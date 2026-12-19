#!/usr/bin/env python3
"""Copia diaria de los datos de Jarvis (VPS → esta laptop).

  python3 local/respaldo.py                      crea la copia de hoy
  python3 local/respaldo.py --listar             copias guardadas
  python3 local/respaldo.py --extraer A.json.gz CARPETA   saca los archivos para verlos
  python3 local/respaldo.py --restaurar A.json.gz         devuelve memoria y recordatorios al VPS
"""
import argparse, base64, gzip, json, os, re, shutil, subprocess, sys, time
import urllib.error, urllib.request
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEST = Path.home() / ".local/share/jearvis/respaldos"
KEEP = 30
DAILY = re.compile(r"jearvis-\d{4}-\d{2}-\d{2}\.json\.gz")


class BackupError(Exception):
    pass


def config():
    env = {}
    for line in (REPO / "satellite.env").read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip("\"'")
    return env["JEARVIS_SERVER_URL"].rstrip("/"), env["STARK_AUTH_TOKEN"]


def call(url, token, body=None, wait=0):
    """Reintenta solo fallos de red o del servidor, hasta `wait` segundos."""
    end = time.time() + wait
    while True:
        req = urllib.request.Request(url + "/api/backup", data=json.dumps(body).encode() if body else None,
                                     headers={"x-stark-token": token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            err = {401: "el servidor rechazó el token", 404: "el VPS aún no tiene la versión con copias: hay que actualizarlo"}.get(
                e.code, f"el servidor respondió {e.code}: {e.read(300).decode(errors='replace')}")
            if e.code < 500:
                raise BackupError(err)
        except (OSError, ValueError) as e:
            err = f"sin conexión con el servidor ({e})"
        if time.time() >= end:
            raise BackupError(err)
        time.sleep(min(30, max(1, end - time.time())))


def load(path):
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, EOFError, ValueError) as e:
        raise BackupError(f"{path} está dañado o no se puede leer: {e}")
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
        raise BackupError(f"{path} no es una copia de Jarvis")
    return data


def save(data, dest=DEST, name=None):
    # Una respuesta vacía nunca debe ocupar el sitio de una copia buena
    if not data.get("success") or "memory_store.json" not in (data.get("files") or {}):
        raise BackupError("la respuesta no trae la memoria de Jarvis; no se guarda")
    dest.mkdir(parents=True, exist_ok=True, mode=0o700)
    out = dest / (name or f"jearvis-{datetime.now():%Y-%m-%d}.json.gz")
    tmp = out.with_name(out.name + ".tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as raw:
        with gzip.GzipFile(fileobj=raw, mode="wb") as z:
            z.write(json.dumps(data, ensure_ascii=False).encode())
        raw.flush()
        os.fsync(raw.fileno())
    if load(tmp) != data:
        raise BackupError("la copia escrita no coincide con la recibida")
    tmp.replace(out)
    for old in sorted(p for p in dest.iterdir() if DAILY.fullmatch(p.name))[:-KEEP]:
        old.unlink()
    return out


def extract(path, folder):
    data, root = load(path), Path(folder).resolve()
    items = [(Path("datos") / n, t.encode()) for n, t in data["files"].items()]
    items += [(Path("documentos") / n, base64.b64decode(t)) for n, t in data.get("workspace", {}).items()]
    for rel, content in items:
        target = (root / rel).resolve()
        if not target.is_relative_to(root):
            raise BackupError(f"ruta sospechosa en la copia: {rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return len(items)


def main():
    ap = argparse.ArgumentParser(description="Copias de seguridad de Jarvis")
    ap.add_argument("--listar", action="store_true")
    ap.add_argument("--restaurar", metavar="COPIA")
    ap.add_argument("--extraer", nargs=2, metavar=("COPIA", "CARPETA"))
    ap.add_argument("--esperar", type=int, default=0, help="segundos reintentando si no hay red")
    a = ap.parse_args()
    if a.listar:
        for p in sorted(DEST.glob("*.json.gz")):
            print(f"{p}  {p.stat().st_size / 1024:.1f} KB")
    elif a.extraer:
        print(f"✔ {extract(*a.extraer)} archivos en {a.extraer[1]}")
    elif a.restaurar:
        data = load(a.restaurar)
        print(f"Copia del {data.get('createdAt')}: {', '.join(data['files'])}")
        if input("Reemplazará los datos actuales del VPS. Escriba SI para seguir: ").strip() != "SI":
            sys.exit("Cancelado: no se cambió nada.")
        url, token = config()
        prev = save(call(url, token), name=f"antes-de-restaurar-{datetime.now():%Y-%m-%d-%H%M%S}.json.gz")
        print(f"✔ Estado actual guardado en {prev}")
        print("✔ Restaurado:", ", ".join(call(url, token, {"files": data["files"]})["restored"]))
    else:
        url, token = config()
        data = call(url, token, wait=a.esperar)
        out = save(data)
        print(f"✔ {out} ({out.stat().st_size / 1024:.1f} KB, {len(data['files'])} de datos, {len(data.get('workspace', {}))} documentos)")
        if data.get("skipped"):
            print("⚠️ Fuera de la copia:", ", ".join(data["skipped"]))


if __name__ == "__main__":
    try:
        main()
    except (BackupError, OSError, KeyError) as e:
        print(f"❌ Copia de Jarvis: {e}", file=sys.stderr)
        if not sys.stdin.isatty() and shutil.which("notify-send"):
            subprocess.run(["notify-send", "-u", "critical", "Jarvis: falló la copia de seguridad", str(e)], check=False)
        sys.exit(1)
