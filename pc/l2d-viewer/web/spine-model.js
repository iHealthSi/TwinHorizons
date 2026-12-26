// A Spine model (or a title screen: pictures + a Spine model) with the members the page uses on a Live2D model:
// play, update, draw, bounds, motions, hidden layers, release. Layers are the skeleton's slots.
import { parseAtlas, SkeletonData, Skeleton, Animation, Renderer, loadTexture, computeWorldVertices } from "/web/spine.js";
import { ParticleScene } from "/web/particles.js";
import { fitScene, DEFAULT_ASPECT } from "/web/screen.js";
import { PoYiBrush } from "/web/poyi.js";

const renderers = new WeakMap();
const QUAD_UV = new Float32Array([0, 1, 0, 0, 1, 0, 1, 1]), QUAD_IDX = new Uint16Array([0, 1, 2, 2, 3, 0]);
const WHITE = [1, 1, 1, 1];

export class SpineModel {
  static async load(gl, info) {
    const m = new SpineModel();
    m.gl = gl;
    if (!renderers.has(gl)) renderers.set(gl, new Renderer(gl));
    m.r = renderers.get(gl);
    m.kind = "spine";
    m.scene = info.scene || null;
    m.textures = [];
    m.images = [];
    if (m.scene) {
      for (const [layer, list] of [["back", m.scene.back], ["front", m.scene.front]]) {
        for (const im of list || []) {
          const t = await loadTexture(gl, im.url);
          m.textures.push(t.tex);
          m.images.push({ ...im, logo: im.layer === "logo", layer, tex: t.tex });
        }
      }
    }
    m.particles = null;
    if (m.scene && m.scene.particlesUrl) {       // the Sky title's petals and light (particles.js)
      const u = m.scene.particlesUrl;
      try { m.particles = await ParticleScene.load(gl, u, u.slice(0, u.lastIndexOf("/") + 1)); } catch (e) { m.particles = null; }
    }
    m.motions = {};
    m.motionMeta = {};
    m.hidden = new Set();
    m.look = {};
    m.extra = {};
    m.physicsOn = true;
    m.poYi = null; m.poYiPage = null; m.onPoYiDone = null;
    if (info.spine) {
      const sp = info.spine, base = info.base;
      const [json, atlasText] = await Promise.all([
        fetch(base + encodeURIComponent(sp.skeleton)).then((r) => r.json()),
        fetch(base + encodeURIComponent(sp.atlas)).then((r) => r.text()),
      ]);
      const atlas = parseAtlas(atlasText);
      const bones = m.scene && m.scene.spine && m.scene.spine.bones;
      if (bones) for (const b of json.bones || []) if (b.name in bones) b.y = bones[b.name];   // layout table lift
      m.data = new SkeletonData(json, atlas);
      m.pages = new Map();
      for (const p of atlas.pages) {
        try {
          const t = await loadTexture(gl, base + encodeURIComponent(p.name));
          m.pages.set(p, t.tex);
          m.textures.push(t.tex);
        } catch (e) { /* a page the bundle lacks: its regions are not drawn */ }
      }
      // the torn-clothes picture is a Texture2D of the bundle that no atlas page names (unity_spine extra page)
      const po = info.behaviour && info.behaviour.poYi;
      if (po && po.replace) {
        try {
          const t = await loadTexture(gl, base + encodeURIComponent(po.replace));
          m.poYiPage = t.tex;
          m.textures.push(t.tex);
        } catch (e) { m.poYiPage = null; }
      }
      m.skel = new Skeleton(m.data);
      if (m.scene && m.scene.spine) {
        m.skel.x = m.scene.spine.x; m.skel.y = m.scene.spine.y;
        m.skel.scaleX = m.skel.scaleY = m.scene.spine.scale;
      }
      for (const [n, a] of Object.entries(m.data.animations)) {
        m.motions[n] = new Animation(n, a, m.data);
        m.motionMeta[n] = { duration: m.motions[n].duration };
      }
      m.slotIds = m.data.slots.map((s) => s.name);
      m.world = new Float32Array(4096);
    } else m.slotIds = [];
    m.cur = null; m.prev = null;
    m.isTitle = info.format === "title";        // titles follow the screen shape; an animated card keeps its frame
    if (m.isTitle) m.setAspect(DEFAULT_ASPECT);
    m.pose();
    return m;
  }

  // Torn-clothes brush of a PoYi dress-up skin (catalog.po_yi of girl/spinesuit.txt).
  setPoYi(info) {
    if (!info || !this.poYiPage) return false;
    this.poYi = { ...info, replaceTex: this.poYiPage, brush: new PoYiBrush(this.gl, info) };
    return true;
  }
  startPoYi(screenW, screenH) {
    if (!this.poYi) return false;
    this.poYi.brush.begin(screenW, screenH);
    return true;
  }
  stopPoYi() { if (this.poYi) this.poYi.brush.stop(); }

