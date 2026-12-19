"""Which models of the game folder nothing in the game loads: the list marks them "unused".

A model counts as used when any of these holds:
  * a game table names it (the catalog gives it a card, outfit, skin, animated card or title name);
  * a row of any game table (setting.u, all TextAssets) holds the model's girl in a girl column and the model's id in
    a model, suit, skin, dress or spine column, or any table holds its bundle name (girl02_2da7001);
  * another bundle depends on its bundle (a UI prefab that holds it: ui_twelfthtower_prefab.u holds girl02_2da3009);
  * its card prefab exists (l2dcard/girlNN_s<id>_prefab.u);
  * a story script loads it (com.u: "load live2d <girl> <id>", or a call of a functions.txt helper such as
    "call load_lielajin (2, ...)" that runs "load live2d 108 clothes"): main story, gacha and vow scenes.
The client scripts find Spine models in the UI prefabs by name, so the dependency scan covers them. Everything else is
"unused" [INFER: the C# side may load a model by a built name this scan cannot see].

The scan reads every bundle's dependency list (a few minutes); the result is kept in <cache>/usage.json with a stamp
of the game folder, and made again when the folder changes.
"""
import json
import os
import re
import threading
import time

import catalog

VERSION = 3
GIRL_COL = re.compile(r"^(girlid|girl|girl_id|npcid|roleid|charid|heroid)$", re.I)
MODEL_COL = re.compile(r"model|l2d|spine|2da|suit|skin|dress|cloth|body", re.I)
NAMED_KINDS = {"Card", "Live2D card", "Dress-up skin", "Outfit", "Animated card", "Title animation", "Title screen",
               "Base body (not in game)"}


def stamp(roots):
    """Count, total size and newest time of the bundles of the game folder."""
    n = size = newest = 0
    for b in catalog.roots_of(roots):
        for dp, _, fs in os.walk(b):
            for f in fs:
                if f.endswith(".u"):
                    st = os.stat(os.path.join(dp, f))
                    n, size, newest = n + 1, size + st.st_size, max(newest, int(st.st_mtime))
    return [n, size, newest]


def table_refs(setting_path):
    """({girl id: {model ids}}, lower-cased text of every table) from all TextAssets of setting.u."""
    import game_data
    with open(setting_path, "rb") as f:
        env = game_data.load_env(f.read())
    refs, texts = {}, []
    for o in env.objects:
        if o.type.name != "TextAsset":
            continue
        s = o.read().m_Script
        b = s.encode("utf-8", "surrogateescape") if isinstance(s, str) else bytes(s)
        text = b.decode("utf-8", "replace")
        texts.append(text.lower())
        lines = text.splitlines()
        hdr = next((ln.split("\t") for ln in lines[:3] if any(ln.split("\t")) and
                    all(re.match(r"^[A-Za-z0-9_\[\],]*$", x) for x in ln.split("\t"))), None)
        if not hdr:
            continue
        gi = [i for i, h in enumerate(hdr) if GIRL_COL.match(h)]
        if not gi and hdr[0].lower() == "id" and "dressId" in hdr:     # live2d/action.txt: id is the girl
            gi = [0]
        mi = [i for i, h in enumerate(hdr) if MODEL_COL.search(h)]
        if not gi or not mi:
            continue
        for ln in lines[2:]:
            c = ln.split("\t")
            for g in gi:
                if g < len(c) and c[g].strip().isdigit():
                    ids = refs.setdefault(int(c[g]), set())
                    for m in mi:
                        if m < len(c):
                            ids.update(int(v) for v in re.findall(r"\d+", c[m]))
    return refs, "\n".join(texts)


STORY_BUNDLE = "com.u"


