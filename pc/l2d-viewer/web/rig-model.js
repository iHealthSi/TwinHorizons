// Player for the Unity sprite rigs exported by unity_rig.py (rig.json): a transform tree, sprite meshes skinned to bone
// transforms (2D Animation SpriteSkin), Animators playing their default clip in a loop. Own code, from the data the
// exporter writes. It offers the same calls as SpineModel (kind "spine": the page treats both alike); its layers
// are the SpriteRenderers. Units: Unity world units times UNIT (100, the sprites' pixels per unit), y up.
import { Renderer, loadTexture } from "./spine.js";
import { fitScene, DEFAULT_ASPECT } from "./screen.js";

const QUAD_UV = new Float32Array([0, 1, 0, 0, 1, 0, 1, 1]), QUAD_IDX = new Uint16Array([0, 1, 2, 2, 3, 0]);
const WHITE = [1, 1, 1, 1];

const UNIT = 100;
const renderers = new WeakMap();

function eulerQ(x, y, z) {   // Unity euler degrees: z, then x, then y
  const ax = (a, d) => { const h = (d * Math.PI) / 360, s = Math.sin(h); return [a[0] * s, a[1] * s, a[2] * s, Math.cos(h)]; };
  const mul = (a, b) => [a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1], a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0],
    a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3], a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2]];
  return mul(mul(ax([0, 1, 0], y), ax([1, 0, 0], x)), ax([0, 0, 1], z));
}

// 3x4 matrices (rows), as 12 numbers
function trs(p, q, s) {
  const [x, y, z, w] = q;
  const xx = x * x, yy = y * y, zz = z * z, xy = x * y, xz = x * z, yz = y * z, wx = w * x, wy = w * y, wz = w * z;
  return [
    (1 - 2 * (yy + zz)) * s[0], 2 * (xy - wz) * s[1], 2 * (xz + wy) * s[2], p[0],
    2 * (xy + wz) * s[0], (1 - 2 * (xx + zz)) * s[1], 2 * (yz - wx) * s[2], p[1],
    2 * (xz - wy) * s[0], 2 * (yz + wx) * s[1], (1 - 2 * (xx + yy)) * s[2], p[2],
  ];
}
function mul34(a, b) {
  const o = new Array(12);
  for (let r = 0; r < 3; r++) {
    for (let c = 0; c < 4; c++) {
      o[r * 4 + c] = a[r * 4] * b[c] + a[r * 4 + 1] * b[4 + c] + a[r * 4 + 2] * b[8 + c] + (c === 3 ? a[r * 4 + 3] : 0);
    }
  }
  return o;
}

// streamed curve: the last key at or before t gives a cubic in the time since that key
export function evalRigCurve(c, t) {
  if (c.v !== undefined) return c.v;
  const ks = c.k;
  if (!ks.length) return 0;
  let k = ks[0];
  for (let i = 1; i < ks.length && ks[i][0] <= t; i++) k = ks[i];
  const x = Math.abs(k[0]) >= 1e8 ? 0 : t - k[0];
  return ((k[1] * x + k[2]) * x + k[3]) * x + k[4];
}

