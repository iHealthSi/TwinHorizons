"use strict";
const $ = s => document.querySelector(s), page = $("#page");
function el(tag, more = {}, ...inside) { const e = document.createElement(tag); for (const [k, v] of Object.entries(more)) if (k.startsWith("on")) e[k] = v; else if (k in e && k !== "list") e[k] = v; else e.setAttribute(k, v); e.append(...parts(inside)); return e; }
const parts = a => a.flat(9).filter(x => x != null && x !== false), fill = (e, ...a) => e.replaceChildren(...parts(a)), add = (e, ...a) => e.append(...parts(a));
function say(text, bad) { $("#say").replaceChildren(...text ? [el("p", { className: bad ? "bad" : "" }, text)] : []); }
async function call(path, body, type) {
  const r = await fetch("/api/" + path, body === undefined ? {} : { method: "POST", headers: { "X-Tools": "1" }, body: body instanceof Blob ? body : JSON.stringify(body) });
  if (type === "bytes" && r.ok) return r.arrayBuffer();
  const j = await r.json(); if (!r.ok) throw new Error(j.error); return j;
}
const url = (path, q) => path + "?" + new URLSearchParams(q);
const safe = f => async (...a) => { try { return await f(...a); } catch (e) { say(e instanceof TypeError ? "The program does not answer. Is its window still open? (" + e.message + ")" : e.message, true); } };
function pick(accept, then) { const i = el("input", { type: "file", accept, onchange: () => i.files[0] && safe(then)(i.files[0]) }); i.click(); }
function save(path) { const a = el("a", { href: "/api/" + path, download: "" }); a.click(); }
function dialog(title, fields, button, then) {
  const d = $("#ask"), form = el("form", { method: "dialog", onsubmit: safe(async e => { e.preventDefault(); await then(Object.fromEntries(new FormData(form))); d.close(); }) }, el("h2", {}, title),
    fields.map(([name, label, value]) => name ? el("label", {}, label, el("input", { name, value: value || "" })) : el("p", { className: "dim" }, label)), el("div", { className: "row" }, el("button", { className: "main" }, button), el("button", { type: "button", onclick: () => d.close() }, "Cancel")));
  fill(d, form); d.showModal();
}

let state = {}, tab = "mods", view = null, dirty = null;
const mod = () => $("#mod").value;
async function start() {
  state = await call("state"); $("#where").textContent = state.game ? "Game: " + state.game + (state.version ? " (" + state.version + ")" : "") : "Choose the game's folder"; $("#where").title = state.game || "";
  if (!state.game) { fill(page, el("div", {}, el("h2", {}, "Where is the game?"), el("p", { className: "dim" }, "Choose the folder of Twin Horizons with the unpacked game. The game's own files are never changed."), state.trouble && el("p", { className: "bad" }, state.trouble), el("button", { className: "main", onclick: where }, "Choose the folder"))); return; }
  await mods(); show(location.hash.slice(1) || "mods");
}
const where = () => dialog("The folder of the game", [["", "Copy the path of the folder with Twin Horizons into this field."], ["folder", "Folder", state.game]], "Use this folder", async f => { if (!canLeaveSave()) return; await call("game", f); dirty = null; say(""); await start(); });
$("#where").onclick = where;

async function mods(want) {
  const all = await call("mods"), old = want || mod() || localStorage.mod; state.list = all;
  fill($("#mod"), el("option", { value: "" }, all.length ? "no mod" : "no mod yet"), ...all.filter(m => !m.problem).map(m => el("option", { value: m.id }, m.name)), el("option", { value: "*" }, "New mod ..."));
  $("#mod").value = all.some(m => m.id === old && !m.problem) ? old : ""; localStorage.mod = mod();
}
$("#mod").onchange = safe(async () => { if (mod() === "*") { $("#mod").value = localStorage.mod || ""; newMod(); return; } localStorage.mod = mod(); show(tab); });
const newMod = m => dialog(m ? "About this mod" : "New mod", [["name", "Name", m?.name], ["author", "Author", m?.author], ["version", "Version", m?.version || "1.0"], ["about", "What it changes", m?.about]], m ? "Save" : "Make the mod", async f => { const r = await call("mods/new", { ...f, id: m?.id || "" }); await mods(r.id); show(tab); });

