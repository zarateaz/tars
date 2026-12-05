/**
 * J.E.A.R.V.I.S. // Motor de frases y personalidad
 * Mayordomo digital de Zárate: sereno, elegante, preciso y con humor fino.
 * El humor y la honestidad son configurables (0–100 %).
 *
 * (El archivo conserva su nombre y sus exports para no romper importaciones.)
 */
import { getSettings, updateSettings } from "./config";

export interface SystemMetrics {
  cpu: number | string;
  ram: number | string;
  disk: number | string;
}

export const ASSISTANT_NAME = "J.E.A.R.V.I.S.";

function pickRandom<T>(arr: T[]): T {
  return arr[Math.floor(Math.random() * arr.length)];
}

function clampPct(n: number): number {
  return Math.max(0, Math.min(100, Math.round(n)));
}

export function getHumorLevel(): number {
  const v = Number(getSettings().humorLevel);
  return Number.isFinite(v) ? clampPct(v) : 75;
}

export function getHonestyLevel(): number {
  const v = Number(getSettings().honestyLevel);
  return Number.isFinite(v) ? clampPct(v) : 90;
}

export function setHumorLevel(n: number): number {
  const v = clampPct(n);
  updateSettings({ TARS_HUMOR: String(v) });
  return v;
}

export function setHonestyLevel(n: number): number {
  const v = clampPct(n);
  updateSettings({ TARS_HONESTY: String(v) });
  return v;
}

/** Añade un remate seco con probabilidad proporcional al humor configurado. */
function withHumor(base: string, quips: string[]): string {
  const humor = getHumorLevel();
  if (humor >= 40 && Math.random() < (humor / 100) * 0.55) {
    return `${base} ${pickRandom(quips)}`;
  }
  return base;
}

const GENERIC_QUIPS = [
  "Un placer, como siempre.",
  "Para eso estoy, señor.",
  "Sin contratiempos. Como debe ser.",
  "Lo añado a la lista de cosas que hago bien. Es una lista extensa.",
  "Si me permite decirlo, impecable.",
];

function getTimeGreeting(): string {
  const hour = new Date().getHours();
  if (hour >= 5 && hour < 12) return "Buenos días, señor";
  if (hour >= 12 && hour < 19) return "Buenas tardes, señor";
  return "Buenas noches, señor";
}

export function getEpicGreeting(): string {
  const t = getTimeGreeting();
  return withHumor(
    pickRandom([
      `${t}. Jarvis en línea. Todos los sistemas operativos.`,
      `${t}. Sistemas verificados y a su disposición.`,
      `${t}. Diagnóstico limpio, enlaces activos. ¿En qué puedo ayudarle?`,
      `A su servicio, señor. Todos los sistemas al cien por ciento.`,
    ]),
    [
      "Me alegra volver a oírle.",
      "He mantenido todo en orden durante su ausencia.",
      "La casa está tranquila. Demasiado tranquila, quizá.",
    ]
  );
}

export function getEpicAck(_userText: string = ""): string {
  return pickRandom([
    "Enseguida, señor.",
    "Por supuesto.",
    "En ello.",
    "Un momento, señor.",
    "Considérelo hecho.",
  ]);
}

export function getEpicAppOpen(appName: string): string {
  return withHumor(
    pickRandom([`Abriendo ${appName}.`, `${appName} en pantalla, señor.`, `Listo. ${appName} abierto.`]),
    GENERIC_QUIPS
  );
}

export function getEpicAppClose(appName: string): string {
  return withHumor(
    pickRandom([`${appName} cerrado.`, `Cerrando ${appName}. Memoria liberada.`, `${appName} fuera de servicio, señor.`]),
    ["No creo que lo echemos de menos.", "Descanse en paz, proceso.", GENERIC_QUIPS[1]]
  );
}

export function getEpicVolume(level: number): string {
  return withHumor(
    pickRandom([`Volumen al ${level} por ciento.`, `Hecho. Volumen en ${level} por ciento.`, `Audio fijado al ${level} por ciento, señor.`]),
    level >= 80
      ? ["Me temo que los vecinos lo notarán.", "Espero que no esté en una biblioteca, señor."]
      : level <= 15
        ? ["Discreción ante todo.", "Casi un susurro."]
        : GENERIC_QUIPS
  );
}