export class RigModel {
  static async load(gl, info) {
    const m = new RigModel();
    m.gl = gl;
    if (!renderers.has(gl)) renderers.set(gl, new Renderer(gl));
    m.r = renderers.get(gl);
    m.kind = "spine";
    m.format = "rig";
    m.scene = info.scene || null;                // a rig shown as a title: frame, logo, cover fit (scene.json)
    m.particles = null;
    m.images = [];
    m.textures = [];
    for (const im of (m.scene && m.scene.front) || []) {
      const t = await loadTexture(gl, im.url);
      m.textures.push(t.tex);
      m.images.push({ ...im, logo: im.layer === "logo", layer: "front", tex: t.tex });
    }
    m.fitS = 1; m.fitY = 0;
    const rig = await fetch(info.base + "rig.json").then((r) => r.json());
    m.rig = rig;
    m.pages = new Map();
    for (const p of rig.pages) {
      const t = await loadTexture(gl, info.base + encodeURIComponent(p));
      m.pages.set(p, t.tex);
      m.textures.push(t.tex);
    }
    m.duration = Math.max(0.001, ...rig.clips.map((c) => c.duration));
    m.motions = { loop: { duration: m.duration } };
    m.motionMeta = { loop: { duration: m.duration } };
    m.slotIds = rig.renderers.map((r, i) => rig.nodes[r.node].name + (rig.renderers.findIndex((x) => rig.nodes[x.node].name === rig.nodes[r.node].name) !== i ? " #" + i : ""));
    m.hidden = new Set();
    m.look = {}; m.extra = {}; m.physicsOn = true;
    // a node shows when it and every parent are active
    const shown = rig.nodes.map(() => null);
    const vis = (i) => shown[i] ?? (shown[i] = rig.nodes[i].active && (rig.nodes[i].parent < 0 || vis(rig.nodes[i].parent)));
    m.visible = rig.renderers.map((r) => r.enabled && vis(r.node) && r.color[3] > 0);
    // each rig bundle holds every root object twice under one name: a copy with its Animators and a still copy. The
    // copy with the most Animators shows; the others start hidden (the page's Layers panel shows them unticked)
    const rootOf = (i) => (rig.nodes[i].parent < 0 ? i : rootOf(rig.nodes[i].parent));
    const anims = new Map();
    for (const a of rig.animators) anims.set(rootOf(a.node), (anims.get(rootOf(a.node)) || 0) + 1);
    const best = new Map();
    rig.nodes.forEach((n, i) => {
      if (n.parent >= 0) return;
      const b = best.get(n.name);
      if (b === undefined || (anims.get(i) || 0) > (anims.get(b) || 0)) best.set(n.name, i);
    });
    m.defaultHidden = rig.renderers.map((r, i) => i).filter((i) => { const ro = rootOf(rig.renderers[i].node); return best.get(rig.nodes[ro].name) !== ro; });
    m.uvs = rig.sprites.map((s) => { const u = new Float32Array(s.uv.length); for (let i = 0; i < u.length; i += 2) { u[i] = s.uv[i]; u[i + 1] = 1 - s.uv[i + 1]; } return u; });
    m.idx = rig.sprites.map((s) => new Uint16Array(s.i));
    m.t = 0;
    m.cur = { t: 0 };
    m.backdrop = rig.renderers.findIndex((r) => rig.sprites[r.sprite].name === "backdrop");
    m.pose();
    if (m.scene && m.scene.rigFit) {
      // the girls' top over the whole loop, unscaled: the cover fit keeps their heads under the top edge
      const skip = new Set([...m.defaultHidden, ...(m.backdrop >= 0 ? [m.backdrop] : [])]);
      m.girlsTop = m.motionBounds(skip).y1;
      m.setAspect(DEFAULT_ASPECT);
    }
    return m;
  }

  // screen width / height (screen.js). The backdrop covers the frame; when it is cut at the top and bottom, the cut
  // keeps the girls' heads `headroom` under the top edge, as far as the backdrop allows
  setAspect(a) {
    if (!this.scene || !this.scene.rigFit) return;
    const [fw, fh] = fitScene(this.scene, a, this.images);
    const { cover, headroom } = this.scene.rigFit;
    const s = Math.max(fw / cover[0], fh / cover[1]);
    const lo = fh / 2 - (cover[1] / 2) * s, hi = (cover[1] / 2) * s - fh / 2;
    this.fitS = s;
    this.fitY = Math.min(hi, Math.max(lo, fh / 2 - headroom - this.girlsTop * s));
    this.pose();
  }

