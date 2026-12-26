// Twin Horizons Live2D viewer page: catalog, the model as the game plays it, saving and export.
import { L2DModel } from "/web/runtime.js";
import { SpineModel } from "/web/spine-model.js";
import { RigModel } from "/web/rig-model.js";
import { ClassicModel } from "/web/classic-model.js";
import { SHAPES, DEFAULT_ASPECT } from "/web/screen.js";

const $ = (s) => document.querySelector(s);
const state = { catalog: null, key: null, model: null, info: null, view: null, fit: null, mode: "game",
  idleIdx: 0, cur: null, curStart: 0, curDur: 0, curLoop: false, next: null, busy: false, pointer: null,
  scenery: [], lastVoice: "", t: 0, userHidden: new Set(), highlight: null, layerOpen: new Set() };

// The server stopped (its window was closed, or it crashed) while this page stays open from the browser cache:
// say so instead of an empty list, and reload the page when the server answers again.
let serverDown = false;
function showServerDown() {
  if (serverDown) return;
  serverDown = true;
  $("#empty").textContent = "The viewer server is not running. Start the viewer again; this page reloads when it is back.";
  $("#empty").style.display = "grid";
  const probe = () => fetch("/api/cache", { cache: "no-store" }).then(() => location.reload(), () => setTimeout(probe, 2000));
  setTimeout(probe, 2000);
}
window.addEventListener("unhandledrejection", (e) => {
  // a refused connection: "Failed to fetch" (Chromium), "NetworkError when attempting to fetch resource" (Firefox)
  if (e.reason instanceof TypeError && /fetch/i.test(e.reason.message)) { e.preventDefault(); showServerDown(); }
});
const canvas = $("#cv"), overlay = $("#overlay"), stage = $("#stage");
window.__viewer = state; // for tests and the browser console
// stencil: Spine clipping attachments (spine.js) mask with stencil bit 0
const gl = canvas.getContext("webgl2", { alpha: true, premultipliedAlpha: true, preserveDrawingBuffer: true, stencil: true });
const isSpine = (m) => m && m.kind === "spine";
const hasAspect = (m) => !!(m && m.scene && (m.isTitle || m.scene.rigFit));
const FADE = 0.3; // Live2DModel.Play default cross-fade (research: NextMotionCfg time = 0.3f)

// ------------------------------------------------------------------------------------------------ catalog
async function loadCatalog() {
  state.catalog = await (await fetch("/api/catalog")).json();
  $("#count").textContent = state.catalog.models.length + " models, " + state.catalog.girls.length + " characters";
  renderList();
  refreshSettings();                         // first-run offer, and progress of an unpack already running
  if (!state.catalog.usage) pollUsage();
  openFromHash();
}

// a link (#girl02/l2d33) can name a model the list now shows under another entry (a merged copy) or not at all
function openFromHash() {
  const want = decodeURIComponent(location.hash.slice(1));
  if (!want || want === state.key || !state.catalog) return;
  const [girl, suit] = want.split("/");
  const m = state.catalog.models.find((x) => x.key === want) ||
    state.catalog.models.find((x) => x.girl === girl && (x.also || []).includes(suit));
  if (m) { if (m.key !== state.key) openModel(m.key); }
  else $("#empty").textContent = want + " is not in the list (it is a copy of another entry or not a model). Pick one on the left.";
}

// the server makes the "Unused" marks in the background on its first start (usage.py, a few minutes): take them over
// when they are ready, keep everything else of the list as it is
async function pollUsage() {
  await new Promise((r) => setTimeout(r, 20000));
  let c;
  try { c = await (await fetch("/api/catalog")).json(); } catch (e) { return pollUsage(); }
  if (!c.usage) return pollUsage();
  const un = new Set(c.models.filter((m) => m.unused).map((m) => m.key));
  for (const m of state.catalog.models) m.unused = un.has(m.key);
  state.catalog.usage = true;
  renderList();
}

function badge(m) {
  const poyi = m.poYi ? '<span class="badge poyi" title="Torn-clothes brush: tick the option and hold the pointer on her">Torn clothes</span>' : "";
  if (m.customBase) return '<span class="badge custom">Custom</span>';
  // "Unused": nothing in the game loads it (usage.py: no table, prefab or card refers to it)
  const spine = (m.format === "spine" ? '<span class="badge sp">Spine animation</span>' : m.format === "rig" ? '<span class="badge sp">Sprites</span>' : m.format === "image" ? '<span class="badge sp">Static image</span>' : "") +
    (m.unused ? '<span class="badge un" title="No game table, screen or card loads this model">Unused</span>' : "");
  if (m.kind === "Live2D card") return '<span class="badge l2d">Live2D card</span>' + poyi;
  if (m.kind === "Animated card") return '<span class="badge l2d">Animated card</span>' + spine + poyi;
  if (m.kind === "Dress-up skin") return '<span class="badge skin">Dress-up</span>' + spine + poyi;
  return spine + poyi;
}

// Sections (catalog.section_of): title screens, the original playable girls (girl01-girl99), custom girls (Neptune,
// the Railgun collab), the other characters (girl101 and up) and props of event screens; each in catalog order.
// A model sits in its group (m.group), which is its bundle folder unless the catalog files it elsewhere.
const SECTIONS = [["title", "Title screens"], ["main", "Girls"], ["custom", "Custom girls"],
                  ["other", "Other characters"], ["props", "Props and UI animations"], ["classic", "Classic client"]];

function renderList() {
  const q = $("#search").value.trim().toLowerCase();
  const side = $("#side");
  side.innerHTML = "";
  const sections = SECTIONS.map(([id, title]) => [title, state.catalog.girls.filter((g) => (g.section || "other") === id)]);
  for (const [title, girls] of sections) {
    const shown = girls.map((g) => [g, state.catalog.models.filter((m) => (m.group || m.girl) === g.girl &&
      (!q || [m.key, m.name, m.outfit, m.girlName, m.card, m.kind, m.unused ? "unused" : "", m.poYi ? "torn clothes poyi" : ""].join(" ").toLowerCase().includes(q)))])
      .filter(([, ms]) => ms.length);
    if (!shown.length) continue;
    const h = document.createElement("div");
    h.className = "listsec";
    h.innerHTML = `<span>${title}</span><span>${shown.length}</span>`;
    side.appendChild(h);
    for (const [g, ms] of shown) renderGirl(side, g, ms, q);
  }
}

function renderGirl(side, g, ms, q) {
  const d = document.createElement("details");
  d.className = "girl";
  d.open = !!q || ms.some((m) => m.key === state.key);
  const folder = /^girl\d+$/.test(g.girl) ? g.girl : "";
  d.innerHTML = `<summary><span>${esc(g.name)} <span class="n">${folder}</span></span><span class="n">${ms.length}</span></summary>`;
  for (const m of ms) {
    const row = document.createElement("div");
    row.className = "m" + (m.key === state.key ? " on" : "");
    row.dataset.key = m.key;
    row.innerHTML = (m.thumb ? `<img loading="lazy" src="/api/thumb/${m.key}${m.thumbV ? "?v=" + m.thumbV : ""}" alt="">` : '<div class="ph"></div>') +
      `<div class="t"><b>${esc(m.name)}</b><span>${esc((m.group && m.group !== m.girl ? m.girl + "/" : "") + m.suit +
        (m.also ? " · " + m.also.join(" · ") : ""))}${badge(m)}</span></div>`;
    row.onclick = () => openModel(m.key);
    d.appendChild(row);
  }
  side.appendChild(d);
}
$("#search").oninput = renderList;
window.addEventListener("hashchange", openFromHash);

