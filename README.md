# ⚡ J.E.A.R.V.I.S. — asistente con voz, HUD y control de escritorio

Next.js 15 + DeepSeek (agente con herramientas) + edge-tts. Puede correr en la
**laptop** (control directo del escritorio) o en un **VPS con Docker**, con un
pequeño agente en la laptop que ejecuta las acciones físicas.

## Arquitectura

```
 Navegador / APK Android ──HTTPS + token──►  NÚCLEO (Next.js)
                                             ├─ src/app/page.tsx         HUD
                                             ├─ src/app/api/command      cerebro: intents locales → DeepSeek
                                             ├─ src/lib/deepseek.ts      agente con tools (run_cli, write_file, open_app, tv_control…)
                                             ├─ src/lib/system.ts        acciones del SO (pactl, apps, bloqueo, bash)
                                             ├─ src/lib/tvControl.ts     Smart TV por ADB + Wake-on-LAN
                                             ├─ src/lib/memory.ts        memoria persistente (memory_store.json)
                                             └─ src/middleware.ts        🔒 autenticación de TODO
                                                     │
                       JARVIS_MODE=cloud: acciones físicas → cola /api/satellite
                                                     ▼
                     laptop_satellite.py (en la laptop, conexión saliente, lista blanca)
                       → apps, volumen, multimedia, bloqueo, captura, TV por ADB/WoL
```

Demonios solo locales: `audio_daemon.py` (micrófono + STT, :8001) y `watchdog_daemon.py`.

## Seguridad (importante)

* **Todo** (páginas y `/api/*`) exige `STARK_AUTH_TOKEN`. Sin token configurado, Jarvis no responde.
  Se acepta como cookie (tras `/login`), header `x-stark-token`, `Authorization: Bearer` o `?token=` en el primer acceso.
* En la nube `JARVIS_ALLOW_CLI=false`: el agente no puede ejecutar bash.
* El satélite no tiene acción `bash`; solo una lista blanca de acciones.
* El túnel de Cloudflare en la laptop es opcional: `JARVIS_TUNNEL=1 ./start_jarvis.sh`.

## Uso local (laptop)

```bash
./start_jarvis.sh        # genera STARK_AUTH_TOKEN en .env si falta y abre el HUD ya autenticado
```

## Despliegue en VPS

```bash
# en el VPS
git clone <repo> jearvis && cd jearvis
./deploy_vps.sh https     # Caddy + HTTPS automático (DNS A del dominio → IP del VPS, puertos 80/443)
# o: ./deploy_vps.sh tunnel  (Cloudflare Tunnel con nombre, sin abrir puertos)
# o: ./deploy_vps.sh         (solo 127.0.0.1:3000, acceso por ssh -L 3000:127.0.0.1:3000)
```

Los datos (memoria, recordatorios, finanzas, audio) viven en el volumen Docker `jearvis-data`.

### Copia de seguridad diaria (en la laptop)

```bash
cp deploy/jearvis-respaldo.* ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now jearvis-respaldo.timer
python3 local/respaldo.py --crear-clave         # una vez: RSA-4096 con la contraseña que usted elija
python3 local/respaldo.py                       # copia ahora
python3 local/respaldo.py --listar              # las 30 últimas, en ~/.local/share/jearvis/respaldos
python3 local/respaldo.py --restaurar <copia>   # guarda antes el estado actual y pide confirmación
```

Incluye memoria, recordatorios, finanzas, notificaciones y documentos; no incluye `.env` (claves).
Las copias van cifradas (AES-256 + RSA-4096, GnuPG). Guarde `~/clave-respaldos-jarvis.asc` en un USB: sin esa clave
y su contraseña no se pueden abrir. En otra laptop: `gpg --homedir ~/.config/jearvis/gnupg --import <clave>`.

Para migrar tu memoria actual: `docker cp memory_store.json jearvis-core:/app/data/`.

## Satélite en la laptop

```bash
cp satellite.env.example satellite.env   # URL del VPS + mismo STARK_AUTH_TOKEN
mkdir -p ~/.config/systemd/user && cp deploy/jearvis-satellite.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now jearvis-satellite
journalctl --user -u jearvis-satellite -f
```

### Con la tapa cerrada

Enchufada, la laptop sigue disponible con la tapa cerrada (y bloquea la sesión). Con batería se
suspende como siempre. Para desactivarlo: `JEARVIS_LID_AWAKE=off` en `satellite.env`.
Con la laptop apagada, Jarvis sigue conversando desde el VPS y avisa de lo que no puede hacer.

## Rutinas

* **"Modo cine"** (o "modo cine al 20"): enciende la TV, volumen al 30 y abre YouTube.
* **"Buenas noches"** o "me voy a dormir": apaga la TV y bloquea la laptop. "Hola, buenas noches" solo saluda.

## Sin internet (laptop)

```bash
local/instalar.sh            # whisper.cpp + llama.cpp + Piper, sin sudo (~2,5 GB)
jearvis                      # conversación por voz
jearvis --buscar "firewall"  # busca en tus documentos
jearvis --indexar            # actualiza el índice (nada sale de la laptop)
```

## Holograma

Botón **Holograma** en la app, o `/holo.html`. Brillo al máximo y la pirámide, punta abajo, en el cuadro central.

## Pruebas

`npm run build && npm test` (no tocan tus datos ni gastan saldo).

## APK Android

La llave de firma vive en `~/.config/jearvis/`: guarda una copia. Sin ella no se puede actualizar la app instalada.


`python3 build_mobile_apk.py` (ya no incrusta la API key de DeepSeek). La primera vez que
el servidor responda 401, la app pide el token y lo guarda en el teléfono.

## Qué no funciona en el VPS

Micrófono del servidor (`/api/record-mic`), control del mouse por socket de Hyprland
(`/api/remote-input`), portapapeles y cámara de la laptop: dependen del escritorio local.
La voz en el navegador/teléfono sí funciona (el audio se genera en el servidor).
