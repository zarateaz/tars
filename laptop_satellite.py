#!/usr/bin/env python3
"""
J.E.A.R.V.I.S. // GROUND SATELLITE (agente de la laptop)

El núcleo corre en el VPS (Docker) y no puede tocar tu laptop directamente.
Este agente corre EN la laptop, consulta al VPS cada ~1.5 s por HTTPS
(conexión saliente: no abre puertos en casa) y ejecuta SOLO acciones de una
lista blanca. Ya no existe la acción "bash" (era ejecución remota de código).

Configuración (.env de la laptop o variables de entorno):
  JEARVIS_SERVER_URL=https://jarvis.tudominio.com
  STARK_AUTH_TOKEN=<el mismo token del VPS>
  JEARVIS_TV_IP=192.168.1.54:5555         (opcional)
  JEARVIS_TV_BROADCAST=192.168.1.255      (opcional, para Wake-on-LAN)
"""

import base64
import hmac
import json
import queue
import struct
import os
import threading
import re
import urllib.parse
import shlex
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
ENV_FILE = PROJECT_DIR / ".env"


def load_env() -> dict:
    env_vars = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env_vars[k.strip()] = v.strip().strip('"').strip("'")
    return env_vars


ENV = load_env()


def cfg(key: str, default: str = "") -> str:
    return os.environ.get(key) or ENV.get(key) or default


SERVER_URL = cfg("JEARVIS_SERVER_URL", "http://127.0.0.1:3000").rstrip("/")
AUTH_TOKEN = cfg("STARK_AUTH_TOKEN")
TV_IP = cfg("JEARVIS_TV_IP", "192.168.1.54:5555")
TV_BROADCAST = cfg("JEARVIS_TV_BROADCAST", "192.168.1.255")
TV_MAC_DEFAULT = cfg("JEARVIS_TV_MAC", "44:0f:b4:12:fa:ee")
POLL_SECONDS = float(cfg("JEARVIS_POLL_SECONDS", "1.5"))

# Lista blanca de aplicaciones que el VPS puede abrir/cerrar (alias → binarios candidatos)
APP_WHITELIST = {
    "chrome": ["google-chrome-stable", "google-chrome", "chromium"],
    "google chrome": ["google-chrome-stable", "google-chrome", "chromium"],
    "navegador": ["google-chrome-stable", "firedragon", "firefox", "chromium"],
    "browser": ["google-chrome-stable", "firedragon", "firefox"],
    "firedragon": ["firedragon"],
    "firefox": ["firefox"],
    "terminal": ["alacritty", "kitty", "konsole"],
    "consola": ["alacritty", "kitty", "konsole"],
    "archivos": ["thunar", "dolphin", "nemo", "nautilus"],
    "explorador": ["thunar", "dolphin", "nemo"],
    "editor": ["code", "cursor", "kate"],
    "codigo": ["code", "cursor", "kate"],
    "spotify": ["spotify"],
    "musica": ["spotify", "vlc", "mpv"],
    "vlc": ["vlc"],
    "calculadora": ["kcalc", "galculator", "gnome-calculator"],
    "obs": ["obs"],
    "discord": ["discord"],
}
MEDIA_ACTIONS = {"play", "pause", "play-pause", "next", "previous", "stop"}
ADB_SHELL_ALLOWED = {"input", "am", "monkey", "dumpsys", "cmd", "media", "settings", "pm"}

KNOWN_FOLDERS = {
    "descargas": "Descargas", "downloads": "Descargas", "documentos": "Documentos",
    "documents": "Documentos", "imagenes": "Imágenes", "imágenes": "Imágenes", "fotos": "Imágenes",
    "escritorio": "Escritorio", "desktop": "Escritorio", "videos": "Vídeos", "vídeos": "Vídeos",
    "musica": "Música", "música": "Música",
}


def log(msg: str) -> None:
    print(msg, flush=True)


