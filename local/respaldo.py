#!/usr/bin/env python3
"""Copia diaria de los datos de Jarvis (VPS → esta laptop), cifrada con RSA-4096 + AES-256 (GnuPG).

Cada copia usa una clave AES-256 nueva, protegida con la clave pública RSA. Para crear copias no hace
falta contraseña; para abrirlas, sí. Sin la clave privada o su contraseña NO hay forma de recuperarlas.

  python3 local/respaldo.py --crear-clave        una sola vez: usted elige la contraseña
  python3 local/respaldo.py                      crea la copia de hoy
  python3 local/respaldo.py --listar             copias guardadas
  python3 local/respaldo.py --extraer COPIA CARPETA   saca los archivos para verlos
  python3 local/respaldo.py --restaurar COPIA         devuelve memoria y recordatorios al VPS
"""
import argparse, base64, gzip, json, os, re, shutil, subprocess, sys, time
import urllib.error, urllib.request
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEST = Path.home() / ".local/share/jearvis/respaldos"
GPG_HOME = Path.home() / ".config/jearvis/gnupg"  # llavero propio: no toca el personal
KEY_EXPORT = Path.home() / "clave-respaldos-jarvis.asc"
KEEP = 30
DAILY = re.compile(r"jearvis-\d{4}-\d{2}-\d{2}\.json\.gz\.gpg")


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


def gpg(*args, data=None, interactive=False):
    env = dict(os.environ)
    if sys.stdin and sys.stdin.isatty():
        env["GPG_TTY"] = os.ttyname(sys.stdin.fileno())
    cmd = ["gpg", "--homedir", str(GPG_HOME), "--no-tty" if not interactive else "--yes", *map(str, args)]
    return subprocess.run(cmd, input=data, stdin=None if data is not None or interactive else subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=None if interactive else subprocess.PIPE, env=env)


def checked(r, what):
    if r.returncode:
        raise BackupError(f"{what}: {(r.stderr or b'').decode(errors='replace').strip()[-300:] or 'GnuPG falló'}")
    return r.stdout


def key_id():
    if GPG_HOME.is_dir():
        for line in gpg("--batch", "--with-colons", "--list-keys").stdout.decode().splitlines():
            if line.startswith("fpr:"):
                return line.split(":")[9]
    raise BackupError("falta la clave de cifrado. Ejecute: python3 ~/tars/local/respaldo.py --crear-clave")


def forget_passphrase():
    subprocess.run(["gpgconf", "--homedir", str(GPG_HOME), "--kill", "gpg-agent"], check=False)


def generate_key(*extra, interactive=True):
    GPG_HOME.mkdir(parents=True, exist_ok=True, mode=0o700)
    (GPG_HOME / "gpg-agent.conf").write_text("default-cache-ttl 0\nmax-cache-ttl 0\n")  # no recordar la contraseña
    checked(gpg(*extra, "--quick-gen-key", "Respaldos de Jarvis", "rsa4096", "encr", "never", interactive=interactive),
            "no se pudo crear la clave")
    forget_passphrase()


def has_passphrase():
    probe = checked(gpg("--batch", "--trust-model", "always", "-r", key_id(), "--encrypt", data=b"x"), "no se pudo cifrar")
    return gpg("--batch", "--pinentry-mode", "error", "--decrypt", data=probe).returncode != 0


def create_key():
    try:
        key_id()
    except BackupError:
        pass
    else:
        raise BackupError(f"ya existe una clave en {GPG_HOME}; no se reemplaza porque las copias viejas dependen de ella")
    print("Elija una contraseña larga (4 o 5 palabras). Sin ella las copias NO se pueden abrir.")
    generate_key()
    if not has_passphrase():
        shutil.rmtree(GPG_HOME)
        raise BackupError("la clave quedó sin contraseña, así que se descartó. Repita y escriba una")
    print("Escríbala otra vez para guardar una copia de la clave:")
    KEY_EXPORT.unlink(missing_ok=True)
    out = checked(gpg("--armor", "--export-secret-keys", key_id(), interactive=True), "no se pudo exportar la clave")
    fd = os.open(KEY_EXPORT, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(out)
    forget_passphrase()
    print(f"✔ Clave RSA-4096 creada.\n✔ Copia de la clave: {KEY_EXPORT}\n  Pásela a un USB: si muere la laptop, sin ella no se abren las copias.")


def load(path):
    if not Path(path).is_file():
        raise BackupError(f"no existe {path}")
    r = gpg("--quiet", "--decrypt", path, interactive=bool(sys.stdin and sys.stdin.isatty()))
    plain = checked(r, f"no se pudo descifrar {path} (contraseña incorrecta o archivo dañado)")
    try:
        data = json.loads(gzip.decompress(plain))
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
    out = dest / (name or f"jearvis-{datetime.now():%Y-%m-%d}.json.gz.gpg")
    # Se cifra en memoria: los datos nunca tocan el disco en claro
    blob = checked(gpg("--batch", "--trust-model", "always", "--cipher-algo", "AES256", "--compress-algo", "none",
                       "-r", key_id(), "--encrypt", data=gzip.compress(json.dumps(data, ensure_ascii=False).encode())),
                   "no se pudo cifrar la copia")
    tmp = out.with_name(out.name + ".tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(blob)
        f.flush()
        os.fsync(f.fileno())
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
    ap.add_argument("--crear-clave", action="store_true")
    ap.add_argument("--listar", action="store_true")
    ap.add_argument("--restaurar", metavar="COPIA")
    ap.add_argument("--extraer", nargs=2, metavar=("COPIA", "CARPETA"))
    ap.add_argument("--esperar", type=int, default=0, help="segundos reintentando si no hay red")
    a = ap.parse_args()
    if a.crear_clave:
        create_key()
    elif a.listar:
        for p in sorted(DEST.glob("*.json.gz.gpg")):
            print(f"{p}  {p.stat().st_size / 1024:.1f} KB")
    elif a.extraer:
        print("⚠️ Los archivos extraídos quedan SIN cifrar: bórrelos al terminar.")
        print(f"✔ {extract(*a.extraer)} archivos en {a.extraer[1]}")
    elif a.restaurar:
        data = load(a.restaurar)
        print(f"Copia del {data.get('createdAt')}: {', '.join(data['files'])}")
        if input("Reemplazará los datos actuales del VPS. Escriba SI para seguir: ").strip() != "SI":
            sys.exit("Cancelado: no se cambió nada.")
        url, token = config()
        prev = save(call(url, token), name=f"antes-de-restaurar-{datetime.now():%Y-%m-%d-%H%M%S}.json.gz.gpg")
        print(f"✔ Estado actual guardado en {prev}")
        print("✔ Restaurado:", ", ".join(call(url, token, {"files": data["files"]})["restored"]))
    else:
        key_id()  # sin clave no se descarga nada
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
