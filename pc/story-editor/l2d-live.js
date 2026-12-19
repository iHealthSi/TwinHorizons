// Live Live2D characters for the story editor page: the official Cubism Web Framework (served under /fw/, kept in
// work/vendor, never committed) drives the model the way the game and ../l2d-viewer do:
//   * the moc3 arrives unscrambled (story_editor.py, l2d_bundle.py),
//   * the start state is the prefab's parameter values and part opacities (start.json), not the moc3 defaults,
//   * the idle of the game tables plays as steps of weighted clips, 0.3 s cross-fades, with the hair physics,
//   * the renderer gets one clipping-mask buffer per 36 mask contexts.
// All models draw into ONE shared WebGL canvas; each frame is copied into the 2D canvas of the layer.
// Derived from ../l2d-viewer/web/runtime.js (the viewer stays the source of truth for the model class).
import { CubismFramework, Option, LogLevel } from "/fw/live2dcubismframework.js";
import { CubismUserModel } from "/fw/model/cubismusermodel.js";
import { CubismMatrix44 } from "/fw/math/cubismmatrix44.js";

const FADE = 0.3;           // seconds, the viewer's cross-fade between idle steps
const SHARED = 1024;        // the shared GL canvas is SHARED x SHARED px; a model draws into its lower-left corner
let started = false, shared = null;

function startFramework() {
  if (started) return;
  const opt = new Option();
  opt.logFunction = () => {};
  opt.loggingLevel = LogLevel.LogLevel_Error;
  CubismFramework.startUp(opt);
  CubismFramework.initialize();
  started = true;
}

function sharedGl() {
  if (!shared) {
    const cv = document.createElement("canvas");
    cv.width = cv.height = SHARED;
    const gl = cv.getContext("webgl2", { alpha: true, premultipliedAlpha: true, antialias: true, preserveDrawingBuffer: true });
    if (!gl) throw new Error("no WebGL");
    shared = { cv, gl };
  }
  return shared;
}

async function fetchBuf(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error("HTTP " + r.status + " " + url);
  return await r.arrayBuffer();
}

async function loadTexture(gl, url) {
  const img = new Image();
  img.src = url;
  await img.decode();
  const tex = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, tex);
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, 1);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
  gl.generateMipmap(gl.TEXTURE_2D);
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, 0);
  return tex;
}

class Model extends CubismUserModel {
  constructor() {
    super();
    this.motions = {};      // clip name -> CubismMotion
    this.durations = {};    // clip name -> seconds
    this.partStart = [];    // [part index, opacity]
    this.idle = [];         // steps of [{clip, weight}]
    this.idleIdx = 0;
    this.cur = null; this.curStart = 0; this.curDur = 0;
    this.time = 0;
    this.targets = new Set();
    this.mvp = new CubismMatrix44();   // reused by every draw
    this.mvpArr = new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
  }

  shown() { for (const c of this.targets) if (c.isConnected) return true; return false; }

  applyPartStart() {
    const model = this.getModel();
    for (const [i, v] of this.partStart) model.setPartOpacityByIndex(i, v);
  }

  play(name) {
    const mo = this.motions[name];
    if (!mo) return;
    mo.setFadeInTime(FADE); mo.setFadeOutTime(FADE);
    mo.setLoop(false); mo.setLoopFadeIn(false);
    this._motionManager.startMotionPriority(mo, false, 2);
    this.cur = name; this.curStart = this.time; this.curDur = this.durations[name];
  }

  pick(step) {
    const total = step.reduce((s, o) => s + o.weight, 0);
    let r = Math.random() * total;
    for (const o of step) { if ((r -= o.weight) <= 0) return o.clip; }
    return step[step.length - 1].clip;
  }

  nextIdle() {
    if (!this.idle.length) return;
    this.idleIdx %= this.idle.length;
    this.play(this.pick(this.idle[this.idleIdx]));
    this.idleIdx = (this.idleIdx + 1) % this.idle.length;
  }

  // the game idle: each step plays once; the next one starts FADE before the end, so the clips cross-fade
  update(dt) {
    const model = this.getModel();
    this.time += dt;
    if (!this.cur || this.time - this.curStart >= this.curDur - FADE) this.nextIdle();
    model.loadParameters();
    this.applyPartStart();
    if (!this._motionManager.isFinished()) this._motionManager.updateMotion(model, dt);
    // no saveParameters(): the baseline stays the prefab start values (a parameter no clip animates returns to it)
    if (this._physics) this._physics.evaluate(model, dt);
    model.update();
  }