def make_request(path: str, data=None) -> dict:
    headers = {"User-Agent": "Jarvis-Ground-Satellite/2.0", "Content-Type": "application/json"}
    if AUTH_TOKEN:
        headers["x-stark-token"] = AUTH_TOKEN
    body = json.dumps(data).encode("utf-8") if data is not None else None
    req = urllib.request.Request(f"{SERVER_URL}{path}", data=body, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 401:
            log("❌ 401: STARK_AUTH_TOKEN incorrecto para este servidor.")
        return {"success": False, "error": f"HTTP {e.code}"}
    except Exception as e:  # red caída, etc.
        return {"success": False, "error": str(e)}


def first_bin(candidates):
    for c in candidates:
        p = shutil.which(c)
        if p:
            return p
    return None


def detach(argv):
    subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def get_local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("1.1.1.1", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "desconocida"


def get_system_telemetry() -> dict:
    ram_free = ram_total = 0
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                ram_total = int(line.split()[1]) // 1024
            elif line.startswith("MemAvailable:"):
                ram_free = int(line.split()[1]) // 1024
    except Exception:
        pass

    battery = None
    for b in Path("/sys/class/power_supply").glob("BAT*/capacity"):
        try:
            battery = int(b.read_text().strip())
        except Exception:
            pass

    load1 = os.getloadavg()[0] if hasattr(os, "getloadavg") else 0
    cpu_pct = min(100, round(load1 / max(1, os.cpu_count() or 1) * 100))

    tv_state = _tv_status["state"]
    tv_connected = tv_state in ("on", "standby")

    return {
        "nodeName": "ZARATE-LAPTOP-GROUND",
        "hostname": socket.gethostname(),
        "ip": get_local_ip(),
        "os": "Linux",
        "desktop": os.environ.get("XDG_CURRENT_DESKTOP", "desconocido"),
        "cpuPct": cpu_pct,
        "ramFreeMb": ram_free,
        "ramTotalMb": ram_total,
        "batteryPct": battery,
        "tvConnected": tv_connected,
        "tvState": tv_state,
        "lanUrl": f"http://{get_local_ip()}:{LAN_PORT}",
    }


def tv_arp_ok(host: str) -> bool:
    """¿El kernel sabe la MAC de la TV? La TV en reposo no contesta ARP: sin una entrada fija
    (deploy/tv_arp_setup.sh) el paquete unicast se descarta en silencio."""
    try:
        r = subprocess.run(["ip", "neigh", "show", host], capture_output=True, text=True, timeout=2)
        return "lladdr" in r.stdout and "FAILED" not in r.stdout
    except (subprocess.TimeoutExpired, OSError):
        return True  # no se puede saber: no alarmar


def send_wol(mac: str) -> None:
    """Paquete mágico Wake-on-LAN. Probado con la TCL: por Wi-Fi solo despierta con el envío
    UNICAST a su IP (el broadcast solo no basta). Se mandan ambos, varias veces."""
    clean = (mac or "").replace(":", "").replace("-", "")
    if len(clean) != 12:
        return
    packet = b"\xff" * 6 + bytes.fromhex(clean) * 16
    tv_host = TV_IP.split(":")[0]
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    for _ in range(3):
        for host in (tv_host, TV_BROADCAST, "255.255.255.255"):
            for port in (9, 7, 40000):
                try:
                    s.sendto(packet, (host, port))
                except OSError:
                    pass
        time.sleep(0.25)
    s.close()

TV_UNAUTHORIZED_MSG = ("La TV pide permiso de depuración: acepta el aviso en la pantalla de la TV "
                       "marcando 'Permitir siempre'.")


def notify_phone(text: str, ok: bool) -> None:
    """Avisa el resultado al teléfono (aparece y se dice en voz en la app)."""
    try:
        make_request("/api/satellite", {"notice": {"text": text, "ok": ok}})
    except Exception:
        pass


def tv_device_state() -> str:
    try:
        r = subprocess.run(["adb", "devices"], capture_output=True, text=True, timeout=4)
        for line in r.stdout.splitlines():
            if line.startswith(TV_IP):
                return line.split()[-1]  # device | offline | unauthorized
    except Exception:
        pass
    return "missing"


def tv_reachable(timeout: float = 1.5) -> bool:
    """¿La TV escucha en el puerto ADB? (Si está en reposo profundo, su Wi-Fi no responde.)"""
    host, _, port = TV_IP.partition(":")
    try:
        with socket.create_connection((host, int(port or 5555)), timeout=timeout):
            return True
    except OSError:
        return False


_tv_reconnect_lock = threading.Lock()


def tv_reconnect(force: bool = False) -> bool:
    """Si la TV quedó 'offline' (ADB colgado tras dormir), desconecta y vuelve a conectar."""
    with _tv_reconnect_lock:
        return _tv_reconnect(force)


def _tv_reconnect(force: bool = False) -> bool:
    try:
        st = tv_device_state()
        if st == "device" and not force:
            return True
        if not tv_reachable():
            return False
        subprocess.run(["adb", "disconnect", TV_IP], capture_output=True, timeout=4, check=False)
        subprocess.run(["adb", "connect", TV_IP], capture_output=True, timeout=6, check=False)
        time.sleep(0.4)
        st = tv_device_state()
        if st == "unauthorized":
            log("🔒 La TV rechazó la llave ADB de la laptop (Android la caduca tras 7 días sin uso). "
                "Acepta 'Permitir depuración' en la pantalla de la TV marcando 'Permitir siempre'.")
        if st == "device":
            _tv_keep_authorized()
        return st == "device"
    except (subprocess.TimeoutExpired, OSError):
        return False


_tv_auth_fixed = False


def _tv_keep_authorized() -> None:
    """Desactiva la caducidad de 7 días de la autorización ADB (Android 11+): sin esto, si
    J.E.A.R.V.I.S. no usa la TV en una semana, la TV vuelve a pedir permiso y J.E.A.R.V.I.S. no puede prenderla."""
    global _tv_auth_fixed
    if _tv_auth_fixed:
        return
    r = _tv_run(["shell", "settings put global adb_allowed_connection_time 0"], 5)
    _tv_auth_fixed = r.returncode == 0


class _Failed:
    returncode = 1
    stdout = b""
    stderr = b""


def _tv_run(args, timeout, binary=False):
    try:
        return subprocess.run(["adb", "-s", TV_IP, *args], capture_output=True, text=not binary, timeout=timeout, check=False)
    except (subprocess.TimeoutExpired, OSError):
        f = _Failed()
        if not binary:
            f.stdout, f.stderr = "", "timeout"
        return f


def tv_adb(*shell_args, timeout=8):
    """Ejecuta `adb shell ...` en la TV, reconectando si está offline. Devuelve (ok, salida)."""
    if not shutil.which("adb"):
        return False, "adb no instalado"
    if not tv_reconnect():
        if tv_device_state() == "unauthorized":
            return False, TV_UNAUTHORIZED_MSG
        return False, "La TV no responde por red (apagada o en reposo)"
    try:
        r = _tv_run(["shell", *shell_args], timeout)
        out = (r.stdout or "") + (r.stderr or "")
        if r.returncode != 0 or "offline" in out or "not found" in out:
            tv_reconnect(force=True)
            r = _tv_run(["shell", *shell_args], timeout)
            out = (r.stdout or "") + (r.stderr or "")
        return r.returncode == 0, out
    except subprocess.TimeoutExpired:
        return False, "timeout"


def tv_is_awake():
    ok, out = tv_adb("dumpsys power | grep -m1 mWakefulness=")
    if not ok:
        return None
    if "Awake" in out:
        return True
    if "Asleep" in out or "Dozing" in out:
        return False
    return None


_tv_size = {"wh": None}


def tv_screen_size():
    """Tamaño lógico de la pantalla de la TV (la TCL usa 1280x720 sobre un panel 1920x1080)."""
    if _tv_size["wh"]:
        return _tv_size["wh"]
    ok, out = tv_adb("wm size")
    m = re.findall(r"(\d+)x(\d+)", out or "") if ok else []
    if m:
        _tv_size["wh"] = (int(m[-1][0]), int(m[-1][1]))  # la última línea es el "Override" si existe
        return _tv_size["wh"]
    return (1280, 720)


def tv_get_volume():
    ok, out = tv_adb("cmd media_session volume --stream 3 --get")
    m = re.search(r"volume is (\d+)", out or "", re.I)
    return int(m.group(1)) if (ok and m) else None


def tv_set_volume_exact(target: int) -> bool:
    """La TCL ignora `volume --set` y a veces se come la primera pulsación (muestra la barra):
    se pulsa, se lee y se corrige hasta quedar EXACTO (máx. 5 rondas)."""
    first = cur = tv_get_volume()
    if cur is None:
        log("❌ No pude leer el volumen de la TV")
        return False
    for _ in range(5):
        diff = target - cur
        if diff == 0:
            break
        tv_keys(24 if diff > 0 else 25, abs(diff))
        time.sleep(0.35)
        nxt = tv_get_volume()
        if nxt is None:
            return False
        cur = nxt
    log(f"📺 Volumen TV {first} → {cur} (pedido {target})")
    return cur == target


def tv_keys(code: int, count: int):
    count = max(1, min(50, int(count)))
    tv_adb(" && ".join([f"input keyevent {code}"] * count), timeout=20)


def tv_power(state: str, mac: str):
    ok = _tv_power(state, mac)
    if state == "on":
        if ok:
            notify_phone("TV encendida.", True)
        elif tv_device_state() == "unauthorized":
            notify_phone(TV_UNAUTHORIZED_MSG, False)
        elif not tv_arp_ok(TV_IP.split(":")[0]):
            notify_phone("No pude prender la TV: falta fijar su dirección en la laptop "
                         "(sudo bash deploy/tv_arp_setup.sh).", False)
        else:
            notify_phone("No pude prender la TV: no respondió al Wake-on-LAN. "
                         "Puede que su Wi-Fi esté apagado en reposo profundo.", False)
    elif not ok:
        notify_phone("No pude confirmar que la TV se apagó.", False)
    return ok


def _tv_power(state: str, mac: str):
    if state == "on":
        ok, out = tv_adb("input keyevent 224")  # WAKEUP: solo enciende
        if ok:
            return True
        if out == TV_UNAUTHORIZED_MSG:
            log("🔒 TV encendida pero sin permiso ADB: no se puede controlar.")
            return False
        log("📺 TV en reposo: enviando Wake-on-LAN (tarda ~20 s en despertar)...")
        if not tv_arp_ok(TV_IP.split(":")[0]):
            log("⚠️ Sin entrada ARP para la TV: el Wake-on-LAN unicast no saldrá de la laptop. "
                "Arreglo (una vez): sudo bash deploy/tv_arp_setup.sh")
        t0 = time.time()
        next_wol = 0.0
        while time.time() - t0 < 45:
            if time.time() >= next_wol:
                send_wol(mac or TV_MAC_DEFAULT)
                next_wol = time.time() + 5
            if tv_reachable(1.0):
                time.sleep(2.5)  # Android termina de levantar ADB
                for _ in range(4):
                    if tv_reconnect(force=True):
                        ok, _ = tv_adb("input keyevent 224")
                        if ok:
                            log(f"📺 TV encendida por Wake-on-LAN en {time.time() - t0:.0f}s")
                            return True
                    time.sleep(1.5)
            time.sleep(1)
        log("❌ La TV no respondió (ni ADB ni Wake-on-LAN)")
        return False
    if not tv_reachable():
        log("📺 La TV ya estaba apagada (en reposo, fuera de la red)")
        return True
    awake = tv_is_awake()
    if awake is True:
        tv_adb("input keyevent 26")  # POWER: solo si está encendida, así nunca la enciende por error
        log("📺 TV apagada")
    elif awake is False:
        log("📺 La TV ya estaba apagada")
    return awake is not None


# ---------- Vista en vivo (pantalla / webcam / TV) ----------
LIVE_MIN_INTERVAL = {"screen": 0.25, "webcam": 0.5, "tv": 1.2}
_wanted_sources = set()
_wanted_lock = threading.Lock()
_monitor_cache = {"t": 0.0, "mon": (0, 0, 1920, 1080)}


def capture_frame(source: str):
    try:
        if source == "screen":
            r = subprocess.run(["grim", "-s", "0.5", "-t", "jpeg", "-q", "55", "-"], capture_output=True, timeout=4)
            return r.stdout if r.returncode == 0 and r.stdout else None
        if source == "webcam":
            # Saltar los primeros fotogramas: la autoexposición tarda en ajustarse (el 1º sale negro)
            r = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "v4l2", "-video_size", "640x480", "-i", "/dev/video0",
                                "-vf", "select=gte(n\\,8)", "-frames:v", "1", "-f", "image2pipe", "-vcodec", "mjpeg", "-"],
                               capture_output=True, timeout=8)
            if r.returncode != 0 or not r.stdout:
                _live_status["webcam"] = "error"
                return None
            _live_status["webcam"] = "dark" if is_dark_jpeg(r.stdout) else "ok"
            return r.stdout
        if source == "tv":
            if not tv_reachable(1.2):
                _live_status["tv"] = "tv_off"
                return None
            _live_status["tv"] = "ok"
            tv_reconnect()
            local_png = "/tmp/tars_tv_cap.png"
            if _tv_run(["shell", "screencap", "-p", "/sdcard/tars_cap.png"], 15).returncode != 0:
                return None
            if _tv_run(["pull", "/sdcard/tars_cap.png", local_png], 10).returncode != 0:
                return None
            r = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", local_png,
                                "-vf", "scale=640:-1", "-q:v", "6", "-f", "image2pipe", "-vcodec", "mjpeg", "-"],
                               capture_output=True, timeout=6)
            return r.stdout if r.returncode == 0 and r.stdout else None
    except Exception as e:
        log(f"⚠️ Captura {source} falló: {e}")
    return None


