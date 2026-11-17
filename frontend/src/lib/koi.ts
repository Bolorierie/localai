/*
 * Koi pond: pixel koi that swim behind the chat.
 *
 * Ported from "ASCII Animals New Tab" by Pawan-webdeveloper
 * (https://github.com/Pawan-webdeveloper/Ascii-Animals-extension). Only the koi
 * are kept, with their swimming, trails, food pellets and ripples; the other
 * animals, the new-tab UI and the settings panel are left out.
 *
 * MIT License
 *
 * Copyright (c) 2026 Pawan-webdeveloper
 *
 * Permission is hereby granted, free of charge, to any person obtaining a copy
 * of this software and associated documentation files (the "Software"), to deal
 * in the Software without restriction, including without limitation the rights
 * to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 * copies of the Software, and to permit persons to whom the Software is
 * furnished to do so, subject to the following conditions:
 *
 * The above copyright notice and this permission notice shall be included in all
 * copies or substantial portions of the Software.
 *
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 * IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 * FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 * AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 * LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 * OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
 * SOFTWARE.
 */

/*
 * How it works: each koi is a procedural shape sampled onto a coarse grid of
 * square cells (one pixel per cell in a tiny image that is scaled up without
 * smoothing). Trails and ripples are monospace glyphs drawn on top. Two big koi
 * "in front of the camera" go on a second canvas that CSS blurs.
 */

type RGB = [number, number, number];

interface Palette {
  base: RGB;
  patch: RGB;
  thr: number;
  dark?: RGB;
}

interface Koi {
  x: number;
  y: number;
  z: number;
  seed: number;
  pal: Palette;
  phase: number;
  rateMul: number;
  speedMul: number;
  amp: number;
  heading: number;
  target: number;
  retargetAt: number;
  nextBite: number;
  fade: number;
  leaving: boolean;
  bokeh: boolean;
  lastTrail: number;
}

interface Food {
  x: number;
  y: number;
  vx: number;
  vy: number;
  age: number;
  life: number;
  tint: number;
  eaten: boolean;
}

interface Ripple {
  x: number;
  y: number;
  age: number;
  dur: number;
  maxR: number;
  chars: string;
  color: RGB;
}

export interface Pond {
  /** Animate (about 30 frames a second). */
  start(): void;
  stop(): void;
  /** Draw a single frame without moving anything, for reduced motion. */
  still(): void;
  /** Call when the window size or zoom changes. */
  resize(): void;
  /** Drop food pellets at a point on the screen (CSS pixels). */
  feed(clientX: number, clientY: number): void;
}

// ---------- small math helpers ----------

const TAU = Math.PI * 2;
const sq = (x: number) => x * x;
const clamp = (x: number, a: number, b: number) => (x < a ? a : x > b ? b : x);
const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
const rand = (a = 0, b = 1) => a + Math.random() * (b - a);
const pick = <T,>(arr: T[]) => arr[(Math.random() * arr.length) | 0];
const ell = (u: number, v: number, cu: number, cv: number, ru: number, rv: number) =>
  sq((u - cu) / ru) + sq((v - cv) / rv);
const mix = (c1: RGB, c2: RGB, t: number): RGB => [lerp(c1[0], c2[0], t), lerp(c1[1], c2[1], t), lerp(c1[2], c2[2], t)];

function angleDiff(a: number, b: number) {
  let d = (a - b) % TAU;
  if (d > Math.PI) d -= TAU;
  if (d < -Math.PI) d += TAU;
  return d;
}

function hash2(i: number, j: number, s: number) {
  let h = (Math.imul(i, 374761393) + Math.imul(j, 668265263) + Math.imul(s, 1442695041)) | 0;
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  h ^= h >>> 16;
  return (h >>> 0) / 4294967296;
}

function vnoise(x: number, y: number, s: number) {
  const xi = Math.floor(x);
  const yi = Math.floor(y);
  const xf = x - xi;
  const yf = y - yi;
  const sx = xf * xf * (3 - 2 * xf);
  const sy = yf * yf * (3 - 2 * yf);
  const a = hash2(xi, yi, s);
  const b = hash2(xi + 1, yi, s);
  const c = hash2(xi, yi + 1, s);
  const d = hash2(xi + 1, yi + 1, s);
  return lerp(lerp(a, b, sx), lerp(c, d, sx), sy);
}

