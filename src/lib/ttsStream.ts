/**
 * J.E.A.R.V.I.S. // Voz en streaming (baja latencia)
 *
 * Antes: IA → síntesis COMPLETA (~2,9 s arrancando el CLI edge-tts) → respuesta → descarga → sonido.
 * Ahora: IA → respuesta inmediata con una URL de audio → la síntesis ya arrancó en paralelo
 * en el servidor de voz persistente (tts_server.py) y el teléfono reproduce los trozos
 * a medida que llegan. Lo generado se guarda en la caché: la próxima vez es instantáneo.
 */
import crypto from "crypto";
import fs from "fs";
import path from "path";
import { AUDIO_CACHE_DIR, normalizeForSpeech, synthesizeSpeech } from "./tts";
import { getSettings } from "./config";

export const TTS_SERVER = process.env.JARVIS_TTS_SERVER || "http://127.0.0.1:8002";

interface SpeechJob {
  chunks: Buffer[];
  done: boolean;
  waiters: Set<() => void>;
}

// globalThis: un único registro aunque varias rutas importen el módulo
const g = globalThis as unknown as { __jarvisSpeechJobs?: Map<string, SpeechJob> };
const jobs: Map<string, SpeechJob> = (g.__jarvisSpeechJobs ||= new Map());

export function voiceParams() {
  const s = getSettings();
  return { voice: s.voice, rate: s.voiceRate, pitch: s.voicePitch, fx: s.voiceFx };
}

/** URL de la voz en el servidor de voz persistente (o null si el texto queda vacío). */
export function ttsServerUrl(cleanText: string): string {
  const p = voiceParams();
  return `${TTS_SERVER}/stream?` + new URLSearchParams({ text: cleanText, voice: p.voice, rate: p.rate, pitch: p.pitch, fx: p.fx });
}

export function speechId(cleanText: string): string {
  const p = voiceParams();
  return crypto.createHash("md5").update(`stream_${p.fx}_${p.voice}_${p.rate}_${p.pitch}_${cleanText}`).digest("hex");
}

export function cachedSpeechFile(id: string): string | null {
  if (!/^[a-f0-9]{32}$/.test(id)) return null;
  const file = path.join(AUDIO_CACHE_DIR, `${id}.mp3`);
  try {
    return fs.statSync(file).size > 500 ? file : null;
  } catch {
    return null;
  }
}

export function getSpeechJob(id: string): SpeechJob | undefined {
  return jobs.get(id);
}

/** Arranca la síntesis YA y devuelve la URL que el teléfono reproduce en streaming. */
export function startSpeechStream(text: string): string | null {
  const clean = normalizeForSpeech(text);
  if (!clean) return null;
  const id = speechId(clean);
  if (!cachedSpeechFile(id) && !jobs.has(id)) void runJob(id, clean);
  return `/api/tts/stream/${id}`;
}

async function runJob(id: string, clean: string): Promise<void> {
  const job: SpeechJob = { chunks: [], done: false, waiters: new Set() };
  jobs.set(id, job);
  const wake = () => {
    for (const w of job.waiters) w();
    job.waiters.clear();
  };
  try {
    const res = await fetch(ttsServerUrl(clean), { signal: AbortSignal.timeout(30000) });
    if (!res.ok || !res.body) throw new Error(`servidor de voz: HTTP ${res.status}`);
    const reader = res.body.getReader();
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      if (value && value.length) {
        job.chunks.push(Buffer.from(value));
        wake();
      }
    }
  } catch (err) {
    if (job.chunks.length === 0) {
      // Sin servidor de voz: síntesis clásica completa (más lenta, pero nunca sin voz)
      console.error("[TTS] streaming no disponible, uso síntesis completa:", String(err));
      try {
        const url = await synthesizeSpeech(clean);
        if (url) job.chunks.push(fs.readFileSync(path.join(AUDIO_CACHE_DIR, path.basename(url))));
      } catch {
        /* el teléfono usará su voz offline */
      }
    }
  } finally {
    const all = Buffer.concat(job.chunks);
    if (all.length > 500) {
      try {
        fs.writeFileSync(path.join(AUDIO_CACHE_DIR, `${id}.mp3`), all);
      } catch {
        /* ignore */
      }
    }
    job.done = true;
    wake();
    setTimeout(() => jobs.delete(id), 120_000);
  }
}