function esc(s) { return String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }

// ------------------------------------------------------------------------------------------------ model
async function openModel(key, keepLayers = false) {
  const request = state.request = Symbol();
  state.key = key;
  location.hash = key;
  document.querySelectorAll(".m").forEach((e) => e.classList.toggle("on", e.dataset.key === key));
  const meta = state.catalog.models.find((m) => m.key === key);
  $("#empty").textContent = "Extracting " + key + " ...";
  $("#empty").style.display = "grid";
  let r, info;
  try {
    r = await fetch("/api/model/" + key);
    info = await r.json();
  } catch (e) {                                        // the server stopped or restarted meanwhile: say so, never hang
    if (state.request === request) $("#empty").textContent = "Could not load " + key + " (" + (e && e.message || e) + "). Pick it again.";
    return;
  }
  if (state.request !== request) return;
  if (!r.ok) { $("#empty").textContent = "Error: " + info.error; return; }
  resize();
  // info.model3 is the composed model file: the game's files plus the model's applied patches (patching.py)
  const release = (m) => { try { m.release(); } catch (e) { /* ignore */ } };
  let model;
  try {
    model = info.format === "rig" ? await RigModel.load(gl, info)
      : info.format === "classic" ? await ClassicModel.load(gl, info)
      : info.format === "spine" || info.format === "title" ? await SpineModel.load(gl, info)
      : await L2DModel.load(gl, info.base, info.model3, "/shaders/");
    if (state.request !== request) { release(model); return; }
    if (info.backdrop && model.loadBackdrop) await model.loadBackdrop(gl, info.backdrop);   // a skin's background
  } catch (e) {
    if (model) release(model);
    if (state.request === request) $("#empty").textContent = "Error loading " + key + ": " + (e && e.message || e);
    return;
  }
  // a load that lost the race to a later pick, or the model it replaces, gives its GPU memory back
  if (state.request !== request) { release(model); return; }
  if (state.model && state.model !== model) release(state.model);
  const keep = keepLayers && state.layers ? { hidden: state.userHidden, open: state.layerOpen } : null;
  state.model = model;
  state.loadedFor = { key, model, request };
  state.drawnFor = null;
  state.info = info;
  state.beh = info.behaviour;
  const poYiReady = !!(state.beh.poYi && model.setPoYi && model.setPoYi(state.beh.poYi));
  if (!poYiReady) state.beh.poYi = null;
  document.body.classList.toggle("haspoyi", poYiReady);
  $("#optPoYi").checked = false;
  model.onPoYiDone = finishPoYi;
  if (!isSpine(model)) {
    // look-at parameters from the game table (x/y by name; range from the table, else the parameter range)
    const P = model.core.parameters;
    model.lookParams = (state.beh.look || []).map((l) => {
      const i = model.paramIds.indexOf(l.param);
      if (i < 0) return null;
      const lim = l.limit || [P.minimumValues[i], P.maximumValues[i]];
      return { id: l.param, axis: /_X$/.test(l.param) ? "x" : "y", min: lim[0], max: lim[1], dir: l.dir || 1 };
    }).filter(Boolean);
    if (!model.lookParams.length) model.lookParams = null;
  }
  // scenery: drawables far outside the model canvas (the card room), same rule as the export
  model.update(0);
  const c = model.canvasInfo(), lim = 3 * Math.max(c.w, c.h);
  state.scenery = model.drawableBoxes().filter((b) => Math.max(Math.abs(b.x0), Math.abs(b.x1), Math.abs(b.y0), Math.abs(b.y1)) > lim).map((b) => b.i);
  document.body.classList.toggle("spine", isSpine(model));
  document.body.classList.toggle("titlescene", !!(model.scene || model.backdrop));
  document.body.classList.toggle("haslogo", !!(model.images && model.images.some((im) => im.logo)));
  document.body.classList.toggle("hasfx", !!model.particles);
  document.body.classList.toggle("hasaspect", hasAspect(model));
  document.body.classList.toggle("hastouch", !!(state.beh.actions && state.beh.actions.length));
  if (hasAspect(model)) model.setAspect(Number($("#optAspect").value));
  // a patch switch reloads the same model with other textures or clips: the drawable ids stay, so the layer choices do
  state.userHidden = keep ? keep.hidden : new Set(model.defaultHidden || []);
  state.highlight = null;
  state.layerOpen = keep ? keep.open : new Set();
  buildLayers();
  applyOptions();
  // a base body plays the clips of the girl's best-matching outfit (base_models.py); name the donor
  const bor = info.extract && info.extract.borrowed;
  const donor = bor && state.catalog.models.find((m) => m.key === bor.from);
  const borLine = bor ? ` · clips of ${esc(donor ? donor.name : bor.from)} (${esc(bor.from.split("/")[1])})` : "";
  const spLine = info.still ? ` · static image ${info.extract.width}x${info.extract.height}` : info.format === "rig" ? ` · Unity sprite rig (${info.extract.renderers} sprites, ${info.extract.animators} animators)` : info.format === "classic" ? ` · Cubism 2 model, ${info.extract.meshes} meshes` : info.spine ? ` · Spine animation ${esc(info.spine.spine)}` : "";
  $("#info").innerHTML = `<h2>${esc(meta.name)}</h2><div>${esc(meta.girlName)} · ${meta.key}${meta.card ? " · card " + meta.card : ""}${meta.kind ? " · " + esc(meta.kind) : ""}${borLine}${spLine}${meta.customBase ? " · rig " + esc(meta.customBase) : ""}</div>`;
  modeHint();
  $("#drivingRow").style.display = state.beh.idleR && state.beh.idleR.length ? "" : "none";
  renderPatches(meta.customBase ? [] : (info.extract && info.extract.patches) || []);
  renderClips();
  state.idleIdx = 0;
  state.cur = null;
  startIdle();
  fitView();
  $("#empty").style.display = "none";
  setTimeout(() => saveThumb(key), 1500);
}

// patches that apply to this model: tick = on. "not needed" = the patch looked and found nothing to fix.
function renderPatches(list) {
  const box = $("#patchList");
  box.innerHTML = "";
  $("#patchSec").hidden = !list.length;
  $("#patchcount").textContent = list.length ? list.filter((p) => p.state === "applied").length + " of " + list.length : "";
  for (const p of list) {
    const row = document.createElement("label");
    row.className = "tg pt";
    row.title = p.description + "\n(" + p.id + " v" + p.version + ")";
    const st = { applied: "applied", off: p.default ? "off (on by default)" : "off",
                 "not needed": "not needed: " + p.reason, failed: "failed: " + p.reason }[p.state] || p.state;
    row.innerHTML = `<span class="tx"><span>${esc(p.title)}</span><span class="st${p.state === "failed" ? " bad" : ""}">${esc(st)}</span></span>`;
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = !!p.on;
    cb.disabled = p.state === "not needed";
    cb.onchange = () => setPatch(p.id, cb.checked === p.default ? null : cb.checked);   // null: back to the default
    row.appendChild(cb);
    box.appendChild(row);
  }
}