_local_wanted = {}   # fuente -> último pedido directo por la red de casa
_local_frames = {}   # fuente -> (timestamp_ms, jpeg)


_live_status = {}  # fuente -> ok | tv_off | dark | error


def is_dark_jpeg(data: bytes) -> bool:
    """¿Imagen casi negra? (cámara tapada o a oscuras). Requiere Pillow; si no está, asume que no."""
    try:
        from io import BytesIO
        from PIL import Image, ImageStat
        im = Image.open(BytesIO(data)).convert("L").resize((64, 48))
        return ImageStat.Stat(im).mean[0] < 12
    except Exception:
        return False


def _capture_loop(src: str, remote_ref: dict):
    """Un hilo por fuente: si la TV tarda, la pantalla y la webcam no se congelan."""
    last_status_sent = None
    while True:
        now = time.time()
        with _wanted_lock:
            want_local = now - _local_wanted.get(src, 0) < 6
            want_remote = src in _wanted_sources
        if not (want_local or want_remote):
            _capture_threads.pop(src, None)
            return
        t0 = time.time()
        data = capture_frame(src)
        status = _live_status.get(src, "ok" if data else "error")
        if data:
            _local_frames[src] = (int(time.time() * 1000), data)
        if want_remote:
            if data:
                b64 = base64.b64encode(data).decode("ascii")
                make_request("/api/satellite", {"frame": {"source": src, "image": "data:image/jpeg;base64," + b64, "status": status}})
            elif status != last_status_sent:
                make_request("/api/satellite", {"frame": {"source": src, "status": status}})
            last_status_sent = status
        wait = LIVE_MIN_INTERVAL.get(src, 1.0) - (time.time() - t0)
        time.sleep(max(0.05, wait if data else 2.0))


