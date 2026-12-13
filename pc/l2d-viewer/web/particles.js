// Particle player for Unity particle systems (Shuriken) exported by unity_particles.py: the Sky title's cherry petals,
// light rays and haze. Own code, written from the module data the exporter writes; it runs the subset those systems
// use: rate and burst emission, box / cone / sphere shapes, start values (constant, curve, random between two),
// gravity, velocity over lifetime, limit velocity (dampen), size, rotation and colour over lifetime, texture sheet
// frames, billboard and stretched billboard quads, prewarm and simulation speed. Positions are canvas units, y up
// (the scene's units); one Unity world unit is `world` canvas units.
import { loadTexture } from "./spine.js";

const GRAVITY = 9.81;

// ---------------------------------------------------------------------------------------------- curves
function hermite(keys, t) {
  if (!keys || !keys.length) return 0;
  if (t <= keys[0][0]) return keys[0][1];
  const last = keys[keys.length - 1];
  if (t >= last[0]) return last[1];
  for (let i = 0; i < keys.length - 1; i++) {
    const a = keys[i], b = keys[i + 1];
    if (t > b[0]) continue;
    const dt = b[0] - a[0];
    if (dt <= 0) return b[1];
    const s = (t - a[0]) / dt, s2 = s * s, s3 = s2 * s;
    return (2 * s3 - 3 * s2 + 1) * a[1] + (s3 - 2 * s2 + s) * a[3] * dt + (-2 * s3 + 3 * s2) * b[1] + (s3 - s2) * b[2] * dt;
  }
  return last[1];
}

// MinMaxCurve: 0 constant, 1 curve, 2 random between two curves, 3 random between two constants; r = the particle's
// fixed random for this value
export function evalCurve(c, t, r) {
  if (!c) return 0;
  switch (c.m) {
    case 1: return c.s * hermite(c.c, t);
    case 2: { const a = hermite(c.d, t), b = hermite(c.c, t); return c.s * (a + (b - a) * r); }
    case 3: return c.n + (c.s - c.n) * r;
    default: return c.s;
  }
}

function evalGrad(g, t) {
  const out = [1, 1, 1, 1];
  const ck = g.c, ak = g.a;
  const pick = (keys, n) => {
    if (!keys.length) return null;
    if (t <= keys[0][0]) return keys[0].slice(1);
    for (let i = 0; i < keys.length - 1; i++) {
      const a = keys[i], b = keys[i + 1];
      if (t <= b[0]) {
        if (g.fixed) return b.slice(1);
        const s = b[0] > a[0] ? (t - a[0]) / (b[0] - a[0]) : 1;
        return a.slice(1).map((v, j) => v + (b[j + 1] - v) * s);
      }
    }
    return keys[keys.length - 1].slice(1, 1 + n);
  };
  const c = pick(ck, 3), a = pick(ak, 1);
  if (c) { out[0] = c[0]; out[1] = c[1]; out[2] = c[2]; }
  if (a) out[3] = a[0];
  return out;
}

// MinMaxGradient: 0 colour, 1 gradient, 2 random between two colours, 3 random between two gradients, 4 random colour
export function evalGradient(g, t, r) {
  if (!g) return [1, 1, 1, 1];
  switch (g.m) {
    case 1: return evalGrad(g.g, t);
    case 2: return g.a.map((v, i) => g.b[i] + (v - g.b[i]) * r);
    case 3: { const a = evalGrad(g.h, t), b = evalGrad(g.g, t); return b.map((v, i) => a[i] + (v - a[i]) * r); }
    case 4: return evalGrad(g.g, r);
    default: return g.a.slice();
  }
}

// --------------------------------------------------------------------------------------------- vectors
function qrot(q, v) {
  const [x, y, z, w] = q, [vx, vy, vz] = v;
  const tx = 2 * (y * vz - z * vy), ty = 2 * (z * vx - x * vz), tz = 2 * (x * vy - y * vx);
  return [vx + w * tx + (y * tz - z * ty), vy + w * ty + (z * tx - x * tz), vz + w * tz + (x * ty - y * tx)];
}
const qinv = (q) => [-q[0], -q[1], -q[2], q[3]];
function eulerQ(e) {   // Unity euler degrees (z, then x, then y)
  const ax = (a, d) => { const h = (d * Math.PI) / 360, s = Math.sin(h); return [a[0] * s, a[1] * s, a[2] * s, Math.cos(h)]; };
  const mul = (a, b) => [a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1], a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0],
    a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3], a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2]];
  return mul(mul(ax([0, 1, 0], e[1]), ax([1, 0, 0], e[0])), ax([0, 0, 1], e[2]));
}

