/**
 * J.E.A.R.V.I.S. // Núcleo azul. Un solo código para la app (build_mobile_apk.py lo copia), la web y el holograma.
 *   const core = createJarvisCore(canvas);  core.render("SPEAKING", nivel);
 * Estados: IDLE, LISTENING, THINKING, SPEAKING. nivel: 0-10, volumen real de la voz (0 = latido simulado).
 */
(function (root) {
root.createJarvisCore = function (canvas, opts = {}) {
  const ctx = canvas.getContext("2d");
  let tick = 0, micState = "IDLE", micRms = 0;

  const CORE = (() => {
    const S = 300;
    const dpr = opts.scale || Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.round(S * dpr);
    canvas.height = Math.round(S * dpr);
    const rnd = (a, b) => a + Math.random() * (b - a);
    const unit = () => { // vector unitario al azar
      const z = rnd(-1, 1), t = rnd(0, Math.PI * 2), r = Math.sqrt(1 - z * z);
      return [r * Math.cos(t), r * Math.sin(t), z];
    };
    const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
    const norm = (a) => { const l = Math.hypot(a[0], a[1], a[2]) || 1; return [a[0] / l, a[1] / l, a[2] / l]; };

    // 2. Membranas: cada una es un lazo alrededor de un eje propio, con pliegues fuera del plano
    const membranes = [];
    for (let m = 0; m < 8; m++) {
      const n = unit();
      const u = norm(cross(n, Math.abs(n[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0]));
      const v = cross(n, u);
      membranes.push({ n, u, v, k: rnd(0.55, 1.05), f1: 2 + (m % 3), f2: 4 + (m % 4), p: [rnd(0, 6.3), rnd(0, 6.3), rnd(0, 6.3)], w: rnd(0.5, 1.2), fold: rnd(0.18, 0.42) });
    }
    // 3. Venas ramificadas desde el centro (caminatas aleatorias en 3D)
    const veins = [];
    const grow = (start, dir, len, depth) => {
      const pts = [start];
      let p = start, d = dir;
      for (let i = 0; i < 7; i++) {
        // se curva un poco, pero siempre hacia fuera (rayos del centro, no garabatos)
        d = norm([d[0] * 0.75 + dir[0] * 0.45 + rnd(-0.22, 0.22), d[1] * 0.75 + dir[1] * 0.45 + rnd(-0.22, 0.22), d[2] * 0.75 + dir[2] * 0.45 + rnd(-0.22, 0.22)]);
        p = [p[0] + d[0] * len, p[1] + d[1] * len, p[2] + d[2] * len];
        pts.push(p);
        if (depth < 2 && Math.random() < 0.22) grow(p, d, len * 0.7, depth + 1);
      }
      veins.push({ pts, depth, ph: rnd(0, 6.3) });
    };
    for (let i = 0; i < 22; i++) grow([0, 0, 0], unit(), 0.085, 0);
    // 1. Nubes de datos en la esfera exterior (racimos de puntos)
    const data = [];
    for (let c = 0; c < 16; c++) {
      const cdir = unit();
      const count = 10 + ((Math.random() * 22) | 0);
      for (let i = 0; i < count; i++) {
        data.push(norm([cdir[0] + rnd(-0.18, 0.18), cdir[1] + rnd(-0.18, 0.18), cdir[2] + rnd(-0.18, 0.18)]));
      }
    }
    // Sprite de brillo (mucho más barato que shadowBlur)
    const glow = document.createElement("canvas");
    glow.width = glow.height = 128;
    const gx = glow.getContext("2d");
    const gg = gx.createRadialGradient(64, 64, 0, 64, 64, 64);
    gg.addColorStop(0, "rgba(255,255,255,1)");
    gg.addColorStop(0.16, "rgba(200,245,255,0.9)");
    gg.addColorStop(0.42, "rgba(40,170,255,0.32)");
    gg.addColorStop(1, "rgba(0,60,255,0)");
    gx.fillStyle = gg;
    gx.fillRect(0, 0, 128, 128);
    return { S, dpr, membranes, veins, data, glow, pulses: [], bolts: [], rotY: 0, rotX: 0.3, dataRot: 0, energy: 0.1 };
  })();

  function renderReactor() {
    const C = CORE, S = C.S, cx = S / 2, cy = S / 2;
    tick += 0.045;
    let target = 0.12 + 0.05 * Math.sin(tick * 1.6), spin = 0.005, boltRate = 0.02, pulseRate = 0.12;
    if (micState === "LISTENING") { target = 0.35 + Math.min(0.65, micRms * 0.07); spin = 0.01; boltRate = 0.08; pulseRate = 0.35; }
    else if (micState === "THINKING") { target = 0.32 + 0.1 * Math.sin(tick * 7); spin = 0.026; boltRate = 0.3; pulseRate = 0.8; }
    else if (micState === "SPEAKING") { target = micRms > 0 ? 0.25 + Math.min(0.7, micRms * 0.07) : 0.3 + 0.22 * Math.abs(Math.sin(tick * 3.2)); spin = 0.012; boltRate = 0.1; pulseRate = 0.45; }
    C.energy += (target - C.energy) * 0.18;
    const e = C.energy;
    C.rotY += spin;
    C.dataRot -= spin * 0.6;
    C.rotX = 0.3 + Math.sin(tick * 0.19) * 0.22;
    const R = 90 + e * 18;
    const t = tick;

    // Proyección con giro (rx, ry) y perspectiva
    const proj = (x, y, z, ry, rx) => {
      const cyR = Math.cos(ry), syR = Math.sin(ry), cxR = Math.cos(rx), sxR = Math.sin(rx);
      const x1 = x * cyR - z * syR, z1 = x * syR + z * cyR;
      const y2 = y * cxR - z1 * sxR, z2 = y * sxR + z1 * cxR;
      const p = 320 / (320 + z2);
      return [cx + x1 * p, cy + y2 * p, z2];
    };

    ctx.setTransform(C.dpr, 0, 0, C.dpr, 0, 0);
    ctx.clearRect(0, 0, S, S);
    ctx.globalCompositeOperation = "lighter";

    // Halo ambiental
    ctx.globalAlpha = 0.3 + e * 0.25;
    const halo = 140;
    ctx.drawImage(C.glow, cx - halo, cy - halo, halo * 2, halo * 2);

    // ---- 1. Esfera holográfica exterior ----
    const RS = R * 1.5;
    ctx.globalAlpha = 1;
    ctx.lineWidth = 1;
    ctx.strokeStyle = `rgba(70, 180, 255, ${0.16 + e * 0.1})`;
    ctx.beginPath();
    ctx.arc(cx, cy, RS, 0, Math.PI * 2);
    ctx.stroke();
    ctx.strokeStyle = "rgba(70, 180, 255, 0.05)";
    ctx.beginPath();
    for (let m = 0; m < 6; m++) {                    // meridianos tenues que giran
      const a = C.dataRot * 0.7 + (m / 6) * Math.PI;
      ctx.ellipse(cx, cy, Math.abs(Math.cos(a)) * RS, RS, 0, 0, Math.PI * 2);
    }
    ctx.stroke();
    for (const d of C.data) {                        // nubes de datos
      const [x, y, z] = proj(d[0] * RS, d[1] * RS, d[2] * RS, C.dataRot, 0.25);
      const front = (RS - z) / (2 * RS);
      if (front < 0.35) continue;
      ctx.globalAlpha = Math.min(1, (front - 0.35) * 1.5);
      ctx.fillStyle = front > 0.8 ? "#c8f2ff" : "#3fb4ff";
      if ((d[0] * 1000 | 0) % 3 === 0) ctx.fillRect(x, y, 3.2, 1);   // guion de "código"
      else ctx.fillRect(x, y, 1.4, 1.4);
    }

    // ---- 2. Membranas de energía plegadas ----
    const PTS = 56;
    // Relleno de las láminas: más luz hacia los bordes (como un velo de energía visto de canto)
    const sheet = ctx.createRadialGradient(cx, cy, R * 0.15, cx, cy, R * 1.1);
    sheet.addColorStop(0, `rgba(40, 150, 255, ${0.02 + e * 0.02})`);
    sheet.addColorStop(0.7, `rgba(50, 170, 255, ${0.06 + e * 0.04})`);
    sheet.addColorStop(1, `rgba(90, 200, 255, ${0.09 + e * 0.05})`);
    for (const M of C.membranes) {
      const pts = [];
      for (let i = 0; i < PTS; i++) {
        const th = (i / PTS) * Math.PI * 2;
        const r = R * M.k * (0.82
          + 0.13 * Math.sin(M.f1 * th + t * M.w + M.p[0])
          + 0.07 * Math.sin(M.f2 * th - t * 1.3 * M.w + M.p[1])
          + e * 0.12 * Math.sin(7 * th + t * 3));
        const lift = R * M.fold * Math.sin(2 * th + t * 0.8 * M.w + M.p[2]); // pliegue fuera del plano
        const c = Math.cos(th), s = Math.sin(th);
        const x = (M.u[0] * c + M.v[0] * s) * r + M.n[0] * lift;
        const y = (M.u[1] * c + M.v[1] * s) * r + M.n[1] * lift;
        const z = (M.u[2] * c + M.v[2] * s) * r + M.n[2] * lift;
        pts.push(proj(x, y, z, C.rotY, C.rotX));
      }
      M.pts = pts;
      ctx.beginPath();                               // curva suave por puntos medios
      const mid = (a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
      let m0 = mid(pts[PTS - 1], pts[0]);
      ctx.moveTo(m0[0], m0[1]);
      for (let i = 0; i < PTS; i++) {
        const a = pts[i], m1 = mid(a, pts[(i + 1) % PTS]);
        ctx.quadraticCurveTo(a[0], a[1], m1[0], m1[1]);
      }
      ctx.closePath();
      ctx.globalAlpha = 1;
      ctx.fillStyle = sheet;                                         // lámina translúcida
      ctx.fill();
      ctx.lineWidth = 7;
      ctx.strokeStyle = `rgba(30, 150, 255, ${0.06 + e * 0.06})`;    // resplandor ancho del borde
      ctx.stroke();
      ctx.lineWidth = 2.2;
      ctx.strokeStyle = `rgba(90, 200, 255, ${0.16 + e * 0.12})`;
      ctx.stroke();
      ctx.lineWidth = 0.9;
      ctx.strokeStyle = `rgba(200, 245, 255, ${0.5 + e * 0.35})`;    // filo incandescente
      ctx.stroke();
    }

    // ---- 3. Venas desde el centro + pulsos ----
    ctx.globalAlpha = 1;
    const veinProj = [];
    for (const V of C.veins) {
      const vp = V.pts.map((p, i) => {
        const wob = 0.012 * i * Math.sin(t * 1.2 + V.ph); // toda la vena se mece junta (sin zigzag)
        return proj((p[0] + wob) * R, (p[1] - wob) * R, (p[2] + wob) * R, C.rotY, C.rotX);
      });
      veinProj.push(vp);
    }
    for (let depth = 0; depth < 3; depth++) {
      ctx.beginPath();
      C.veins.forEach((V, k) => {
        if (V.depth !== depth) return;
        const vp = veinProj[k];
        ctx.moveTo(vp[0][0], vp[0][1]);
        for (let i = 1; i < vp.length - 1; i++) {      // curvas suaves, no zigzag
          ctx.quadraticCurveTo(vp[i][0], vp[i][1], (vp[i][0] + vp[i + 1][0]) / 2, (vp[i][1] + vp[i + 1][1]) / 2);
        }
      });
      ctx.lineWidth = depth === 0 ? 0.9 : 0.6;
      ctx.strokeStyle = `rgba(185, 240, 255, ${(depth === 0 ? 0.3 : 0.18) + e * 0.2})`;
      ctx.stroke();
    }
    if (Math.random() < pulseRate) C.pulses.push({ k: (Math.random() * C.veins.length) | 0, s: 0, v: 0.05 + Math.random() * 0.05 });
    for (let i = C.pulses.length - 1; i >= 0; i--) {
      const P = C.pulses[i];
      P.s += P.v;
      const vp = veinProj[P.k];
      if (!vp || P.s >= vp.length - 1) { C.pulses.splice(i, 1); continue; }
      const j = Math.floor(P.s), f = P.s - j;
      const x = vp[j][0] + (vp[j + 1][0] - vp[j][0]) * f, y = vp[j][1] + (vp[j + 1][1] - vp[j][1]) * f;
      ctx.globalAlpha = 0.95;
      ctx.drawImage(C.glow, x - 6, y - 6, 12, 12);
    }
    if (C.pulses.length > 50) C.pulses.splice(0, C.pulses.length - 50);

    // ---- 4. Arcos eléctricos entre pliegues ----
    if (Math.random() < boltRate) {
      const A = C.membranes[(Math.random() * C.membranes.length) | 0], B = C.membranes[(Math.random() * C.membranes.length) | 0];
      if (A.pts && B.pts) {
        const ia = (Math.random() * A.pts.length) | 0;
        const a = A.pts[ia], b = B.pts[(ia + ((Math.random() * 6) | 0)) % B.pts.length];
        const seg = [];
        for (let i = 0; i <= 7; i++) {
          const f = i / 7, jit = i === 0 || i === 7 ? 0 : 9;
          seg.push([a[0] + (b[0] - a[0]) * f + (Math.random() - 0.5) * jit, a[1] + (b[1] - a[1]) * f + (Math.random() - 0.5) * jit]);
        }
        C.bolts.push({ seg, life: 1 });
      }
    }
    for (let i = C.bolts.length - 1; i >= 0; i--) {
      const B = C.bolts[i];
      B.life -= 0.2;
      if (B.life <= 0) { C.bolts.splice(i, 1); continue; }
      ctx.globalAlpha = B.life;
      ctx.beginPath();
      ctx.moveTo(B.seg[0][0], B.seg[0][1]);
      for (let k = 1; k < B.seg.length; k++) ctx.lineTo(B.seg[k][0], B.seg[k][1]);
      ctx.lineWidth = 1.4;
      ctx.strokeStyle = "#e8fbff";
      ctx.stroke();
    }

    // ---- 5. Centro incandescente + destello ----
    const core = 24 + e * 30 + Math.sin(tick * 4) * 2;
    ctx.globalAlpha = 1;
    ctx.drawImage(C.glow, cx - core, cy - core, core * 2, core * 2);
    ctx.drawImage(C.glow, cx - core * 0.45, cy - core * 0.45, core * 0.9, core * 0.9);
    ctx.globalAlpha = 0.35 + e * 0.3;                 // destello horizontal
    ctx.drawImage(C.glow, cx - core * 2.2, cy - 3, core * 4.4, 6);

    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = "source-over";
  }

  return { render(state, level) { micState = state; micRms = level || 0; renderReactor(); } };
};

/**
 * Pirámide holográfica: la misma imagen en cuatro caras, con la base de cada una hacia el centro.
 * Pantalla al máximo de brillo y la pirámide (punta abajo) apoyada en el cuadro central.
 */
root.drawJarvisHologram = function (source, target) {
  const dpr = Math.min(2, root.devicePixelRatio || 1);
  const w = Math.round(target.clientWidth * dpr), h = Math.round(target.clientHeight * dpr);
  if (target.width !== w || target.height !== h) { target.width = w; target.height = h; }
  const c = target.getContext("2d"), side = Math.min(w, h), view = side * 0.36, gap = side * 0.13;
  c.setTransform(1, 0, 0, 1, 0, 0);
  c.fillStyle = "#000";
  c.fillRect(0, 0, w, h);
  for (let k = 0; k < 4; k++) {
    c.setTransform(1, 0, 0, 1, w / 2, h / 2);
    c.rotate((k * Math.PI) / 2);
    c.drawImage(source, -view / 2, -gap - view, view, view);
  }
  c.setTransform(1, 0, 0, 1, w / 2, h / 2);
  c.strokeStyle = "rgba(0,160,255,.22)";           // guía para colocar la pirámide
  c.strokeRect(-gap * 0.45, -gap * 0.45, gap * 0.9, gap * 0.9);
};
})(globalThis);