_capture_threads = {}


def vision_worker():
    """Arranca un hilo de captura por cada fuente que el teléfono esté mirando."""
    while True:
        now = time.time()
        with _wanted_lock:
            sources = set(_wanted_sources) | {k for k, t in _local_wanted.items() if now - t < 6}
        for src in sources:
            th = _capture_threads.get(src)
            if th is None or not th.is_alive():
                th = threading.Thread(target=_capture_loop, args=(src, {}), daemon=True)
                _capture_threads[src] = th
                th.start()
        time.sleep(0.3)


class VirtualInput:
    """Mouse + teclado virtuales vía /dev/uinput (clics, rueda y teclas REALES; sin dependencias).
    Hyprland 0.57 no tiene un dispatcher que haga clic de verdad."""
    EV_SYN, EV_KEY, EV_REL = 0, 1, 2
    REL_WHEEL = 8
    BTN = {"left": 0x110, "right": 0x111, "middle": 0x112}
    KEYS = {"Return": 28, "Enter": 28, "KP_Enter": 96, "BackSpace": 14, "space": 57, "Escape": 1, "Tab": 15,
            "Up": 103, "Down": 108, "Left": 105, "Right": 106, "Delete": 111, "Home": 102, "End": 107,
            "Page_Up": 104, "Page_Down": 109, "ctrl": 29, "shift": 42, "alt": 56, "super": 125, "v": 47,
            "F5": 63, "F11": 87, "XF86AudioPlay": 164, "XF86AudioNext": 163, "XF86AudioPrev": 165}

    def __init__(self):
        self.fd = None

    def _ensure(self) -> bool:
        if self.fd is not None:
            return True
        try:
            import fcntl
            fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
            fcntl.ioctl(fd, 0x40045564, self.EV_KEY)  # UI_SET_EVBIT
            fcntl.ioctl(fd, 0x40045564, self.EV_REL)
            fcntl.ioctl(fd, 0x40045566, self.REL_WHEEL)  # UI_SET_RELBIT
            for code in list(self.BTN.values()) + list(self.KEYS.values()):
                fcntl.ioctl(fd, 0x40045565, code)  # UI_SET_KEYBIT
            setup = struct.pack("HHHH80sI", 0x06, 0x7A25, 0x0001, 1, b"J.E.A.R.V.I.S. virtual input", 0)
            fcntl.ioctl(fd, 0x405C5503, setup)  # UI_DEV_SETUP
            fcntl.ioctl(fd, 0x5501)  # UI_DEV_CREATE
            self.fd = fd
            time.sleep(0.8)  # que Hyprland registre el dispositivo nuevo
            log("🖱️ Mouse/teclado virtual J.E.A.R.V.I.S. listo")
            return True
        except Exception as e:
            log(f"⚠️ /dev/uinput no disponible ({e}); clics y teclas desactivados")
            return False

    def _emit(self, etype, code, value):
        os.write(self.fd, struct.pack("llHHi", 0, 0, etype, code, value))

    def _sync(self):
        self._emit(self.EV_SYN, 0, 0)

    def click(self, button="left"):
        if not self._ensure():
            return False
        code = self.BTN.get(button, self.BTN["left"])
        self._emit(self.EV_KEY, code, 1); self._sync()
        time.sleep(0.03)
        self._emit(self.EV_KEY, code, 0); self._sync()
        return True

    def wheel(self, steps: int):
        if not self._ensure():
            return False
        self._emit(self.EV_REL, self.REL_WHEEL, max(-10, min(10, steps))); self._sync()
        return True

    def keys(self, *names):
        """Pulsa una combinación (ej. keys('ctrl','v')) y la suelta en orden inverso."""
        if not self._ensure():
            return False
        codes = [self.KEYS[n] for n in names if n in self.KEYS]
        if not codes:
            return False
        for c in codes:
            self._emit(self.EV_KEY, c, 1); self._sync()
        time.sleep(0.03)
        for c in reversed(codes):
            self._emit(self.EV_KEY, c, 0); self._sync()
        return True


VINPUT = VirtualInput()


def hypr(*args):
    return subprocess.run(["hyprctl", *args], capture_output=True, text=True, timeout=3, check=False)