async function setPatch(id, on) {
  if (!currentModel()) return;
  const key = state.key;
  document.querySelectorAll("#patchList input").forEach((i) => { i.disabled = true; });
  try {
    const r = await postJson("/api/patch", { key, id, on });
    if (!r.ok) alert(r.data.error);
  } catch (e) {
    alert("The viewer did not answer: " + (e && e.message || e));
  }
  if (state.key === key) openModel(key, true);         // redraws the list from the server's state either way
}

function renderClips() {
  const box = $("#clips");
  box.innerHTML = "";
  const names = Object.keys(state.model.motions).sort();
  $("#clipcount").textContent = names.length;
  for (const n of names) {
    const b = document.createElement("button");
    b.textContent = n.replace(/^M?girl\d+_/i, "");
    b.title = n + " (" + state.model.motionMeta[n].duration.toFixed(2) + " s)";
    b.dataset.clip = n;
    b.onclick = () => playClip(n, state.mode === "clip", true);
    box.appendChild(b);
  }
}

// ------------------------------------------------------------------------------------------------ playing
function playClip(name, loop = false, user = false) {
  const m = state.model;
  if (!m || !m.motions[name]) return;
  m.play(name, { loop, fadeIn: FADE, fadeOut: FADE });
  state.cur = name;
  state.curStart = state.t;
  state.curDur = m.motionMeta[name].duration;
  state.curLoop = loop;
  state.busy = !!(state.beh.clipInfo[name] && state.beh.clipInfo[name].dontBreak);
  const snd = state.beh.clipInfo[name] && state.beh.clipInfo[name].sound;
  state.lastVoice = snd ? snd.split(",").slice(1).join(",") : "";
  document.querySelectorAll("#clips button").forEach((b) => b.classList.toggle("on", b.dataset.clip === name));
  if (user && state.mode === "game") state.next = null;
}

function pick(step) {
  const total = step.reduce((s, o) => s + o.weight, 0);
  let r = Math.random() * total;
  for (const o of step) { if ((r -= o.weight) <= 0) return o.clip; }
  return step[step.length - 1].clip;
}

function idleSteps() {
  const b = state.beh;
  return $("#optDriving").checked && b.idleR && b.idleR.length ? b.idleR : b.idle;
}

function startIdle() {
  const steps = idleSteps();
  if (!steps.length) return;
  state.idleIdx %= steps.length;
  const clip = pick(steps[state.idleIdx]);
  state.idleIdx = (state.idleIdx + 1) % steps.length;
  // a Spine model or sprite rig whose next idle clip is the one playing: it runs on through its end (the clips loop
  // seamlessly), no restart or fade: a restart FADE before the end cut the hair wave of every loop
  const m = state.model;
  if (isSpine(m) && clip === state.cur && m.continueLoop && m.continueLoop(clip)) {
    state.curStart += state.curDur;
    return;
  }
  playClip(clip, false);
}

function playSteps(steps, then) {
  if (!steps || !steps.length) { then && then(); return; }
  const [first, ...rest] = steps;
  playClip(pick(first), false);
  state.next = rest.length ? () => playSteps(rest, then) : then;
}

function tickBehaviour() {
  if (!state.model || state.mode !== "game" || !state.cur || state.curLoop) return;
  if (state.model.loading) { state.curStart = state.t; return; }     // a classic clip starts when its file is there
  if (state.t - state.curStart >= state.curDur - FADE) {
    const n = state.next;
    state.next = null;
    state.busy = false;
    if (n) n(); else startIdle();
  }
}

// ------------------------------------------------------------------------------------------------ touch
function toModel(ev) {
  const r = canvas.getBoundingClientRect(), v = state.view;
  const x = v.x0 + ((ev.clientX - r.left) / r.width) * (v.x1 - v.x0);
  const y = v.y1 - ((ev.clientY - r.top) / r.height) * (v.y1 - v.y0);
  return { x, y };
}

// the torn-clothes mask is normalised by the screen width (x and y, measured from the bottom)
function toWidthNorm(ev) {
  const r = canvas.getBoundingClientRect();
  return { x: (ev.clientX - r.left) / r.width, y: (r.bottom - ev.clientY) / r.width };
}

// a touch region in view units: a Spine skin's regions are in skeleton units (catalog.behaviour, spine=True), and its
// skeleton may sit in a scene (card or skin background) with its own place and scale
function regionBox(a) {
  const r = a.region, m = state.model, sk = m && isSpine(m) && m.skel;
  if (!sk || !Array.isArray(r)) return r;
  return [r[0] * sk.scaleX + sk.x, r[1] * sk.scaleX + sk.x, r[2] * sk.scaleY + sk.y, r[3] * sk.scaleY + sk.y];
}

function actionAt(p, kinds) {
  const driving = $("#optDriving").checked, lock = Number($("#optLock").value);
  for (const a of state.beh.actions) {
    if (a.action.startsWith("ui_gift")) continue;
    if (a.driving !== driving) continue;
    if (a.lockLevel > lock) continue;
    if (!kinds.includes(a.eventType)) continue;
    if (a.region.drawable) { if (onDrawable(a.region.drawable, p)) return a; continue; }
    const [x0, x1, y0, y1] = regionBox(a);
    if (p.x >= x0 && p.x <= x1 && p.y >= y0 && p.y <= y1) return a;
  }
  return null;
}

// region given as a drawable id (action.txt): hit when the point is inside one of its triangles
function onDrawable(id, p) {
  if (isSpine(state.model)) {                          // a classic model: the box of the mesh, as its client does
    const b = drawableBox(id);
    return !!b && p.x >= b[0] && p.x <= b[1] && p.y >= b[2] && p.y <= b[3];
  }
  const d = state.model.core.drawables, i = state.model.drawableIds.indexOf(id);
  if (i < 0 || d.opacities[i] < 0.05) return false;
  const v = d.vertexPositions[i], t = d.indices[i];
  for (let k = 0; k + 2 < t.length; k += 3) {
    const a = t[k] * 2, b = t[k + 1] * 2, c = t[k + 2] * 2;
    const s1 = (p.x - v[b]) * (v[a + 1] - v[b + 1]) - (v[a] - v[b]) * (p.y - v[b + 1]);
    const s2 = (p.x - v[c]) * (v[b + 1] - v[c + 1]) - (v[b] - v[c]) * (p.y - v[c + 1]);
    const s3 = (p.x - v[a]) * (v[c + 1] - v[a + 1]) - (v[c] - v[a]) * (p.y - v[a + 1]);
    if (!((s1 < 0 || s2 < 0 || s3 < 0) && (s1 > 0 || s2 > 0 || s3 > 0))) return true;
  }
  return false;
}

function drawableBox(id) {
  const i = (state.model.drawableIds || []).indexOf(id);
  return i < 0 ? null : drawableBoxAt(i);
}