  // view = {x0, x1, y0, y1} in model units (y up); draws into the lower-left w x h px of the shared canvas
  draw(view, w, h) {
    const { gl } = sharedGl();
    const sx = 2 / (view.x1 - view.x0), sy = 2 / (view.y1 - view.y0);
    const tx = -(view.x1 + view.x0) / (view.x1 - view.x0), ty = -(view.y1 + view.y0) / (view.y1 - view.y0);
    const m = this.mvp, a = this.mvpArr;
    a[0] = sx; a[5] = sy; a[12] = tx; a[13] = ty;
    m.setMatrix(a);
    gl.viewport(0, 0, w, h);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    const r = this.getRenderer();
    r.setMvpMatrix(m);
    r.setRenderState(null, [0, 0, w, h]);
    r.drawModel("/shaders/");
  }

  // draws the model and copies the picture to every canvas that shows it
  present() {
    const L = this.live;
    for (const c of this.targets) if (!c.isConnected) this.targets.delete(c);
    if (!this.targets.size) return false;
    this.draw(L.view, L.w, L.h);
    for (const c of this.targets) {
      const g = c.getContext("2d");
      g.clearRect(0, 0, c.width, c.height);
      g.drawImage(shared.cv, 0, SHARED - L.h, L.w, L.h, 0, 0, c.width, c.height);
    }
    return true;
  }
}

// scans the picture of the first frame for the drawn pixels: -> {x0, x1, y0, y1} in px, y down
function drawnBox(gl, w, h) {
  const px = new Uint8Array(w * h * 4);
  gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, px);
  let x0 = w, x1 = -1, y0 = h, y1 = -1;
  for (let y = 0; y < h; y += 2) for (let x = 0; x < w; x += 2) {
    if (px[(y * w + x) * 4 + 3] > 12) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
  }
  return x1 < 0 ? null : { x0, x1: Math.min(w, x1 + 2), y0, y1: Math.min(h, y1 + 2) };   // y runs bottom-up here
}

const live = { models: new Set(), running: false, last: 0, paused: false };

