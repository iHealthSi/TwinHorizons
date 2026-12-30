"use strict";
// The installed game's FIRST HORIZON, Spine and static art share the same camera and export controls.
async function classicModels(root) {
  window.stopClassic?.();
  const { SHAPES, DEFAULT_ASPECT } = await import("./screen.js");
  const search = el("input", { type: "search", placeholder: "Find a model or card", style: "width:100%" });
  const group = el("select", { style: "width:100%" }), list = el("div"), stage = el("div", { className: "stage" }), tools = el("div", { className: "tools" });
  const labels = { classic: "FIRST HORIZON · Live2D", spine: "NEXT HORIZON · Spine", static: "NEXT HORIZON · Pictures",
    titles: "NEXT HORIZON · Title screens" };
  fill(root, el("div", { className: "side" }, group, search, list), stage, tools);
  let serial = 0, stop, disposed = false;
  window.stopClassic = () => { disposed = true; ++serial; stop?.(); };
  const all = await call("classic");
  if (disposed) return;
  for (const [kind, title] of Object.entries(labels)) {
    const count = all.filter(x => x.kind === kind).length;
    if (count) group.append(el("option", { value: kind }, title + " (" + count + ")"));
  }
  const open = safe(async item => {
    const seq = ++serial, current = () => seq === serial && root.isConnected;
    stop?.(); stop = null;
    const base = "/api/classic/file?id=" + encodeURIComponent(item.id) + "&file=";
    const canvas = el("canvas", { width: 1080, height: 1440, style: "touch-action:none;cursor:grab" });
    fill(stage, canvas);
    const status = el("p", { className: "dim" }, "Loading…");
    fill(tools, el("h2", {}, item.title), status);
    let player, image, gl, box, frame, clip, paused = false, exporting = false, t = 0, duration = 0;
    stop = () => { cancelAnimationFrame(frame); player?.release(); gl?.getExtension("WEBGL_lose_context")?.loseContext(); };
    if (item.kind === "static" || item.info?.still) {
      image = new Image();
      image.src = base + "image.png";
      await image.decode();
      box = { x0: 0, y0: 0, x1: image.width, y1: image.height };
    } else {
      const Model = item.kind === "classic" ? (await import("./classic-model.js")).ClassicModel : (await import("./spine-model.js")).SpineModel;
      if (!current()) return;
      gl = canvas.getContext("webgl2", { stencil: true, alpha: true, preserveDrawingBuffer: true });
      if (!gl) throw new Error("Enable WebGL 2 to preview animated models.");
      player = await Model.load(gl, { base, ...item.info });
      if (!current()) { player.release(); return; }
      if (item.kind === "spine" && !player.pages.size) throw new Error("This Spine model has no available texture pages.");
    }
    if (!current()) return;
    let zoom = 1, panX = 0, panY = 0, drag;
    function draw() {
      const w = canvas.width, h = canvas.height;
      const pad = player?.isTitle ? 1 : 1.04;   // a title's frame fills the canvas edge to edge
      const unit = Math.max((box.x1 - box.x0) / w, (box.y1 - box.y0) / h) * pad / zoom;
      const cx = (box.x1 + box.x0) / 2 - panX * w * unit, cy = (box.y1 + box.y0) / 2 + panY * h * unit;
      if (image) {
        const ctx = canvas.getContext("2d");
        ctx.clearRect(0, 0, w, h);
        ctx.drawImage(image, w / 2 - cx / unit, h / 2 - (image.height - cy) / unit, image.width / unit, image.height / unit);
      } else {
        gl.viewport(0, 0, w, h);
        gl.clear(gl.COLOR_BUFFER_BIT | gl.STENCIL_BUFFER_BIT);
        player.draw({ x0: cx - w*unit/2, x1: cx + w*unit/2, y0: cy - h*unit/2, y1: cy + h*unit/2 }, w, h);
      }
    }
    const resize = () => {
      if (exporting || !box || !current() || !stage.clientWidth) return;
      const frame = player?.isTitle && player.scene ? player.scene.frame : null;
      // a title keeps its screen frame's aspect on any stage (letterboxed, never stretched); other views follow the stage
      const aspect = frame ? frame[0] / frame[1]
        : Math.max(.25, Math.min(4, stage.clientWidth / Math.max(1, stage.clientHeight)));
      canvas.width = Math.round(1600 * Math.min(1, aspect));
      canvas.height = Math.round(1600 * Math.min(1, 1/aspect));
      canvas.style.objectFit = frame ? "contain" : "";
      draw();
    };
    const observer = new ResizeObserver(resize);
    const dispose = stop;
    stop = () => { observer.disconnect(); dispose(); };
    observer.observe(stage);
    canvas.onwheel = e => { e.preventDefault(); zoom = Math.max(.15, Math.min(15, zoom * Math.exp(-e.deltaY*.001))); if (box) draw(); };
    canvas.onpointerdown = e => { canvas.setPointerCapture(e.pointerId); drag = e; };
    canvas.onpointermove = e => {
      if (!drag || !box) return;
      panX += (e.clientX - drag.clientX) / canvas.clientWidth;
      panY += (e.clientY - drag.clientY) / canvas.clientHeight;
      drag = e; draw();
    };
    canvas.onlostpointercapture = () => drag = null;
    status.textContent = "Drag to move. Scroll to zoom.";
    tools.append(el("button", { onclick: () => { zoom = 1; panX = panY = 0; resize(); } }, "Fit"));
    const name = item.title.replace(/[^a-z0-9_-]/gi, "_");
    tools.append(el("button", { onclick: () => el("a", { href: image ? image.src : canvas.toDataURL(), download: name + ".png" }).click() }, "Save PNG"));
    if (player?.isTitle && player.scene) add(tools, el("p", {}, "Screen shape ", el("select", { style: "width:100%", onchange: e => {
      player.setAspect(Number(e.target.value)); box = player.bounds(new Set()); resize();
    } }, SHAPES.map(([label, a]) => el("option", { value: a, selected: a === DEFAULT_ASPECT }, label)))));
    if (image) { resize(); return; }
    const idle = item.info.idle?.length ? item.info.idle : null;
    const hasMotion = !!idle || Object.keys(player.motions).length > 0;   // Hall: a scene without a rig has nothing to play
    const touches = (item.info.touches || []).filter(x => Array.isArray(x.region));
    if (touches.length) status.textContent = "Drag to move. Scroll to zoom. Tap her head, face, nose or hands.";
    const choices = el("select", { style: "width:100%" },
      idle ? el("option", { value: "__idle" }, "Idle — the game's sequence") : null,
      Object.keys(player.motions).map(n => el("option", { value: n }, n)));
    choices.value = idle ? "__idle" : item.info.extract?.stand || choices.value;
    const play = el("button", { onclick: () => { paused = !paused; play.textContent = paused ? "Play" : "Pause"; } }, "Pause");
    const seek = el("input", { type: "range", min: 0, step: .001, value: 0, style: "width:100%" });
    const speed = el("select", {}, [.25,.5,1,1.5,2].map(n => el("option", { value: n, selected: n === 1 }, n + "×")));
    const output = el("div");
    let idleMode = false, idleStep = 0, touchReturn = null;
    const pick = step => step[Math.floor(Math.random() * step.length)];
    function pose(at) { if (clip) player.stepClip(clip, at, 0); draw(); }
    seek.oninput = () => { t = Number(seek.value); pose(t); };
    const loadClip = safe(async (next, rebuild) => {
      if (next && player.ready) await player.ready(next);
      if (!current()) return;
      clip = next; t = 0;
      if (clip) player.stepClip(clip, 0, 0);
      duration = player.motionMeta[clip]?.duration || 0;
      seek.max = duration; seek.value = 0;
      box = player.bounds(new Set()); resize();
      if (rebuild) fill(output, loopControls(canvas, name, seconds => {
        if (!current()) throw new Error("The selected model changed.");
        exporting = seconds != null;
        pose(exporting ? seconds : t);
        return canvas;
      }, duration || 6));
      else pose(0);
    });
    const start = safe(async () => {
      idleMode = choices.value === "__idle"; touchReturn = null;
      if (idleMode) { idleStep = 0; await loadClip(pick(idle[0]), true); }
      else await loadClip(choices.value, true);
    });
    choices.onchange = start;
    let downAt = null;
    const pointerDown = canvas.onpointerdown;
    canvas.onpointerdown = e => { downAt = [e.clientX, e.clientY]; pointerDown?.(e); };
    canvas.onclick = safe(async e => {
      if (!touches.length || !box || !clip || touchReturn || (downAt && Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]) > 5)) return;
      const r = canvas.getBoundingClientRect();
      const wx = box.x0 + (e.clientX - r.left) / r.width * (box.x1 - box.x0);
      const wy = box.y1 - (e.clientY - r.top) / r.height * (box.y1 - box.y0);
      const hit = touches.find(x => wx >= x.region[0] && wx <= x.region[2] && wy >= x.region[1] && wy <= x.region[3]);
      if (!hit) return;
      touchReturn = clip;
      await loadClip(hit.clips[0], false);
    });
    const layers = el("details", {}, el("summary", {}, "Layers"), player.slotIds.map((id, i) =>
      el("label", { style: "display:block" }, el("input", { type: "checkbox", checked: true, onchange: e => {
        if (e.target.checked) player.hidden.delete(i); else player.hidden.add(i);
        draw();
      } }), " ", id)));
    if (hasMotion) add(tools, el("h3", {}, "Motion"), choices, seek, play, speed, output, layers);
    if (player.scene) add(tools, el("p", {},
      el("label", {}, el("input", { type: "checkbox", checked: true, onchange: e => {
        player.showBackground = e.target.checked; if (player.skel) box = player.bounds(new Set()); resize();
      } }), " Background"), "  ",
      el("label", {}, el("input", { type: "checkbox", checked: true, onchange: e => {
        player.showLogo = e.target.checked; draw();
      } }), " Logo")));
    if (hasMotion) await start();
    else if (player.isTitle && player.scene) { box = player.bounds(new Set()); resize(); }
    let prev = performance.now();
    function tick(now) {
      if (!current()) return;
      if (!paused && !exporting && duration) {
        const before = t;
        t = (t + Math.min(.1, (now-prev)/1000) * Number(speed.value)) % duration;
        if (t < before && touchReturn) { const back = touchReturn; touchReturn = null; loadClip(back, false); }
        else if (t < before && idleMode) { idleStep = (idleStep + 1) % idle.length; loadClip(pick(idle[idleStep]), false); }
        else { seek.value = t; pose(t); }
      }
      prev = now; frame = requestAnimationFrame(tick);
    }
    if (current() && hasMotion) tick(prev);
  });
  function refresh(selectFirst) {
    const q = search.value.trim().toLowerCase();
    const rows = all.filter(x => x.kind === group.value && (x.title + " " + x.id).toLowerCase().includes(q));
    fill(list, rows.map(item => {
      const b = el("button", { onclick: () => { list.querySelector(".on")?.classList.remove("on"); b.classList.add("on"); open(item); } }, item.title);
      return b;
    }));
    if (!rows.length) fill(list, "No matching models.");
    else if (selectFirst) list.firstChild.click();
  }
  group.onchange = () => { search.value = ""; refresh(true); };
  search.oninput = () => refresh(false);
  refresh(true);
}
