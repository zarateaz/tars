"use client";

import React, { useEffect, useRef } from "react";
import "../../public/nucleo.js";

export type OrbState = "IDLE" | "LISTENING" | "PROCESSING" | "SPEAKING";

interface NeuralOrbProps {
  state: OrbState;
  audioElement: HTMLAudioElement | null;
  onClick?: () => void;
}

type CoreFactory = (canvas: HTMLCanvasElement, opts?: { scale?: number }) => { render(state: string, level?: number): void };

export default function NeuralOrb({ state, audioElement, onClick }: NeuralOrbProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const stateRef = useRef<OrbState>(state);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);

  useEffect(() => {
    stateRef.current = state;
  }, [state]);

  // El núcleo late con el volumen real de la voz
  useEffect(() => {
    if (!audioElement) return;
    const onPlay = () => {
      audioCtxRef.current?.resume().catch(() => {});
      if (analyserRef.current) return;
      try {
        const ac = new AudioContext();
        const analyser = ac.createAnalyser();
        analyser.fftSize = 512;
        ac.createMediaElementSource(audioElement).connect(analyser);
        analyser.connect(ac.destination);
        audioCtxRef.current = ac;
        analyserRef.current = analyser;
      } catch {
        /* ya conectado: se usa el latido simulado */
      }
    };
    audioElement.addEventListener("play", onPlay);
    return () => audioElement.removeEventListener("play", onPlay);
  }, [audioElement]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const core = (globalThis as unknown as { createJarvisCore: CoreFactory }).createJarvisCore(canvas, { scale: 2 });
    const samples = new Uint8Array(512);
    let id = 0;
    let last = 0;
    const loop = (ts: number) => {
      id = requestAnimationFrame(loop);
      if (ts - last < 33) return;
      last = ts;
      let level = 0;
      if (stateRef.current === "SPEAKING" && analyserRef.current) {
        analyserRef.current.getByteTimeDomainData(samples);
        let sum = 0;
        for (const v of samples) sum += (v - 128) ** 2;
        level = Math.min(10, Math.sqrt(sum / samples.length) / 4);
      }
      core.render(stateRef.current === "PROCESSING" ? "THINKING" : stateRef.current, level);
    };
    id = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(id);
  }, []);

  return (
    <div onClick={onClick} className="relative flex items-center justify-center cursor-pointer select-none" title="Haz clic para hablar con J.E.A.R.V.I.S.">
      <canvas
        ref={canvasRef}
        className="w-[280px] h-[280px] sm:w-[360px] sm:h-[360px] md:w-[420px] md:h-[420px] lg:w-[460px] lg:h-[460px] max-h-[50vh] max-w-[50vh] aspect-square relative z-10"
      />
    </div>
  );
}
