// Live2D model runtime for the Twin Horizons Live2D viewer: the official Cubism Web Framework (served under /fw/)
// plus the game behaviour (idle clip, touch clips, physics, look-at, blink).
// Used by both the interactive page (index.html) and the export page (render.html).
import { CubismFramework, Option, LogLevel } from "/fw/live2dcubismframework.js";
import { CubismUserModel } from "/fw/model/cubismusermodel.js";
import { CubismMatrix44 } from "/fw/math/cubismmatrix44.js";
import { CubismMotion } from "/fw/motion/cubismmotion.js";
import { Renderer as ImageRenderer, loadTexture as loadImage } from "/web/spine.js";
import { ParticleScene } from "/web/particles.js";
import { PoYiBrush } from "/web/poyi.js";
import { CubismShader_WebGL, CubismShaderManager_WebGL } from "/fw/rendering/cubismshader_webgl.js";

const QUAD_UV = new Float32Array([0, 1, 0, 0, 1, 0, 1, 1]), QUAD_IDX = new Uint16Array([0, 1, 2, 2, 3, 0]);

// ---------------------------------------------------------------- the torn-clothes brush (PoYi)
// The game's touch shader shows the outfit's other picture through a screen-space mask. The framework's
// premultiplied fragment shaders get the same mix; three more uniforms name the mask and the other page.
const POYI_FRAGMENTS = new Set(["fragshadersrcpremultipliedalpha.frag", "fragshadersrcmaskpremultipliedalpha.frag",
  "fragshadersrcmaskinvertedpremultipliedalpha.frag", "fragshadersrcpremultipliedalphablend.frag"]);
const POYI_DECLS = "\nuniform float u_touchAble;\nuniform sampler2D s_touchMask;\nuniform sampler2D s_touchReplace;\nuniform vec2 u_touchScreen;\n";
const POYI_MIX = "\n  if (u_touchAble > 0.5) {\n    vec4 touchOther = texture2D(s_touchReplace, v_texCoord);\n    float touchMask = texture2D(s_touchMask, gl_FragCoord.xy / u_touchScreen).r;\n    texColor = mix(touchOther, texColor, touchMask);\n  }\n";

function patchPoYiShader(src, url) {
  if (!POYI_FRAGMENTS.has(url.split("/").pop())) return src;
  const sample = /vec4\s+texColor\s*=\s*texture2D\(s_texture0,\s*v_texCoord\);/;
  if (!sample.test(src) || src.includes("u_touchAble")) return src;
  return src.replace(/void\s+main\s*\(\s*\)/, POYI_DECLS + "\nvoid main()")
            .replace(sample, (s) => s + POYI_MIX);
}

const poYiShaderInstalled = new WeakSet();
function installPoYiShaders(gl) {
  const shader = CubismShaderManager_WebGL.getInstance().getShader(gl);
  if (!shader || poYiShaderInstalled.has(shader)) return;
  poYiShaderInstalled.add(shader);
  const load = shader.loadShader.bind(shader);
  shader.loadShader = async (url) => patchPoYiShader(await load(url), url);
}

// After the framework has picked and bound a program for a drawable, bind the two extra textures and set the
// switch. The framework's own texture units (0 the main page, 1 the clipping mask, 2 the blend target) stay.
const poYiUniforms = new WeakMap();
function poYiLocations(gl, program) {
  let u = poYiUniforms.get(program);
  if (!u) {
    u = { able: gl.getUniformLocation(program, "u_touchAble"), screen: gl.getUniformLocation(program, "u_touchScreen"),
          mask: gl.getUniformLocation(program, "s_touchMask"), replace: gl.getUniformLocation(program, "s_touchReplace") };
    poYiUniforms.set(program, u);
  }
  return u;
}
const frameworkSetupShader = CubismShader_WebGL.prototype.setupShaderProgramForDrawable;
CubismShader_WebGL.prototype.setupShaderProgramForDrawable = function (renderer, model, index) {
  frameworkSetupShader.call(this, renderer, model, index);
  const gl = this.gl, prog = gl.getParameter(gl.CURRENT_PROGRAM);
  if (!prog) return;
  const u = poYiLocations(gl, prog);
  if (!u.able) return;
  const po = renderer._poYi, on = !!(po && po.brush.visible);
  gl.uniform1f(u.able, on ? 1 : 0);
  if (!on) return;
  gl.uniform2f(u.screen, gl.drawingBufferWidth, gl.drawingBufferHeight);
  gl.activeTexture(gl.TEXTURE3); gl.bindTexture(gl.TEXTURE_2D, po.brush.tex); gl.uniform1i(u.mask, 3);
  gl.activeTexture(gl.TEXTURE4); gl.bindTexture(gl.TEXTURE_2D, po.replaceTex); gl.uniform1i(u.replace, 4);
  gl.activeTexture(gl.TEXTURE0);
};