// Loads a model of /api/l2d (info) -> handle {cx, cy, bw, bh, w, h, drawn, attach(canvas)}. Throws when the model fails.
export async function loadLive(info, fileUrl) {
  startFramework();
  const { gl } = sharedGl();
  const m = new Model();
  let textures = [];
  try {
    m.loadModel(await fetchBuf(fileUrl("model.moc3")), false);
    if (!m.getModel()) throw new Error("the runtime could not build the model");
    if (info.physics) { const pb = await fetchBuf(fileUrl("physics.json")); m.loadPhysics(pb, pb.byteLength); }
    const core = m.getModel().getModel();
    const partIds = Array.from(core.parts.ids);
    // clipping masks: one mask buffer holds 36 mask contexts; with too few the rest draw unclipped
    const dr = core.drawables, ctx = new Set();
    for (let i = 0; i < dr.count; i++) if (dr.maskCounts[i] > 0) ctx.add(Array.from(dr.masks[i]).sort((a, b) => a - b).join(","));
    m.createRenderer(SHARED, SHARED, Math.max(1, Math.ceil(ctx.size / 36)));
    const r = m.getRenderer();
    if (typeof r.setClippingMaskBufferSize === "function") r.setClippingMaskBufferSize(1024);
    r.startUp(gl);
    r.setIsPremultipliedAlpha(true);
    r.loadShaders("/shaders/");
    const settled = await Promise.allSettled(Array.from({ length: info.textures }, (_, i) => loadTexture(gl, fileUrl("tex" + i + ".png"))));
    textures = settled.filter(o => o.status === "fulfilled").map(o => o.value);   // kept for the cleanup below
    const bad = settled.find(o => o.status === "rejected");
    if (bad) throw bad.reason;
    textures.forEach((t, i) => r.bindTexture(i, t));
    m.textures = textures;
    // the game's start state: prefab CubismParameter.Value (the saved baseline) and CubismPart.Opacity (every frame)
    const sv = await (await fetch(fileUrl("start.json"))).json(), idm = CubismFramework.getIdManager(), model = m.getModel();
    const paramIds = new Set(Array.from(core.parameters.ids));
    for (const [id, v] of Object.entries(sv.Parameters || {})) if (paramIds.has(id)) model.setParameterValueById(idm.getId(id), v);
    for (const [id, v] of Object.entries(sv.Parts || {})) { const i = partIds.indexOf(id); if (i >= 0) m.partStart.push([i, v]); }
    model.saveParameters();
    m.applyPartStart();
    const clips = Object.entries(info.clips || {});
    const bufs = await Promise.all(clips.map(([, file]) => fetchBuf(fileUrl(file))));
    clips.forEach(([name], k) => {
      const buf = bufs[k];
      const json = JSON.parse(new TextDecoder().decode(buf));
      const mo = m.loadMotion(buf, buf.byteLength, name);
      if (!mo) return;
      mo.setEffectIds([], []);
      m.motions[name] = mo;
      m.durations[name] = json.Meta.Duration;
    });
    m.idle = (info.idle || []).map(s => s.filter(o => m.motions[o.clip])).filter(s => s.length);
    m.setInitialized(true);
    // the first picture, from the first idle step: the drawn box places the character on the screen
    m.update(0);
    for (let i = 0; i < 30; i++) m.update(1 / 30);             // let the hair physics settle
    const ci = core.canvasinfo, ppu = ci.PixelsPerUnit;
    const fw = ci.CanvasWidth / ppu, fh = ci.CanvasHeight / ppu, fx0 = -ci.CanvasOriginX / ppu, fy0 = -(ci.CanvasHeight - ci.CanvasOriginY) / ppu;
    const H0 = Math.min(SHARED, Math.round(ci.CanvasHeight)), W0 = Math.max(1, Math.min(SHARED, Math.round(H0 * fw / fh)));
    m.draw({ x0: fx0, x1: fx0 + fw, y0: fy0, y1: fy0 + fh }, W0, H0);
    const box = drawnBox(gl, W0, H0);
    if (!box) throw new Error("nothing is drawn");
    // the picture around the drawn box gets a margin so that swinging hair and tails are not cut
    const mx = (box.x1 - box.x0) * 0.12, my = (box.y1 - box.y0) * 0.08;
    const ux = fw / W0, uy = fh / H0;                          // model units per pixel
    const view = { x0: fx0 + (box.x0 - mx) * ux, x1: fx0 + (box.x1 + mx) * ux, y0: fy0 + (box.y0 - my) * uy, y1: fy0 + (box.y1 + my) * uy };
    const vw = view.x1 - view.x0, vh = view.y1 - view.y0;
    const scale = Math.min(1, SHARED / (vh / uy), SHARED / (vw / ux));
    const h = Math.max(2, Math.round(vh / uy * scale)), w = Math.max(2, Math.round(vw / ux * scale));
    m.live = { view, w, h };
    live.models.add(m);
    return {
      cx: (view.x0 + view.x1) / 2, cy: (view.y0 + view.y1) / 2, bw: vw, bh: vh, w, h,
      drawn: dr.count, idle: m.idle, model: m,
      attach(canvas) {
        canvas.width = w; canvas.height = h;
        m.targets.add(canvas);
        m.present();
        start();
      },
      step(dt) { m.update(dt); return m.present(); },
      shown() { return m.shown(); },
      dispose() {
        live.models.delete(m); m.targets.clear();
        for (const t of textures) gl.deleteTexture(t);
        try { m.release(); } catch (e) { /* the framework frees what it can */ }
      },
    };
  } catch (e) {
    // a failed load must not leak GL textures or the runtime model
    for (const t of textures) gl.deleteTexture(t);
    try { const r = m.getRenderer(); if (r && typeof r.release === "function") r.release(); } catch (_) { /* best effort */ }
    try { m.release(); } catch (_) { /* best effort */ }
    throw e;
  }
}

function anyShown() { for (const m of live.models) if (m.shown()) return true; return false; }

function frame(now) {
  const dt = Math.min(0.1, (now - live.last) / 1000);
  if (dt < 1 / 31) { requestAnimationFrame(frame); return; }      // 30 pictures a second are enough
  live.last = now;
  let any = false;
  if (!document.hidden && !live.paused) {
    for (const m of live.models) {
      if (!m.shown()) continue;
      m.update(dt);
      any = m.present() || any;
    }
  } else any = true;
  if (any || anyShown()) requestAnimationFrame(frame);
  else live.running = false;
}

function start() {
  if (live.running) return;
  live.running = true; live.last = performance.now();
  requestAnimationFrame(frame);
}

export const control = live;
