/** Rutinas: una frase, varias acciones. */
import { tvOpenApp, tvPowerOff, tvPowerOn, tvSetVolume } from "./tvControl";
import { IS_CLOUD, lockScreen } from "./system";
import { SatelliteOfflineError } from "./satelliteQueue";

const CINE_VOLUME = 30;

export interface RoutineResult {
  reply: string;
  action: string;
}

const START = "^(?:(?:activa|activar|pon|poner|inicia|iniciar|ejecuta)\\s+(?:el\\s+|la\\s+)?)?";
const END = "(?:[,\\s]+(?:j\\.?e?\\.?a?\\.?r\\.?v\\.?i\\.?s|yarvis|jarbis|tars))?[.!\\s]*$";
const CINE = new RegExp(
  `${START}(?:modo|protocolo|rutina)\\s+(?:de\\s+)?(?:cine|pel[ií]culas?)(?:\\s+en\\s+la\\s+(?:tv|tele|televisi[oó]n))?(?:[,\\s]+(?:(?:con|a|al|en|el|volumen)\\s+)*(\\d{1,3})\\s*(?:%|por\\s*ciento)?)?${END}`,
  "i"
);
// Solo la frase exacta: "hola, buenas noches" sigue siendo un saludo
const NIGHT = new RegExp(`${START}(?:(?:modo|protocolo|rutina)\\s+(?:de\\s+)?)?(?:buenas\\s+noches|me\\s+voy\\s+a\\s+dormir)${END}`, "i");

export async function startCinema(volume = CINE_VOLUME): Promise<RoutineResult> {
  const level = Math.max(0, Math.min(100, volume));
  // El satélite ejecuta las órdenes de TV en orden: volumen y YouTube esperan a que encienda
  const on = await tvPowerOn();
  if (on.startsWith("Error")) {
    return { reply: "La televisión no responde por red, señor. Enciéndala con el control remoto y repita «modo cine».", action: "routine_cinema" };
  }
  await tvSetVolume(level);
  await tvOpenApp("youtube");
  return {
    reply: IS_CLOUD
      ? `Modo cine en marcha, señor: enciendo la televisión, volumen al ${level} y YouTube. Puede tardar medio minuto; le aviso si no responde.`
      : `Modo cine listo, señor: televisión encendida, volumen al ${level} y YouTube.`,
    action: "routine_cinema",
  };
}

async function goodNight(): Promise<RoutineResult> {
  const action = "routine_night";
  try {
    const locked = (await lockScreen()).success;
    const tv = await tvPowerOff();
    const tvText = tv.startsWith("Error") ? "la televisión no responde, quizá ya esté apagada" : IS_CLOUD ? "apago la televisión" : "televisión apagada";
    const lockText = !locked ? "no he podido bloquear la laptop" : IS_CLOUD ? "bloqueo la laptop" : "laptop bloqueada";
    return { reply: `Buenas noches, señor: ${tvText} y ${lockText}. Que descanse.`, action };
  } catch (err) {
    if (!(err instanceof SatelliteOfflineError)) throw err;
    return { reply: "Buenas noches, señor. Su laptop está apagada o suspendida, así que no he podido apagar la televisión. Que descanse.", action };
  }
}

export async function runRoutine(text: string): Promise<RoutineResult | null> {
  const cine = text.match(CINE);
  if (cine) return startCinema(cine[1] ? parseInt(cine[1], 10) : undefined);
  if (NIGHT.test(text)) return goodNight();
  return null;
}

export const isRoutine = (text: string): boolean => CINE.test(text) || NIGHT.test(text);