function drawableBoxAt(i) {
  if (isSpine(state.model)) return state.model.slotBox(i);
  const v = state.model.core.drawables.vertexPositions[i];
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  for (let j = 0; j < v.length; j += 2) { x0 = Math.min(x0, v[j]); x1 = Math.max(x1, v[j]); y0 = Math.min(y0, v[j + 1]); y1 = Math.max(y1, v[j + 1]); }
  return [x0, x1, y0, y1];
}

canvas.addEventListener("contextmenu", (e) => e.preventDefault());
canvas.addEventListener("pointerdown", (ev) => {
  if (!state.model) return;
  canvas.setPointerCapture(ev.pointerId);
  if (ev.button === 1 || ev.button === 2) { state.pan = { x: ev.clientX, y: ev.clientY, v: { ...state.view } }; return; }
  if (state.model.poYi && state.model.poYi.brush.active) {   // the brush takes the left button; no touch reactions
    const q = toWidthNorm(ev);
    state.model.poYi.brush.press(q.x, q.y);
    state.pointer = { x0: ev.clientX, y0: ev.clientY, t0: state.t, p: toModel(ev), dragging: false, drag: null, poyi: true };
    updateCursor(ev);
    return;
  }
  const p = toModel(ev);
  state.pointer = { x0: ev.clientX, y0: ev.clientY, t0: state.t, p, dragging: false, drag: actionAt(p, ["drag", "both"]) };
  updateLook(ev);
});
// finger cursor over a touch area that would react now (same test as a tap or a drag: driving, content level)
function updateCursor(ev) {
  if (state.model && state.model.poYi && state.model.poYi.brush.active) { canvas.style.cursor = "crosshair"; return; }
  const on = state.model && state.beh && state.mode === "game" && !state.pan &&
    (state.pointer?.dragging || actionAt(toModel(ev), ["pointer", "drag", "both"]));
  canvas.style.cursor = on ? "pointer" : "";
}
canvas.addEventListener("pointerleave", () => { canvas.style.cursor = ""; });
canvas.addEventListener("pointermove", (ev) => {
  updateCursor(ev);
  if (state.pan) {
    const r = canvas.getBoundingClientRect(), v = state.pan.v;
    const dx = ((ev.clientX - state.pan.x) / r.width) * (v.x1 - v.x0), dy = ((ev.clientY - state.pan.y) / r.height) * (v.y1 - v.y0);
    state.view = { x0: v.x0 - dx, x1: v.x1 - dx, y0: v.y0 + dy, y1: v.y1 + dy };
    return;
  }
  if (state.pointer?.poyi && state.model && state.model.poYi) {
    const q = toWidthNorm(ev);
    state.model.poYi.brush.point(q.x, q.y);
    return;
  }
  updateLook(ev);
  const P = state.pointer;
  if (!P || state.mode !== "game") return;
  if (!P.dragging && Math.hypot(ev.clientX - P.x0, ev.clientY - P.y0) > 8 && P.drag && !state.busy) {
    P.dragging = true;
    P.dragT0 = state.t;
    const during = P.drag.during[0];
    if (during) { playClip(pick(during), true); state.next = null; }
  }
  // dragEvent [dir, parameter, factor, back]: the drag moves one parameter (skirt, ribbon) and it springs back
  // on release. The game's exact maths is C# (DragEvent.BlendValue): here 0.3 model units of drag x factor = full
  // range [INFER].
  if (P.dragging && P.drag.dragParam && state.model && state.model.core) {
    const dp = P.drag.dragParam, q = toModel(ev), m = state.model;
    const dx = q.x - P.p.x, dy = q.y - P.p.y;
    const dir = dp.dir.toLowerCase().replace("only", "");
    const ids = dp.param.split(";").map((s) => s.trim()).filter(Boolean);
    // "center" rows name two parameters (x;y) moved by the drag in both axes; the others one, by one axis
    const dists = dir === "center" ? [dx, dy] : ids.map(() => ({ up: dy, down: -dy, left: -dx, right: dx }[dir] ?? dy));
    const P2 = m.core.parameters;
    state.dragBack = { ids: [], back: dp.back };
    ids.forEach((id, n) => {
      const i = m.paramIds.indexOf(id), dist = dists[n] ?? 0;
      if (i < 0) return;
      const k = Math.max(0, Math.min(1, (Math.abs(dist) / 0.3) * dp.factor));
      const target = dist >= 0 || dir !== "center" ? P2.maximumValues[i] : P2.minimumValues[i];
      m.extra[id] = (dir === "center" || dist >= 0 ? k : 0) * (target - P2.defaultValues[i]);
      state.dragBack.ids.push(id);
    });
  }
});
canvas.addEventListener("pointerup", (ev) => {
  if (state.pan) { state.pan = null; return; }
  if (state.pointer?.poyi) {
    state.pointer = null;
    if (state.model) { state.model.poYi?.brush.release(); state.model.look.on = $("#optLook").value === "always"; }
    return;
  }
  const P = state.pointer;
  state.pointer = null;
  if (state.model) state.model.look.on = $("#optLook").value === "always";
  if (!P || !state.model || state.mode !== "game") return;
  if (P.dragging) {
    // head stroke: long enough -> the "love" reaction (touch_head_love), else touch_head_fail (research 3.3)
    const long = state.t - P.dragT0 >= 0.8;
    const head = /^touch_head/.test(P.drag.action);   // only a head stroke has a "love" reaction
    const love = head && state.beh.actions.find((a) => a.action === (P.drag.driving ? "touch_head_loveR" : "touch_head_love"));
    const steps = long && love ? love.dragRelease : (P.drag.release.length ? P.drag.release : P.drag.dragRelease);
    playSteps(steps, null);
    return;
  }
  if (state.busy) return;
  const a = actionAt(P.p, ["pointer", "both"]);
  if (a) playSteps(a.release.length ? a.release : a.dragRelease, null);
});
canvas.addEventListener("pointercancel", () => {
  if (state.pan) { state.pan = null; return; }
  if (state.pointer?.poyi && state.model && state.model.poYi) state.model.poYi.brush.release();
  state.pointer = null;
  if (state.model) state.model.look.on = $("#optLook").value === "always";
});

function updateLook(ev) {
  const m = state.model;
  if (!m) return;
  const mode = $("#optLook").value;
  if (mode === "off" || (mode === "press" && !state.pointer)) { m.look.on = false; return; }
  const r = canvas.getBoundingClientRect();
  const p = toModel(ev), f = state.fit;
  const cx = (f.x0 + f.x1) / 2, cy = (f.y0 + f.y1) / 2;
  m.look.on = true;
  m.look.tx = Math.max(-1, Math.min(1, (p.x - cx) / ((f.x1 - f.x0) / 2)));
  m.look.ty = Math.max(-1, Math.min(1, (p.y - cy) / ((f.y1 - f.y0) / 2)));
}
window.addEventListener("pointermove", (ev) => { if ($("#optLook").value === "always") updateLook(ev); });

canvas.addEventListener("wheel", (ev) => {
  if (!state.view) return;
  ev.preventDefault();
  const p = toModel(ev), k = Math.exp(ev.deltaY * 0.0015), v = state.view;
  state.view = { x0: p.x + (v.x0 - p.x) * k, x1: p.x + (v.x1 - p.x) * k, y0: p.y + (v.y0 - p.y) * k, y1: p.y + (v.y1 - p.y) * k };
}, { passive: false });
canvas.addEventListener("dblclick", () => fitView());

