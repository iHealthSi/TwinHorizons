// Player for the classic client's Live2D models (classic.py): base.json holds the meshes, each clip is a file of baked
// poses (classic_pose/Program.cs describes both). It offers the same calls as SpineModel (kind "spine": the page treats
// both alike); its layers are the meshes. Units: canvas pixels, y up.
// A clip file is loaded, and on the server baked, when the clip is first played: until it is there the model holds its
// pose and `loading` is true. The poses are finished, so there is no look-at and no physics switch.
import { Renderer, loadTexture } from "./spine.js";

const renderers = new WeakMap(), NOT_THERE = 0xffff, HEAD = 28;
const TURN_FADE = 0.3;                                  // seconds, where a clip whose end is another pose starts over
const smooth = (x) => x * x * (3 - 2 * x);

export function readClip(buffer) {
  const d = new DataView(buffer);
  if (buffer.byteLength < HEAD || d.getUint32(0, true) !== 0x32504c43) throw new Error("not a clip file");   // "CLP2"
  const meshes = d.getInt32(4, true), points = d.getInt32(8, true), frames = d.getInt32(12, true);
  const size = meshes * 4 + points * 4;
  if (buffer.byteLength !== HEAD + frames * size) throw new Error("the clip file is cut short");
  const c = { loops: d.getInt32(16, true) === 1, duration: d.getFloat32(20, true), scale: d.getFloat32(24, true), frames: [] };
  for (let f = 0, at = HEAD; f < frames; f++, at += size) {
    c.frames.push({ order: new Uint16Array(buffer, at, meshes), opacity: new Uint16Array(buffer, at + meshes * 2, meshes),
      points: new Int16Array(buffer, at + meshes * 4, points * 2) });
  }
  return c;
}

export class ClassicModel {
  static async load(gl, info) {
    const m = new ClassicModel();
    m.gl = gl;
    if (!renderers.has(gl)) renderers.set(gl, new Renderer(gl));
    m.r = renderers.get(gl);
    m.kind = "spine";
    m.format = "classic";
    m.base = info.base;
    const base = await fetch(info.base + "base.json").then((r) => r.json());
    m.height = base.canvas[1];
    m.size = { w: base.canvas[0], h: base.canvas[1] };
    let at = 0;
    m.meshes = base.meshes.map((x) => {
      const uv = new Float32Array(x.uv), mesh = { ...x, uv, idx: new Uint16Array(x.idx), at, verts: new Float32Array(uv.length) };
      at += uv.length;
      return mesh;
    });
    m.total = at;
    m.textures = [];
    for (const p of info.extract.pages) m.textures.push((await loadTexture(gl, info.base + p)).tex);
    m.motions = info.clips;
    m.motionMeta = Object.fromEntries(Object.entries(info.clips).map(([n, c]) => [n, { duration: c.duration }]));
    m.slotIds = m.drawableIds = m.meshes.map((x) => x.id);
    m.hidden = new Set();
    m.look = {}; m.extra = {}; m.physicsOn = true;
    m.files = new Map();
    m.loading = false;
    const first = info.extract.stand;
    m.cur = { clip: first, t: 0, from: null, fade: 0, age: 0 };
    m.showing = null;
    await m.ready(first);
    m.pose();
    return m;
  }

  // the baked clip; asked for once
  ready(name) {
    let f = this.files.get(name);
    if (!f) {
      f = { data: null };
      f.wait = (async () => {
        const r = await fetch(this.base + this.motions[name].file);
        if (!r.ok) throw new Error("clip " + name + ": " + r.status);
        f.data = readClip(await r.arrayBuffer()); this.motionMeta[name].duration = f.data.duration;
      })();
      f.wait.catch(() => this.files.delete(name));       // asked for again the next time it plays
      this.files.set(name, f);
    }
    return f.wait;
  }

  play(name, { fadeIn = 0 } = {}) {
    const go = () => { this.cur = { clip: name, t: 0, from: fadeIn > 0 ? this.showing : null, fade: fadeIn, age: 0 }; this.loading = false; };
    const f = this.files.get(name);
    this.wanted = name;
    if (f && f.data) { go(); return; }
    this.loading = true;
    this.ready(name).then(() => { if (this.wanted === name) go(); }, (e) => { console.error(e); if (this.wanted === name) this.loading = false; });
  }

  continueLoop(name) { const f = this.files.get(name); return !!(f && f.data && f.data.loops); }
  get duration() { return this.motionMeta[this.cur.clip].duration; }