function canLeaveSave() { return !dirty || confirm("Your changes to this save are not saved. Leave them?"); }
const pages = { mods: modsPage, story: storyPage, models: modelsPage, saves: savesPage };
const show = safe(async name => {
  if (!canLeaveSave()) return; dirty = null;
  window.stopStory?.(); window.stopClassic?.(); view?.stop(); view = null; tab = pages[name] ? name : "mods"; location.hash = tab;
  $("#catalogs").hidden = tab !== "models";
  document.querySelectorAll("#tabs button").forEach(b => b.classList.toggle("on", b.dataset.tab === tab)); $("#target").hidden = tab === "saves" || tab === "mods"; await pages[tab]();
});
document.querySelectorAll("#tabs button").forEach(b => b.onclick = () => { if (state.game) { say(""); show(b.dataset.tab); } });
onbeforeunload = e => { if (dirty) e.preventDefault(); };

// ---- mods ----
async function modsPage() {
  await mods(); const all = state.list, keep = safe(async () => { state.list = await call("mods/keep", { mods: all.map(m => ({ id: m.id, on: m.on })) }); modsPage(); });
  fill(page, el("div", { className: "wide" }, el("h2", {}, "Mods"), el("p", { className: "dim" }, "A mod changes texts, pictures and models. The game's own files stay as they are. If two mods change the same thing, the lower one counts. The game takes changes at its next start."),
    el("div", { className: "row" }, el("button", { className: "main", onclick: () => newMod() }, "New mod"), el("button", { onclick: () => pick(".zip", async f => { const r = await call(url("mods/install", { name: f.name }), f); say("The mod is in."); await mods(r.id); modsPage(); }) }, "Add a mod (zip)")),
    all.length === 0 && el("p", {}, "There are no mods yet."),
    all.map((m, i) => el("div", { className: "item" }, el("div", {}, el("b", {}, m.name), " ", el("span", { className: "dim" }, [m.version, m.author && "by " + m.author].filter(Boolean).join(" ")), el("br"), m.problem ? el("span", { className: "bad" }, "Not used: " + m.problem) : el("span", { className: "dim" }, `${m.texts} ${m.texts === 1 ? "text" : "texts"}, ${m.files} ${m.files === 1 ? "file" : "files"}${m.about ? ". " + m.about : ""}`), m.refused.length > 0 && el("div", { className: "bad" }, "Not allowed and not used: " + m.refused.slice(0, 5).join(", "))),
      el("label", {}, el("input", { type: "checkbox", checked: m.on, onchange: e => { m.on = e.target.checked; keep(); } }), " on"), el("button", { disabled: i === 0, onclick: () => { [all[i - 1], all[i]] = [all[i], all[i - 1]]; keep(); } }, "Up"), !m.problem && el("button", { onclick: () => newMod(m) }, "Edit"), !m.problem && el("button", { onclick: () => save(url("mods/zip", { mod: m.id })) }, "Save as zip")))));
}

// ---- story ----
let contents, scene;