// ------------------------------------------------------------------------------------------------ view
function resize() {
  const r = stage.getBoundingClientRect(), dpr = Math.min(2, window.devicePixelRatio || 1);
  for (const c of [canvas, overlay]) { c.width = Math.round(r.width * dpr); c.height = Math.round(r.height * dpr); }
  if (state.view) fitAspect(state.view);
}
window.addEventListener("resize", resize);

function fitAspect(v) {
  const a = canvas.width / canvas.height, cx = (v.x0 + v.x1) / 2, cy = (v.y0 + v.y1) / 2;
  let w = v.x1 - v.x0, h = v.y1 - v.y0;
  if (w / h > a) h = w / a; else w = h * a;
  state.view = { x0: cx - w / 2, x1: cx + w / 2, y0: cy - h / 2, y1: cy + h / 2 };
}

function fitView() {
  const m = state.model;
  if (!m) return;
  const skip = new Set([...m.hidden, ...state.scenery]);
  const b = m.bounds(skip);
  const pad = 0.06 * Math.max(b.x1 - b.x0, b.y1 - b.y0);
  state.fit = { x0: b.x0 - pad, x1: b.x1 + pad, y0: b.y0 - pad, y1: b.y1 + pad };
  fitAspect(state.fit);
}

function drawAreas() {
  const ctx = overlay.getContext("2d");
  ctx.clearRect(0, 0, overlay.width, overlay.height);
  if (!state.model) return;
  const v = state.view, sx = overlay.width / (v.x1 - v.x0), sy = overlay.height / (v.y1 - v.y0);
  if (state.highlight && state.highlight.length) {   // the layer under the pointer in the Layers panel
    const boxes = state.highlight.map(drawableBoxAt).filter(Boolean);
    if (boxes.length) {
      const x0 = Math.min(...boxes.map((b) => b[0])), x1 = Math.max(...boxes.map((b) => b[1]));
      const y0 = Math.min(...boxes.map((b) => b[2])), y1 = Math.max(...boxes.map((b) => b[3]));
      ctx.setLineDash([]);
      ctx.lineWidth = Math.max(1, window.devicePixelRatio || 1);
      ctx.strokeStyle = "#e8789a";
      ctx.fillStyle = "#e8789a1f";
      const X = (x0 - v.x0) * sx, Y = (v.y1 - y1) * sy, W = (x1 - x0) * sx, H = (y1 - y0) * sy;
      ctx.fillRect(X, Y, W, H);
      ctx.strokeRect(X, Y, W, H);
    }
  }
  if (!$("#optAreas").checked) return;
  const driving = $("#optDriving").checked;
  ctx.font = Math.round(11 * (window.devicePixelRatio || 1)) + "px system-ui";
  for (const a of state.beh.actions) {
    if (a.driving !== driving) continue;
    const box = a.region.drawable ? drawableBox(a.region.drawable) : regionBox(a);
    if (!box) continue;
    const [x0, x1, y0, y1] = box;
    const X = (x0 - v.x0) * sx, Y = (v.y1 - y1) * sy, W = (x1 - x0) * sx, H = (y1 - y0) * sy;
    const gift = a.action.startsWith("ui_gift");
    ctx.strokeStyle = gift ? "#7fb4ff88" : a.lockLevel > Number($("#optLock").value) ? "#ff6b6b99" : "#e8789acc";
    ctx.setLineDash(gift ? [6, 6] : []);
    ctx.strokeRect(X, Y, W, H);
    ctx.fillStyle = ctx.strokeStyle;
    ctx.fillText(a.action + (a.explain ? " " + a.explain : ""), X + 4, Y + 14);
  }
}

// ------------------------------------------------------------------------------------------------ layers
// The model's parts (its layer folders) as a tree, with the art meshes inside each part. A tick shows or hides a
// mesh; a part's tick does it for everything under it. Hidden meshes stay hidden in screenshots and leave the loop
// export too (body.hide). Hovering a row outlines it on the canvas.
function buildLayers() {
  // a Spine model: its slots, in setup draw order, with no folders
  const core = isSpine(state.model)
    ? { parts: { count: 0, ids: [], parentIndices: [] },
        drawables: { count: state.model.slotIds.length, ids: state.model.slotIds, parentPartIndices: state.model.slotIds.map(() => -1) } }
    : state.model.core;
  const P = core.parts, D = core.drawables;
  const kids = Array.from({ length: P.count }, () => ({ parts: [], meshes: [] }));
  const root = { parts: [], meshes: [] };
  for (let i = 0; i < P.count; i++) (P.parentIndices[i] >= 0 ? kids[P.parentIndices[i]] : root).parts.push(i);
  for (let i = 0; i < D.count; i++) (D.parentPartIndices[i] >= 0 ? kids[D.parentPartIndices[i]] : root).meshes.push(i);
  const under = new Array(P.count);
  const collect = (p) => under[p] || (under[p] = [...kids[p].meshes, ...kids[p].parts.flatMap(collect)]);
  for (let p = 0; p < P.count; p++) collect(p);
  state.layers = { P, D, kids, root, under };
  $("#layercount").textContent = isSpine(state.model) ? D.count + " slots" : P.count + " parts, " + D.count + " meshes";
  renderLayers();
}

function layerRow(kind, i, depth, meshes, folder) {
  const L = state.layers, id = kind === "part" ? L.P.ids[i] : L.D.ids[i];
  const row = document.createElement(folder ? "summary" : "div");
  row.className = "ly" + (kind === "mesh" ? " mesh" : "");
  row.style.setProperty("--d", depth);
  row.dataset.kind = kind;
  row.dataset.i = i;
  row.innerHTML = (folder ? '<span class="tw" aria-hidden="true">›</span>' : '<span class="tw"></span>') +
    `<input type="checkbox" aria-label="Show ${esc(id)}"><span class="nm" title="${esc(id)}">${esc(id)}</span>` +
    (kind === "part" ? `<span class="n">${meshes.length}</span>` : "");
  row.onmouseenter = () => { state.highlight = meshes; };
  row.onmouseleave = () => { if (state.highlight === meshes) state.highlight = null; };
  const cb = row.querySelector("input");
  cb.onclick = (e) => e.stopPropagation();            // a tick on a part row must not open or close it
  cb.onchange = () => {
    for (const m of meshes) { if (cb.checked) state.userHidden.delete(m); else state.userHidden.add(m); }
    applyOptions();
    syncLayerChecks();
  };
  return row;
}