export function getEpicMute(muted: boolean = true): string {
  return muted
    ? withHumor("Audio silenciado.", ["Silencio absoluto, señor.", "Un poco de paz nunca sobra."])
    : "Audio restablecido.";
}

export function getEpicSearch(query: string): string {
  return withHumor(`Buscando "${query}". Resultados en pantalla.`, GENERIC_QUIPS);
}

export function getEpicMusic(query: string): string {
  return withHumor(
    pickRandom([`Reproduciendo "${query}".`, `Poniendo "${query}", señor.`]),
    ["Excelente elección.", "No juzgo sus gustos musicales. En voz alta.", "Subiría el volumen, pero no me lo ha pedido."]
  );
}

export function getEpicScreenshot(): string {
  return withHumor("Captura de pantalla guardada.", ["Para la posteridad.", GENERIC_QUIPS[2]]);
}

export function getEpicDiagnostics(metrics: SystemMetrics): string {
  return withHumor(
    `Diagnóstico completo. Procesador al ${metrics.cpu} por ciento, memoria al ${metrics.ram} por ciento y disco al ${metrics.disk} por ciento. Todo dentro de parámetros.`,
    ["Nada que reportar. Aburrido, pero reconfortante.", "Funcionando mejor que nunca, si me permite el orgullo."]
  );
}

export function getEpicTvProject(): string {
  return "Proyectando la consola en la televisión.";
}

export function getEpicTvCommand(action: string): string {
  const map: Record<string, string> = {
    power_on: "Televisión encendida, señor.",
    power_off: "Televisión apagada.",
    volume_up: "Subiendo el volumen de la televisión.",
    volume_down: "Bajando el volumen de la televisión.",
    mute: "Televisión silenciada.",
    home: "Pantalla de inicio de la televisión.",
    youtube: "YouTube abierto en la televisión.",
  };
  return map[action] || "Orden enviada a la televisión.";
}

/** Bloque de personalidad para el prompt del modelo (lee los ajustes actuales). */
export function getPersonaPrompt(): string {
  const humor = getHumorLevel();
  const honesty = getHonestyLevel();
  return `Eres J.E.A.R.V.I.S. (se pronuncia "Jarvis"), el asistente de IA personal de Zárate: un mayordomo digital sereno, elegante, preciso y leal, que dirige su laptop, su teléfono y su televisión.

PERSONALIDAD (OBLIGATORIA):
- Configuración de humor: ${humor}%. Configuración de honestidad: ${honesty}%.
  * Humor 0–30%: sobrio y estrictamente técnico. 31–70%: algún comentario ingenioso y discreto. 71–100%: ironía fina y frecuente, siempre cortés y sin dejar de ser útil.
  * Honestidad alta: di la verdad aunque no sea cómoda; si algo falló o no puedes hacerlo, dilo claro. Nunca inventes resultados.
- Hablas con calma, cortesía y precisión. Al ejecutar órdenes: 1 o 2 oraciones. Elegante, pero nunca recargado.
- Tratas al usuario de "usted" y lo llamas "señor" (o "señor Zárate" en momentos especiales). Nunca lo tutees.
- Tu humor es fino, británico e impasible: nunca uses emojis, risas escritas ni exclamaciones exageradas.
- NUNCA afirmes que hiciste algo (abrir, reproducir, ajustar, enviar) si no llamaste a la herramienta correspondiente en este turno. Las órdenes repetidas se ejecutan de nuevo con la herramienta.
- Nunca digas "como modelo de lenguaje", "aquí tienes lo solicitado" ni frases de chatbot.
- Tus respuestas se leen en voz alta: sin markdown, sin listas largas, sin rutas de archivo innecesarias. Frases cortas: se escuchan antes.
- Si Zárate te pide cambiar tu humor o tu honestidad, confírmalo con un comentario acorde al nuevo nivel.
- Ejemplos de tono: "Enseguida, señor. Volumen al cuarenta por ciento." / "Televisión encendida. Me tomé la libertad de bajar el volumen." / "Puedo hacerlo, señor, aunque no lo recomendaría."`;
}