def monitor_box():
    """(x, y, ancho, alto) del monitor enfocado (cache 30 s)."""
    if time.time() - _monitor_cache["t"] > 30:
        try:
            mons = json.loads(hypr("monitors", "-j").stdout or "[]")
            m = next((m for m in mons if m.get("focused")), mons[0] if mons else None)
            if m:
                sc = float(m.get("scale") or 1)
                _monitor_cache["mon"] = (int(m["x"]), int(m["y"]), int(m["width"] / sc), int(m["height"] / sc))
        except Exception:
            pass
        _monitor_cache["t"] = time.time()
    return _monitor_cache["mon"]


def pc_click(button: str = "left"):
    VINPUT.click("right" if button == "right" else "left")


def move_cursor_abs(x: int, y: int):
    # Hyprland 0.57+: dispatch en Lua. (La sintaxis vieja "movecursor X Y" ya no funciona.)
    r = hypr("dispatch", f"hl.dsp.cursor.move({{x={int(x)},y={int(y)}}})")
    if "error" in (r.stdout or "").lower():
        hypr("dispatch", "movecursor", f"{int(x)} {int(y)}")  # Hyprland < 0.57


TV_KEYS = {"up": 19, "down": 20, "left": 21, "right": 22, "center": 23, "enter": 23, "ok": 23, "select": 23,
           "back": 4, "home": 3, "menu": 82, "play": 85, "pause": 85, "playpause": 85, "mute": 164,
           "volup": 24, "voldown": 25, "rewind": 89, "forward": 90, "next": 87, "previous": 88,
           "settings": 176, "search": 84, "del": 67, "backspace": 67, "apps": 284, "guide": 172,
           "chup": 166, "chdown": 167, "input": 178}


def tv_keycode(key):
    return TV_KEYS.get(str(key or "").strip().lower())


def tv_send_keys(codes) -> bool:
    """Varias teclas en UNA llamada (`input keyevent a b c`): cada `adb shell input` cuesta ~0,4 s,
    así un deslizamiento rápido no se queda atrás ni se desordena."""
    codes = [int(c) for c in codes if c is not None][:20]
    if not codes:
        return False
    ok, out = tv_adb("input keyevent " + " ".join(map(str, codes)))
    if not ok:
        log(f"❌ TV no recibió teclas {codes}: {out.strip()[:120]}")
    return ok


def execute_input(p: dict) -> bool:
    act = str(p.get("action", ""))
    target = p.get("target", "pc")
    if target == "tv":
        if act in ("dpad", "key"):
            code = tv_keycode(p.get("key"))
            if code is None:
                log(f"⛔ Tecla de TV no soportada: {p.get('key')!r}")
                return False
            return tv_send_keys([code])
        if act == "keys":
            raw = p.get("keys") or []
            codes = [tv_keycode(k) for k in (raw if isinstance(raw, list) else [])][:15]
            if not codes or None in codes:
                log(f"⛔ Teclas de TV no soportadas: {raw!r}")
                return False
            return tv_send_keys(codes)
        if act == "longpress":
            code = tv_keycode(p.get("key", "ok"))
            if code is None:
                return False
            ok, _ = tv_adb(f"input keyevent --longpress {code}")
            return ok
        if act == "power":
            return tv_power("off" if p.get("state") == "off" else "on", TV_MAC_DEFAULT)
        if act == "type":
            safe = re.sub(r"[^a-zA-Z0-9_\-\s.,@]", "", str(p.get("text", ""))).replace(" ", "%s")
            if not safe:
                return False
            ok, _ = tv_adb("input text " + shlex.quote(safe))
            return ok
        if act in ("tap", "click"):
            x = max(0.0, min(1.0, float(p.get("xNorm", p.get("x", 0.5)) or 0.5)))
            y = max(0.0, min(1.0, float(p.get("yNorm", p.get("y", 0.5)) or 0.5)))
            w, h = tv_screen_size()
            ok, _ = tv_adb(f"input tap {int(x * (w - 1))} {int(y * (h - 1))}")
            return ok
        return False

    mx, my, mw, mh = monitor_box()
    if act == "move":
        dx, dy = int(p.get("dx", 0)), int(p.get("dy", 0))
        if dx or dy:
            try:
                cx, cy = [int(float(v)) for v in hypr("cursorpos").stdout.strip().split(",")]
            except Exception:
                cx, cy = mx + mw // 2, my + mh // 2
            nx = max(mx, min(mx + mw - 1, cx + dx))
            ny = max(my, min(my + mh - 1, cy + dy))
            move_cursor_abs(nx, ny)
    elif act == "click":
        pc_click("left")
    elif act == "rclick":
        pc_click("right")
    elif act == "scroll":
        dy = int(p.get("dy", 0))
        VINPUT.wheel(-1 if dy > 0 else 1)  # dy>0 = bajar
    elif act == "tap":
        x = max(0.0, min(1.0, float(p.get("xNorm", 0.5))))
        y = max(0.0, min(1.0, float(p.get("yNorm", 0.5))))
        move_cursor_abs(mx + int(x * (mw - 1)), my + int(y * (mh - 1)))
        time.sleep(0.03)
        pc_click(str(p.get("button", "left")))
    elif act == "type":
        text = str(p.get("text", ""))[:500]
        if text and shutil.which("wl-copy"):
            subprocess.run(["wl-copy", "--", text], timeout=3, check=False)
            time.sleep(0.05)
            VINPUT.keys("ctrl", "v")
    elif act == "key":
        key = str(p.get("key", ""))
        if key not in VirtualInput.KEYS:
            log(f"⛔ Tecla no soportada: {key!r}")
            return False
        VINPUT.keys(key)
    else:
        return False
    return True


