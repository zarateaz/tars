import fs from "fs";
import { cachedSpeechFile, getSpeechJob } from "@/lib/ttsStream";

export const dynamic = "force-dynamic";

const AUDIO_HEADERS = {
  "Content-Type": "audio/mpeg",
  "Cache-Control": "no-store",
  // nginx no debe acumular el audio: cada trozo sale al teléfono en cuanto existe
  "X-Accel-Buffering": "no",
};

export async function GET(_req: Request, context: { params: Promise<{ id: string }> }) {
  const { id } = await context.params;
  if (!/^[a-f0-9]{32}$/.test(id)) return new Response("id inválido", { status: 400 });

  const job = getSpeechJob(id);
  if (job) {
    let i = 0;
    const body = new ReadableStream<Uint8Array>({
      async pull(controller) {
        for (;;) {
          if (i < job.chunks.length) {
            controller.enqueue(new Uint8Array(job.chunks[i++]));
            return;
          }
          if (job.done) {
            if (i === 0) controller.error(new Error("sin audio"));
            else controller.close();
            return;
          }
          await new Promise<void>((resolve) => job.waiters.add(resolve));
        }
      },
    });
    return new Response(body, { headers: AUDIO_HEADERS });
  }

  const file = cachedSpeechFile(id);
  if (file) {
    const buf = fs.readFileSync(file);
    return new Response(new Uint8Array(buf), {
      headers: { ...AUDIO_HEADERS, "Content-Length": String(buf.length), "Cache-Control": "private, max-age=3600" },
    });
  }
  return new Response("no encontrado", { status: 404 });
}
