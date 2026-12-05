#!/usr/bin/env python3
"""
J.E.A.R.V.I.S. — Servidor de voz persistente (127.0.0.1:8002)

Antes, cada respuesta lanzaba el CLI `edge-tts` (arrancar Python + importar + conectar)
y esperaba el MP3 completo: ~2,9 s antes de que sonara nada. Este proceso queda vivo y
TRANSMITE el audio mientras Microsoft lo genera (desde el VPS la conexión tarda ~0,04 s),
así el teléfono empieza a sonar con el primer trozo.

GET /stream?text=&voice=&rate=&pitch=&fx=   → audio/mpeg en trozos (chunked)
GET /health                                  → ok

fx = "jarvis" | "tars" | "none": el efecto se aplica en vivo con ffmpeg (entrada/salida por tuberías).
Solo escucha en localhost: el que habla con internet es Next.js (con token).
"""
import asyncio
import os
import re
import sys

import edge_tts
from aiohttp import web

HOST = os.environ.get("JARVIS_TTS_HOST", "127.0.0.1")
PORT = int(os.environ.get("JARVIS_TTS_PORT", "8002"))
MAX_TEXT = 3000

# Timbre J.E.A.R.V.I.S.: voz limpia y "holográfica": banda amplia, brillo y presencia,
# un reflejo muy corto (sensación de casco/sala de control) y compresión suave.
FX = {
    "jarvis": (
        "highpass=f=85,lowpass=f=11000,"
        "aecho=0.85:0.6:16:0.10,"
        "equalizer=f=180:t=q:w=1:g=1.5,equalizer=f=3200:t=q:w=1.2:g=2.5,equalizer=f=8000:t=q:w=1:g=1.5,"
        "acompressor=threshold=-18dB:ratio=3:attack=6:release=90:makeup=1.6,alimiter=limit=0.9"
    ),
    "tars": (
        "highpass=f=110,lowpass=f=6500,aecho=0.8:0.55:7|12:0.28|0.18,"
        "equalizer=f=220:t=q:w=1:g=3,equalizer=f=1900:t=q:w=1.4:g=3.5,"
        "acompressor=threshold=-20dB:ratio=4:attack=5:release=80:makeup=2,volume=1.3,alimiter=limit=0.89"
    ),
}


def _valid_prosody(v: str, unit: str, default: str) -> str:
    """Acepta "+5%" / "-12Hz" (lo que pide edge-tts); cualquier otra cosa → valor por defecto."""
    v = (v or "").strip()
    return v if re.fullmatch(r"[+-]\d{1,3}" + unit, v) else default


async def stream(request: web.Request) -> web.StreamResponse:
    q = request.query
    text = (q.get("text") or "").strip()[:MAX_TEXT]
    if not text:
        return web.Response(status=400, text="text vacío")
    voice = q.get("voice") or "es-MX-JorgeNeural"
    if not voice.replace("-", "").isalnum():
        return web.Response(status=400, text="voz inválida")
    rate = _valid_prosody(q.get("rate", ""), "%", "+0%")
    pitch = _valid_prosody(q.get("pitch", ""), "Hz", "+0Hz")
    fx = FX.get((q.get("fx") or "none").lower())

    resp = web.StreamResponse(headers={"Content-Type": "audio/mpeg", "Cache-Control": "no-store"})
    await resp.prepare(request)
    comm = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)

    if not fx:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                await resp.write(chunk["data"])
        await resp.write_eof()
        return resp

    # Con efecto: edge → ffmpeg (stdin) → cliente (stdout), todo en vivo
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-loglevel", "error", "-fflags", "nobuffer", "-f", "mp3", "-i", "pipe:0",
        "-af", fx, "-ar", "24000", "-ac", "1", "-b:a", "64k", "-flush_packets", "1", "-f", "mp3", "pipe:1",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )

    async def feed():
        try:
            async for chunk in comm.stream():
                if chunk["type"] == "audio":
                    proc.stdin.write(chunk["data"])
                    await proc.stdin.drain()
        finally:
            try:
                proc.stdin.close()
            except Exception:
                pass

    feeder = asyncio.create_task(feed())
    try:
        while True:
            data = await proc.stdout.read(4096)
            if not data:
                break
            await resp.write(data)
        await feeder  # propaga errores de edge-tts
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        await proc.wait()
    await resp.write_eof()
    return resp


async def health(_request: web.Request) -> web.Response:
    return web.json_response({"ok": True, "name": "jarvis-tts"})


def main() -> None:
    app = web.Application()
    app.router.add_get("/stream", stream)
    app.router.add_get("/health", health)
    print(f"🔊 Voz J.E.A.R.V.I.S. lista en http://{HOST}:{PORT}", file=sys.stderr, flush=True)
    web.run_app(app, host=HOST, port=PORT, print=None, access_log=None)


if __name__ == "__main__":
    main()