// small seeded random (mulberry32), so a system looks the same each time it opens
function rng(seed) {
  let a = seed >>> 0 || 0x9e3779b9;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// ---------------------------------------------------------------------------------------------- system
export class ParticleSystem {
  constructor(def, world, tex, seed) {
    this.d = def;
    this.tex = tex;
    this.seed = seed;
    this.rand = rng(seed);
    this.parts = [];
    this.time = 0;          // system time (simulation seconds) since start
    this.emitAcc = 0;
    this.burstDone = new Map();
    // units: the simulation runs in "sim units"; canvas = pos + rot * (K * p)
    const chain = def.scale[0];       // canvas units per local unit (the transform chain up to the scene root)
    if (def.scaling === 0) { this.K = chain; this.shapeK = 1; }                       // hierarchy: all scaled
    else if (def.scaling === 1) { this.K = def.ownScale[0] * world; this.shapeK = 1; } // local: own scale only
    else { this.K = world; this.shapeK = chain / world; }                              // shape: only the emitter shape
    this.world = world;
    this.q = def.rot;
    this.qi = qinv(def.rot);
    // gravity is a world-space pull; in the system's local, unscaled sim units
    this.gravity = qrot(this.qi, [0, -GRAVITY * world / this.K, 0]);
    this.shapeQ = eulerQ(def.shape.rot);
    this.blend = def.render.blend === "add" ? 1 : def.render.blend === "mul" ? 2 : 0;
    this.stopped = false;
    if (def.prewarm && def.loop) {
      const step = 1 / 30;
      for (let t = 0; t < def.duration; t += step) this.simulate(step);
      this.time = 0;
      this.burstDone.clear();
    }
  }

  reset() {
    this.parts = [];
    this.time = 0;
    this.emitAcc = 0;
    this.burstDone.clear();
    this.stopped = false;
  }

  // Periodic mode, for a loop video: every `frames` frames of 1/fps s the emission repeats with the same random
  // numbers and the same whole count, so once every particle alive was born in this mode, frame k + frames equals
  // frame k. The particle cap would tie each birth to the deaths before it (no repeat); in its place the rate is
  // lowered to what the cap lets live at once (cap / mean lifetime). Prewarm is left out: the warm-up takes its place.
  setPeriod(frames, fps) {
    this.reset();
    this.periodic = { N: frames, fps, k: 0, seed: this.seed };
  }

  // real seconds after which every particle alive was born in periodic mode
  maxLife() {
    const l = this.d.init.life;
    return (l.m === 3 ? Math.max(l.s, l.n) : l.m === 0 ? l.s : Math.max(l.s, ...(l.c || []).map((k) => k[1] * l.s))) / Math.max(1e-3, this.d.speed);
  }

  tickPeriodic() {
    const P = this.periodic, d = this.d, i = P.k % P.N;
    const span = (P.N / P.fps) * d.speed;           // simulation seconds in one period
    const l = d.init.life, mean = l.m === 3 ? (l.s + l.n) / 2 : l.s;
    const rate = Math.min(evalCurve(d.rate, 0, 0.5), mean > 0 ? d.init.max / mean : Infinity);
    const total = Math.round(rate * span);
    let n = Math.floor((total * (i + 1)) / P.N) - Math.floor((total * i) / P.N);
    const t0 = (i / P.fps) * d.speed, t1 = ((i + 1) / P.fps) * d.speed;
    for (const b of d.bursts) {
      for (let at = b.t; at < span && d.duration > 0; at += d.duration) {
        for (let c = 0; c < Math.max(1, b.cycles); c++) {
          const tb = at + c * b.every;
          if (tb >= t0 && tb < t1) n += Math.round(evalCurve(b.n, 0, 0.5));
        }
      }
    }
    // each emission slot of the period has its own random numbers
    for (let j = 0; j < n; j++) { this.rand = rng(P.seed * 31 + i * 1031 + j * 7 + 1); this.emit(true); }
    this.simulate(1 / P.fps * d.speed, true);
    P.k++;
  }

  update(dt) {
    if (this.periodic) { this.tickPeriodic(); return; }
    let left = Math.max(0, dt) * this.d.speed;
    while (left > 1e-6) {             // fixed small steps keep the dampen and gravity stable on a slow frame
      const step = Math.min(left, 1 / 30);
      this.simulate(step);
      left -= step;
    }
  }

  simulate(dt, noEmit = false) {
    const d = this.d;
    const t0 = this.time;
    this.time += dt;
    if (!d.loop && this.time > d.duration) this.stopped = true;
    if (!this.stopped && !noEmit) {
      const cyc = d.duration > 0 ? (t0 % d.duration) / d.duration : 0;
      const rate = evalCurve(d.rate, cyc, this.rand());
      this.emitAcc += rate * dt;
      while (this.emitAcc >= 1) { this.emitAcc -= 1; this.emit(); }
      for (let i = 0; i < d.bursts.length; i++) {
        const b = d.bursts[i];
        const cycle = d.duration > 0 ? Math.floor(this.time / d.duration) : 0;
        const local = this.time - cycle * d.duration;
        for (let k = 0; k < Math.max(1, b.cycles); k++) {
          const at = b.t + k * b.every, key = i + ":" + k + ":" + cycle;
          if (local >= at && !this.burstDone.has(key)) {
            this.burstDone.set(key, true);
            if (this.rand() <= b.p) {
              const n = Math.round(evalCurve(b.n, 0, this.rand()));
              for (let j = 0; j < n; j++) this.emit();
            }
          }
        }
      }
      if (this.burstDone.size > 256) this.burstDone.clear();
    }
    const m = d.mods;
    const alive = [];
    for (const p of this.parts) {
      p.age += dt;
      if (p.age >= p.life) continue;
      const a = p.age / p.life;
      // gravity
      if (p.grav) { p.v[0] += this.gravity[0] * p.grav * dt; p.v[1] += this.gravity[1] * p.grav * dt; p.v[2] += this.gravity[2] * p.grav * dt; }
      // limit velocity: the part over the limit shrinks by `dampen` each 1/30 s
      if (m.limit) {
        const lim = evalCurve(m.limit.mag, a, p.r[4]);
        const sp = Math.hypot(p.v[0], p.v[1], p.v[2]);
        if (sp > lim && sp > 0) {
          const keep = Math.pow(1 - m.limit.dampen, dt * 30);
          const ns = lim + (sp - lim) * keep;
          p.v[0] *= ns / sp; p.v[1] *= ns / sp; p.v[2] *= ns / sp;
        }
      }
      let vx = p.v[0], vy = p.v[1], vz = p.v[2];
      if (m.vel) {
        let ax = evalCurve(m.vel.x, a, p.r[5]), ay = evalCurve(m.vel.y, a, p.r[5]), az = evalCurve(m.vel.z, a, p.r[5]);
        if (m.vel.world) [ax, ay, az] = qrot(this.qi, [ax * this.world / this.K, ay * this.world / this.K, az * this.world / this.K]);
        const k = evalCurve(m.vel.mod, a, p.r[5]);
        vx += ax * k; vy += ay * k; vz += az * k;
      }
      if (m.force) {
        let fx = evalCurve(m.force.x, a, p.r[6]), fy = evalCurve(m.force.y, a, p.r[6]), fz = evalCurve(m.force.z, a, p.r[6]);
        if (m.force.world) [fx, fy, fz] = qrot(this.qi, [fx * this.world / this.K, fy * this.world / this.K, fz * this.world / this.K]);
        p.v[0] += fx * dt; p.v[1] += fy * dt; p.v[2] += fz * dt;
      }
      p.p[0] += vx * dt; p.p[1] += vy * dt; p.p[2] += vz * dt;
      p.vis = [vx, vy, vz];
      if (m.rot) p.rot += evalCurve(m.rot, a, p.r[7]) * p.spin * dt;
      alive.push(p);
    }
    this.parts = alive;
  }

  emit(uncapped = false) {
    const d = this.d;
    if (!uncapped && this.parts.length >= d.init.max) return;
    const R = this.rand, r = [R(), R(), R(), R(), R(), R(), R(), R(), R(), R(), R()];
    const [pos, dir] = this.shapePoint(R);
    const speed = evalCurve(d.init.speed, 0, r[0]);
    const life = Math.max(0.01, evalCurve(d.init.life, 0, r[1]));
    const sx = evalCurve(d.init.size, 0, r[2]);
    const sy = d.init.size3D ? evalCurve(d.init.sizeY, 0, r[2]) : sx;
    const flip = R() < d.init.flip ? -1 : 1;
    this.parts.push({
      age: 0, life, p: pos, v: [dir[0] * speed, dir[1] * speed, dir[2] * speed], vis: [0, 0, 0],
      sx, sy, rot: evalCurve(d.init.rot, 0, r[3]) * flip, spin: flip,
      color: evalGradient(d.init.color, R(), r[8]), grav: evalCurve(d.init.gravity, 0, r[9]), r,
      frame0: Math.floor(R() * 1e6),
    });
  }

  // a spawn point and direction in sim units, from the shape module (box, cone, sphere; others as a cone)
  shapePoint(R) {
    const s = this.d.shape;
    let p, dir;
    if (!s.on) { p = [0, 0, 0]; dir = [0, 0, 1]; }
    else if (s.type === 5 || s.type === 15 || s.type === 16) {            // box: volume, emits along +Z
      p = [(R() - 0.5) * s.scale[0], (R() - 0.5) * s.scale[1], (R() - 0.5) * s.scale[2]];
      dir = [0, 0, 1];
    } else if (s.type <= 3) {                                               // sphere / hemisphere
      const u = R() * 2 - 1, th = R() * Math.PI * 2, rr = s.radius * Math.cbrt(1 - R() * s.thick);
      const sq = Math.sqrt(1 - u * u);
      dir = [sq * Math.cos(th), sq * Math.sin(th), s.type >= 2 ? Math.abs(u) : u];
      p = [dir[0] * rr * s.scale[0], dir[1] * rr * s.scale[1], dir[2] * rr * s.scale[2]];
    } else {                                                                // cone (4, 7, 8, 9) and the rest
      const th = (R() * s.arc * Math.PI) / 180;
      const k = Math.sqrt(1 - R() * s.thick);                               // 0 centre .. 1 edge
      const ang = (s.angle * Math.PI) / 180;
      const cx = Math.cos(th), cy = Math.sin(th);
      p = [cx * k * s.radius * s.scale[0], cy * k * s.radius * s.scale[1], 0];
      const sa = Math.sin(ang * k), ca = Math.cos(ang * k);
      dir = [cx * sa, cy * sa, ca];
      if (s.type === 8 || s.type === 9) {                                   // cone volume: anywhere along its length
        const l = R() * s.length;
        p = [p[0] + dir[0] * l, p[1] + dir[1] * l, p[2] + dir[2] * l];
      }
    }
    if (s.randDir > 0 || s.sphDir > 0) {
      const u = R() * 2 - 1, th = R() * Math.PI * 2, sq = Math.sqrt(1 - u * u), rd = [sq * Math.cos(th), sq * Math.sin(th), u];
      const w = Math.max(s.randDir, s.sphDir);
      dir = dir.map((v, i) => v * (1 - w) + rd[i] * w);
      const n = Math.hypot(...dir) || 1;
      dir = dir.map((v) => v / n);
    }
    p = qrot(this.shapeQ, p);
    dir = qrot(this.shapeQ, dir);
    const k = this.shapeK;
    return [[(p[0] + s.pos[0]) * k, (p[1] + s.pos[1]) * k, (p[2] + s.pos[2]) * k], dir];
  }

  // canvas position of a sim point
  toCanvas(v) {
    const r = qrot(this.q, [v[0] * this.K, v[1] * this.K, v[2] * this.K]);
    return [this.d.pos[0] + r[0], this.d.pos[1] + r[1]];
  }

  draw(r) {
    const d = this.d, m = d.mods, rd = d.render, tint = rd.tint;
    if (!this.tex) return;
    const st = rd.st || [1, 1, 0, 0];
    for (const p of this.parts) {
      const a = p.age / p.life;
      let sx = p.sx, sy = p.sy;
      if (m.size) { const k = evalCurve(m.size.x, a, p.r[10]); sx *= k; sy *= m.size.sep ? evalCurve(m.size.y, a, p.r[10]) : k; }
      sx *= this.K; sy *= this.K;
      let c = p.color;
      if (m.color) { const g = evalGradient(m.color, a, p.r[8]); c = [c[0] * g[0], c[1] * g[1], c[2] * g[2], c[3] * g[3]]; }
      const light = [c[0] * tint[0], c[1] * tint[1], c[2] * tint[2], Math.min(1, c[3] * tint[3])];
      if (light[3] <= 0.002) continue;
      // texture sheet frame (Unity: frame 0 is the top left tile)
      let u0 = 0, v0 = 0, u1 = 1, v1 = 1;
      if (m.sheet) {
        const n = m.sheet.x * m.sheet.y;
        let f;
        if (m.sheet.frame.m === 3 || m.sheet.frame.m === 0) f = Math.floor(evalCurve(m.sheet.frame, 0, p.r[6]) * (m.sheet.type === 1 ? m.sheet.x : n) + 1e-6);
        else f = Math.floor(evalCurve(m.sheet.frame, (a * m.sheet.cycles) % 1, p.r[6]) * (m.sheet.type === 1 ? m.sheet.x : n));
        f = Math.max(0, Math.min(n - 1, f));
        if (m.sheet.type === 1) f = (m.sheet.randomRow ? (p.frame0 % m.sheet.y) : m.sheet.row) * m.sheet.x + Math.min(f, m.sheet.x - 1);
        const fx = f % m.sheet.x, fy = Math.floor(f / m.sheet.x);
        u0 = fx / m.sheet.x; u1 = (fx + 1) / m.sheet.x;
        v0 = fy / m.sheet.y; v1 = (fy + 1) / m.sheet.y;    // image rows: v 0 is the top
      }
      const U = (u) => u * st[0] + st[2], V = (v) => v * st[1] - st[3];
      const c0 = this.toCanvas(p.p);
      let verts;
      if (rd.mode === 1) {
        // stretched billboard: along the screen velocity, `len` times the size long (negative: ahead of the head)
        const vv = qrot(this.q, p.vis);
        let dx = vv[0], dy = vv[1];
        const n = Math.hypot(dx, dy);
        if (n < 1e-9) { dx = 1; dy = 0; } else { dx /= n; dy /= n; }
        const L = sx * rd.len + n * this.K * rd.vel;        // the length, from the head back along the velocity
        const W = (d.init.size3D ? sy : sx) / 2;
        const nx = -dy * W, ny = dx * W;
        const hx = c0[0], hy = c0[1], tx = c0[0] - dx * L, ty = c0[1] - dy * L;
        // u runs from the tail (0) to the head (1)
        verts = new Float32Array([tx - nx, ty - ny, tx + nx, ty + ny, hx + nx, hy + ny, hx - nx, hy - ny]);
        const uv = new Float32Array([U(u0), V(v1), U(u0), V(v0), U(u1), V(v0), U(u1), V(v1)]);
        r.draw(this.tex, verts, uv, QUAD, light, null, this.blend);
        continue;
      }
      const cs = Math.cos(-p.rot), sn = Math.sin(-p.rot), hx = sx / 2, hy = sy / 2;
      const pt = (x, y) => [c0[0] + x * cs - y * sn, c0[1] + x * sn + y * cs];
      const a0 = pt(-hx, -hy), a1 = pt(-hx, hy), a2 = pt(hx, hy), a3 = pt(hx, -hy);
      verts = new Float32Array([a0[0], a0[1], a1[0], a1[1], a2[0], a2[1], a3[0], a3[1]]);
      const uv = new Float32Array([U(u0), V(v1), U(u0), V(v0), U(u1), V(v0), U(u1), V(v1)]);
      r.draw(this.tex, verts, uv, QUAD, light, null, this.blend);
    }
  }
}

const QUAD = new Uint16Array([0, 1, 2, 2, 3, 0]);

// every system of one particles.json, grouped "back" (behind the Spine) and the rest (in front)
export class ParticleScene {
  static async load(gl, url, base) {
    const rep = await fetch(url).then((r) => r.json());
    const s = new ParticleScene();
    s.systems = [];
    const tex = new Map();
    let seed = 1;
    for (const def of rep.systems) {
      const f = def.render.tex;
      if (!tex.has(f)) tex.set(f, (await loadTexture(gl, base + encodeURIComponent(f))).tex);
      s.systems.push(new ParticleSystem(def, rep.world, tex.get(f), seed++ * 7919));
    }
    s.textures = [...tex.values()];
    return s;
  }

  update(dt) { for (const p of this.systems) p.update(dt); }
  setPeriod(frames, fps) { for (const p of this.systems) p.setPeriod(frames, fps); }
  warmupSeconds() { return Math.max(0, ...this.systems.map((p) => p.maxLife())); }
  reset() { for (const p of this.systems) p.reset(); }
  draw(r, group) {
    for (const p of this.systems) if ((p.d.group === "back") === (group === "back")) p.draw(r);
  }
  count() { return this.systems.reduce((n, p) => n + p.parts.length, 0); }
  release(gl) { for (const t of this.textures) gl.deleteTexture(t); this.textures = []; }
}