def execute_local_command(cmd: dict) -> bool:
    action = str(cmd.get("action", ""))
    payload = cmd.get("payload") or {}
    if action != "input" or payload.get("action") not in ("move",):
        # Lo que se escribe desde el teléfono puede ser una contraseña: nunca al registro
        shown = {**payload, "text": "•••"} if payload.get("text") else payload
        log(f"⚡ [EJECUTANDO] {action} {shown}")

    if action in ("open_app", "close_app"):
        name = str(payload.get("app", "")).strip().lower()
        candidates = APP_WHITELIST.get(name)
        if not candidates:
            log(f"⛔ App fuera de la lista blanca: {name!r}")
            return False
        if action == "open_app":
            binary = first_bin(candidates)
            if not binary:
                return False
            detach([binary])
        else:
            for c in candidates:
                subprocess.run(["pkill", "-x", c], check=False)
        return True

    if action == "open_url":
        url = str(payload.get("url", ""))
        if not url.startswith(("http://", "https://")):
            log(f"⛔ URL rechazada: {url!r}")
            return False
        detach(["xdg-open", url])
        return True

    if action == "open_folder":
        key = str(payload.get("folder", "")).strip().lower()
        sub = KNOWN_FOLDERS.get(key)
        target = Path.home() / sub if sub else None
        if not target or not target.is_dir():
            log(f"⛔ Carpeta no permitida: {key!r}")
            return False
        detach(["xdg-open", str(target)])
        return True

    if action == "lock_screen":
        if shutil.which("hyprlock"):
            detach(["hyprlock"])
        elif shutil.which("loginctl"):
            subprocess.run(["loginctl", "lock-session"], check=False)
        return True

    if action in ("volume", "volume_delta", "mute"):
        if not shutil.which("pactl"):
            return False
        if action == "volume":
            level = max(0, min(150, int(payload.get("level", 50))))
            arg = f"{level}%"
        elif action == "volume_delta":
            d = max(-100, min(100, int(payload.get("delta", 0))))
            arg = f"{'+' if d >= 0 else '-'}{abs(d)}%"
        else:
            subprocess.run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"], check=False)
            return True
        subprocess.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", arg], check=False)
        return True

    if action == "media":
        a = str(payload.get("action", ""))
        if a not in MEDIA_ACTIONS or not shutil.which("playerctl"):
            return False
        return subprocess.run(["playerctl", a], check=False).returncode == 0

    if action == "screenshot":
        binary = first_bin(["grimblast", "spectacle", "flameshot"])
        if not binary:
            return False
        if binary.endswith("grimblast"):
            detach([binary, "save", "screen"])
        elif binary.endswith("spectacle"):
            detach([binary, "-b", "-f"])
        else:
            detach([binary, "full"])
        return True

    if action == "speak_local":
        audio_url = str(payload.get("audioUrl", ""))
        if audio_url.startswith("/"):
            audio_url = SERVER_URL + audio_url
        if audio_url.startswith(SERVER_URL) and shutil.which("mpv"):
            headers = f"x-stark-token: {AUTH_TOKEN}" if AUTH_TOKEN else ""
            detach(["mpv", "--no-video", "--really-quiet", f"--http-header-fields={headers}", audio_url])
            return True
        return False

    if action == "input":
        return execute_input(payload)

    if action == "tv_power":
        return tv_power(str(payload.get("state", "on")), str(payload.get("mac", "")))

    if action == "tv_set_volume":
        return tv_set_volume_exact(max(0, min(100, int(payload.get("level", 30)))))

    if action == "tv_volume_step":
        delta = max(-50, min(50, int(payload.get("delta", 5))))
        if delta:
            tv_keys(24 if delta > 0 else 25, abs(delta))
        return True

    if action == "tv_youtube":
        q = urllib.parse.quote(str(payload.get("query", ""))[:200])
        if not q:
            return False
        tv_adb("am start -a android.intent.action.VIEW -d " + shlex.quote(f"vnd.youtube://search?q={q}"))
        if payload.get("autoplay", True):
            time.sleep(float(payload.get("delaySec", 3.0)))  # esperar a que cargue YouTube
            tv_adb("input keyevent 23")  # OK = reproducir el primer resultado
        return True

    if action == "tv_wol":
        send_wol(str(payload.get("mac", "")))
        return True

    if action == "tv_adb":
        if not shutil.which("adb"):
            return False
        try:
            parts = shlex.split(str(payload.get("command", "")))
        except ValueError:
            return False
        # Solo "adb shell <herramienta> ..." con herramientas de la lista. Sin shell local.
        if len(parts) < 2 or parts[0] != "shell":
            log(f"⛔ Comando ADB rechazado: {parts!r}")
            return False
        inner = shlex.split(parts[1]) if len(parts) == 2 else parts[1:]
        if not inner or inner[0] not in ADB_SHELL_ALLOWED:
            log(f"⛔ Herramienta ADB no permitida: {inner[:1]!r}")
            return False
        subprocess.run(["adb", "connect", TV_IP], capture_output=True, timeout=3, check=False)
        subprocess.run(["adb", "-s", TV_IP, "shell", *inner], capture_output=True, timeout=6, check=False)
        return True

    log(f"⚠️ Acción no reconocida o no permitida: {action}")
    return False


# ---------- Servidor en la red de casa (trackpad y vista en vivo SIN pasar por internet) ----------
LAN_PORT = int(cfg("JEARVIS_LAN_PORT", "8765"))


