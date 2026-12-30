async function storyPage() {
  if (contents?.folder !== state.game) { contents = await call("story"); contents.folder = state.game; scene = null; } const entries = []; let serial = 0; const side = el("div", { className: "side" }), wide = el("div", { className: "wide" }), find = el("input", { placeholder: "Search all texts", type: "search", style: "width:100%", onkeydown: e => { if (e.key === "Enter") search(); } });
  const search = safe(async () => { window.stopStory?.(); const token = ++serial; const r = await call(url("story/search", { q: find.value, mod: mod() })); if (token !== serial || !wide.isConnected) return; scene = null; lines(wide, `"${find.value}"`, r.lines, r.more && "Only the first ones are shown.", (sid, key) => open({ id: sid, title: sid }, null, key)); });
  const open = safe(async (s, b, key) => { window.stopStory?.(); const token = ++serial; scene = s; side.querySelectorAll(".on").forEach(x => x.classList.remove("on")); b?.classList.add("on"); const r = await call(url("story/scene", { id: s.id, mod: mod() })); if (token !== serial || !wide.isConnected) return; storyPlayer(wide, entries.find(x => x.id === s.id) ?? s, r, entries, open); wide.scrollTop = 0; if (key) { const t = [...wide.querySelectorAll("textarea")].find(x => x.title === key.replace(/^\w+:/, "")); t?.scrollIntoView({ block: "center" }); } });
  const by = (list, k) => list.reduce((m, x) => m.set(x[k], [...m.get(x[k]) || [], x]), new Map());
  for (const x of contents.groups) for (const s of x.scenes) entries.push({ id: s.id, title: x.title + ": " + s.name }); side.append(find); for (const [story, a] of by(contents.groups, "story")) { side.append(el("h3", {}, story)); for (const [part, b] of by(a, "part")) side.append(fold(part, () => b.map(x => fold(x.title, () => x.scenes.map(s => { const n = { id: s.id, title: x.title + ": " + s.name }, e = el("button", { onclick: () => open(n, e) }, s.name); return e; }))))); }
  fill(page, side, wide); if (scene) await open(scene); else wide.append(el("p", { className: "dim" }, "Choose a scene, or search. A line that you change goes into the mod at once."));
}
function fold(title, inside) { const d = el("details", { ontoggle: () => { if (d.open && d.children.length < 2) d.append(...inside()); } }, el("summary", {}, title)); return d; }
function lines(to, title, all, more, openScene) {
  const tags = {};
  for (const l of all) if (l.key) tags[l.tag || "original"] = (tags[l.tag || "original"] || 0) + 1;
  fill(to, el("div", { className: "lines" }, el("h2", {}, title), Object.keys(tags).length > 1 && el("p", { className: "dim" }, Object.entries(tags).map(([t, n]) => `${t}: ${n}`).join(" · ")), !mod() && el("p", { className: "dim" }, "To change texts, choose a mod at the top or make a new one."), more && el("p", { className: "dim" }, more), all.length === 0 && el("p", {}, "Nothing found."), all.map(l => {
    if (l.kind === "part") return el("div", { className: "part" }, l.note); if (!l.key) return el("div", { className: "note" }, l.note);
    const box = el("textarea", { value: l.text ?? l.original ?? "", rows: 1, spellcheck: true, disabled: !mod(), title: l.key.replace(/^\w+:/, "") }), info = el("small"), undo = el("button", { className: "undo", onclick: () => { box.value = l.original ?? ""; box.onchange(); } }, "Back to the original"), who = el("div", { className: "who", ...(l.scene && openScene ? { title: "Open where this line is played", onclick: () => openScene(l.scene, l.key), style: "cursor:pointer;text-decoration:underline" } : {}) }, l.who || { title: "Title", choice: "Choice" }[l.kind] || ""), row = el("div", { className: "line" }, who, box, info, undo);
    const draw = w => { row.classList.toggle("changed", l.text != null); undo.hidden = l.text == null; info.textContent = [l.tag, l.chinese, l.text != null && "Original: " + (l.original ?? "(no text)"), l.note, l.original == null && l.text == null && "The game has no text for this line.", w && "Check the marks: " + w].filter(Boolean).join("\n"); info.hidden = !info.textContent; };
    box.onchange = safe(async () => { const r = await call("story/edit", { mod: mod(), key: l.key, text: box.value }); l.text = r.text; say(""); draw(r.warning); }); draw(); return row;
  })));
}

