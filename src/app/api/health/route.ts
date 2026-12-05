import { NextResponse } from "next/server";

// Público: solo para healthchecks de Docker / monitor. No expone datos.
export async function GET() {
  // voiceStream: la APK 10+ solo usa el saludo hablado si el servidor ya tiene voz en streaming
  return NextResponse.json({ ok: true, mode: process.env.JARVIS_MODE || "local", voiceStream: true });
}