function renderLayers() {
  const box = $("#layers"), L = state.layers;
  state.highlight = null;                              // the hovered row is replaced; its mouseleave never comes
  box.innerHTML = "";
  if (!L) return;
  const q = $("#layerFilter").value.trim().toLowerCase();
  if (q) {                                             // filter: a flat list of matching parts and meshes
    for (let p = 0; p < L.P.count; p++) if (L.P.ids[p].toLowerCase().includes(q)) box.appendChild(layerRow("part", p, 0, L.under[p], false));
    for (let d = 0; d < L.D.count; d++) if (L.D.ids[d].toLowerCase().includes(q)) box.appendChild(layerRow("mesh", d, 0, [d], false));
    if (!box.children.length) box.innerHTML = '<div class="empty">No layer matches</div>';
  } else {
    const add = (parent, node, depth) => {
      for (const p of node.parts) {
        const det = document.createElement("details");
        det.open = state.layerOpen.has(p);
        det.ontoggle = () => { if (det.open) state.layerOpen.add(p); else state.layerOpen.delete(p); };
        det.appendChild(layerRow("part", p, depth, L.under[p], true));
        add(det, L.kids[p], depth + 1);
        parent.appendChild(det);
      }
      for (const d of node.meshes) parent.appendChild(layerRow("mesh", d, depth, [d], false));
    };
    add(box, L.root, 0);
  }
  syncLayerChecks();
}

function syncLayerChecks() {
  for (const row of document.querySelectorAll("#layers .ly")) {
    const i = Number(row.dataset.i);
    const meshes = row.dataset.kind === "part" ? state.layers.under[i] : [i];
    const hidden = meshes.filter((m) => state.userHidden.has(m)).length;
    const cb = row.querySelector("input");
    cb.checked = hidden < meshes.length || !meshes.length;
    cb.indeterminate = hidden > 0 && hidden < meshes.length;
    row.classList.toggle("off", meshes.length > 0 && hidden === meshes.length);
  }
}

$("#layerFilter").oninput = renderLayers;
$("#layersAll").onclick = () => { state.userHidden.clear(); applyOptions(); syncLayerChecks(); };

// ------------------------------------------------------------------------------------------------ options
function applyOptions() {
  const m = state.model;
  if (!m) return;
  m.physicsOn = $("#optPhysics").checked;
  m.hidden = new Set([...($("#optScenery").checked ? [] : state.scenery), ...state.userHidden]);
  if (isSpine(m) || m.backdrop) { m.showBackground = $("#optTitleBg").checked; m.showLogo = $("#optTitleLogo").checked; m.showEffects = $("#optTitleFx").checked; }
  const bg = $("#optBg").value;
  stage.classList.toggle("checker", bg === "checker");
  stage.style.background = bg === "checker" ? "" : bg;
}
for (const id of ["#optPhysics", "#optScenery", "#optBg", "#optTitleBg", "#optTitleLogo", "#optTitleFx"]) $(id).onchange = applyOptions;
$("#optPoYi").onchange = () => {
  const m = state.model;
  if (!m || !m.poYi) return;
  if ($("#optPoYi").checked) {
    m.startPoYi(canvas.width, canvas.height);
    canvas.style.cursor = "crosshair";
  } else {
    m.stopPoYi();
    canvas.style.cursor = "";
  }
  if (state.pointer?.poyi) state.pointer = null;
};
$("#optTitleBg").addEventListener("change", fitView);      // the frame of a title or card, or the model alone
// screen shape of a title (screen.js): the login canvas keeps its height, its width follows the phone
for (const [label, a] of SHAPES) $("#optAspect").add(new Option(label, String(a), a === DEFAULT_ASPECT, a === DEFAULT_ASPECT));
$("#optAspect").onchange = () => { const m = state.model; if (hasAspect(m)) { m.setAspect(Number($("#optAspect").value)); fitView(); } };
$("#optDriving").onchange = () => { state.idleIdx = 0; if (state.mode === "game") { state.next = null; startIdle(); } };
$("#optScenery").addEventListener("change", fitView);
function modeHint() {
  const classic = state.model && state.model.format === "classic";
  let h = state.mode === "game"
    ? classic ? "Idle sequence from the classic client's tables. Tap the head, the face or a hand of a girl who has touch areas."
      : "Idle sequence from the game tables. Tap the girl: head, hands, body, feet react. Stroke the head."
    : classic ? "Pick a clip below; it loops." : "Pick a clip below; it loops. Physics and look-at still apply.";
  if (state.beh && state.beh.poYi && state.mode === "game")
    h += " Torn-clothes skin: tick the torn-clothes brush in Options and hold the pointer on her.";
  $("#modehint").textContent = h;
}

// LimitPoYi: the hold has lasted PoYiTime -> EndPoYiTouch, then the PoYiAnimation; the idle sequence goes on after it
function finishPoYi() {
  if (!state.model) return;
  $("#optPoYi").checked = false;
  const clip = state.beh && state.beh.poYi && state.beh.poYi.animationClip;
  if (clip && state.model.motions && state.model.motions[clip]) playClip(clip, false);
  canvas.style.cursor = "";
  modeHint();
}
document.querySelectorAll("#mode button").forEach((b) => b.onclick = () => {
  state.mode = b.dataset.m;
  document.querySelectorAll("#mode button").forEach((x) => x.classList.toggle("on", x === b));
  modeHint();
  if (state.mode === "game") { state.next = null; startIdle(); }
  else if (state.cur) playClip(state.cur, true);
});

// ------------------------------------------------------------------------------------------------ save
function contentPng(scale = 1) {
  // tight crop of the drawing from the current frame, transparent background
  const w = canvas.width, h = canvas.height, px = new Uint8Array(w * h * 4);
  gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, px);
  let x0 = w, y0 = h, x1 = -1, y1 = -1;
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) if (px[(y * w + x) * 4 + 3]) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
  if (x1 < 0) return null;
  const cw = x1 - x0 + 1, ch = y1 - y0 + 1, c = document.createElement("canvas");
  c.width = Math.max(1, Math.round(cw * scale)); c.height = Math.max(1, Math.round(ch * scale));
  c.getContext("2d").drawImage(canvas, x0, h - 1 - y1, cw, ch, 0, 0, c.width, c.height);
  return c.toDataURL("image/png");
}

function currentModel() {
  return state.model && state.loadedFor?.request === state.request && state.loadedFor.model === state.model;
}

$("#btnShot").onclick = () => {
  if (!currentModel() || state.drawnFor !== state.key) return;
  const url = contentPng(1);
  if (!url) return;
  const a = document.createElement("a");
  a.href = url; a.download = state.key.replace("/", "-") + "-" + (state.cur || "frame") + ".png"; a.click();
};
$("#btnZip").onclick = () => { if (state.key) location.href = "/api/zip/" + state.key; };

async function saveThumb(key, tries = 0) {
  // only for the model still on screen (a fast switch must not save model A's picture as model B's)
  if (key !== state.key || !currentModel()) return;
  const m = state.catalog.models.find((x) => x.key === key);
  if (!m) return;
  // the canvas keeps its last frame: a hidden window draws nothing, so that frame may still be the previous model.
  // Save only from a frame of this model; every open saves the thumbnail again, so an old wrong one heals.
  if (state.drawnFor !== key || document.hidden) { if (tries < 20) setTimeout(() => saveThumb(key, tries + 1), 1000); return; }
  const url = contentPng(0.25);
  if (!url) return;
  const r = await fetch("/api/thumb/" + state.key, { method: "POST", headers: { "X-TH-GUI": "1" }, body: url });
  if (r.ok) { m.thumb = true; m.thumbV = Date.now(); renderList(); }
}