// ---------- the koi ----------

const WHITE: RGB = [240, 244, 255];
const DEEP: RGB = [40, 50, 70]; // trails and ripples are darkened toward this on a light page
const FOOD: RGB = [204, 126, 58];

/** The water's colors, taken from the page's background so the pond follows a light or dark theme. */
interface Water {
  bg: RGB;
  packed: number;
  light: boolean;
  grid: string;
  vignette: string;
}

function water(bg: RGB): Water {
  const light = (0.2126 * bg[0] + 0.7152 * bg[1] + 0.0722 * bg[2]) / 255 > 0.5;
  return {
    bg,
    packed: (255 << 24) | (bg[2] << 16) | (bg[1] << 8) | bg[0],
    light,
    grid: light ? "rgba(0, 0, 0, 0.07)" : "rgba(5, 6, 9, 0.94)",
    vignette: light ? "rgba(0,0,0,0.08)" : "rgba(0,0,0,0.55)",
  };
}

/** The page's background color, or null while it is transparent or unreadable. */
function pageBackground(): RGB | null {
  const parts = getComputedStyle(document.body).backgroundColor.match(/[\d.]+/g);
  if (!parts || parts.length < 3 || (parts.length > 3 && Number(parts[3]) === 0)) return null;
  return [Number(parts[0]), Number(parts[1]), Number(parts[2])];
}
const FONT = 'ui-monospace, "Cascadia Code", Consolas, monospace';

const KOI = {
  radius: 13,
  count: 8, // on a 1440×900 window; scaled with the window's area
  bokehCount: 2,
  speed: 4.4,
  turn: 1.1,
  phaseRate: 5,
  retarget: [2.5, 6] as const,
  direction: -Math.PI / 2,
  spread: 0.9,
  trail: { chars: "~-~=", color: [150, 175, 210] as RGB, life: 1.8, at: [-10, 0] as const },
  variants: [
    { base: [236, 232, 226], patch: [214, 48, 36], thr: 0.5 },
    { base: [236, 232, 226], patch: [205, 45, 35], thr: 0.55, dark: [30, 30, 34] },
    { base: [244, 196, 44], patch: [250, 150, 30], thr: 0.72 },
    { base: [240, 118, 38], patch: [255, 172, 72], thr: 0.68 },
    { base: [214, 220, 228], patch: [176, 186, 202], thr: 0.6 },
  ] as Palette[],
};

const TUNE = { size: 1, depth: 0.6, sway: 0.5, cell: 9, reach: 220 };
const MAX_DPR = 2;
const FRAME_MS = 1000 / 30;

// Sampler output, reused to avoid allocations.
const out = { r: 0, g: 0, b: 0, a: 1 };

function hit(c: RGB, a = 1, k = 1) {
  out.r = c[0] * k;
  out.g = c[1] * k;
  out.b = c[2] * k;
  out.a = a;
  return true;
}

/** Is cell (u, v) part of this koi? u points the way it faces, v is sideways. */
function sampleKoi(u: number, v: number, e: Koi) {
  if (u < -12.6 || u > 8.4) return false;
  const P = e.pal;
  const tw = clamp((8 - u) / 20, 0, 1);
  const vv = v - e.amp * Math.sin(e.phase - u * 0.34) * tw * tw * 1.6;
  const av = Math.abs(vv);
  let hw = 0;
  if (u > 3.6) hw = 3.0 * Math.sqrt(Math.max(0, 1 - sq((u - 3.6) / 4.7)));
  else if (u > -8) hw = 0.75 + 2.25 * Math.pow((u + 8) / 11.6, 1.25);
  if (av < hw) {
    if (u > 5.5 && u < 6.9 && av > hw - 1.15 && av < hw - 0.2) return hit([22, 22, 26]); // eyes
    const n = vnoise(u * 0.3 + e.seed * 7, vv * 0.42, e.seed);
    let c = n > P.thr ? P.patch : P.base;
    if (P.dark && vnoise(u * 0.45, vv * 0.5 + 9, e.seed + 3) > 0.68) c = P.dark;
    const k = hw - av < 0.65 ? 0.78 : av < 0.5 ? 1.05 : 1;
    return hit(c, 1, k);
  }
  const fin = mix(P.base, WHITE, 0.25);
  if (u > 0.2 && u < 3.4 && ell(u + (av - hw) * 0.45, av, 1.6, hw + 1.1, 1.3, 1.3) < 1) return hit(fin, 0.55);
  if (u <= -7.4) {
    const t = -7.4 - u;
    const fw = 0.55 + t * 0.72;
    if (av < fw && !(t > 3.7 && av < (t - 3.7) * 1.1)) return hit(fin, 0.62); // tail
  }
  return false;
}

