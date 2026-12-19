"""Prueba completa sin internet con los modelos reales (no usa micrófono ni altavoz).
  ~/.local/share/jearvis/venv/bin/python tests/voz_real.py"""
import difflib, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "local"))
import jearvis_local as j, memoria

def wav(voice, text):
    return subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "s16le", "-ar", str(voice.voice.config.sample_rate), "-ac", "1", "-i", "-",
                           "-ar", "16000", "-f", "wav", "-"], input=voice.pcm(text), capture_output=True, check=True).stdout
servers, ok = [], True
try:
    t = time.perf_counter(); voice = j.Voice(); print(f"voz cargada      {time.perf_counter()-t:.2f} s")
    t = time.perf_counter(); servers.append(j.stt_server().wait()); print(f"oído cargado     {time.perf_counter()-t:.2f} s")
    t = time.perf_counter(); servers.append(j.llm_server().wait()); print(f"modelo cargado   {time.perf_counter()-t:.2f} s")
    stt, llm = servers
    j.warm_up(llm)
    for phrase in ("Buenas tardes, quiero saber cuánto falta para terminar el proyecto.", "Busca el documento de seguridad del servidor.",
                   # Más de 20 s y sin frases repetidas (Whisper colapsa las repeticiones): comprueba que no se corta
                   "Primero quiero que revises el estado del servidor y me digas si hay algún problema. Después abre el "
                   "documento de la tesis y busca el capítulo donde explico las copias de seguridad. Mañana tengo que "
                   "presentar el trabajo ante el jurado, así que necesito un resumen corto y fácil de recordar. También "
                   "recuérdame llamar a mi madre por la noche y comprar pan antes de volver a casa. La palabra final es elefante."):
        t = time.perf_counter(); a = wav(voice, phrase); t1 = time.perf_counter(); secs = len(a) / 32000; heard = j.transcribe(stt, a); t2 = time.perf_counter()
        sim = difflib.SequenceMatcher(None, memoria.plain(phrase), memoria.plain(heard)).ratio(); ok &= sim > 0.8 and (len(phrase) < 200 or "elefante" in heard.lower())
        print(f"audio {secs:.0f} s | hablar {t1-t:.2f} s | oír {t2-t1:.2f} s | parecido {sim:.0%} | {heard[-90:]}")
    for q in ("¿Qué es un agujero negro?", "¿De qué trata el documento de mi tesis sobre seguridad?"):
        t = time.perf_counter(); first = []
        reply = j.answer(llm, [], q, lambda s: first or first.append(time.perf_counter() - t)); ok &= bool(reply)
        print(f"   [{q}] primera frase {first[0]:.1f} s, total {time.perf_counter()-t:.1f} s")
    for s in servers:
        rss = next(l for l in open(f"/proc/{s.proc.pid}/status") if l.startswith("VmRSS")).split()[1]
        print(f"RAM {Path(s.proc.args[0]).name}: {int(rss)//1024} MB")
finally:
    for s in servers: s.stop()
print("RESULTADO:", "OK" if ok else "FALLO"); sys.exit(not ok)