let started = false;
export function startFramework() {
  if (started) return;
  const opt = new Option();
  opt.logFunction = (m) => console.log("[cubism] " + m);
  opt.loggingLevel = LogLevel.LogLevel_Warning;
  CubismFramework.startUp(opt);
  CubismFramework.initialize();
  started = true;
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

const EASE = 0.3;                          // seconds: the baseline goes back to the start pose after a cross-fade

// Parameter ids differ between old (PARAM_ANGLE_X) and new (ParamAngleX) Cubism naming.
const LOOK = {
  angleX: ["PARAM_ANGLE_X", "ParamAngleX"], angleY: ["PARAM_ANGLE_Y", "ParamAngleY"],
  angleZ: ["PARAM_ANGLE_Z", "ParamAngleZ"], bodyX: ["PARAM_BODY_ANGLE_X", "ParamBodyAngleX"],
  eyeX: ["PARAM_EYE_BALL_X", "ParamEyeBallX"], eyeY: ["PARAM_EYE_BALL_Y", "ParamEyeBallY"],
  eyeL: ["PARAM_EYE_L_OPEN", "ParamEyeLOpen"], eyeR: ["PARAM_EYE_R_OPEN", "ParamEyeROpen"],
};

export class L2DModel extends CubismUserModel {
  constructor() {
    super();
    this.motions = {};       // name -> CubismMotion
    this.motionJson = {};    // name -> motion3 JSON (exact-time evaluation for exports)
    this.motionMeta = {};    // name -> {duration, loop}
    this.hidden = new Set(); // drawable indices forced invisible
    this.look = { x: 0, y: 0, tx: 0, ty: 0, on: false };
    this.blink = { on: false, t: 0, next: 3, phase: -1 };
    this.physicsOn = true;
    this.extra = {};         // parameter id -> additive value (drag reactions)
    this.current = null;
    this.queue = null;
    this.time = 0;
    this.poYi = null;        // torn-clothes brush: { ...catalog.po_yi info, replaceTex, brush }
    this.onPoYiDone = null;
  }

  static async load(gl, base, model3Name, shaderPath) {
    startFramework();
    const m = new L2DModel();
    m.gl = gl;
    m.base = base.endsWith("/") ? base : base + "/";
    m.shaderPath = shaderPath;
    const setting = await (await fetch(m.base + model3Name)).json();
    m.setting = setting;
    const refs = setting.FileReferences;
    m.loadModel(await fetchBuf(m.base + refs.Moc), false);
    if (!m.getModel()) throw new Error("moc3 did not load: " + refs.Moc);
    if (refs.Physics) {
      const pb = await fetchBuf(m.base + refs.Physics);
      m.loadPhysics(pb, pb.byteLength);
    }
    const files = new Set();
    for (const g of Object.values(refs.Motions || {})) for (const it of g) files.add(it.File);
    await Promise.all([...files].map(async (f) => {
      const buf = await fetchBuf(m.base + f);
      const name = f.split("/").pop().replace(/\.motion3\.json$/, "");
      const json = JSON.parse(new TextDecoder().decode(buf));
      const mo = m.loadMotion(buf, buf.byteLength, name);
      if (!mo) return;
      mo.setEffectIds([], []); // no eye-blink / lip-sync groups: the framework needs the arrays to exist
      m.motions[name] = mo;
      m.motionJson[name] = json;
      m.motionMeta[name] = { duration: json.Meta.Duration, loop: !!json.Meta.Loop };
    }));
    // Clipping masks: one mask buffer holds 36 mask contexts (4 colour channels x 9 tiles); game models have more
    // (girl04 l2d01: 55). With too few buffers the framework skips the rest ("not supported mask count") and those
    // drawables draw unclipped: a tongue outside the mouth, eye shading outside the eye. So count them first.
    const dr = m.getModel().getModel().drawables, ctx = new Set();
    for (let i = 0; i < dr.count; i++) if (dr.maskCounts[i] > 0) ctx.add(Array.from(dr.masks[i]).sort((a, b) => a - b).join(","));
    m.maskContexts = ctx.size;
    m.createRenderer(gl.canvas.width, gl.canvas.height, Math.max(1, Math.ceil(ctx.size / 36)));
    const r = m.getRenderer();
    // mask resolution: 256 px (the default) shows jagged clip edges at export sizes. Before startUp(gl): the
    // call rebuilds the clipping manager, and startUp hands it the GL context.
    if (typeof r.setClippingMaskBufferSize === "function") r.setClippingMaskBufferSize(2048);
    r.startUp(gl);
    r.setIsPremultipliedAlpha(true);
    installPoYiShaders(gl);
    r.loadShaders(shaderPath);
    const textures = await Promise.all(refs.Textures.map((t) => loadTexture(gl, m.base + t)));
    textures.forEach((t, i) => r.bindTexture(i, t));
    m.textures = textures;

    const core = m.getModel();
    m.core = core.getModel();          // raw Live2DCubismCore.Model
    m.paramIds = Array.from(m.core.parameters.ids);
    m.drawableIds = Array.from(m.core.drawables.ids);
    m.partIds = Array.from(m.core.parts.ids);
    m.ids = {};
    for (const [k, alts] of Object.entries(LOOK)) m.ids[k] = alts.find((a) => m.paramIds.includes(a)) || null;
    // the game's start state: prefab values of CubismParameter.Value / CubismPart.Opacity (start.json, written
    // by unity_l2d.py). Parameters become the saved baseline that loadParameters() restores every frame; part
    // opacities are re-applied every frame before the clip (Unity's Animator writes defaults back the same way).
    m.partStart = [];
    try {
      const r = await fetch(m.base + "start.json");
      if (r.ok) {
        const sv = await r.json(), model = m.getModel(), idm = CubismFramework.getIdManager();
        for (const [id, v] of Object.entries(sv.Parameters || {})) {
          if (m.paramIds.includes(id)) model.setParameterValueById(idm.getId(id), v);
        }
        for (const [id, v] of Object.entries(sv.Parts || {})) {
          const i = m.partIds.indexOf(id);
          if (i >= 0) m.partStart.push([i, v]);
        }
        model.saveParameters();
        m.startValues = { parameters: Object.keys(sv.Parameters || {}).length, parts: m.partStart.length };
      }
    } catch (e) { m.startValues = { error: String(e) }; }
    m.getModel().saveParameters();
    m.baseline = Float32Array.from(m.core.parameters.values);     // the start pose (restored after each cross-fade)
    m.motionPose = null;
    m.fadeEnd = null;
    m.applyPartStart();
    m.getModel().update();          // vertex positions for the nearest-vertex search
    m.repairs = m.repairMesh();
    m.setInitialized(true);
    return m;
  }

  // The torn-clothes brush of a dress-up skin (girl/spinesuit.txt's PoYiId rows). The other picture is one of the
  // model's texture pages (l2d: a page of FileReferences.Textures; this is the page named by ReplaceTex).
  setPoYi(info) {
    if (!info || !this.textures) return false;
    const file = String(info.replace || "").split("/").pop().toLowerCase();
    const refs = this.setting.FileReferences.Textures || [];
    const i = refs.findIndex((t) => String(t).split("/").pop().toLowerCase() === file);
    if (i < 0 || !this.textures[i]) return false;
    const brush = new PoYiBrush(this.gl, info);
    this.poYi = { ...info, replaceTex: this.textures[i], brush };
    return true;
  }
  startPoYi(screenW, screenH) {
    if (!this.poYi) return false;
    this.poYi.brush.begin(screenW, screenH);
    return true;
  }
  stopPoYi() { if (this.poYi) this.poYi.brush.stop(); }

  // Guard. A moc3 left scrambled (the game's CubismMoc.encrypt; unity_l2d.py unscrambles it) carries triangle
  // indices past a drawable's vertex list and UVs outside the atlas. WebGL refuses such a draw ("vertex buffer is
  // not big enough") and a wild UV paints a sliver. Repair once, in place (indices and UVs are static in the
  // core): the bad triangle becomes degenerate, a bad UV takes the UV of the nearest vertex with a sane one.
  // An unscrambled moc3 needs 0 repairs.
  repairMesh() {
    const d = this.core.drawables;
    const out = { triangles: 0, uvs: 0, drawables: [] };
    for (let i = 0; i < d.count; i++) {
      const n = d.vertexCounts[i], idx = d.indices[i], uv = d.vertexUvs[i], pos = d.vertexPositions[i];
      let bad = 0;
      for (let k = 0; k + 2 < idx.length; k += 3) {
        if (idx[k] >= n || idx[k + 1] >= n || idx[k + 2] >= n) { idx[k] = idx[k + 1] = idx[k + 2] = 0; bad++; }
      }
      const ok = (j) => uv[2 * j] >= -0.01 && uv[2 * j] <= 1.01 && uv[2 * j + 1] >= -0.01 && uv[2 * j + 1] <= 1.01;
      let badUv = 0;
      for (let j = 0; j < n; j++) {
        if (ok(j)) continue;
        let best = -1, bd = Infinity;
        for (let q = 0; q < n; q++) {
          if (q === j || !ok(q)) continue;
          const dd = (pos[2 * q] - pos[2 * j]) ** 2 + (pos[2 * q + 1] - pos[2 * j + 1]) ** 2;
          if (dd < bd) { bd = dd; best = q; }
        }
        if (best >= 0) { uv[2 * j] = uv[2 * best]; uv[2 * j + 1] = uv[2 * best + 1]; badUv++; }
      }
      if (bad || badUv) { out.triangles += bad; out.uvs += badUv; out.drawables.push(d.ids[i]); }
    }
    return out;
  }

  shadersReady() {
    try {
      const sm = this.getRenderer();
      // the shader set is shared per GL context; drawing before it is loaded draws nothing
      return !!(sm && sm.gl);
    } catch (e) { return false; }
  }

  // ---------------------------------------------------------------- motions
  play(name, { loop = false, fadeIn = 0.25, fadeOut = 0.25, priority = 2, then = null } = {}) {
    const mo = this.motions[name];
    if (!mo) return false;
    mo.setFadeInTime(fadeIn);
    mo.setFadeOutTime(fadeOut);
    if (typeof mo.setLoop === "function") mo.setLoop(loop);
    else mo._isLoop = loop;
    if (typeof mo.setLoopFadeIn === "function") mo.setLoopFadeIn(false);
    else mo._isLoopFadeIn = false;
    // a cross-fade blends the old and the new clip over the baseline that loadParameters() restores each frame;
    // over the start pose, a quarter of that pose showed mid-fade: every restart of a looping idle clip pulled
    // the arm toward it (girl02 base body, Mgirl02_stand: PARAM_ARM_R 3.95 -> 2.75 for a few frames). The fade
    // now runs over the pose of the moment it starts; the start pose comes back when it is over (update()).
    if (this.motionPose && fadeIn > 0 && !this._motionManager.isFinished()) {
      const v = this.core.parameters.values;
      v.set(this.motionPose);
      this.getModel().saveParameters();
      this.fadeFrom = Float32Array.from(this.motionPose);
      this.fadeEnd = this.time + Math.max(fadeIn, fadeOut);
      this.easeEnd = null;
    }
    this._motionManager.startMotionPriority(mo, false, priority);
    this.current = name;
    this.queue = then;
    return true;
  }

  motionFinished() {
    return this._motionManager.isFinished();
  }

  // ---------------------------------------------------------------- update + draw
  update(dt) {
    const model = this.getModel();
    this.time += dt;
    if (this.backdrop && this.backdrop.particles && this.showEffects !== false) this.backdrop.particles.update(dt);
    // the cross-fade is over: the baseline goes back to the start pose. Over EASE seconds, not at once: a parameter
    // that the new clip does not drive (a reaction cut short by the idle clip) would jump otherwise.
    if (this.fadeEnd !== null && this.fadeEnd !== undefined && this.time >= this.fadeEnd && this.baseline) {
      this.fadeEnd = null;
      this.easeEnd = this.time + EASE;
    }
    if (this.easeEnd !== null && this.easeEnd !== undefined && this.baseline) {
      const w = Math.min(1, 1 - (this.easeEnd - this.time) / EASE), v = this.core.parameters.values;
      const from = this.fadeFrom && this.fadeFrom.length === v.length ? this.fadeFrom : this.baseline;
      for (let i = 0; i < v.length; i++) v[i] = from[i] + (this.baseline[i] - from[i]) * w;
      model.saveParameters();
      if (w >= 1) { this.easeEnd = null; this.fadeFrom = null; }
    }
    model.loadParameters();
    this.applyPartStart();
    const playing = !this._motionManager.isFinished();
    if (playing) this._motionManager.updateMotion(model, dt);
    if (this.motionPose && this.motionPose.length === this.core.parameters.values.length) this.motionPose.set(this.core.parameters.values);
    else this.motionPose = Float32Array.from(this.core.parameters.values);     // the clips' pose (before blink, look)
    if (this._motionManager.isFinished() && this.queue) {
      const q = this.queue;
      this.queue = null;
      q();
    }
    // No saveParameters() here (the framework sample has one): the saved baseline stays the prefab start values,
    // so a parameter the playing clip does not animate goes back to its start value, as Unity's Animator writes
    // defaults back. With the save, a reaction's last value stuck after the clip ended (girl05 card 1-5-8-3: the
    // tongue stayed out under the stand clip, which does not animate it). Cross-fades still work: the fading clip
    // and the new one are both applied each frame on top of the baseline.

    if (this.blink.on && this.ids.eyeL) this.updateBlink(dt);

    // look-at: smooth toward the target (framework CubismTargetPoint does the same idea)
    const L = this.look;
    const k = Math.min(1, dt * 6);
    L.x += ((L.on ? L.tx : 0) - L.x) * k;
    L.y += ((L.on ? L.ty : 0) - L.y) * k;
    if ((Math.abs(L.x) > 1e-4 || Math.abs(L.y) > 1e-4) && this.lookParams) {
      // game table look_at.txt: per parameter a drag range [min, max]; x/y from the parameter name
      const idm = CubismFramework.getIdManager();
      for (const p of this.lookParams) {
        const t = p.axis === "x" ? L.x : L.y;
        model.addParameterValueById(idm.getId(p.id), p.dir * (t >= 0 ? t * p.max : -t * p.min));
      }
    } else if (Math.abs(L.x) > 1e-4 || Math.abs(L.y) > 1e-4) {
      const add = (id, v) => { if (id) model.addParameterValueById(CubismFramework.getIdManager().getId(id), v); };
      add(this.ids.angleX, L.x * 30);
      add(this.ids.angleY, L.y * 30);
      add(this.ids.angleZ, L.x * L.y * -30);
      add(this.ids.bodyX, L.x * 10);
      add(this.ids.eyeX, L.x);
      add(this.ids.eyeY, L.y);
    }

    // drag reactions (action.txt dragEvent, e.g. lift a skirt): id -> value added on top of the clip
    for (const id in this.extra) {
      const v = this.extra[id];
      if (Math.abs(v) > 1e-4) model.addParameterValueById(CubismFramework.getIdManager().getId(id), v);
    }

    if (this.physicsOn && this._physics) this._physics.evaluate(model, dt);
    model.update();
    if (this.hidden.size) {
      const op = this.core.drawables.opacities;
      for (const i of this.hidden) op[i] = 0;
    }
    if (this.poYi && this.poYi.brush.update(dt) && this.onPoYiDone) this.onPoYiDone();
  }

  applyPartStart() {
    if (!this.partStart || !this.partStart.length) return;
    const model = this.getModel();
    for (const [i, v] of this.partStart) model.setPartOpacityByIndex(i, v);
  }

  // Export path: the clip at an exact time t (seconds into the clip), then physics with step dt.
  // Independent of the framework's motion clock, so frame f and frame f + period get the same clip values.
  stepClip(name, t, dt) {
    const json = this.motionJson[name];
    const model = this.getModel();
    const idm = CubismFramework.getIdManager();
    model.loadParameters();
    this.applyPartStart();
    for (const c of json.Curves) {
      const v = evalSegments(c.Segments, t);
      if (c.Target === "Parameter") model.setParameterValueById(idm.getId(c.Id), v);
      else if (c.Target === "PartOpacity") model.setPartOpacityByIndex(model.getPartIndex(idm.getId(c.Id)), v);
    }
    model.saveParameters();
    if (this.physicsOn && this._physics) this._physics.evaluate(model, dt);
    model.update();
    if (this.hidden.size) {
      const op = this.core.drawables.opacities;
      for (const i of this.hidden) op[i] = 0;
    }
    this.time += dt;
  }

  updateBlink(dt) {
    const B = this.blink;
    B.t += dt;
    let v = 1;
    if (B.phase < 0 && B.t >= B.next) { B.phase = 0; B.t = 0; }
    if (B.phase >= 0) {
      const d = 0.1;               // close 0.1 s, closed 0.05 s, open 0.15 s
      if (B.t < d) v = 1 - B.t / d;
      else if (B.t < d + 0.05) v = 0;
      else if (B.t < d + 0.2) v = (B.t - d - 0.05) / 0.15;
      else { B.phase = -1; B.t = 0; B.next = B.fixed || (2 + Math.random() * 4); v = 1; }
    }
    if (v < 1) {
      const model = this.getModel();
      const mul = (id) => { if (id) model.multiplyParameterValueById(CubismFramework.getIdManager().getId(id), v); };
      mul(this.ids.eyeL);
      mul(this.ids.eyeR);
    }
  }

  // A skin's background prefab (l2d_viewer.ensure_backdrop): pictures behind the model and its particles, in model
  // units. Drawn with the Spine player's image renderer; showBackground / showEffects switch the two parts.
  async loadBackdrop(gl, sc) {
    const bd = { r: new ImageRenderer(gl), images: [], particles: null };
    for (const im of sc.back || []) bd.images.push({ ...im, tex: (await loadImage(gl, im.url)).tex });
    if (sc.particlesUrl) {
      const u = sc.particlesUrl;
      try { bd.particles = await ParticleScene.load(gl, u, u.slice(0, u.lastIndexOf("/") + 1)); } catch (e) { bd.particles = null; }
    }
    this.backdrop = bd;
    this.particles = bd.particles;
  }

  drawBackdrop(view, width, height, fbo, layer) {
    const bd = this.backdrop, gl = this.gl;
    if (!bd || !gl) return;
    const back = layer === "back" && this.showBackground !== false && bd.images.length;
    const fx = bd.particles && this.showEffects !== false;
    if (!back && !fx) return;
    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
    gl.viewport(0, 0, width, height);
    bd.r.begin(view, width, height);
    if (back) {
      for (const im of bd.images) {
        const v = new Float32Array([im.x - im.w / 2, im.y - im.h / 2, im.x - im.w / 2, im.y + im.h / 2,
          im.x + im.w / 2, im.y + im.h / 2, im.x + im.w / 2, im.y - im.h / 2]);
        bd.r.draw(im.tex, v, QUAD_UV, QUAD_IDX, [1, 1, 1, 1], null, 0);
      }
    }
    if (fx) bd.particles.draw(bd.r, layer);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.bindVertexArray(null);          // the Live2D renderer sets attributes without a vertex array of its own
  }

  release() {
    const bd = this.backdrop, gl = this.gl;
    if (bd && gl) {
      for (const im of bd.images) gl.deleteTexture(im.tex);
      if (bd.particles) bd.particles.release(gl);
      this.backdrop = null;
    }
    if (this.poYi) { this.poYi.brush.releaseTexture(); this.poYi = null; }
    super.release();
  }

  // view = {x0, x1, y0, y1} in model units (y up)
  draw(view, width, height, fbo = null) {
    this.drawBackdrop(view, width, height, fbo, "back");
    const sx = 2 / (view.x1 - view.x0), sy = 2 / (view.y1 - view.y0);
    const tx = -(view.x1 + view.x0) / (view.x1 - view.x0), ty = -(view.y1 + view.y0) / (view.y1 - view.y0);
    const m = new CubismMatrix44();
    m.setMatrix(new Float32Array([sx, 0, 0, 0, 0, sy, 0, 0, 0, 0, 1, 0, tx, ty, 0, 1]));
    const r = this.getRenderer();
    r.setMvpMatrix(m);
    r.setRenderState(fbo, [0, 0, width, height]);
    r._poYi = this.poYi ? { brush: this.poYi.brush, replaceTex: this.poYi.replaceTex } : null;
    r.drawModel(this.shaderPath);
    this.drawBackdrop(view, width, height, fbo, "front");
  }

  // ---------------------------------------------------------------- geometry
  canvasInfo() {
    const c = this.core.canvasinfo;
    return { w: c.CanvasWidth / c.PixelsPerUnit, h: c.CanvasHeight / c.PixelsPerUnit,
             ox: c.CanvasOriginX / c.PixelsPerUnit, oy: c.CanvasOriginY / c.PixelsPerUnit };
  }

  // Bounds of every drawn vertex (opacity > 0.01), in model units.
  bounds(skip = this.hidden) {
    const d = this.core.drawables;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (let i = 0; i < d.count; i++) {
      if (skip.has(i) || d.opacities[i] < 0.01) continue;
      const v = d.vertexPositions[i];
      for (let j = 0; j < v.length; j += 2) {
        if (v[j] < x0) x0 = v[j];
        if (v[j] > x1) x1 = v[j];
        if (v[j + 1] < y0) y0 = v[j + 1];
        if (v[j + 1] > y1) y1 = v[j + 1];
      }
    }
    return { x0, y0, x1, y1 };
  }

  // Bounding box of each drawable at rest (for the scenery rule).
  drawableBoxes() {
    const d = this.core.drawables;
    const out = [];
    for (let i = 0; i < d.count; i++) {
      const v = d.vertexPositions[i];
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (let j = 0; j < v.length; j += 2) {
        x0 = Math.min(x0, v[j]); x1 = Math.max(x1, v[j]);
        y0 = Math.min(y0, v[j + 1]); y1 = Math.max(y1, v[j + 1]);
      }
      out.push({ i, id: d.ids[i], x0, y0, x1, y1, opacity: d.opacities[i] });
    }
    return out;
  }

  // Topmost drawn drawable under a model-space point (triangle test, render order).
  pick(px, py) {
    const d = this.core.drawables;
    const order = d.renderOrders;
    const idx = [...Array(d.count).keys()].sort((a, b) => order[b] - order[a]);
    for (const i of idx) {
      if (this.hidden.has(i) || d.opacities[i] < 0.05) continue;
      const v = d.vertexPositions[i], t = d.indices[i];
      for (let k = 0; k + 2 < t.length; k += 3) {
        const a = t[k] * 2, b = t[k + 1] * 2, c = t[k + 2] * 2;
        if (inTri(px, py, v[a], v[a + 1], v[b], v[b + 1], v[c], v[c + 1])) return d.ids[i];
      }
    }
    return null;
  }
}

// motion3 segment evaluation (0 linear, 1 bezier with restricted control times, 2 stepped, 3 inverse stepped)
export function evalSegments(s, t) {
  let px = s[0], py = s[1], i = 2;
  if (t <= px) return py;
  while (i < s.length) {
    const typ = s[i];
    if (typ === 1) {
      const c1y = s[i + 2], c2y = s[i + 4], x = s[i + 5], y = s[i + 6];
      if (t <= x) {
        const k = (t - px) / (x - px), u = 1 - k;
        return u * u * u * py + 3 * u * u * k * c1y + 3 * u * k * k * c2y + k * k * k * y;
      }
      px = x; py = y; i += 7;
    } else {
      const x = s[i + 1], y = s[i + 2];
      if (t < x || (typ === 3 && t <= x)) {
        if (typ === 0) return py + ((t - px) / (x - px)) * (y - py);
        if (typ === 2) return py;
        return y;
      }
      px = x; py = y; i += 3;
    }
  }
  return py;
}

function inTri(px, py, ax, ay, bx, by, cx, cy) {
  const d1 = (px - bx) * (ay - by) - (ax - bx) * (py - by);
  const d2 = (px - cx) * (by - cy) - (bx - cx) * (py - cy);
  const d3 = (px - ax) * (cy - ay) - (cx - ax) * (py - ay);
  const neg = d1 < 0 || d2 < 0 || d3 < 0, pos = d1 > 0 || d2 > 0 || d3 > 0;
  return !(neg && pos);
}

export { CubismMotion };