$("#btnExport").onclick = async () => {
  if (!currentModel()) return;
  const box = $("#job"), btn = $("#btnExport");
  const setBar = (pct, stage, sub, wait) => {
    $("#jstage").textContent = stage; $("#jpct").textContent = wait ? "" : Math.round(pct) + "%";
    $("#jbar i").style.width = pct + "%"; $("#jbar").classList.toggle("wait", !!wait);
    $("#jbar").setAttribute("aria-valuenow", String(Math.round(pct))); $("#jsub").textContent = sub || "";
  };
  box.hidden = false; box.className = ""; $("#jdone").hidden = true; $("#jlog").textContent = "";
  setBar(2, "Starting export", state.key, true);
  btn.disabled = true; btn.firstChild.textContent = "Exporting...";
  const finish = () => { btn.disabled = false; btn.firstChild.textContent = "Export loop video"; };
  const body = { key: state.key, seconds: Number($("#expSec").value), height: Number($("#expH").value) };
  if (state.mode === "clip" && state.cur) body.motion = state.cur;
  if ($("#optScenery").checked) body.keepScenery = true;
  const ids = isSpine(state.model) ? state.model.slotIds : state.model.drawableIds;
  if (state.userHidden.size) body.hide = [...state.userHidden].map((i) => ids[i]);   // Layers panel
  if (isSpine(state.model)) {
    body.background = $("#optTitleBg").checked; body.logo = $("#optTitleLogo").checked; body.effects = $("#optTitleFx").checked;
    if (hasAspect(state.model)) body.aspect = Number($("#optAspect").value);
  }
  const job = await (await fetch("/api/export", { method: "POST", headers: { "X-TH-GUI": "1" }, body: JSON.stringify(body) })).json();
  if (job.error) { box.className = "bad"; setBar(100, "Export not started", job.error); finish(); return; }
  // stages: setup 0-3 %, measure and warm-up 3-20 % (length unknown: moving bar), frames 20-80 %, encode 80-95 %, checks 95-100 %
  const progress = (log) => {
    const L = log.split("\n"); let pct = 2, stage = "Preparing model", sub = "", wait = true, m;
    for (const l of L) {
      if (l.startsWith("EXTRACT")) { pct = 3; stage = "Measuring and warming up"; sub = l.replace(/^EXTRACT /, ""); wait = true; }
      else if (l.startsWith("STAGE render")) { pct = 3; stage = "Measuring and warming up"; wait = true; }
      else if ((m = /^FRAME (\d+)\/(\d+)/.exec(l))) { const f = +m[1] / +m[2]; pct = 20 + 60 * f; stage = "Rendering frames"; sub = m[1] + " of " + m[2] + " frames"; wait = false; }
      else if (l.startsWith("RENDER OK")) { pct = 80; stage = "Encoding video"; sub = ""; wait = true; }
      else if ((m = /^ENCODING (\d+)\/(\d+)/.exec(l))) { pct = 80 + 15 * Math.min(1, +m[1] / +m[2]); stage = "Encoding video"; sub = m[1] + " of " + m[2] + " frames"; wait = false; }
      else if (l.startsWith("STAGE gates")) { pct = 95; stage = "Checking the loop"; sub = ""; wait = true; }
    }
    return { pct, stage, sub, wait };
  };
  const poll = async () => {
    let j;
    try { j = await (await fetch("/api/job/" + job.id)).json(); } catch (e) { setTimeout(poll, 2000); return; }
    const lines = j.log.split("\n").filter((l) => /^(PATCHES|EXTRACT|PERIOD|MEASURE|HIDE|RENDER|ENCODE|GATE|EXPORT)/.test(l));
    $("#jlog").innerHTML = lines.map((l) => esc(l).replace(/ PASS /, ' <span class="pass">PASS</span> ').replace(/ FAIL/, ' <span class="fail">FAIL</span>')).join("\n");
    if (j.state === "running") { const p = progress(j.log); setBar(p.pct, p.stage, p.sub, p.wait); setTimeout(poll, 700); return; }
    finish();
    if (j.state === "done" && j.report) {
      const n = j.report.webm.split(/[\\/]/).pop();
      box.className = "ok"; setBar(100, "Export finished", j.report.frames + " frames, " + j.report.fps + " fps, " + j.report.width + "x" + j.report.height);
      $("#jfile").textContent = j.report.webm;
      $("#jDownload").href = j.out + n; $("#jDownload").setAttribute("download", n);
      $("#jReveal").onclick = async () => {
        const r = await fetch("/api/reveal", { method: "POST", headers: { "X-TH-GUI": "1" }, body: JSON.stringify({ id: job.id }) });
        if (!r.ok) $("#jsub").textContent = "Could not open Explorer: " + ((await r.json()).error || r.status);
      };
      $("#jdone").hidden = false;
    } else {
      const why = (lines.filter((l) => l.startsWith("EXPORT FAIL")).pop() || "EXPORT FAIL").replace(/^EXPORT FAIL\s*/, "");
      box.className = "bad"; setBar(100, "Export failed", why); $("#jlogwrap").open = true;
    }
  };
  poll();
};

// ------------------------------------------------------------------------------------------------ settings
// Unpacking happens once per model. "Unpack missing models" does them all in the background so later loads are
// instant; "Re-extract all" redoes them (after a game data update); "Clear" deletes the unpacked models and
// thumbnails. The first visit with nothing unpacked offers the one big unpack.
const SECONDS_PER_MODEL = 1.3;   // measured: 0.8 s for a card model, about 8 s for each of the 16 base bodies
let settingsPoll = null, wasRunning = false;

async function postJson(url, body) {
  const r = await fetch(url, { method: "POST", headers: { "X-TH-GUI": "1" }, body: JSON.stringify(body || {}) });
  return { ok: r.ok, data: await r.json() };
}

function mb(bytes) { return bytes >= 1e9 ? (bytes / 1e9).toFixed(1) + " GB" : Math.round(bytes / 1e6) + " MB"; }
function minutes(sec) { return sec < 90 ? Math.round(sec) + " s" : Math.round(sec / 60) + " min"; }

async function refreshSettings() {
  clearTimeout(settingsPoll);
  let s;
  try { s = await (await fetch("/api/cache")).json(); } catch (e) { return; }
  const p = s.prepare, running = p.state === "running";
  const missing = s.models - s.unpacked;
  $("#setStatus").textContent = `${s.unpacked} of ${s.models} models unpacked, ${mb(s.bytes)} on disk`;
  $("#setStatus").title = s.cache;
  $("#setUnpackMeta").textContent = missing ? `${missing} left, about ${minutes(missing * SECONDS_PER_MODEL)}` : "all done";
  $("#setProg").hidden = !(running || ["done", "stopped", "failed"].includes(p.state));
  if (p.total) {
    $("#setBar").style.width = (100 * p.done / p.total).toFixed(1) + "%";
    const ended = { stopped: "stopped at", failed: "failed at" }[p.state] || "finished";
    $("#setNow").textContent = running
      ? `${p.done} / ${p.total}  ${p.current}  ${minutes(p.seconds)}`
      : `${ended} ${p.done} / ${p.total} in ${minutes(p.seconds)}`;
  }
  $("#setErrs").hidden = !p.errors.length;
  $("#setErrs").textContent = p.errors.join("\n");
  for (const id of ["#setUnpack", "#setForce", "#setClear"]) $(id).disabled = running;
  $("#setUnpack").disabled = running || !missing;
  $("#setStop").hidden = !running;
  let later = false;
  try { later = !!localStorage.getItem("l2d.firstrun.later"); } catch (e) { /* storage blocked: offer it */ }
  $("#firstrun").hidden = running || s.unpacked > 0 || later;
  $("#firstText").textContent = `Unpack all ${s.models} models once (about ${minutes(missing * SECONDS_PER_MODEL)}) so each one opens at once`;
  if (wasRunning && !running) {             // the list's thumbnails and "unpacked" marks may have changed
    state.catalog = await (await fetch("/api/catalog")).json();
    renderList();
  }
  wasRunning = running;
  if (running) settingsPoll = setTimeout(refreshSettings, 1000);
}