function storyPlayer(wide, item, data, entries, open) {
  const script = el("div"), player = el("div", {hidden:true}), button = (text, onclick) => el("button", {onclick}, text);
  const index = entries.findIndex(s => s.id === item.id), previous = button("Previous scene", () => open(entries[index-1])), next = button("Next scene", () => open(entries[index+1]));
  previous.disabled = index < 1; next.disabled = index >= entries.length-1;
  const preview = data.preview, steps = [], targets = new Map(), history = [];
  let jump = null;
  for (const l of preview) {
    if (l.kind === "part") targets.set(l.note.slice(5), steps.length);
    if (!l.key) {
      if (l.note?.startsWith("Goes to part ") && steps.length) steps.at(-1).jump = l.note.slice(13);
      continue;
    }
    if (l.kind === "choice" && l.note?.startsWith("goes to part ") && steps.length) {
      steps.at(-1).choices.push(l); continue;
    }
    if (l.cue?.step && !targets.has(l.cue.step)) targets.set(l.cue.step, steps.length);
    steps.push({line:l, choices:[], jump:l.cue?.next});
  }
  const play = button("Play", () => { script.hidden = true; player.hidden = false; wide.scrollTop = 0; render(); });
  play.disabled = !steps.length;
  const scriptButton = button("Script", () => { pause(); player.hidden = true; script.hidden = false; });
  fill(wide, el("div", {className:"row storyBar"}, previous, next, play, scriptButton), player, script);
  lines(script, item.title, data.lines);
  const edits = new Map(data.lines.filter(l => l.key).map((l,i) => [l.key, script.querySelectorAll("textarea")[i]]));
  const stage = el("div",{className:"storyStage"}), name = el("strong"), text = el("div"), choices = el("div",{className:"row"});
  const canvas = el("canvas",{width:900,height:960}), classicCanvas = el("canvas",{width:1080,height:1440,hidden:true,style:"position:absolute;inset:0;width:100%;height:100%"}), status = el("small",{className:"dim"}), count = el("span");
  const opts = Object.assign({bg:true,chars:true,type:false,music:.32,sound:.5,voice:1}, JSON.parse(localStorage.storyOpts || "{}"));
  const saveOpts = () => { localStorage.storyOpts = JSON.stringify(opts); };
  let typeTimer = null, typeFull = "";
  const optCheck = (key,label) => el("label",{}, el("input",{type:"checkbox",checked:opts[key],onchange:e=>{opts[key]=e.target.checked;saveOpts();render();}}), " ", label);
  const vol = (key,label) => el("label",{className:"dim"}, label+" ", el("input",{type:"range",min:0,max:1,step:.05,value:opts[key],style:"width:70px",oninput:e=>{opts[key]=+e.target.value;saveOpts();applyVol();}}));
  const applyVol = () => { tracks[0].volume = opts.music; tracks[1].volume = opts.voice; tracks[2].volume = opts.sound; };
  const slider = el("input",{type:"range",min:0,max:steps.length-1,value:0,className:"grow",title:"Jump to line",onchange:e => go(Number(e.target.value))});
  const media = id => "/api/" + url("story/media",{id});
  const tracks = [new Audio(),new Audio(),new Audio()]; tracks[0].loop = true; applyVol();
  let at = 0, mute = localStorage.storyMute === "yes", chinese = false, generation = 0, renderer, loaded, about;
  const back = button("Back", () => { if (history.length) { at = history.pop(); render(); } });
  const forward = button("Next", () => go(jump));
  const restart = button("Restart", () => { at = 0; history.length = 0; render(); });
  const sound = button("", () => { mute = !mute; localStorage.storyMute = mute ? "yes" : "no"; render(); });
  const language = button("Chinese", () => { chinese = !chinese; render(); }); language.hidden = !contents.chinese;
  const edit = button("Edit this line", () => { const field = edits.get(steps[at].line.key); scriptButton.click(); field?.scrollIntoView({block:"center"}); field?.focus(); });
  stage.append(canvas,classicCanvas,el("div",{className:"storyText"},name,text,choices));
  stage.onclick = e => { if (e.target.closest("button")) return; if (typeTimer) { clearInterval(typeTimer); typeTimer = null; text.textContent = typeFull; } else if (!forward.disabled) forward.click(); };
  player.append(el("h2",{},item.title),stage,el("div",{className:"row"},back,forward,restart,count,slider,sound,language,edit),el("div",{className:"row"},optCheck("bg","Pictures"),optCheck("chars","Characters"),optCheck("type","Typewriter"),vol("music","Music"),vol("voice","Voice"),vol("sound","Sound")),status);
  function pause() { ++generation; tracks.forEach(a => a.pause()); if (renderer) renderer.speed = 0; }
  function go(n) { if (!Number.isInteger(n) || n < 0 || n >= steps.length || n === at) return; history.push(at); at = n; render(); }
  function words(l) { return (chinese && l.chinese || (edits.get(l.key)?.value ?? l.text ?? l.original ?? l.key)).replace(/<[^>]*>/g,"").replace(/\\n/g,"\n"); }
  function render() {
    const {line,choices:opts,jump:dest} = steps[at], cue = line.cue || {};
    const token = ++generation;
    name.textContent = line.who || (line.kind === "title" ? "Title" : "");
    clearInterval(typeTimer); typeTimer = null; typeFull = words(line);
    if (opts.type && typeFull.length > 1) { text.textContent = ""; let shown = 0; typeTimer = setInterval(() => { shown = Math.min(typeFull.length, shown + 3); text.textContent = typeFull.slice(0, shown); if (shown >= typeFull.length) { clearInterval(typeTimer); typeTimer = null; } }, 16); }
    else text.textContent = typeFull;
    slider.value = at; count.textContent = (at+1)+" / "+steps.length;
    back.disabled = !history.length; jump = dest ? targets.get(dest) : at+1;
    forward.disabled = !!opts.length || jump == null || jump >= steps.length;
    sound.textContent = mute ? "Unmute" : "Mute"; language.textContent = chinese ? "English" : "Chinese";
    fill(choices,opts.map(o => {const n = targets.get(o.note.slice(13)); const b = button(words(o), () => go(n)); b.disabled = n == null || n >= steps.length; return b;}));
    stage.style.backgroundImage = opts.bg !== false && cue.background ? "url("+media(cue.background)+")" : "none";
    status.textContent = "";
    [cue.music,cue.voice,cue.sound].forEach((id,i) => {
      const audio = tracks[i]; audio.muted = mute;
      if (!id) { audio.pause(); audio.removeAttribute("src"); return; }
      if (i !== 0 || audio.getAttribute("src") !== media(id)) audio.src = media(id);
      audio.play().catch(() => { if (token === generation) status.textContent = "This audio cue could not play."; });
    });
    canvas.hidden = true; classicCanvas.hidden = true;
    if (cue.model && opts.chars !== false) (cue.model.startsWith("first:") ? drawClassic(cue,token) : draw(cue,token)).catch(e => { if (token === generation) status.textContent = "Character unavailable. " + e.message; });
  }
  let classicPlayer, classicLoaded, classicGl, classicList;
  async function drawClassic(cue,token) {
    const id = cue.model.slice(6);
    classicList ??= await call("classic");
    if (generation !== token) return;
    const item = classicList.find(x => x.id === id);
    if (!item) throw new Error("This speaker has no FIRST HORIZON model in the catalogue.");
    if (classicLoaded !== id) {
      classicGl ??= classicCanvas.getContext("webgl2", { alpha: true, preserveDrawingBuffer: true });
      if (!classicGl) throw new Error("Enable WebGL 2 to show FIRST HORIZON characters.");
      const Model = (await import("./classic-model.js")).ClassicModel;
      if (generation !== token) return;
      classicPlayer = await Model.load(classicGl, { base: "/api/classic/file?id=" + encodeURIComponent(id) + "&file=", ...item.info });
      classicLoaded = id;
    }
    if (generation !== token) return;
    const stand = item.info?.extract?.stand;
    if (stand && classicPlayer.ready) await classicPlayer.ready(stand);
    if (generation !== token) return;
    classicPlayer.stepClip?.(stand, 0, 0);
    classicPlayer.draw(classicPlayer.bounds(new Set()), classicCanvas.width, classicCanvas.height);
    classicCanvas.hidden = false;
  }
  async function draw(cue,token) {
    const options = { name:cue.model, mod:mod() };
    if (loaded !== cue.model) {
      const m = await call(url("models/open",options));
      if (generation !== token) return;
      const images = await Promise.all(m.textures.map(async t => { const img = new Image(); img.src = "/api/"+url("models/texture",{...options,file:t.file}); await img.decode(); return img; }));
      if (generation !== token) return;
      renderer ||= new ModelView(canvas); renderer.model(m,images); loaded = cue.model; about = m;
    }
    const motion = about.motions?.find(m => m.name === cue.motion || (cue.motion && m.name.endsWith("_" + cue.motion)))?.name || about.stand || "";
    const frames = await call(url("models/frames",{...options,motion,fps:24}),undefined,"bytes");
    if (generation !== token) return;
    renderer.motion(new Float32Array(frames),24); renderer.speed = 1; canvas.hidden = opts.chars === false;
  }
  function keys(e) {
    if (player.hidden || e.altKey || e.ctrlKey || e.metaKey || e.target.closest("textarea,input,select,dialog")) return;
    if (e.key === " " && typeTimer) { e.preventDefault(); clearInterval(typeTimer); typeTimer = null; text.textContent = typeFull; return; }
    const key = {ArrowLeft:back, ArrowRight:forward, " ":forward, m:sound, l:language, e:edit}[e.key];
    if (key && !key.hidden) { e.preventDefault(); key.click(); }
  }
  document.addEventListener("keydown",keys);
  window.stopStory = () => { pause(); renderer?.stop(); document.removeEventListener("keydown",keys); window.stopStory = null; };
}