// ---- models ----
let models, model, catalog = "live";
$("#catalogs").onclick = e => { if (e.target.dataset.view) { catalog = e.target.dataset.view; show("models"); } };
async function modelsPage() {
  for (const b of $("#catalogs").children) b.classList.toggle("on", b.dataset.view === catalog);
  if (catalog === "classic") { fill(page); return classicModels(page); }
  models = await call("models"); if (tab !== "models" || catalog !== "live") return;
  const side = el("div", { className: "side" }), canvas = el("canvas"), tools = el("div", { className: "tools" }), find = el("input", { placeholder: "Search a girl or outfit", type: "search", style: "width:100%", oninput: () => list() }), box = el("div");
  const list = () => { const q = find.value.toLowerCase(); box.replaceChildren(); let girl = null; for (const m of models.filter(m => (m.girl + " " + m.title + " " + m.name).toLowerCase().includes(q))) { if (m.girl !== girl) box.append(el("h3", {}, girl = m.girl)); const b = el("button", { className: m.name === model ? "on" : "", onclick: () => { box.querySelectorAll(".on").forEach(x => x.classList.remove("on")); b.classList.add("on"); open(m.name); } }, m.title, m.mods.length > 0 && el("span", { className: "good" }, "  changed by a mod")); box.append(b); } };
  const open = safe(async name => {
    model = name; const m = await call(url("models/open", { name, mod: mod() })), about = models.find(x => x.name === name), fps = 30;
    const images = await Promise.all(m.textures.map(t => new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = () => no(new Error("The picture " + t.file + " cannot be shown.")); i.src = "/api/" + url("models/texture", { name, mod: mod(), file: t.file, now: Date.now() }); })));
    if (model !== name || !canvas.isConnected) return;
    view ||= new ModelView(canvas); view.model(m, images); view.zoom = 1; view.pan = [0, 0];
    const { play, controls } = viewerControls(view, name, m);
    const again = safe(async () => { models = await call("models"); list(); await open(name); });
    fill(tools, el("h2", {}, (about ? about.girl + ": " + about.title : name)), el("p", { className: "dim" }, name + ". Wheel: larger or smaller. Drag: move. Double click: back."),
      ...controls,
      el("h3", {}, "Pictures of the model"), m.textures.map(t => el("div", {}, el("div", { className: "dim" }, t.file, t.changed && el("span", { className: "good" }, "  changed")), el("div", { className: "row" }, el("button", { onclick: () => save(url("models/texture", { name, mod: mod(), file: t.file })) }, "Save as file"), el("button", { disabled: !mod(), onclick: () => pick(".png", async f => { const r = await call(url("models/texture", { name, mod: mod(), file: t.file }), f); await again(); say(r.warning || "The picture is in the mod.", !!r.warning); }) }, "Put another in")))),
      el("h3", {}, "Whole model"), el("p", { className: "dim" }, "A zip with the files that Cubism Editor writes: .model3.json, .moc3, pictures, motions."), el("div", { className: "row" }, el("button", { disabled: !mod(), onclick: () => whole(name) }, "Put another model in"), el("button", { disabled: !mod(), onclick: () => dialog("A new model", [["", "Its name in the game, for example girl30_l2d01. The game shows a new model only when a table asks for it; full custom characters come later."], ["name", "Name"]], "Choose the zip", async f => { if (!f.name) throw new Error("The model needs a name."); whole(f.name); }) }, "Add as a new model")),
      name.endsWith("_l2d00") && el("div", { className: "row" }, el("button", { disabled: !mod(), onclick: safe(async () => { const r = await call(url("models/patch", { name, mod: mod(), patch: "clips" })); say(`Borrowed ${r.clips} clips from ${r.donor} (${r.curvesKept} curves kept, ${r.curvesDropped} dropped, ${r.restAdded} rest curves added${r.renamed.length ? ", its own clips kept as " + r.renamed.map(x => x + "_own").join(", ") : ""}).`); await again(); }) }, "Base body: borrow her outfit's clips")), el("p", { className: "dim" }, "The base body's own clip only jerks the hand between poses. This copies the clips of her closest outfit into the mod, without curves for parts this body lacks."),
      window.patchControls?.(m, name, again),
      m.textures.some(t => t.changed) || m.whole ? el("button", { onclick: async () => { if (confirm("Take everything that this mod has for the model out of it?")) { await safe(() => call("models/remove", { name, mod: mod() }))(); await again(); } } }, "Back to the game's model") : null, !mod() && el("p", { className: "dim" }, "To change a model, choose a mod at the top or make a new one."));
    await play(m.stand || "");
  });
  const whole = name => pick(".zip", async f => { const r = await call(url("models/import", { name, mod: mod() }), f); models = await call("models"); model = name; list(); await open(name); say(`The model is in the mod, with ${r.motions} motions.` + (r.missing.length ? ` The game's model has ${r.missing.length} motions that this one lacks; scenes that ask for them show it standing: ${r.missing.slice(0, 12).join(", ")}${r.missing.length > 12 ? " ..." : ""}` : ""), r.missing.length > 0); });
  side.append(find, box); list(); fill(page, side, el("div", { className: "stage" }, canvas), tools); const first = model && models.some(m => m.name === model) ? model : models[0]?.name; if (first) await open(first);
}

// ---- saves ----
safe(start)();
