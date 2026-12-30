"use strict";

function viewerControls(player, name, m) {
  const canvas = player.canvas, options = {}, choose = el("select", { className: "grow" });
  let serial = 0, playlist = [], index = 0, playing = "", timer, queued = null;
  const track = el("input", { type: "range", min: 0, max: 1, value: 0, step: 1, style: "width:100%", title: "Frame" });
  const pause = el("button", { onclick: () => { player.paused = !player.paused; sync(); } }, "Pause");
  const sync = () => { pause.textContent = player.paused ? "Play" : "Pause"; };
  let pristine = null;
  const hiddenMeshes = new Set();
  const applyHidden = () => {
    if (!player.frames || !pristine) return;
    const { floats, size } = player.frames;
    floats.set(pristine);
    for (const i of hiddenMeshes) for (let f = 0; f < floats.length; f += size) floats[f + i] = 0;
  };
  const play = safe(async motion => {
    const token = ++serial;
    const bytes = await call(url("models/frames", { name, mod: mod(), motion, fps: 30, ...options }), undefined, "bytes");
    if (token !== serial || player.dead || player.about !== m) return;
    playing = motion;
    choose.value = motion; pristine = new Float32Array(bytes); player.motion(new Float32Array(pristine), 30);
    applyHidden();
    track.max = player.frames.count - 1;
    player.ended = false;
  });
  const sequences = m.sequences || {};
  const sequence = el("select", { className: "grow", onchange: () => run(sequence.value) },
    el("option", { value: "" }, "Repeat one motion"),
    Object.keys(sequences).sort().map(s => el("option", { value: s }, s.replaceAll("_", " "))));
  const pickStep = step => {
    if (!Array.isArray(step)) return step?.clip || step || "";
    const total = step.reduce((a, o) => a + (o.weight || 1), 0);
    let r = Math.random() * total;
    for (const o of step) { r -= o.weight || 1; if (r <= 0) return o.clip; }
    return step[0]?.clip || "";
  };
  function runSteps(steps, once = false) {
    playlist = steps || []; index = 0;
    queued = once ? sequence.value : null;
    player.paused = false; sync();
    play(pickStep(playlist[0]) || choose.value);
  }
  function run(key, once = false) { runSteps(sequences[key], once); }
  player.onFrame = (frame, ended) => {
    track.value = frame;
    if (!ended || !playlist.length) return;
    index = (index + 1) % playlist.length;
    if (!index && queued != null) { const key = queued; queued = null; if (key) run(key); else { playlist = []; play(m.stand || ""); } }
    else play(pickStep(playlist[index]));
  };
  track.oninput = () => { player.paused = true; sync(); player.time = +track.value / 30; };
  for (const x of m.motions || []) choose.append(el("option", { value: x.name, selected: x.name === m.stand },
    x.name.replace(/^Mgirl\d+_/, "") + " (" + x.length.toFixed(1) + " s)"));
  choose.onchange = () => { playlist = []; sequence.value = ""; play(choose.value); };
  const toggle = (key, label, checked) => el("label", {}, el("input", { type: "checkbox", checked,
    onchange: e => { options[key] = e.target.checked ? "on" : "off"; play(playing); } }), " " + label);
  const row = (...children) => el("div", { className: "row" }, ...children);
  const scene = el("select", { onchange: e => canvas.style.background = e.target.value },
    ["", "#151821", "#fafafa", "#00ff00"].map((value, i) => el("option", { value }, ["Transparent", "Dark", "White", "Green"][i])));
  const gaze = el("input", { type: "checkbox" });
  const touch = el("input", { type: "checkbox", checked: true });
  const areas = el("input", { type: "checkbox", onchange: () => canvas.parentElement.classList.toggle("areas", areas.checked) });

  let origin;
  canvas.onclick = e => {
    if (!origin || Math.hypot(origin.x - e.clientX, origin.y - e.clientY) > 5 || !touch.checked) return;
    const zones = m.touches || [];
    if (zones.length && player.box) {
      const b = player.box, s = player.zoom * 1.9 / Math.max((b[2] - b[0]) * canvas.height / canvas.width, b[3] - b[1]);
      const wx = ((2 * e.offsetX / canvas.clientWidth - 1) - player.pan[0]) / (s * canvas.height / canvas.width) + (b[0] + b[2]) / 2;
      const wy = ((1 - 2 * e.offsetY / canvas.clientHeight) - player.pan[1]) / s + (b[1] + b[3]) / 2;
      const hit = zones.filter(z => wx >= Math.min(z.box[0], z.box[2]) && wx <= Math.max(z.box[0], z.box[2]) && wy >= Math.min(z.box[1], z.box[3]) && wy <= Math.max(z.box[1], z.box[3]))
        .sort((a, b2) => Math.abs(a.box[2] - a.box[0]) * Math.abs(a.box[3] - a.box[1]) - Math.abs(b2.box[2] - b2.box[0]) * Math.abs(b2.box[3] - b2.box[1]))[0];
      if (hit) { runSteps(hit.steps, true); return; }
    }
    const y = e.offsetY / canvas.clientHeight;
    const zone = y < .25 ? "head" : y < .75 ? "body" : "foot";
    const keys = Object.keys(sequences).filter(k => k.includes("touch") && (k.includes(zone) || (zone === "foot" && k.includes("feet"))));
    const key = keys.find(k => k.endsWith("_normal")) || keys[0];
    if (key) run(key, true);
    else {
      const clip = m.motions.find(x => x.name.toLowerCase().includes("touch" + zone));
      if (clip) { playlist = [[{ clip: clip.name, weight: 1 }]]; index = 0; queued = sequence.value; play(clip.name); }
    }
  };
  canvas.onmousedown = e => { origin = { x: e.clientX, y: e.clientY }; };
  canvas.onpointerleave = () => { clearTimeout(timer); };
  gaze.onchange = () => { if (!gaze.checked) { clearTimeout(timer); options.x = options.y = 0; play(playing); } };
  canvas.onmousemove = e => {
    if (!gaze.checked || e.buttons) return;
    clearTimeout(timer);
    timer = setTimeout(() => {
      if (player.dead || player.about !== m || !gaze.checked) return;
      options.x = Math.round(200 * e.offsetX / canvas.clientWidth - 100);
      options.y = Math.round(100 - 200 * e.offsetY / canvas.clientHeight);
      play(playing);
    }, 240);
  };
  const layers = m => {
    const find = el("input", { type: "search", placeholder: "Find a layer", style: "width:100%" });
    const list = el("div", { style: "max-height:220px;overflow:auto" });
    const rows = m.meshes.map((x, i) => el("label", { style: "display:block" }, el("input", { type: "checkbox", checked: true,
      onchange: e => { if (e.target.checked) hiddenMeshes.delete(i); else hiddenMeshes.add(i); applyHidden(); } }), " ", x.id || ("mesh " + i)));
    const refresh = () => rows.forEach((r, i) => r.hidden = !find.value || (m.meshes[i].id || "").toLowerCase().includes(find.value.toLowerCase()));
    find.oninput = refresh;
    return el("details", {}, el("summary", {}, "Layers (" + m.meshes.length + ")"), find, list.append(...rows), el("div", { className: "dim" }, "A hidden layer stays hidden in a saved picture and in a loop video."));
  };
  const pictures = loopControls(canvas, name, (time, length, w, h) => {
    if (time === null) { player.capturing = false; return; }
    if (player.dead || player.about !== m || !player.frames) throw new Error("Select a motion before exporting.");
    player.capturing = true;
    const count = player.frames.count, repeats = Math.max(1, Math.round(length * 30 / count));
    player.draw(Math.floor(time / length * repeats * count) % count, w, h);
  }, m.motions.find(x => x.name === m.stand)?.length || 6);
  const result = [
    row("Motion", choose), Object.keys(sequences).length ? row("Sequence", sequence) : null,
    track, row(pause, el("select", { onchange: e => player.speed = +e.target.value },
      [.25,.5,1,1.5,2].map(x => el("option", { value:x, selected:x===1 }, x + "×"))), scene),
    row(toggle("physics", "Physics", true), toggle("blink", "Blink", false), toggle("breath", "Breathing", true)),
    row(el("label", {}, gaze, " Look at pointer"), el("label", {}, touch, " Tap reactions")),
    row(el("label", {}, areas, " Show tap zones")),
    m.expressions.length ? row("Expression", el("select", { onchange: e => { options.expression = e.target.value; play(playing); } },
      el("option", { value:"" }, "Default"), m.expressions.map(x => el("option", {}, x)))) : null,
    m.meshes?.length ? layers(m) : null,
    row(el("button", { onclick: () => canvas.toBlob(blob => downloadMedia(blob, name + ".png")) }, "Save PNG"),
      el("button", { onclick: () => save(url("models/archive", {name, mod:mod()})) }, "Cubism ZIP")),
    pictures
  ];
  return { controls: result, play };
}