// ---------- the pond ----------

export function createPond(world: HTMLCanvasElement, bokehCanvas: HTMLCanvasElement): Pond {
  const ctx = world.getContext("2d", { alpha: false });
  const bctx = bokehCanvas.getContext("2d");
  const lo = document.createElement("canvas");
  const blo = document.createElement("canvas");
  const overlay = document.createElement("canvas");
  const loCtx = lo.getContext("2d");
  const bloCtx = blo.getContext("2d");
  if (!ctx || !bctx || !loCtx || !bloCtx) return { start() {}, stop() {}, still() {}, resize() {}, feed() {} };

  const R = {
    dpr: 1,
    W: 0,
    H: 0,
    cell: 9,
    cols: 0,
    rows: 0,
    line: 1,
    img: null as ImageData | null,
    buf: new Uint32Array(0),
    bimg: null as ImageData | null,
    bbuf: new Uint32Array(0),
    occ: new Int16Array(0),
    tLife: new Float32Array(0),
    tChar: new Uint8Array(0),
    font: "",
  };

  let entities: Koi[] = [];
  let bokehs: Koi[] = [];
  let seedCounter = 1;
  let simTime = 0;
  const foods: Food[] = [];
  const ripples: Ripple[] = [];
  let raf = 0;
  let last = 0;
  let W = water(pageBackground() ?? [15, 17, 20]);
  let framesSinceColorCheck = 0;

  /** Follow a theme change (checked about every 2 seconds, and on resize). */
  function syncWater() {
    const bg = pageBackground();
    if (!bg || bg.every((c, i) => c === W.bg[i])) return;
    W = water(bg);
    drawOverlay();
  }

  const ink = (c: RGB): RGB => (W.light ? mix(c, DEEP, 0.55) : c);

  function resize() {
    R.dpr = Math.min(window.devicePixelRatio || 1, MAX_DPR);
    R.W = Math.max(1, Math.round(window.innerWidth * R.dpr));
    R.H = Math.max(1, Math.round(window.innerHeight * R.dpr));
    R.cell = Math.max(4, Math.round(TUNE.cell * R.dpr));
    R.line = Math.max(1, Math.round(R.dpr));
    R.cols = Math.ceil(R.W / R.cell) + 1;
    R.rows = Math.ceil(R.H / R.cell) + 1;

    for (const c of [world, bokehCanvas]) {
      c.width = R.W;
      c.height = R.H;
    }
    lo.width = blo.width = R.cols;
    lo.height = blo.height = R.rows;
    R.img = loCtx!.createImageData(R.cols, R.rows);
    R.buf = new Uint32Array(R.img.data.buffer);
    R.bimg = bloCtx!.createImageData(R.cols, R.rows);
    R.bbuf = new Uint32Array(R.bimg.data.buffer);

    const n = R.cols * R.rows;
    R.occ = new Int16Array(n);
    R.tLife = new Float32Array(n);
    R.tChar = new Uint8Array(n);
    R.font = `600 ${Math.round(R.cell * 1.02)}px ${FONT}`;
    W = water(pageBackground() ?? W.bg);
    drawOverlay();
    syncPopulation(entities.length === 0);
  }

  /** The dark grid lines between cells, and a soft vignette. */
  function drawOverlay() {
    overlay.width = R.W;
    overlay.height = R.H;
    const g = overlay.getContext("2d");
    if (!g) return;
    g.clearRect(0, 0, R.W, R.H);
    g.fillStyle = W.grid;
    for (let i = 0; i <= R.cols; i++) g.fillRect(i * R.cell, 0, R.line, R.H);
    for (let j = 0; j <= R.rows; j++) g.fillRect(0, j * R.cell, R.W, R.line);
    const rg = g.createRadialGradient(
      R.W / 2,
      R.H * 0.45,
      Math.min(R.W, R.H) * 0.2,
      R.W / 2,
      R.H * 0.5,
      Math.hypot(R.W, R.H) * 0.62,
    );
    rg.addColorStop(0, "rgba(0,0,0,0)");
    rg.addColorStop(1, W.vignette);
    g.fillStyle = rg;
    g.fillRect(0, 0, R.W, R.H);
  }

  function scaleFor(e: Koi) {
    const far = 1 - TUNE.depth * 0.62;
    return TUNE.size * lerp(far, 1.12, e.z) * (e.bokeh ? 1.7 : 1);
  }

  function makeKoi(opts: { bokeh?: boolean; z?: number; fade?: number } = {}): Koi {
    const heading = KOI.direction + rand(-1, 1) * Math.PI * KOI.spread;
    return {
      x: rand(0, R.W),
      y: rand(0, R.H),
      z: opts.z ?? Math.pow(Math.random(), 0.85),
      seed: (seedCounter++ * 2654435761) >>> 16,
      pal: pick(KOI.variants),
      phase: rand(0, TAU),
      rateMul: rand(0.85, 1.15),
      speedMul: rand(0.75, 1.25),
      amp: 1.3 * (0.35 + TUNE.sway),
      heading,
      target: heading,
      retargetAt: 0,
      nextBite: 0,
      fade: opts.fade ?? 0,
      leaving: false,
      bokeh: !!opts.bokeh,
      lastTrail: -1,
    };
  }

  function syncPopulation(initial: boolean) {
    const area = (window.innerWidth * window.innerHeight) / (1440 * 900);
    const want = Math.max(1, Math.round(KOI.count * clamp(area, 0.35, 2.2)));
    const live = entities.filter((e) => !e.leaving);
    for (let i = live.length; i < want; i++) entities.push(makeKoi({ fade: initial ? 1 : 0 }));
    live.slice(want).forEach((e) => (e.leaving = true));
    for (let i = bokehs.length; i < KOI.bokehCount; i++) bokehs.push(makeKoi({ bokeh: true, z: 1, fade: initial ? 1 : 0 }));
  }

  function addRipple(x: number, y: number, opts: Partial<Omit<Ripple, "x" | "y" | "age">> = {}) {
    ripples.push({
      x,
      y,
      age: 0,
      dur: opts.dur ?? 0.9,
      maxR: opts.maxR ?? 6,
      chars: opts.chars ?? "·",
      color: opts.color ?? [200, 210, 230],
    });
    if (ripples.length > 24) ripples.shift();
  }

  function feed(clientX: number, clientY: number) {
    const x = clientX * R.dpr;
    const y = clientY * R.dpr;
    const n = 6 + ((Math.random() * 4) | 0);
    for (let i = 0; i < n; i++) {
      const a = rand(0, TAU);
      const r = Math.sqrt(Math.random()) * 2.6 * R.cell;
      const s = rand(0.3, 1.2) * R.cell;
      foods.push({
        x: x + Math.cos(a) * r,
        y: y + Math.sin(a) * r,
        vx: Math.cos(a) * s,
        vy: Math.sin(a) * s,
        age: 0,
        life: rand(14, 18),
        tint: rand(0.85, 1.12),
        eaten: false,
      });
    }
    while (foods.length > 80) foods.shift();
    addRipple(x, y, { dur: 1.3, maxR: 7, chars: "~", color: [150, 185, 220] });
  }

  // ---------- simulation ----------

  function step(dt: number) {
    simTime += dt;
    const t = simTime;
    const reachPx = TUNE.reach * R.dpr;

    // pellets drift apart a little, then sit and slowly dissolve
    for (const f of foods) {
      f.age += dt;
      f.x += f.vx * dt;
      f.y += f.vy * dt;
      f.vx *= Math.pow(0.12, dt);
      f.vy *= Math.pow(0.12, dt);
    }
    for (let i = foods.length - 1; i >= 0; i--) if (foods[i].age > foods[i].life || foods[i].eaten) foods.splice(i, 1);

    for (const r of ripples) r.age += dt;
    while (ripples.length && ripples[0].age > ripples[0].dur) ripples.shift();

    for (const e of entities.concat(bokehs)) {
      e.fade = e.leaving ? Math.max(0, e.fade - dt / 0.6) : Math.min(1, e.fade + dt / 0.9);
      e.phase += dt * KOI.phaseRate * e.rateMul;

      // where does it want to go?
      if (t >= e.retargetAt) {
        e.target = KOI.direction + rand(-1, 1) * Math.PI * KOI.spread;
        e.retargetAt = t + rand(KOI.retarget[0], KOI.retarget[1]);
      }

      let dx = Math.cos(e.target);
      let dy = Math.sin(e.target);
      const k = scaleFor(e);
      const reach = KOI.radius * k * R.cell;
      let boost = 1;
      let turnMul = 1;
      let crowd = 1.6;

      // find the nearest pellet in range and go for it
      if (foods.length && !e.bokeh && !e.leaving) {
        const hx = e.x + Math.cos(e.heading) * 6.5 * k * R.cell;
        const hy = e.y + Math.sin(e.heading) * 6.5 * k * R.cell;
        // close koi rush in; koi further out notice more slowly and drift over
        let best: Food | null = null;
        let bestD = reachPx * 2.6;
        for (const f of foods) {
          if (f.eaten) continue;
          const d = Math.hypot(f.x - hx, f.y - hy);
          if (d < bestD) {
            bestD = d;
            best = f;
          }
        }
        if (best) {
          const close = clamp(1 - bestD / reachPx, 0, 1);
          const far = bestD > reachPx;
          const pull = far ? 2.2 : 3 + 5 * close;
          dx += ((best.x - hx) / (bestD || 1)) * pull;
          dy += ((best.y - hy) / (bestD || 1)) * pull;
          boost = far ? 3.2 : 3.6 + 3.0 * close;
          turnMul = far ? 2.2 : 2.6 + 3.5 * close;
          crowd = far ? 0.8 : 0.35;
          if (bestD < 3.5 * k * R.cell) boost *= 0.45;
          if (bestD < (1.3 * k + 0.8) * R.cell && best.age > 0.4 && t >= e.nextBite) {
            best.eaten = true;
            e.nextBite = t + rand(0.5, 0.9);
            addRipple(best.x, best.y, { dur: 0.7, maxR: 2.5, chars: "°", color: [170, 200, 230] });
            e.retargetAt = t + rand(0.4, 1.4);
          }
        }
      }

      // keep a little distance from koi at a similar depth
      if (!e.bokeh) {
        for (const o of entities) {
          if (o === e || o.leaving || Math.abs(o.z - e.z) > 0.35) continue;
          const ox = e.x - o.x;
          const oy = e.y - o.y;
          const d = Math.hypot(ox, oy);
          const lim = (reach + KOI.radius * scaleFor(o) * R.cell) * 0.75;
          if (d > 0 && d < lim) {
            const w = (1 - d / lim) * crowd;
            dx += (ox / d) * w;
            dy += (oy / d) * w;
          }
        }
      }

      const turn = KOI.turn * turnMul * dt;
      e.heading += clamp(angleDiff(Math.atan2(dy, dx), e.heading), -turn, turn);

      const parallax = e.bokeh ? 0.55 : 0.55 + 0.45 * e.z;
      const v = KOI.speed * e.speedMul * parallax * boost * R.cell * k * 0.6;
      e.x += Math.cos(e.heading) * v * dt;
      e.y += Math.sin(e.heading) * v * dt;

      // wrap around, re-entering at a fresh spot along the far edge
      const m = reach + 4 * R.cell;
      if (e.x < -m) {
        e.x = R.W + m;
        e.y = rand(0, R.H);
      } else if (e.x > R.W + m) {
        e.x = -m;
        e.y = rand(0, R.H);
      }
      if (e.y < -m) {
        e.y = R.H + m;
        e.x = rand(0, R.W);
      } else if (e.y > R.H + m) {
        e.y = -m;
        e.x = rand(0, R.W);
      }
    }

    entities = entities.filter((e) => !(e.leaving && e.fade <= 0));
  }

  // ---------- drawing ----------

  function rasterize(e: Koi, order: number, buf: Uint32Array, transparentBg: boolean) {
    const k = scaleFor(e);
    const cx = e.x / R.cell;
    const cy = e.y / R.cell;
    const rad = KOI.radius * k;
    const i0 = Math.max(0, Math.floor(cx - rad));
    const i1 = Math.min(R.cols - 1, Math.ceil(cx + rad));
    const j0 = Math.max(0, Math.floor(cy - rad));
    const j1 = Math.min(R.rows - 1, Math.ceil(cy + rad));
    if (i0 > i1 || j0 > j1) return;

    const cs = Math.cos(e.heading) / k;
    const sn = Math.sin(e.heading) / k;
    const bright = e.bokeh ? 1 : lerp(0.38, 1, e.z);
    const cols = R.cols;
    const occ = R.occ;

    for (let j = j0; j <= j1; j++) {
      const dy = j + 0.5 - cy;
      for (let i = i0; i <= i1; i++) {
        const dx = i + 0.5 - cx;
        const u = dx * cs + dy * sn;
        const v = -dx * sn + dy * cs;
        if (!sampleKoi(u, v, e)) continue;
        const idx = j * cols + i;
        const a = out.a * e.fade;
        if (a <= 0.01) continue;

        const jit = 0.86 + 0.28 * hash2(i, j, e.seed);
        let r = out.r * jit;
        let g = out.g * jit;
        let b = out.b * jit;

        if (transparentBg) {
          const al = clamp(a * 255, 0, 255) | 0;
          buf[idx] = (al << 24) | (clamp(b, 0, 255) << 16) | (clamp(g, 0, 255) << 8) | clamp(r, 0, 255);
          continue;
        }

        const p = buf[idx];
        const t = a * bright;
        r = clamp(lerp(p & 255, r, t), 0, 255) | 0;
        g = clamp(lerp((p >>> 8) & 255, g, t), 0, 255) | 0;
        b = clamp(lerp((p >>> 16) & 255, b, t), 0, 255) | 0;
        buf[idx] = (255 << 24) | (b << 16) | (g << 8) | r;
        if (a > 0.5) occ[idx] = order;
      }
    }
  }

  function emitTrail(e: Koi) {
    if (e.bokeh || e.fade < 0.5) return;
    const k = scaleFor(e);
    const c = Math.cos(e.heading);
    const s = Math.sin(e.heading);
    const [tu, tv] = KOI.trail.at;
    const i = Math.floor(e.x / R.cell + (tu * c - tv * s) * k);
    const j = Math.floor(e.y / R.cell + (tu * s + tv * c) * k);
    if (i < 0 || j < 0 || i >= R.cols || j >= R.rows) return;
    const idx = j * R.cols + i;
    if (idx === e.lastTrail) return;
    e.lastTrail = idx;
    if (Math.random() > 0.75) return;
    R.tLife[idx] = lerp(0.35, 0.9, e.z);
    R.tChar[idx] = (Math.random() * KOI.trail.chars.length) | 0;
  }

  // pellets float on the surface, so they sit above the koi
  function drawFood(buf: Uint32Array) {
    for (const f of foods) {
      const i = Math.floor(f.x / R.cell);
      const j = Math.floor(f.y / R.cell);
      if (i < 0 || j < 0 || i >= R.cols || j >= R.rows) continue;
      const a = clamp(f.age / 0.18, 0, 1) * clamp((f.life - f.age) / 2.5, 0, 1);
      if (a <= 0.02) continue;
      const idx = j * R.cols + i;
      const p = buf[idx];
      const r = clamp(lerp(p & 255, FOOD[0] * f.tint, a), 0, 255) | 0;
      const g = clamp(lerp((p >>> 8) & 255, FOOD[1] * f.tint, a), 0, 255) | 0;
      const b = clamp(lerp((p >>> 16) & 255, FOOD[2] * f.tint, a), 0, 255) | 0;
      buf[idx] = (255 << 24) | (b << 16) | (g << 8) | r;
      R.occ[idx] = 32000;
    }
  }

  function drawRipples(half: number) {
    for (const rp of ripples) {
      const p = clamp(rp.age / rp.dur, 0, 1);
      const radius = 0.6 + rp.maxR * (1 - Math.pow(1 - p, 2.2));
      const alpha = Math.pow(1 - p, 1.3) * 0.8;
      if (alpha <= 0.02) continue;
      const ci = rp.x / R.cell;
      const cj = rp.y / R.cell;
      const n = Math.max(8, Math.ceil(TAU * radius * 1.15));
      const seen = new Set<number>();
      const c = ink(rp.color);
      ctx!.fillStyle = `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${alpha.toFixed(3)})`;
      for (let q = 0; q < n; q++) {
        const a = (q / n) * TAU;
        const i = Math.floor(ci + Math.cos(a) * radius);
        const j = Math.floor(cj + Math.sin(a) * radius);
        const key = i * 65536 + j;
        if (seen.has(key) || i < 0 || j < 0 || i >= R.cols || j >= R.rows) continue;
        seen.add(key);
        ctx!.fillText(rp.chars[q % rp.chars.length], i * R.cell + half, j * R.cell + half);
      }
    }
  }

  function render(dt: number) {
    if (!R.img || !R.bimg) return;
    const buf = R.buf;
    buf.fill(W.packed);
    R.occ.fill(-1);

    const sorted = entities.slice().sort((a, b) => a.z - b.z);
    for (let n = 0; n < sorted.length; n++) {
      rasterize(sorted[n], n, buf, false);
      if (dt > 0) emitTrail(sorted[n]);
    }
    drawFood(buf);

    loCtx!.putImageData(R.img, 0, 0);
    ctx!.imageSmoothingEnabled = false;
    ctx!.drawImage(lo, 0, 0, R.cols * R.cell, R.rows * R.cell);
    ctx!.drawImage(overlay, 0, 0);

    ctx!.font = R.font;
    ctx!.textAlign = "center";
    ctx!.textBaseline = "middle";
    const half = R.cell / 2 + R.line / 2;

    // trails fade out underneath the koi
    const { chars, life: trailLife } = KOI.trail;
    const color = ink(KOI.trail.color);
    const life = R.tLife;
    const decay = dt / trailLife;
    for (let idx = 0; idx < life.length; idx++) {
      const l = life[idx];
      if (l <= 0) continue;
      const nl = l - decay;
      life[idx] = nl;
      if (nl <= 0.02 || R.occ[idx] >= 0) continue;
      ctx!.fillStyle = `rgba(${color[0]},${color[1]},${color[2]},${(nl * 0.55).toFixed(3)})`;
      ctx!.fillText(chars[R.tChar[idx] % chars.length], (idx % R.cols) * R.cell + half, ((idx / R.cols) | 0) * R.cell + half);
    }

    drawRipples(half);

    // out-of-focus koi close to the camera
    bctx!.clearRect(0, 0, R.W, R.H);
    R.bbuf.fill(0);
    for (const b of bokehs) rasterize(b, 0, R.bbuf, true);
    bloCtx!.putImageData(R.bimg, 0, 0);
    bctx!.imageSmoothingEnabled = false;
    bctx!.drawImage(blo, 0, 0, R.cols * R.cell, R.rows * R.cell);
  }

  function frame(now: number) {
    raf = requestAnimationFrame(frame);
    if (last && now - last < FRAME_MS - 2) return; // about 30 frames a second is plenty for a background
    const dt = last ? clamp((now - last) / 1000, 0, 0.05) : 0.016;
    last = now;
    if (++framesSinceColorCheck >= 60) {
      framesSinceColorCheck = 0;
      syncWater();
    }
    step(dt);
    render(dt);
  }

  resize();

  return {
    start() {
      if (raf) return;
      last = 0;
      render(0); // show the pond right away, not only from the first animation frame
      raf = requestAnimationFrame(frame);
    },
    stop() {
      cancelAnimationFrame(raf);
      raf = 0;
    },
    still() {
      syncWater();
      render(0);
    },
    resize() {
      resize();
      if (!raf) render(0);
    },
    feed,
  };
}