  update(dt) {
    if (!this.loading) {
      const c = this.files.get(this.cur.clip).data, t = this.cur.t + dt;
      this.cur = !c.loops && Math.floor(t / c.duration) > Math.floor(this.cur.t / c.duration)
        ? { ...this.cur, t, from: this.showing, fade: TURN_FADE, age: 0 } : { ...this.cur, t, age: this.cur.age + dt };
    }
    this.pose();
  }
  stepClip(name, t) { this.cur = { clip: name, t, from: null, fade: 0, age: 0 }; this.pose(); }
  snapshot() { return this.cur; }                        // never changed after it is made
  restore(s) { this.cur = s; this.pose(); }
  canvasInfo() { return this.size; }
  drawableBoxes() { return []; }

  // the points (canvas pixels, y up), opacities and draw order of the current time
  pose() {
    const f = this.files.get(this.cur.clip), c = f && f.data;
    if (!c) return;
    const n = c.frames.length, at = (((this.cur.t / c.duration) % 1) * n + n) % n;
    const i = Math.min(n - 1, Math.floor(at)), k = at - i, a = c.frames[i], b = c.frames[c.loops ? (i + 1) % n : Math.min(i + 1, n - 1)];
    const out = { points: new Float32Array(this.total), opacity: new Float32Array(this.meshes.length), order: a.order };
    for (let j = 0; j < this.total; j++) out.points[j] = (a.points[j] + (b.points[j] - a.points[j]) * k) / c.scale;
    for (let j = 1; j < this.total; j += 2) out.points[j] = this.height - out.points[j];
    for (let j = 0; j < out.opacity.length; j++) out.opacity[j] = (a.opacity[j] + (b.opacity[j] - a.opacity[j]) * k) / 65535;
    const { from, fade, age } = this.cur;
    if (from && age < fade) {
      const w = smooth(age / fade);
      for (let j = 0; j < this.total; j++) out.points[j] = from.points[j] + (out.points[j] - from.points[j]) * w;
      for (let j = 0; j < out.opacity.length; j++) out.opacity[j] = from.opacity[j] + (out.opacity[j] - from.opacity[j]) * w;
    }
    this.showing = out;
  }

  slotBox(i) {
    const m = this.meshes[i], p = this.showing.points;
    if (this.showing.order[i] === NOT_THERE) return null;
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    for (let j = m.at; j < m.at + m.uv.length; j += 2) { x0 = Math.min(x0, p[j]); x1 = Math.max(x1, p[j]); y0 = Math.min(y0, p[j + 1]); y1 = Math.max(y1, p[j + 1]); }
    return [x0, x1, y0, y1];
  }

  frameBounds(skip) {
    let box = null;
    this.meshes.forEach((_, i) => {
      if (skip.has(i) || this.showing.opacity[i] < 0.01) return;
      const b = this.slotBox(i);
      if (b) box = box ? { x0: Math.min(box.x0, b[0]), x1: Math.max(box.x1, b[1]), y0: Math.min(box.y0, b[2]), y1: Math.max(box.y1, b[3]) } : { x0: b[0], x1: b[1], y0: b[2], y1: b[3] };
    });
    return box || { x0: 0, x1: this.size.w, y0: 0, y1: this.size.h, empty: true };
  }

  bounds(skip) { return this.motionBounds(skip); }

  motionBounds(skip) {
    const keep = this.cur, shown = this.showing;
    let box = null;
    for (let i = 0; i < 12; i++) {
      this.cur = { ...keep, t: (this.duration * i) / 12, from: null };
      this.pose();
      const b = this.frameBounds(skip);
      if (!b.empty) box = box ? { x0: Math.min(box.x0, b.x0), x1: Math.max(box.x1, b.x1), y0: Math.min(box.y0, b.y0), y1: Math.max(box.y1, b.y1) } : b;
    }
    this.cur = keep;
    this.showing = shown;
    return box || this.frameBounds(skip);
  }

  draw(view, w, h) {
    const r = this.r, gl = this.gl, s = this.showing;
    r.begin(view, w, h);
    const list = this.meshes.map((_, i) => i).filter((i) => s.order[i] !== NOT_THERE && s.opacity[i] > 0.001 && !this.hidden.has(i));
    for (const i of list.sort((a, b) => s.order[a] - s.order[b])) {
      const m = this.meshes[i];
      m.verts.set(s.points.subarray(m.at, m.at + m.uv.length));
      r.draw(this.textures[m.tex], m.verts, m.uv, m.idx, [1, 1, 1, s.opacity[i]], null, m.blend);
    }
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.bindVertexArray(null);
  }

  release() {
    for (const t of this.textures) this.gl.deleteTexture(t);
    this.textures = [];
    this.files.clear();
  }
}
