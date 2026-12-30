async function savesPage() {
  const l = await call("saves"), side = el("div", { className: "side" }), wide = el("div", { className: "wide" });
  const open = safe(async (id, b) => { if (!canLeaveSave()) return; dirty = null; side.querySelectorAll(".on").forEach(x => x.classList.remove("on")); b?.classList.add("on"); form(wide, await call(url("saves/open", { id })), async to => { await savesPage(); [...page.querySelectorAll(".side button")].find(x => x.dataset.id === to)?.click(); }); });
  side.append(el("button", { className: "main", style: "background:var(--mark);margin-bottom:8px", onclick: () => pick(".json", async f => { if (!canLeaveSave()) return; const r = await call(url("saves/load", { name: f.name }), f); dirty = null; await savesPage(); [...page.querySelectorAll(".side button")].find(x => x.dataset.id === r.id)?.click(); }) }, "Open a save file"));
  for (const s of l.saves) { const b = el("button", { "data-id": s.id, onclick: () => open(s.id, b) }, s.name, el("br"), el("small", { className: "dim" }, s.at), s.headline && el("br"), s.headline && el("small", { className: "dim" }, s.headline)); side.append(b);
    if (s.id.startsWith("backup/")) side.append(el("button", { onclick: safe(async () => { if (!canLeaveSave()) return; if (!confirm("Put this backup into the game? The save that is there now is kept as a backup first. Close the game first.")) return; const r = await call("saves/restore", { id: s.id }); dirty = null; await savesPage(); say(r.log.join("\n")); }) }, "Restore this backup into the game")); }
  wide.append(el("p", { className: "dim" }, "A save from a phone: on the phone, Manage saves, Export save. Open that file here, change it, save it as a file, and import it on the phone.")); fill(page, side, wide);
}
function form(to, s, after) {
  const q = { id: s.id, next: {}, first: {} }, mark = () => { dirty = q; bar.disabled = false; }, put = (part, key, v) => { (q[part][key[0]] ??= {}); if (key.length === 1) q[part][key[0]] = v; else if (key.length === 2) q[part][key[0]][key[1]] = v; else (q[part][key[0]][key[1]] ??= {})[key[2]] = v; mark(); };
  const num = (part, key, value, most, small, least = 0) => el("input", { type: "number", className: small ? "small" : "", value, min: least, max: most, onchange: e => { if (e.target.value === "") e.target.value = value; put(part, key, Math.round(Number(e.target.value))); } });
  const bar = el("button", { className: "main", disabled: true, onclick: safe(async () => { const r = await call("saves/edit", q); dirty = null; await after(r.id); say(r.log.length ? r.log.join("\n") : "Nothing was changed."); }) }, s.live ? "Save into the game" : "Keep these changes");
  const table = (heads, rows) => el("table", {}, el("tr", {}, heads.map(h => el("th", {}, h))), rows.map(r => el("tr", {}, r.map(c => el("td", {}, c)))));
  const adder = (all, add) => { const id = "l" + Math.random().toString(36).slice(2), i = el("input", { placeholder: "Name", style: "width:320px" }); i.setAttribute("list", id); return el("div", { className: "row" }, i, el("datalist", { id }, all.map(x => el("option", { value: `${x.name} [${x.key}]` }))), el("button", { onclick: () => { const x = all.find(x => `${x.name} [${x.key}]` === i.value); if (!x) return say("Choose a name from the list.", true); add(x); i.value = ""; say(`${x.name}: added when you save.`); } }, "Add")); };
  const click = (text, onclick) => el("button", { onclick }, text);
  const set = (i, value) => { i.value = value; i.dispatchEvent(new Event("change")); };
  const row = (...children) => el("div", { className: "row" }, children);
  const opt = (value, text, selected = false) => el("option", { value, selected }, text);
  const choose = (title, options) => el("select", { "aria-label": title }, options);
  const player = (part, data) => {
    const level = num(part, ["level"], data.level, data.mostLevel, true, 1);
    const cap = () => +level.value >= data.mostLevel ? 0 : Math.max(0, (data.expCaps[level.value] || 1) - 1);
    const exp = num(part, ["exp"], data.exp, cap(), true), help = el("small", { className: "dim" });
    const refresh = () => { exp.max = cap(); help.textContent = "of " + cap(); };
    level.addEventListener("change", () => { refresh(); set(exp, Math.min(+exp.value, cap())); });
    refresh();
    return row(data.name || "No name", "Level", level, "EXP", exp, help,
      part === "next" && ["Proficiency", num(part, ["proficiency"], data.proficiency, 100000000)]);
  };
  const girls = (part, data) => fold("Girls", () => {
    const next = part === "next";
    const rows = data.girls.map(x => [x.name, num(part, ["girls", x.id], x.level, x.most || 100, true, 1),
      ...(next ? [num(part, ["moods", x.id], x.mood, 100, true)] : [])]);
    return [row(click("Max affection", () => rows.forEach(r => set(r[1], r[1].max))),
      next && click("Full mood", () => rows.forEach(r => set(r[2], 100)))),
      table(next ? ["Name", "Affection", "Mood"] : ["Name", "Affection"], rows)];
  });
  const clothes = (part, data) => fold("Outfits (" + data.outfits.filter(o => o.owned).length + " of " + data.outfits.length + ")", () => {
    const byGirl = new Map(), pending = new Set();
    for (const x of data.outfits) {
      if (!byGirl.has(x.owner)) byGirl.set(x.owner, row(el("strong", {}, x.owner)));
      const b = click(x.name + (x.owned ? " · owned" : ""), () => {
        if (pending.has(x.key)) pending.delete(x.key); else pending.add(x.key);
        b.setAttribute("aria-pressed", String(pending.has(x.key)));
        b.textContent = x.name + (pending.has(x.key) ? " · added" : "");
        put(part, ["addCostumes"], [...pending]);
      });
      b.disabled = x.owned;
      byGirl.get(x.owner).append(b);
    }
    return byGirl.size ? [...byGirl.values()] : [el("p", {}, "No additional outfits for these characters.")];
  });
  const cards = data => fold("Cards (" + data.cards.length + ")", () => {
    const girlNames = new Map(data.girls.map(g => [String(g.id), g.name]));
    const girl = c => c.key.split("-")[1];
    const ids = [...new Set([...data.cards, ...data.more].map(girl))];
    const filter = choose("Character", [opt("", "All characters"), ...ids.map(id => opt(id, girlNames.get(id) || "Girl " + id))]);
    const rows = data.cards.map(c => {
      const caps = c.caps || data.caps;
      const lv = num("next", ["cards", c.guid, "level"], c.level, caps[c.stage], true, 1);
      const stage = num("next", ["cards", c.guid, "stage"], c.stage, 3, true);
      stage.addEventListener("change", () => {
        lv.max = caps[stage.value] || 70;
        if (+lv.value > +lv.max) set(lv, lv.max);
      });
      const values = [...c.skills];
      return [c.name, stage, lv, ...values.map((v, i) => el("input", { type: "number", className: "small", min: 1, max: 4,
        value: v, onchange: e => { values[i] = Math.round(Number(e.target.value)); put("next", ["cards", c.guid, "skills"], values); } }))];
    });
    const list = table(["Card", "Limit break", "Level", "Tactical", "Passive 1", "Passive 2", "Resistance"], rows);
    const selector = choose("Card to add", []), queue = new Map(), chips = row();
    const refresh = () => {
      const matches = x => !filter.value || girl(x) === filter.value;
      data.cards.forEach((c, i) => { list.rows[i + 1].hidden = !matches(c); });
      const remaining = data.more.filter(x => matches(x) && !queue.has(x.key));
      fill(selector, remaining.length ? remaining.map(x => opt(x.key, x.name + " [" + x.key + "]")) : opt("", "No more cards"));
      fill(chips, [...queue].map(([k, name]) => click(name + " ×", () => { queue.delete(k); update(); })));
    };
    const update = () => { put("next", ["addCards"], [...queue.keys()]); refresh(); };
    filter.onchange = refresh; refresh();
    return [row(filter, click("Max visible cards", () => rows.forEach((r, i) => {
      if (list.rows[i + 1].hidden) return;
      set(r[1], 3); set(r[2], r[2].max); r.slice(3).forEach(input => set(input, 4));
    }))), el("div", { style: "overflow:auto" }, list), row(selector, click("Add card", () => {
      if (!selector.value) return;
      queue.set(selector.value, selector.selectedOptions[0].textContent); update();
    })), chips];
  });
  const story = (part, data) => fold("Stages", () => {
    const chapters = data.chapters, normal = chapters.filter(c => c.difficulty === "Normal");
    const upTo = choose("Clear normal stages through", normal.map((c, i) => opt(i, c.name)));
    const diff = choose("Difficulty", [opt("", "All difficulties"), ...[...new Set(chapters.map(x => x.difficulty).filter(Boolean))].map(d => opt(d, d))]);
    const boxes = new Map(), unlocked = [], summaries = [];
    const won = x => q[part].stages?.[x.id] ?? x.won;
    const setWon = (x, yes) => {
      if (won(x) !== yes) put(part, ["stages", x.id], yes);
      if (boxes.has(x.id)) boxes.get(x.id).checked = yes;
    };
    const refresh = () => {
      for (const [b, x] of unlocked) { b.disabled = won(x); b.textContent = won(x) ? "Unlocked" : "Unlock"; }
      for (const [d, c] of summaries) {
        d.hidden = !!diff.value && diff.value !== c.difficulty;
        d.querySelector("summary").textContent = c.name + " · " + c.difficulty + " · " + c.stages.filter(won).length + " of " + c.stages.length;
      }
    };
    const bulk = (list, yes) => { list.forEach(x => setWon(x, yes)); refresh(); };
    diff.onchange = refresh;
    for (const c of chapters) {
      const d = fold(c.name, () => [row(click("All won", () => bulk(c.stages, true)), click("Reset chapter", () => bulk(c.stages, false))),
        el("div", { className: "stages" }, c.stages.map(x => {
          const input = el("input", { type: "checkbox", checked: won(x), onchange: () => bulk([x], input.checked) });
          boxes.set(x.id, input);
          return el("label", { title: x.name }, input, " ", x.name);
        }))]);
      summaries.push([d, c]);
    }
    const index = new Map(chapters.flatMap(c => c.stages.map(x => [x.id, x])));
    const unlocks = (data.unlocks || []).map(u => {
      const x = index.get(u.stage), b = click("Unlock", () => { put(part, ["unlocks"], [...new Set([...(q[part].unlocks || []), u.stage])]); bulk([x], true); });
      unlocked.push([b, x]); return [u.name, x.name, b];
    });
    refresh();
    return [row(diff, normal.length > 0 && ["Normal through", upTo, click("Clear", () => bulk(normal.slice(0, +upTo.value + 1).flatMap(c => c.stages), true))]),
      ...(unlocks.length ? [fold("Feature unlocks", () => [table(["Feature", "Required stage", "Status"], unlocks)])] : []),
      ...summaries.map(([d]) => d)];
  });
  const mode = choose("Experience", [["", "Choose on next start"], ["f2p", "Free to play"], ["monthly", "Monthly budget"], ["whale", "Whale"]].map(([v, text]) => opt(v, text, v === s.mode)));
  mode.onchange = () => { q.mode = mode.value; mark(); };
  fill(to, el("div", { className: "stick row" }, el("h2", { className: "grow", style: "margin:0" }, s.name), bar,
    click("Discard changes", () => { if (!dirty || confirm("Discard your changes?")) { dirty = null; form(to, s, after); } }),
    click("Save as file", () => dirty ? say("Save your changes first.", true) : save(url("saves/export", { id: s.id })))),
    s.live && el("p", { className: "dim" }, "Close the game first. A backup is kept before each edit."),
    row("Experience", mode, el("small", { className: "dim" }, "This choice applies to both stories.")));
  const n = s.next, f = s.first;
  if (n) add(to, el("h2", {}, "NEXT HORIZON"), player("next", n),
    fold("Currencies", () => [table(["Currency", "Number", "Limit"], n.money.map(m => {
      const input = num("next", ["money", m.id], m.count, m.most);
      return [m.name, input, row(click("Max", () => set(input, m.most)), m.most)];
    }))]), girls("next", n), clothes("next", n), cards(n), story("next", n));
  if (f) add(to, el("h2", { style: "margin-top:24px" }, "FIRST HORIZON"), player("first", f),
    table(["Gold", "Diamonds", "Stamina", "VIP level"], [[num("first", ["gold"], f.gold, 999999999), num("first", ["diamonds"], f.diamonds, 999999999), num("first", ["stamina"], f.stamina, 9999), num("first", ["vipLevel"], f.vip, f.vipTop || 16, true)]]),
    girls("first", f), clothes("first", f),
    fold("Items (" + f.items.length + ")", () => [table(["Item", "Number", "Level"], f.items.map(x => [x.name,
      x.wears ? "" : num("first", ["items", x.guid, "count"], x.count, 99999, false, 1),
      x.wears ? num("first", ["items", x.guid, "level"], x.level, 70, true, 1) : ""])),
      el("h3", {}, "Another item"), adder(f.more, x => {
        const c = x.kind === "item" ? Number(prompt("How many?", "10")) : 1;
        if (c > 0) { (q.first.addItems ??= []).push({ key: x.key, count: Math.round(c) }); mark(); }
      })]), story("first", f));
}