def story_refs(roots):
    """{girl id: {model ids}} that the story scripts of com.u load (main story, gacha, vow and event scenes)."""
    import UnityPy
    texts = []
    for b in catalog.roots_of(roots):
        p = os.path.join(b, STORY_BUNDLE)
        if not os.path.isfile(p):
            continue
        try:
            env = UnityPy.load(p)
        except Exception:
            continue
        for o in env.objects:
            if o.type.name == "TextAsset":
                d = o.read()
                sc = d.m_Script
                raw = sc.encode("utf-8", "surrogateescape") if isinstance(sc, str) else bytes(sc)
                texts.append((d.m_Name, raw.decode("utf-8", "replace")))
    # helpers: function load_l2d_x(clothes, order, ...) ... load live2d 108 clothes as x ... end
    helpers = {}
    for name, t in texts:
        for m in re.finditer(r"function\s+(\w+)\s*\(([^)]*)\)(.*?)\n\s*end\b", t, re.S):
            args = [a.strip() for a in m.group(2).split(",")]
            for ld in re.finditer(r"load live2d (\w+) (\w+)", m.group(3)):
                g, c = ld.group(1), ld.group(2)
                helpers.setdefault(m.group(1), []).append(
                    (args.index(g) if g in args else g, args.index(c) if c in args else c))
    refs = {}

    def add(g, c):
        if str(g).isdigit() and str(c).isdigit():
            refs.setdefault(int(g), set()).add(int(c))
    for _, t in texts:
        for ld in re.finditer(r"load live2d (\d+) (\d+)", t):
            add(ld.group(1), ld.group(2))
        for c in re.finditer(r"call (\w+)\s*\(([^)]*)\)", t):
            args = [a.strip() for a in c.group(2).split(",")]
            for g, cl in helpers.get(c.group(1), ()):
                add(args[g] if isinstance(g, int) and g < len(args) else g,
                    args[cl] if isinstance(cl, int) and cl < len(args) else cl)
    return refs


def dependency_users(roots):
    """{dependency path ("2danimation/x.u", "l2d/girlNN/l2dX.u"): [bundles that depend on it]}."""
    import UnityPy
    users = {}
    for b in catalog.roots_of(roots):
        for dp, _, fs in os.walk(b):
            for f in fs:
                p = os.path.join(dp, f)
                if not f.endswith(".u") or os.path.getsize(p) > 60_000_000:
                    continue
                try:
                    env = UnityPy.load(p)
                    for o in env.objects:
                        if o.type.name == "AssetBundle":
                            for d in o.read().m_Dependencies:
                                if d.startswith(("2danimation/", "l2d/")):
                                    users.setdefault(d, []).append(os.path.relpath(p, b).replace("\\", "/"))
                            break
                except Exception:      # a bundle UnityPy cannot read (setting.u, lua.u are not plain bundles)
                    continue
    return users


def unused(models, roots, setting_path):
    refs, text = table_refs(setting_path) if setting_path and os.path.isfile(setting_path) else ({}, "")
    users = dependency_users(roots)
    for g, ids in story_refs(roots).items():
        refs.setdefault(g, set()).update(ids)
    out = []
    for m in models:
        if m.get("kind") in NAMED_KINDS or m["key"].startswith("title/"):
            continue
        girl, suit = m["key"].split("/")
        g = catalog.girl_id(girl)
        num = re.match(r"(?:l2d|2da)(\d+)$", suit)
        if num and int(num.group(1)) in refs.get(g, ()):
            continue
        if ("%s_%s" % (girl, suit)).lower() in text:
            continue
        dep = ("2danimation/%s_%s.u" % (girl, suit)) if suit.startswith("2da") else "l2d/%s/%s.u" % (girl, suit)
        if dep in users:
            continue
        if num and any(os.path.isfile(os.path.join(b, "l2dcard", "%s_s%s_prefab.u" % (girl, num.group(1))))
                       for b in catalog.roots_of(roots)):
            continue
        out.append(m["key"])
    return out


_lock = threading.Lock()


def make(models, roots, setting_path, cache, log=print):
    """Write <cache>/usage.json when it is missing or the game folder changed; returns True when it wrote."""
    path = os.path.join(cache, "usage.json")
    st = stamp(roots)
    with _lock:
        try:
            with open(path, encoding="utf-8") as f:
                old = json.load(f)
            if old.get("version") == VERSION and old.get("stamp") == st:
                return False
        except (OSError, ValueError):
            pass
        t0 = time.time()
        rep = {"version": VERSION, "stamp": st, "unused": unused(models, roots, setting_path)}
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rep, f, indent=1)
        os.replace(tmp, path)
        log("usage: %d models marked unused (%.0f s)" % (len(rep["unused"]), time.time() - t0))
        return True