async function startUnpack(force) {
  const r = await postJson("/api/prepare", { force });
  if (!r.ok) alert(r.data.error);
  refreshSettings();
}

$("#btnSettings").onclick = () => { $("#settings").showModal(); refreshSettings(); listPatches(); };

async function listPatches() {
  let j;
  try { j = await (await fetch("/api/patches")).json(); } catch (e) { return; }
  $("#setPatches").innerHTML = j.patches.map((p) =>
    `<div><b>${esc(p.title)}</b> <code>${esc(p.id)}</code> · ${p.default ? "on" : "off"} by default<br>${esc(p.description)}</div>`
  ).join("") + j.errors.map((e) => `<div class="bad">Broken patch file: ${esc(e)}</div>`).join("")
    || "No patches";
}
$("#setClose").onclick = () => $("#settings").close();
$("#setUnpack").onclick = () => startUnpack(false);
$("#setForce").onclick = () => {
  if (confirm("Unpack every model again? The page stays usable meanwhile.")) startUnpack(true);
};
$("#setStop").onclick = async () => { await postJson("/api/prepare/stop"); refreshSettings(); };
$("#setClear").onclick = async () => {
  if (!confirm("Delete the unpacked models and thumbnails? They are unpacked again when needed.")) return;
  const r = await postJson("/api/clear");
  if (!r.ok) alert(r.data.error);
  state.catalog = await (await fetch("/api/catalog")).json();
  renderList();
  refreshSettings();
};
$("#firstGo").onclick = () => { startUnpack(false); $("#firstrun").hidden = true; };
$("#firstLater").onclick = () => {
  try { localStorage.setItem("l2d.firstrun.later", "1"); } catch (e) { /* private window: ask again next time */ }
  $("#firstrun").hidden = true;
};

// ------------------------------------------------------------------------------------------------ loop
// Pause and frame step. Every simulated frame stores the model's parameters and part opacities; "back" restores the
// stored frame before the one on screen. Resuming continues from the newest simulated frame.
const STEP_DT = 1 / 60, HIST_MAX = 900;
const hist = { frames: [], idx: -1, model: null };
let pendingStep = 0;
function snapshot(m) {
  hist.frames.push(isSpine(m) ? { s: m.snapshot(), t: state.t }
    : { p: Float32Array.from(m.core.parameters.values), o: Float32Array.from(m.core.parts.opacities), t: state.t });
  if (hist.frames.length > HIST_MAX) hist.frames.shift();
  hist.idx = hist.frames.length - 1;
}
function restore(m, i) {
  const f = hist.frames[i];
  if (isSpine(m)) m.restore(f.s);
  else {
    m.core.parameters.values.set(f.p);
    m.core.parts.opacities.set(f.o);
    m.core.update();
    if (m.hidden.size) for (const k of m.hidden) m.core.drawables.opacities[k] = 0;
  }
  state.t = f.t;
  hist.idx = i;
}
function setPaused(on) {
  state.paused = on;
  pendingStep = 0;
  $("#btnPause").textContent = on ? "Resume" : "Pause";
  $("#btnBack").disabled = $("#btnFwd").disabled = !on;
}
$("#btnPause").onclick = () => setPaused(!state.paused);
$("#btnBack").onclick = () => { if (state.paused) pendingStep -= 1; };
$("#btnFwd").onclick = () => { if (state.paused) pendingStep += 1; };
addEventListener("keydown", (e) => {
  if (e.target.closest && e.target.closest("input, textarea, select, dialog[open]")) return;
  if (e.key === " ") { e.preventDefault(); setPaused(!state.paused); }
  else if (e.key === "ArrowLeft" && state.paused) { e.preventDefault(); pendingStep -= 1; }
  else if (e.key === "ArrowRight" && state.paused) { e.preventDefault(); pendingStep += 1; }
});
setPaused(false);

let last = performance.now();
function frame(now) {
  const m = state.model;
  if (m && hist.model !== m) { hist.model = m; hist.frames = []; hist.idx = -1; pendingStep = 0; }
  let dt = Math.min(0.05, (now - last) / 1000);
  last = now;
  let advance = !state.paused;
  if (state.paused && pendingStep && m) {
    const n = pendingStep;
    pendingStep = 0;
    if (n > 0) {
      if (hist.idx < hist.frames.length - 1) restore(m, hist.idx + 1);
      else { dt = STEP_DT; advance = true; }
    } else if (hist.idx > 0) restore(m, hist.idx - 1);
  } else if (!state.paused && hist.idx < hist.frames.length - 1) {
    hist.frames.length = hist.idx + 1;        // playing again after a rewind: drop the frames ahead
  }
  if (advance) state.t += dt;
  if (m && state.view) {
    if (advance) tickBehaviour();
    if (advance && state.dragBack && !state.pointer) {        // spring back after a drag reaction
      const f = Math.pow(1 - Math.min(0.95, state.dragBack.back), dt * 60 / 4);
      for (const id of state.dragBack.ids) {
        m.extra[id] = (m.extra[id] || 0) * f;
        if (Math.abs(m.extra[id]) < 1e-3) delete m.extra[id];
      }
      if (!state.dragBack.ids.some((id) => id in m.extra)) state.dragBack = null;
    }
    if (advance) { m.update(dt); snapshot(m); }
    else if (isSpine(m)) m.pose();      // paused: the same frame again (draw skips hidden slots itself)
    else {
      // Paused: no update() runs, so rebuild the drawables from the stored parameters here. That is what makes a
      // layer tick (m.hidden) take effect on the frozen frame, hide or show.
      m.core.update();
      if (m.hidden.size) for (const k of m.hidden) m.core.drawables.opacities[k] = 0;
    }
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    m.draw(state.view, canvas.width, canvas.height, null);
    state.drawnFor = state.loadedFor && state.loadedFor.model === m ? state.loadedFor.key : null;
    drawAreas();
    const el = state.cur ? (state.t - state.curStart) : 0;
    $("#status").innerHTML = `<span class="clip">${esc(state.cur || "")} ${el.toFixed(1)} / ${state.curDur.toFixed(1)} s</span>` +
      (state.lastVoice ? `<span class="voice">voice: ${esc(state.lastVoice)}</span>` : "") +
      (state.busy ? "<span>(cannot be interrupted)</span>" : "");
  }
  requestAnimationFrame(frame);
}
resize();
requestAnimationFrame(frame);
loadCatalog();