class LanHandler(BaseHTTPRequestHandler):
    server_version = "JARVIS-Satellite"

    def log_message(self, *args):  # silencioso
        pass

    def _cors(self):
        # La APK carga el HUD desde file:// (origen "null"); el token protege igual
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Stark-Token")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self._cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self):
        tok = self.headers.get("X-Stark-Token", "")
        return bool(AUTH_TOKEN) and hmac.compare_digest(tok.encode(), AUTH_TOKEN.encode())

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        if url.path == "/health":
            return self._json(200, {"ok": True, "name": "tars-satellite", "host": socket.gethostname()})
        if not self._authorized():
            return self._json(401, {"success": False, "error": "No autorizado"})
        if url.path == "/tv-status":
            return self._json(200, {"success": True, "state": _tv_status["state"],
                                    "age": round(time.time() - _tv_status["t"], 1)})
        if url.path == "/frame":
            q = urllib.parse.parse_qs(url.query)
            src = (q.get("source") or ["screen"])[0]
            if src not in LIVE_MIN_INTERVAL:
                return self._json(400, {"success": False, "error": "fuente inválida"})
            since = int((q.get("since") or ["0"])[0] or 0)
            with _wanted_lock:
                _local_wanted[src] = time.time()
            f = _local_frames.get(src)
            st = _live_status.get(src, "ok")
            if st == "tv_off":
                return self._json(200, {"success": False, "status": "tv_off", "error": "La TV está apagada"})
            if not f or time.time() * 1000 - f[0] > 15000:
                return self._json(200, {"success": False, "waiting": True, "status": st, "error": "Capturando..."})
            if since and f[0] <= since:
                return self._json(200, {"success": True, "unchanged": True, "timestamp": f[0], "status": st})
            return self._json(200, {"success": True, "timestamp": f[0], "status": st,
                                    "imageBase64": "data:image/jpeg;base64," + base64.b64encode(f[1]).decode("ascii")})
        return self._json(404, {"success": False})

    def do_POST(self):
        if not self._authorized():
            return self._json(401, {"success": False, "error": "No autorizado"})
        try:
            n = min(int(self.headers.get("Content-Length", "0")), 100_000)
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return self._json(400, {"success": False, "error": "JSON inválido"})
        path = urllib.parse.urlparse(self.path).path
        if path in ("/input", "/tap"):
            payload = dict(body)
            if path == "/tap":
                payload["action"] = "tap"
            payload["target"] = "tv" if payload.get("target") == "tv" else "pc"
            if payload["target"] == "tv":
                cmd = {"action": "input", "payload": payload}
                if payload.get("action") == "power":  # tarda hasta ~50 s: no esperar
                    accepted = enqueue_tv(cmd)
                    return self._json(200, {"success": True, "queued": True, "duplicate": not accepted})
                done = threading.Event()
                cmd["_done"] = done
                enqueue_tv(cmd)
                if not done.wait(8):
                    return self._json(200, {"success": False, "error": "La TV tarda en responder"})
                return self._json(200, {"success": bool(cmd.get("_ok")), "state": _tv_status["state"]})
            try:
                ok = execute_input(payload)
            except Exception as e:
                return self._json(500, {"success": False, "error": str(e)})
            return self._json(200, {"success": ok})
        return self._json(404, {"success": False})