  play() { this.cur = { t: 0 }; }
  continueLoop() { return this.rig.clips.every((c) => c.loop); }    // its clips wrap by themselves (pose)
  update(dt) { this.cur.t += dt; this.pose(); }
  stepClip(name, t) { this.cur = { t }; this.pose(); }
  snapshot() { return { t: this.cur.t }; }
  restore(s) { this.cur = { t: s.t }; this.pose(); }
  canvasInfo() { const b = this.bounds(new Set()); return { w: b.x1 - b.x0, h: b.y1 - b.y0 }; }
  drawableBoxes() { return []; }

  // local transforms of the current time, then world matrices, then the skinned vertices of every renderer
  pose() {
    const rig = this.rig, N = rig.nodes;
    const loc = N.map((n) => ({ p: n.p.slice(), q: n.q.slice(), s: n.s.slice(), e: null }));
    for (const a of rig.animators) {
      const c = rig.clips[a.clip];
      const t = c.loop ? this.cur.t % c.duration : Math.min(this.cur.t, c.duration);
      c.bindings.forEach((b, i) => {
        const n = a.targets[i];
        if (n < 0) return;
        const v = b.c.map((cv) => evalRigCurve(cv, t));
        const L = loc[n];
        if (b.attr === "pos") L.p = v;
        else if (b.attr === "scale") L.s = v;
        else if (b.attr === "rot") { const l = Math.hypot(...v) || 1; L.q = v.map((x) => x / l); }
        else if (b.attr === "euler") L.q = eulerQ(v[0], v[1], v[2]);
      });
    }
    const W = new Array(N.length);
    const world = (i) => W[i] || (W[i] = N[i].parent < 0 ? trs(loc[i].p, loc[i].q, loc[i].s) : mul34(world(N[i].parent), trs(loc[i].p, loc[i].q, loc[i].s)));
    for (let i = 0; i < N.length; i++) world(i);
    this.world = W;
    this.verts = rig.renderers.map((r, ri) => this.visible[ri] ? this.skin(r) : null);
  }

  skin(r) {
    const sp = this.rig.sprites[r.sprite], v = sp.v, n = v.length / 2, out = new Float32Array(v.length);
    const fx = r.flip[0] ? -1 : 1, fy = r.flip[1] ? -1 : 1;
    const U = UNIT * this.fitS;               // a rig title: scaled and moved onto the login canvas (setAspect)
    if (r.bones && sp.w.length && sp.bind.length) {
      const mats = sp.bind.map((b, j) => {
        const node = r.bones[j];
        return node >= 0 ? mul34(this.world[node], b) : null;
      });
      for (let i = 0; i < n; i++) {
        const x = v[i * 2] * fx, y = v[i * 2 + 1] * fy;
        let ox = 0, oy = 0, tw = 0;
        for (let k = 0; k < 4; k++) {
          const w = sp.w[i * 4 + k], M = mats[sp.b[i * 4 + k]];
          if (!w || !M) continue;
          ox += w * (M[0] * x + M[1] * y + M[3]);
          oy += w * (M[4] * x + M[5] * y + M[7]);
          tw += w;
        }
        if (tw > 0 && Math.abs(tw - 1) > 1e-4) { ox /= tw; oy /= tw; }
        out[i * 2] = ox * U; out[i * 2 + 1] = oy * U + this.fitY;
      }
    } else {
      const M = this.world[r.node];
      for (let i = 0; i < n; i++) {
        const x = v[i * 2] * fx, y = v[i * 2 + 1] * fy;
        out[i * 2] = (M[0] * x + M[1] * y + M[3]) * U;
        out[i * 2 + 1] = (M[4] * x + M[5] * y + M[7]) * U + this.fitY;
      }
    }
    return out;
  }

  // draw order: sorting layer, order in layer, then farther (larger z) first, then the file order
  drawOrder() {
    const rig = this.rig;
    return rig.renderers.map((r, i) => i).sort((a, b) => {
      const A = rig.renderers[a], B = rig.renderers[b];
      return A.layer - B.layer || A.order - B.order || this.world[B.node][11] - this.world[A.node][11] || a - b;
    });
  }