  // screen width / height of a title (screen.js): the frame and its pictures refit; the girls keep their size and their
  // offset from the centre, as in the game
  setAspect(a) {
    if (this.isTitle && this.scene) fitScene(this.scene, a, this.images);
  }

  play(name, opt = {}) {
    if (!this.motions[name]) return;
    const fade = opt.fadeIn ?? 0.3;
    this.prev = this.cur && fade > 0 ? { ...this.cur, mixT: 0, mixDur: fade } : null;
    this.cur = { anim: this.motions[name], t: 0, loop: !!opt.loop };
  }

  // keep the current clip running past its end (app.js startIdle, the same idle clip again): true when it does
  continueLoop(name) {
    if (!this.cur || this.cur.anim !== this.motions[name]) return false;
    this.cur.loop = true;
    return true;
  }

  update(dt) {
    if (this.particles && this.showEffects !== false) this.particles.update(dt);
    if (this.cur) this.cur.t += dt;
    if (this.prev) { this.prev.t += dt; this.prev.mixT += dt; if (this.prev.mixT >= this.prev.mixDur) this.prev = null; }
    this.pose();
    if (this.poYi && this.poYi.brush.update(dt) && this.onPoYiDone) this.onPoYiDone();
  }

  // the pose of the current time: setup pose, the animation being faded out, then the current one
  pose() {
    const s = this.skel;
    if (!s) return;
    s.setupPose();
    for (const sl of s.slots) { sl.deform = []; sl.deformFor = null; }
    const at = (tr) => {
      const d = tr.anim.duration;
      return d > 0 ? (tr.loop ? tr.t % d : Math.min(tr.t, d)) : 0;
    };
    if (this.prev) this.prev.anim.apply(s, at(this.prev), 1);
    if (this.cur) this.cur.anim.apply(s, at(this.cur), this.prev ? Math.min(1, this.prev.mixT / this.prev.mixDur) : 1);
    s.updateWorld();
  }

  // exact clip clock for the loop export (render.html): the pose of clip time t, the particles one step of dt on
  stepClip(name, t, dt) {
    const anim = this.motions[name];
    if (!anim) return;
    this.cur = { anim, t, loop: true };
    this.prev = null;
    if (this.particles && this.showEffects !== false) this.particles.update(dt);
    this.pose();
  }

  snapshot() { return { cur: this.cur && { ...this.cur }, prev: this.prev && { ...this.prev } }; }
  restore(st) { this.cur = st.cur && { ...st.cur }; this.prev = st.prev && { ...st.prev }; this.pose(); }

  canvasInfo() { const b = this.bounds(new Set()); return { w: b.x1 - b.x0, h: b.y1 - b.y0 }; }
  drawableBoxes() { return []; }

  // world vertices of a slot's attachment (region quad or mesh), or null
  slotVertices(slot) {
    const a = slot.attachment;
    if (!a) return null;
    if (a.type === "region") {
      const b = slot.bone, o = a.offset, out = new Float32Array(8);
      for (let i = 0; i < 8; i += 2) { out[i] = o[i] * b.a + o[i + 1] * b.b + b.worldX; out[i + 1] = o[i] * b.c + o[i + 1] * b.d + b.worldY; }
      return out;
    }
    if (a.type === "mesh" || a.type === "clipping" || a.type === "boundingbox") {
      const out = new Float32Array(a.worldLength);
      computeWorldVertices(this.skel, slot, a, 0, a.worldLength, out, 0, 2);
      return out;
    }
    return null;
  }

  slotBox(i) {
    const s = this.skel && this.skel.slots[i], v = s && (s.attachment && s.attachment.type !== "clipping") && this.slotVertices(s);
    if (!v) return null;
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    for (let j = 0; j < v.length; j += 2) { x0 = Math.min(x0, v[j]); x1 = Math.max(x1, v[j]); y0 = Math.min(y0, v[j + 1]); y1 = Math.max(y1, v[j + 1]); }
    return [x0, x1, y0, y1];
  }

  // the box of the whole current animation (sampled 12 times), not of one frame: some animations grow from a dot
  bounds(skip) {
    if (this.scene && this.showBackground !== false) { const [w, h] = this.scene.frame; return { x0: -w / 2, x1: w / 2, y0: -h / 2, y1: h / 2 }; }
    if (!this.cur || !(this.cur.anim.duration > 0)) return this.frameBounds(skip);
    const keep = this.snapshot(), d = this.cur.anim.duration;
    let box = null;
    for (let i = 0; i < 12; i++) {
      this.cur = { anim: keep.cur.anim, t: (d * i) / 12, loop: true };
      this.prev = null;
      this.pose();
      const b = this.frameBounds(skip);
      if (b.empty) continue;
      box = box ? { x0: Math.min(box.x0, b.x0), x1: Math.max(box.x1, b.x1), y0: Math.min(box.y0, b.y0), y1: Math.max(box.y1, b.y1) } : b;
    }
    this.restore(keep);
    return box || { x0: -100, x1: 100, y0: -100, y1: 100 };
  }