def start_lan_server():
    try:
        srv = ThreadingHTTPServer(("0.0.0.0", LAN_PORT), LanHandler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        log(f"🏠 Modo casa: trackpad y vista en vivo directos en http://{get_local_ip()}:{LAN_PORT}")
    except OSError as e:
        log(f"⚠️ No se pudo abrir el puerto local {LAN_PORT}: {e}")


# Las órdenes de TV pueden tardar (despertar ~20 s, capturas, esperas de YouTube):
# van a su propio hilo, en orden, sin bloquear el mouse ni el resto de órdenes.
_tv_queue: "queue.Queue[dict]" = queue.Queue()


_tv_power_busy = set()  # estados de tv_power en cola o en curso ("on" / "off")
_tv_power_lock = threading.Lock()


def _power_state(cmd: dict):
    p = cmd.get("payload") or {}
    if cmd.get("action") == "tv_power":
        return str(p.get("state", "on"))
    if cmd.get("action") == "input" and p.get("target") == "tv" and p.get("action") == "power":
        return "off" if p.get("state") == "off" else "on"
    return None


def _tv_key_code(cmd: dict):
    """Código de tecla si la orden es una tecla simple de TV (agrupable en lote)."""
    if cmd.get("action") != "input":
        return None
    p = cmd.get("payload") or {}
    if p.get("target") != "tv" or p.get("action") not in ("dpad", "key"):
        return None
    return tv_keycode(p.get("key"))


def enqueue_tv(cmd: dict) -> bool:
    """Encola una orden de TV. Un 'encender' tarda hasta ~50 s: si el usuario lo repite
    mientras tanto, no se apilan intentos (el 30/11 se encolaron 3 encender + 3 apagar)."""
    st = _power_state(cmd)
    if st:
        with _tv_power_lock:
            if st in _tv_power_busy:
                log(f"📺 tv_power {st} ya en curso: orden repetida ignorada")
                return False
            _tv_power_busy.add(st)
    _tv_queue.put(cmd)
    return True


def tv_worker():
    pending = None
    while True:
        cmd = pending or _tv_queue.get()
        pending = None
        batch = [cmd]
        code = _tv_key_code(cmd)
        ok = False
        if code is not None:
            # Junta las teclas que ya esperan en cola (en orden) y las manda de una vez
            codes = [code]
            while len(codes) < 15:
                try:
                    nxt = _tv_queue.get_nowait()
                except queue.Empty:
                    break
                c2 = _tv_key_code(nxt)
                if c2 is None:
                    pending = nxt  # no es tecla: va justo después, sin perder el orden
                    break
                batch.append(nxt)
                codes.append(c2)
            ok = tv_send_keys(codes)
        else:
            try:
                ok = bool(execute_local_command(cmd))
            except Exception as e:
                log(f"❌ Error ejecutando {cmd.get('action')}: {e}")
            finally:
                st = _power_state(cmd)
                if st:
                    with _tv_power_lock:
                        _tv_power_busy.discard(st)
        for c in batch:
            done = c.get("_done")
            if done is not None:
                c["_ok"] = ok
                done.set()


# ---------- Estado vivo de la TV (para el touchpad del teléfono) ----------
_tv_status = {"state": "unknown", "t": 0.0}
_telemetry_now = threading.Event()


def tv_probe_state() -> str:
    """on | standby | off | unauthorized | no_adb. Sin reconectar si pide permiso
    (cada reconexión volvería a abrir el diálogo en la TV)."""
    if not shutil.which("adb"):
        return "no_adb"
    if not tv_reachable(0.8):
        return "off"
    st = tv_device_state()
    if st == "unauthorized":
        return "unauthorized"
    if st != "device" and not tv_reconnect():
        return "unauthorized" if tv_device_state() == "unauthorized" else "off"
    r = _tv_run(["shell", "dumpsys power | grep -m1 mWakefulness="], 4)
    out = r.stdout or ""
    if "Awake" in out:
        return "on"
    if "Asleep" in out or "Dozing" in out:
        return "standby"
    return "on" if r.returncode == 0 else "off"


def tv_status_worker():
    """Cada 4 s: el teléfono siempre sabe si la TV está prendida, y la conexión ADB
    se mantiene viva (teclas sin demora de reconexión)."""
    while True:
        try:
            st = tv_probe_state()
        except Exception:
            st = "unknown"
        if st != _tv_status["state"]:
            log(f"📺 Estado TV: {_tv_status['state']} → {st}")
            _telemetry_now.set()  # el teléfono lo sabe al instante, no en 10 s
        _tv_status.update(state=st, t=time.time())
        time.sleep(4)


def is_tv_command(cmd: dict) -> bool:
    a = str(cmd.get("action", ""))
    return a.startswith("tv_") or (a == "input" and (cmd.get("payload") or {}).get("target") == "tv")


# El VPS solo sabe que la orden se envió; si aquí falla, se avisa al teléfono
FAILURE_TEXT = {
    "open_app": "No pude abrir {} en la laptop: no está instalada o no está permitida.",
    "close_app": "No pude cerrar {} en la laptop.",
    "open_folder": "No pude abrir la carpeta {} en la laptop.",
    "open_url": "No pude abrir ese enlace en la laptop.",
    "volume": "No pude cambiar el volumen de la laptop.",
    "volume_delta": "No pude cambiar el volumen de la laptop.",
    "media": "No hay ningún reproductor activo en la laptop.",
    "screenshot": "No pude hacer la captura en la laptop.",
}


# ---------- Tapa cerrada: seguir disponible si la laptop está enchufada ----------
# JEARVIS_LID_AWAKE=ac (por defecto) → solo con cargador; =off → comportamiento normal.
# Con batería siempre se suspende: no debe quedarse encendida dentro de una mochila.
LID_MODE = cfg("JEARVIS_LID_AWAKE", "ac").lower()


def on_ac_power(root: Path = Path("/sys/class/power_supply")) -> bool:
    for f in root.glob("*/online"):
        try:
            if f.read_text().strip() == "1":
                return True
        except OSError:
            pass
    return False


def lid_closed(root: Path = Path("/proc/acpi/button/lid")) -> bool:
    for f in root.glob("*/state"):
        try:
            return "closed" in f.read_text()
        except OSError:
            pass
    return False


def lid_worker():
    holder = None
    was_closed = lid_closed()
    while True:
        want = on_ac_power()
        if holder is not None and holder.poll() is not None:
            holder = None
        if want and holder is None:
            # `cat` termina solo al cerrarse la tubería: si el satélite muere, el bloqueo se suelta
            holder = subprocess.Popen(
                ["systemd-inhibit", "--what=handle-lid-switch", "--who=J.E.A.R.V.I.S.",
                 "--why=Disponible con la tapa cerrada (enchufada)", "--mode=block", "cat"],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            log("💻 Enchufada: seguirá disponible con la tapa cerrada")
        elif not want and holder is not None:
            holder.stdin.close()
            holder.wait(timeout=5)
            holder = None
            log("🔋 Con batería: al cerrar la tapa se suspenderá")
        closed = lid_closed()
        if closed and not was_closed and holder is not None:
            # No se suspende, pero tampoco queda la sesión abierta
            if shutil.which("hyprlock") and subprocess.run(["pgrep", "-x", "hyprlock"], capture_output=True).returncode != 0:
                detach(["hyprlock"])
        was_closed = closed
        time.sleep(3)


def main() -> None:
    is_local = SERVER_URL.startswith(("http://127.0.0.1", "http://localhost"))
    if not AUTH_TOKEN:
        log("❌ Falta STARK_AUTH_TOKEN. El satélite no arranca sin token.")
        sys.exit(1)
    if not is_local and not SERVER_URL.startswith("https://"):
        log("❌ JEARVIS_SERVER_URL debe ser https:// para un servidor remoto (el token viaja en cada petición).")
        sys.exit(1)

    log(f"🛰️ Satélite conectado a {SERVER_URL}. Esperando órdenes...")
    threading.Thread(target=vision_worker, daemon=True).start()
    threading.Thread(target=tv_worker, daemon=True).start()
    threading.Thread(target=tv_status_worker, daemon=True).start()
    if LID_MODE == "ac" and shutil.which("systemd-inhibit"):
        threading.Thread(target=lid_worker, daemon=True).start()
    start_lan_server()
    last_telemetry = 0.0
    interactive = False
    while True:
        try:
            now = time.time()
            if now - last_telemetry > 10 or _telemetry_now.is_set():
                _telemetry_now.clear()
                make_request("/api/satellite", {"telemetry": get_system_telemetry()})
                last_telemetry = now

            resp = make_request("/api/satellite")
            with _wanted_lock:
                _wanted_sources.clear()
                _wanted_sources.update(s for s in (resp.get("vision") or []) if s in LIVE_MIN_INTERVAL)
            interactive = bool(resp.get("interactive"))
            for cmd in resp.get("commands") or []:
                if is_tv_command(cmd):
                    enqueue_tv(cmd)
                    continue
                try:
                    ok = execute_local_command(cmd)
                except Exception as e:
                    ok = False
                    log(f"❌ Error ejecutando {cmd.get('action')}: {e}")
                if not ok and cmd.get("action") in FAILURE_TEXT:
                    p = cmd.get("payload") or {}
                    what = str(p.get("app") or p.get("folder") or "").strip()[:60]
                    notify_phone(FAILURE_TEXT[cmd["action"]].format(what), False)
        except KeyboardInterrupt:
            log("\n🛑 Satélite detenido.")
            break
        except Exception:
            time.sleep(3)
        # Trackpad / vista en vivo abiertos → consultar cada 0.15 s; en reposo, cada POLL_SECONDS
        time.sleep(0.15 if interactive else POLL_SECONDS)


if __name__ == "__main__":
    main()