  slotBox(i) {
    const v = this.verts[i];
    if (!v || !v.length) return null;
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    for (let j = 0; j < v.length; j += 2) { x0 = Math.min(x0, v[j]); x1 = Math.max(x1, v[j]); y0 = Math.min(y0, v[j + 1]); y1 = Math.max(y1, v[j + 1]); }
    return [x0, x1, y0, y1];
  }

  frameBounds(skip) {
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    this.verts.forEach((v, i) => {
      if (!v || skip.has(i)) return;
      const b = this.slotBox(i);
      if (!b) return;
      x0 = Math.min(x0, b[0]); x1 = Math.max(x1, b[1]); y0 = Math.min(y0, b[2]); y1 = Math.max(y1, b[3]);
    });
    if (x0 === Infinity) return { x0: -100, x1: 100, y0: -100, y1: 100, empty: true };
    return { x0, x1, y0, y1 };
  }

  bounds(skip) {
    if (this.scene && this.showBackground !== false) { const [w, h] = this.scene.frame; return { x0: -w / 2, x1: w / 2, y0: -h / 2, y1: h / 2 }; }
    return this.motionBounds(skip);
  }

  motionBounds(skip) {
    const keep = this.cur.t;
    let box = null;
    for (let i = 0; i < 12; i++) {
      this.cur = { t: (this.duration * i) / 12 };
      this.pose();
      const b = this.frameBounds(skip);
      if (b.empty) continue;
      box = box ? { x0: Math.min(box.x0, b.x0), x1: Math.max(box.x1, b.x1), y0: Math.min(box.y0, b.y0), y1: Math.max(box.y1, b.y1) } : b;
    }
    this.cur = { t: keep };
    this.pose();
    return box || { x0: -100, x1: 100, y0: -100, y1: 100 };
  }

  draw(view, w, h) {
    const r = this.r, gl = this.gl, rig = this.rig;
    r.begin(view, w, h);
    const showBack = this.showBackground !== false;
    if (this.scene && showBack) {            // a rig title shows what the screen shows: crop to the frame
      const [fw, fh] = this.scene.frame;
      const X = (x) => ((x - view.x0) / (view.x1 - view.x0)) * w, Y = (y) => ((y - view.y0) / (view.y1 - view.y0)) * h;
      const x0 = Math.max(0, Math.floor(X(-fw / 2))), y0 = Math.max(0, Math.floor(Y(-fh / 2)));
      const x1 = Math.min(w, Math.ceil(X(fw / 2))), y1 = Math.min(h, Math.ceil(Y(fh / 2)));
      gl.enable(gl.SCISSOR_TEST);
      gl.scissor(x0, y0, Math.max(0, x1 - x0), Math.max(0, y1 - y0));
    }
    for (const i of this.drawOrder()) {
      const v = this.verts[i];
      if (!v || this.hidden.has(i) || (i === this.backdrop && !showBack)) continue;
      const R = rig.renderers[i], sp = rig.sprites[R.sprite];
      r.draw(this.pages.get(sp.page), v, this.uvs[R.sprite], this.idx[R.sprite], R.color, null, 0);
    }
    for (const im of this.images) {
      if (im.logo ? this.showLogo === false : !showBack) continue;
      const q = new Float32Array([im.x - im.w / 2, im.y - im.h / 2, im.x - im.w / 2, im.y + im.h / 2, im.x + im.w / 2, im.y + im.h / 2, im.x + im.w / 2, im.y - im.h / 2]);
      r.draw(im.tex, q, QUAD_UV, QUAD_IDX, WHITE, null, 0);
    }
    gl.disable(gl.SCISSOR_TEST);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.bindVertexArray(null);
  }

  release() {
    for (const t of this.textures) this.gl.deleteTexture(t);
    this.textures = [];
  }
}