  frameBounds(skip) {
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    this.skel.slots.forEach((s, i) => {
      if (skip.has(i) || !s.attachment || s.attachment.type !== "region" && s.attachment.type !== "mesh") return;
      if (s.color[3] * s.attachment.color[3] <= 0.01) return;
      const b = this.slotBox(i);
      if (!b) return;
      x0 = Math.min(x0, b[0]); x1 = Math.max(x1, b[1]); y0 = Math.min(y0, b[2]); y1 = Math.max(y1, b[3]);
    });
    if (x0 === Infinity) return { x0: -100, x1: 100, y0: -100, y1: 100, empty: true };
    return { x0, x1, y0, y1 };
  }

  drawImage(im) {
    const v = new Float32Array([im.x - im.w / 2, im.y - im.h / 2, im.x - im.w / 2, im.y + im.h / 2, im.x + im.w / 2, im.y + im.h / 2, im.x + im.w / 2, im.y - im.h / 2]);
    this.r.draw(im.tex, v, QUAD_UV, QUAD_IDX, WHITE, null, 0);
  }

  draw(view, w, h) {
    const r = this.r, gl = this.gl;
    r.begin(view, w, h);
    // with its background, a title or a card shows what the screen shows: crop to the frame
    if (this.scene && this.showBackground !== false) {
      const [fw, fh] = this.scene.frame;
      const X = (x) => ((x - view.x0) / (view.x1 - view.x0)) * w, Y = (y) => ((y - view.y0) / (view.y1 - view.y0)) * h;
      const x0 = Math.max(0, Math.floor(X(-fw / 2))), y0 = Math.max(0, Math.floor(Y(-fh / 2)));
      const x1 = Math.min(w, Math.ceil(X(fw / 2))), y1 = Math.min(h, Math.ceil(Y(fh / 2)));
      gl.enable(gl.SCISSOR_TEST);
      gl.scissor(x0, y0, Math.max(0, x1 - x0), Math.max(0, y1 - y0));
    }
    const showBack = this.showBackground !== false, showLogo = this.showLogo !== false;
    if (showBack) for (const im of this.images) if (im.layer === "back") this.drawImage(im);
    const fx = this.particles && this.showEffects !== false;
    if (fx) this.particles.draw(r, "back");
    const s = this.skel;
    if (s) {
      const po = this.poYi, poOn = !!(po && po.brush.visible);
      if (poOn) r.setTouch(po.brush.tex, po.replaceTex);
      let clip = null;
      for (const slot of s.drawOrder) {
        const i = slot.data.index, a = slot.attachment;
        if (a && a.type === "clipping") {
          if (clip) r.clipEnd();
          clip = { end: a.end };
          const v = this.slotVertices(slot);
          if (v) r.clipBegin(v);
          continue;
        }
        if (a && !this.hidden.has(i) && (a.type === "region" || a.type === "mesh")) {
          const tex = this.pages.get(a.region.page);
          const c = slot.color, ac = a.color;
          const light = [c[0] * ac[0], c[1] * ac[1], c[2] * ac[2], c[3] * ac[3]];
          if (tex && light[3] > 0) {
            const v = this.slotVertices(slot);
            const idx = a.type === "region" ? QUAD_IDX : a.triangles;
            r.draw(tex, v, a.uvs, idx, light, slot.dark ? [slot.dark[0], slot.dark[1], slot.dark[2], 1] : null, slot.data.blend);
          }
        }
        if (clip && clip.end === i) { r.clipEnd(); clip = null; }
      }
      if (clip) r.clipEnd();
      if (poOn) r.clearTouch();
    }
    if (fx) this.particles.draw(r, "front");
    for (const im of this.images) if (im.layer === "front" && (im.logo ? showLogo : showBack)) this.drawImage(im);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.disable(gl.SCISSOR_TEST);
    gl.bindVertexArray(null);          // the Live2D renderer sets attributes without a vertex array of its own
  }

  release() {
    if (this.poYi) { this.poYi.brush.releaseTexture(); this.poYi = null; }
    for (const t of this.textures) this.gl.deleteTexture(t);
    this.textures = [];
    if (this.particles) { this.particles.release(this.gl); this.particles = null; }
  }
}
