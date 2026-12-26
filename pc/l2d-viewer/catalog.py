"""Catalog of the Live2D models in the game bundles, and the in-game behaviour of each model.

The tables come from a folder of plain-text tables (game_data.materialize writes it from setting.u and lang.u):
girl names from girl/GirlInfo + lang.json; a card model (ModelId < 1000 or a Live2D card 80xx) from
item/charactercard.txt (DescriptionIndex -> "item.<key>", ClothName -> outfit name); a dress-up skin from
girl/SpineSuit.txt (ClothName key).

Behaviour (what the game plays): live2d/action.txt -> sequence.txt -> motions.txt, read the way the client does
(the Lua screens UI_Main and UI_Girl call Live2DMgr; the C# side is data driven by these tables):
  * idle   = action loop_day (else loop_fulltime / lose_focus), motion cell of an affection band, + "_normal" =
             a sequence key; each sequence cell is one step, "A,500;B,500" = weighted random pick.
  * touch  = action rows with a region [xmin, xmax, ymin, ymax] in model units; cells are
             "pointer-release, drag-release, while-dragging" sequence keys.
  * a row with dressId = this model's id wins over the girl's default row (empty dressId) of the same action.
  * motions.txt maps a logical name (Lgirl04_stand) to a clip (Mgirl04_stand), per SuitId (else the default row).
"""
import json
import os
import re

# girlNN/l2dXX: a Live2D bundle (l2d/girlNN/); girlNN/2daXX: a Spine bundle (2danimation/girlNN_2daXX.u);
# title/<name>: a title screen (spine_catalog.TITLES); classic/<name>: a model of the classic client (classic.py)
KEY_RE = re.compile(r"^(girl\d{2,4}/(l2d|2da)[0-9a-z_]+|girl\d{2}/stars|title/[a-z]+|classic/[a-z]{2,32})$")


def valid_key(key):
    return bool(KEY_RE.match(key or ""))


# ------------------------------------------------------------------------------------------------ table reading
def read_lines(path):
    with open(path, "rb") as f:
        raw = f.read()
    for enc in ("utf-8-sig", "gbk"):
        try:
            return raw.decode(enc).splitlines()
        except UnicodeDecodeError:
            pass
    return raw.decode("utf-8", "replace").splitlines()


def read_table(path, key_row=None, must=None):
    """Rows as dicts. key_row = index of the line with the column names, or None: the first of the first four
    lines that has the column `must` (dumps differ: some start with a type row and a comment row)."""
    if not path or not os.path.isfile(path):
        return []
    lines = read_lines(path)
    if key_row is None:
        key_row = next((i for i in range(min(4, len(lines))) if must in lines[i].split("\t")), 0)
    keys = lines[key_row].split("\t")
    out = []
    for ln in lines[key_row + 1:]:
        if not ln.strip():
            continue
        cells = ln.split("\t")
        out.append({k: (cells[i] if i < len(cells) else "") for i, k in enumerate(keys) if k})
    return out


def find_ci(root, rel):
    """Case-insensitive lookup of root/rel (dumps use lower-case names, AssetRipper keeps the case)."""
    if not root:
        return None
    cur = root
    for part in rel.split("/"):
        if not os.path.isdir(cur):
            return None
        hit = next((n for n in os.listdir(cur) if n.lower() == part.lower()), None)
        if hit is None:
            return None
        cur = os.path.join(cur, hit)
    return cur


_cache = {}


def cached(name, fn):
    if name not in _cache:
        _cache[name] = fn()
    return _cache[name]


def lang(path):
    def load():
        if not path or not os.path.isfile(path):
            return {}
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return cached(("lang", path), load)


def girl_id(girl):
    return int(girl[4:])


def model_id(suit):
    m = re.match(r"l2d(\d+)", suit)
    return int(m.group(1)) if m else -1


# ------------------------------------------------------------------------------------------------ names
def names(tables, lang_path=None, cards_path=None):
    lang_path = lang_path or find_ci(tables, "lang.json")
    cards_path = cards_path or find_ci(tables, "item/charactercard.txt")

    def build():
        L = lang(lang_path)
        out = {}
        for r in read_table(find_ci(tables, "girl/girlinfo.txt"), must="GirlId"):
            try:
                g = int(r["GirlId"])
            except (KeyError, ValueError):
                continue
            # the English name: GirlName, or for other characters BoyName, ManName, AnimalName, MonsterName, then
            # NickName; the table's GirlCode (a Chinese code like "tongzi") only when the text has none
            en = next((L.get("_GirlInfo.%d.%s" % (g, f)) for f in ("GirlName", "BoyName", "ManName", "AnimalName",
                                                                   "MonsterName", "NickName")
                       if L.get("_GirlInfo.%d.%s" % (g, f))), "")
            out["girl%02d" % g] = {"name": en or r.get("GirlCode", ""),
                                   "nick": L.get("_GirlInfo.%d.NickName" % g, "")}
        # cards: Genre 1, Detail = girl, ModelId -> model; keep the highest Level row of a model
        for r in read_table(cards_path, must="ModelId"):
            if r.get("Genre") != "1":
                continue
            try:
                g, mid, lvl = int(r["Detail"]), int(r["ModelId"]), int(r.get("Level") or 0)
            except (KeyError, ValueError):
                continue
            card = L.get("item." + r.get("DescriptionIndex", ""), "")
            outfit = L.get(r.get("ClothName", ""), "")
            cid = "%s-%s-%s-%s" % (r["Genre"], r["Detail"], r["Particular"], r["Level"])
            keys = [("girl%02d/l2d%02d" % (g, mid) if mid < 100 else "girl%02d/l2d%d" % (g, mid), "Card")]
            # Live2D card prefab id -> its own model bundle:
            # H80NN -> l2d80NN, S3xxx -> l2d3xxx, S0NN -> l2d50NN
            lc = re.match(r"girl\d+_([HS])(\d+)$", r.get("L2dCardId", ""), re.I)
            if lc:
                kind_, num = lc.group(1).upper(), lc.group(2)
                lm = int(num) if (kind_ == "H" or num.startswith("3")) else 5000 + int(num)
                lkey = "girl%02d/l2d%d" % (g, lm)
                keys = [(k, kd) for k, kd in keys if k != lkey] + [(lkey, "Live2D card")]
            for key, kind in keys:
                prev = out.get(key)
                if prev and prev.get("_lvl", -1) >= lvl:
                    continue
                out[key] = {"name": card or outfit or key, "outfit": outfit, "kind": kind, "card": cid,
                            "pic": r.get("PicCard", ""), "_lvl": lvl}
        # default outfits: girl/suit.txt (Name is Chinese only; SuitId = the L2D model id)
        for r in read_table(find_ci(tables, "girl/suit.txt"), must="GirlId"):
            try:
                g, mid = int(r["GirlId"]), int(r["SuitId"])
            except (KeyError, ValueError):
                continue
            key = "girl%02d/l2d%02d" % (g, mid) if mid < 100 else "girl%02d/l2d%d" % (g, mid)
            if key not in out:
                out[key] = {"name": "Default outfit" if mid == 0 else "Outfit %d" % mid, "outfit": r.get("Name", ""),
                            "kind": "Outfit"}
        for r in read_table(find_ci(tables, "girl/spinesuit.txt"), must="GirlId"):
            try:
                g, mid = int(r["GirlId"]), int(r["ModelId"])
            except (KeyError, ValueError):
                continue
            key = "girl%02d/l2d%02d" % (g, mid) if mid < 100 else "girl%02d/l2d%d" % (g, mid)
            # a skin wins over the card rows of its model: those are hidden skin cards (Particular 71, 72) titled
            # "Official Dress - Rococo" for every girl. ModelName ("ui.SuitItemNN") is the skin's own short name;
            # ClothName swaps the names of SuitItem08 and 09 (girls 9 and 16) in the game's text.
            name = L.get(r.get("ModelName", ""), "") or L.get(r.get("ClothName", ""), "") or r.get("Nul", key)
            out[key] = {"name": name, "outfit": L.get(r.get("ClothName", ""), ""), "kind": "Dress-up skin",
                        "suit": r.get("SuitId", "")}
        for v in out.values():
            v.pop("_lvl", None)
        return out
    return cached(("names", tables, lang_path, cards_path), build)


def po_yi(tables):
    """{key: info} of the dress-up skins with a torn-clothes brush (girl/spinesuit.txt, PoYiId above 0).

    The row's ModelId is the number of the Live2D (l2dNNNN) or Spine (2daNNNN) bundle. ReplaceTex is the other
    picture shown under the pointer; PoYiTime is in the table's units (5 by default), and PoYiAnimation is a
    logical motions.txt name (resolved to a clip by behaviour)."""
    def load():
        out = {}
        for r in read_table(find_ci(tables, "girl/spinesuit.txt"), must="GirlId"):
            try:
                g, mid, pid = int(r["GirlId"]), int(r["ModelId"]), int(r.get("PoYiId") or 0)
            except (KeyError, ValueError):
                continue
            if pid <= 0:
                continue
            try:
                takes = float(r.get("PoYiTime") or 0)
            except ValueError:
                takes = 0
            info = {
                "id": pid,
                "time": takes if takes > 0 else 5.0,
                "animation": (r.get("PoYiAnimation") or "").strip(),
                "replace": (r.get("ReplaceTex") or "").replace("\\", "/").rsplit("/", 1)[-1],
                "replaced": (r.get("ReplacedTex") or "").replace("\\", "/").rsplit("/", 1)[-1],
            }
            for fmt in ("l2d", "2da"):
                key = "girl%02d/%s%02d" % (g, fmt, mid) if mid < 100 else "girl%02d/%s%d" % (g, fmt, mid)
                out[key] = info
        return out
    return cached(("poYi", tables), load)


def roots_of(bundles):
    return [bundles] if isinstance(bundles, str) else [b for b in bundles if b]


# A Live2D bundle holds a moc3 and textures. Measured 2026-11-29 on the English release data: the
# smallest model bundle is girl119/l2d02.u, 519,842 bytes; l2d/girl111/l2d999.u is 363 bytes and holds only an
# AssetBundle and a TextAsset "encrypt", no model. scan() leaves out bundles smaller than this.
MIN_MODEL_BUNDLE = 16 * 1024


def scan(bundles):
    """(girl, suit, path) of every l2d/girlNN/l2d*.u under the bundle roots (one path or a list; the first root
    that has a model wins), girls by number, models by id."""
    seen, out = set(), []
    for b in roots_of(bundles):
        root = os.path.join(b, "l2d")
        if not os.path.isdir(root):
            continue
        for g in os.listdir(root):
            gd = os.path.join(root, g)
            if not (re.match(r"girl\d+$", g) and os.path.isdir(gd)):
                continue
            for f in os.listdir(gd):
                if f.startswith("l2d") and f.endswith(".u") and (g, f[:-2]) not in seen:
                    if os.path.getsize(os.path.join(gd, f)) < MIN_MODEL_BUNDLE:
                        continue   # holds no model; a later root may still have the real one
                    seen.add((g, f[:-2]))
                    out.append((g, f[:-2], os.path.join(gd, f)))
    out.sort(key=lambda r: (girl_id(r[0]), model_id(r[1]), r[1]))
    return out


def find_bundle(bundles, key):
    """Path of the bundle of key (girlNN/l2dSUIT) in the first root that has it, or None."""
    girl, suit = key.split("/")
    for b in roots_of(bundles):
        p = os.path.join(b, "l2d", girl, suit + ".u")
        if os.path.isfile(p):
            return p
    return None


def outfit_name(card_title, *girl_names):
    """A card is titled "<outfit> - <girl>" ("Casual - Cornelia", "Moon-viewing·Cornelia"; the girl is her short name,
    "Juno" for "Juno Emmons"). The list groups models by girl, so show the outfit alone, as the game's Fashion tab
    does. `girl_names`: her full name, nick name and the words of the full name. Another girl's name (a card filed
    under a girl it is not for) or none of these: the title as it is."""
    names = {n for full in girl_names if full for n in [full] + full.split()}
    for n in sorted(names, key=len, reverse=True):
        m = re.match(r"^(.+?)\s*[-·]\s*" + re.escape(n) + r"$", card_title)
        if m:
            return m.group(1)
    return card_title


# A private, texture-only outfit shares its base model's rig, clips and interaction tables.
# Require a suffix so a local outfit cannot override a numbered game model.
CUSTOM_KEY = re.compile(r"girl[0-9]{2,4}/l2d[0-9]+_[a-z0-9_]+")
TEXTURE = re.compile(r"textures/texture_[0-9]+\.png")


def custom_variant(bundles, cache, key):
    if not CUSTOM_KEY.fullmatch(key) or find_bundle(bundles, key):
        return None
    folder = os.path.join(cache, "custom", key)
    try:
        with open(os.path.join(folder, "custom.json"), encoding="utf-8-sig") as f:
            info = json.load(f)
        if not isinstance(info, dict) or not all(isinstance(info.get(k), str) and info[k].strip()
                                                for k in ("base", "name")):
            return None
        girl, suit = key.split("/")
        base = info["base"]
        if not re.fullmatch(girl + r"/l2d[0-9]+", base) or not find_bundle(bundles, base):
            return None
        textures = ["textures/" + file for file in os.listdir(os.path.join(folder, "textures"))]
        if not any(TEXTURE.fullmatch(t) and os.path.isfile(os.path.join(folder, t)) for t in textures):
            return None
        return {"key": key, "girl": girl, "suit": suit, "modelId": model_id(suit),
                "name": info["name"], "outfit": str(info.get("outfit", "")), "card": "",
                "format": "live2d", "kind": "Custom", "customBase": base,
                "extracted": os.path.isfile(os.path.join(cache, "models", base, "extract.json")),
                "thumb": os.path.isfile(os.path.join(cache, "thumbs", key + ".png"))}
    except (OSError, ValueError):
        return None


def custom_models(bundles, cache):
    from pathlib import Path
    root = Path(cache) / "custom"
    for manifest in sorted(root.glob("girl*/l2d*_*/custom.json")):
        row = custom_variant(bundles, cache, manifest.parent.relative_to(root).as_posix())
        if row:
            yield row


def build(bundles, cache, tables, extra=()):
    """The list. extra: finished rows of another source (classic.catalog_rows)."""
    nm = names(tables)
    models = []
    for girl, suit, path in scan(bundles):
        key = girl + "/" + suit
        info = nm.get(key, {})
        girl_name = nm.get(girl, {}).get("name", girl)
        name = info.get("name")
        if name and info.get("kind") in ("Card", "Live2D card"):     # a skin's name is already the short one
            short = outfit_name(name, girl_name, nm.get(girl, {}).get("nick", ""))
            # a title with another girl's name ("Official Dress - Rococo" on a card of Cornelia; "Cat Ears- Carol",
            # an older English name of Kaanal): the card's own outfit name
            name = short if short != name else (info.get("outfit") or name)
        name = name.replace("​", "") if name else name       # the game text has "Sea ​​moon" (zero-width spaces)
        models.append({
            "key": key, "girl": girl, "suit": suit, "modelId": model_id(suit),
            "girlName": girl_name,
            # l2d00 without a table row: the girl's base body, which no screen shows (base_models.py); l2d01
            # without one: the girl's own outfit (custom Neptune, girl27, has no card row in these tables)
            "name": name or {0: "Base body", 1: "Default outfit"}.get(model_id(suit), "Model %d" % model_id(suit)),
            "outfit": info.get("outfit", ""),
            "kind": info.get("kind") or {0: "Base body (not in game)", 1: "Outfit"}.get(model_id(suit), "Model"),
            "card": info.get("card", ""),
            "bytes": os.path.getsize(path),
            "extracted": os.path.isfile(os.path.join(cache, "models", key, "extract.json")),
            "thumb": os.path.isfile(os.path.join(cache, "thumbs", key + ".png")),
            "format": "live2d",
        })
    import spine_catalog                       # imports this module: import it here, not at the top
    models += spine_catalog.models(bundles, cache, tables, nm)
    import oath_stars                          # the girls whose star is a still picture (the others have Spine)
    spine_stars = {"girl" + m["suit"][3:] for m in models
                   if m["girl"] == "girl304" and re.match(r"2da\d\d$", m["suit"])}
    models += oath_stars.rows(bundles, cache, tables, nm, skip=spine_stars)
    models = merge_same_models(models, cache)
    models.extend(custom_models(bundles, cache))  # local outfits stay distinct even when their base was merged
    models.extend(extra)
    po = po_yi(tables)
    for m in models:
        if m["key"] in po:
            m["poYi"] = {"id": po[m["key"]]["id"], "time": po[m["key"]]["time"]}
    stars_label = oath_stars.label(tables)
    usage = load_usage(cache)
    girls = {}
    listed = []
    for m in models:
        group = arrange(m, nm, stars_label)
        if group is None:
            continue
        listed.append(m)
        if usage is not None and m["key"] in usage.get("unused", ()):
            m["unused"] = True
        g = girls.setdefault(group, {"girl": group, "name": group_name(group, nm), "count": 0,
                                     "section": section_of(group)})
        g["count"] += 1
        m["girlName"] = g["name"]
    return {"models": listed, "girls": list(girls.values()), "usage": usage is not None}


# ------------------------------------------------------------------------------------------------ list arrangement
# How the list groups and names the models (the viewer's choices, Alex 2026-12-13): the bundle folders (girlNN) are
# kept as keys; a model may be shown under another group (m["group"]).
# One character with two ids in the game data: shown as one.
MERGE = {"girl117": "girl113",      # Cecilia is Allocer
         "girl116": "girl106",      # Nidhogg: the boy (106) and the dragon (116), same name in the English text
         "girl118": "girl16"}       # the story's Final Backup is Yui (main2.nstory1107126)
GROUP_NAMES = {"girl113": "Allocer (Cecilia)",
               "girl120": "Asuka (Joker)",           # Asuka, in Joker's body (the stitched patch and crown)
               "girl125": "Unnamed enemy (mon_249)", # no name in the English text; its atlas parts are mon_249_*
               "props": "Props and UI animations", "title": "Title screens", "classic": "Classic client"}
# the models of a merged character: which one each is (the English text names them)
MERGED_NAMES = {"girl113/l2d01": "Allocer", "girl117/l2d01": "Cecilia",
                "girl106/l2d01": "Nidhogg (boy)", "girl116/l2d01": "Nidhogg (dragon)",
                "girl118/l2d01": "Final Backup"}
CUSTOM = {"girl27", "girl201", "girl202", "girl203", "girl204"}    # not in the original game: Neptune, Railgun
# Spine bundles that are props of event screens, not characters (atlas part names in brackets)
PROPS = {"girl301/2da01": "Envelope (thank-you letter)", "girl302/2da01": "Amusement park",
         "girl303/2da01": "Tower event: balls", "girl303/2da02": "Tower event: figure",
         "girl303/2da03": "Tower event: boxes", "girl303/2da04": "Tower event: fire and balls",
         "girl304/2da3001": "Lottery wheel", "girl1001/2daqiqiu": "Balloon"}


def arrange(m, nm, stars_label="Oath stars"):
    """Set m["group"] (the list group) and, for props and oath stars, its name; returns the group."""
    girl, suit = m["key"].split("/")
    group = MERGE.get(girl, girl)
    if m["key"] in MERGED_NAMES:
        m["name"] = MERGED_NAMES[m["key"]]
    if m["key"] in PROPS:
        group, m["name"], m["kind"] = "props", PROPS[m["key"]], "Prop"
    elif girl == "girl1002":
        return None     # the girls of the Snow, Sky and Shards titles: each title screen shows them (not listed twice)
    elif girl == "girl304" and re.match(r"2da\d\d$", suit):
        # girl304/2daNN: girl NN's portrait in her star of the oath screen (oath_stars.py; the others are stills)
        group, m["name"], m["kind"] = "girl%s" % suit[3:], stars_label, stars_label
    m["group"] = group
    return group


def group_name(group, nm):
    return GROUP_NAMES.get(group) or nm.get(group, {}).get("name") or group


def section_of(group):
    if group == "title":
        return "title"
    if group in ("props", "classic"):
        return group
    if group in CUSTOM:
        return "custom"
    n = re.match(r"girl(\d+)$", group)
    return "main" if n and int(n.group(1)) < 100 else "other"


_HASHES = {}
_HASH_LOCK = __import__("threading").Lock()


def _model_hash(cache, key):
    """Hash of an unpacked Live2D model's moc3 and textures, or None when it is not unpacked. Kept in
    <cache>/model-hashes.json by the moc3's size and time (reading the textures takes a while)."""
    import hashlib
    d = os.path.join(cache, "models", *key.split("/"))
    moc = os.path.join(d, key.split("/")[1] + ".moc3")
    if not os.path.isfile(moc):
        return None
    store = os.path.join(cache, "model-hashes.json")
    td = os.path.join(d, "textures")
    files = [moc] + (sorted(os.path.join(td, f) for f in os.listdir(td)) if os.path.isdir(td) else [])
    # the tag holds the size and time of every file, so a changed texture is hashed again
    tag = ";".join("%d:%d" % (st.st_size, int(st.st_mtime)) for st in map(os.stat, files))
    with _HASH_LOCK:
        if store not in _HASHES:
            try:
                with open(store, encoding="utf-8") as f:
                    _HASHES[store] = json.load(f)
            except (OSError, ValueError):
                _HASHES[store] = {}
        known = _HASHES[store].get(key)
    if known and known[0] == tag:
        return known[1]
    h = hashlib.sha1()
    for p in files:
        with open(p, "rb") as f:
            h.update(f.read())
    with _HASH_LOCK:
        _HASHES[store][key] = [tag, h.hexdigest()]
        snapshot = dict(_HASHES[store])
        try:
            with open(store + ".tmp", "w", encoding="utf-8") as f:
                json.dump(snapshot, f)
            os.replace(store + ".tmp", store)
        except OSError:
            pass
    return h.hexdigest()


def merge_same_models(models, cache):
    """Two Live2D bundles of one girl with the same model (Neptune's l2d01 and l2d9103: same moc3, textures and
    clips, kept by the game under a card id and a dress-up id): one entry, the other id in m["also"]."""
    # only bundles of one girl within 2 % of each other's size are compared (Neptune's two differ by 227 bytes, the
    # Nurse dress-ups l2d7017 and their copies l2d33 by up to 31 KB of 3.4 MB)
    near = set()
    by_girl = {}
    for m in models:
        if m.get("format") == "live2d":
            by_girl.setdefault(m["girl"], []).append(m)
    for ms in by_girl.values():
        ms = sorted(ms, key=lambda x: x.get("bytes", 0))
        for i, a in enumerate(ms):
            for b in ms[i + 1:]:
                if b.get("bytes", 0) - a.get("bytes", 0) > 0.02 * a.get("bytes", 0):
                    break
                near.update((a["key"], b["key"]))
    seen, out = {}, []
    for m in models:
        if m.get("format") != "live2d" or m["key"] not in near:
            out.append(m)
            continue
        h = _model_hash(cache, m["key"])
        first = seen.get((m["girl"], h)) if h else None
        # one entry only when nothing is lost: same name, or one of them has no game name ("Model 33"); a model the
        # game uses under two names (Casual l2d01 and Birthday l2d22) keeps both entries
        if first is not None and not (first["name"] == m["name"] or "Model" in (first.get("kind"), m.get("kind"))):
            out.append(m)
            continue
        if first is not None:
            # the entry with a game name leads (girl15/l2d33 is her Nurse dress-up l2d7017); a dress-up skin's name
            # over a card's
            rank = {"Dress-up skin": 3, "Live2D card": 2, "Card": 2, "Outfit": 1}
            if rank.get(m.get("kind"), 0) > rank.get(first.get("kind"), 0):
                lead, other = m, first
                out[out.index(first)] = lead
                seen[(m["girl"], h)] = lead
            else:
                lead, other = first, m
            lead["also"] = lead.get("also", []) + other.get("also", []) + [other["suit"]]
            continue
        if h:
            seen[(m["girl"], h)] = m
        out.append(m)
    return out


def load_usage(cache):
    """The unused-model list (usage.py) of this game folder, or None while it is not made yet."""
    try:
        with open(os.path.join(cache, "usage.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def thumbnail(bundles, cache, key):
    p = os.path.join(cache, "thumbs", key + ".png")
    return p if os.path.isfile(p) else None


# ------------------------------------------------------------------------------------------------ behaviour
def live2d_tables(tables):
    def load():
        return {
            "action": read_table(find_ci(tables, "live2d/action.txt"), must="action"),
            "sequence": {r[0]: r[2:] for r in (ln.split("\t") for ln in read_lines(find_ci(tables, "live2d/sequence.txt"))[2:])
                         if r and r[0]} if find_ci(tables, "live2d/sequence.txt") else {},
            "motions": read_table(find_ci(tables, "live2d/motions.txt"), must="Motion"),
            "look": read_table(find_ci(tables, "live2d/look_at.txt"), must="Parameter"),
        }
    return cached(("l2dtables", tables), load)


def parse_region(s):
    try:
        v = json.loads(s)
        return v if isinstance(v, list) and len(v) == 4 else None
    except (ValueError, TypeError):
        return None


SPINE_REGION_UNIT = 100.0   # action.txt regions of a Spine skin are in Unity units; the skeleton is drawn at 0.01 [INFER]


def behaviour(key, rep, anim, tables=None, spine=False):
    """What the viewer plays for this model, resolved to clip names present in the bundle. Without tables: the
    model's _stand clip only. spine: a Spine dress-up skin (girlNN/2daXXXX): the same tables drive it in the game
    (rows with dressId = the skin's ModelId, sequences and motions of its clips); only its own rows count (the girl's
    default rows are for her Live2D outfits), and regions are scaled to skeleton units (SPINE_REGION_UNIT)."""
    clips = set(rep["motions"])
    girl, suit = key.split("/")
    # a base body plays the clips of a donor outfit (base_models.py), so it takes that outfit's table rows too: most
    # clips are listed only for the outfit ids they were made for
    donor = (rep.get("borrowed") or {}).get("from")
    if donor:
        suit = donor.split("/")[1]
    g, mid = girl_id(girl), model_id(suit)
    if spine:
        m = re.match(r"2da(\d+)$", suit)
        mid = int(m.group(1)) if m else -1
        if mid < 1000:          # not a dress-up skin (title girls 2da01..03): no table rows of its own
            tables = None
    stand = next((m for m in sorted(clips) if m.lower().endswith("_stand")), None)
    fallback = {"source": "fallback", "idle": [[{"clip": stand, "weight": 1}]] if stand else [], "idleR": [],
                "actions": [], "look": [], "clipInfo": {}}
    if not tables:
        return fallback
    T = live2d_tables(tables)

    # motions.txt: logical name -> clip, suit row first
    mot = {}
    for r in T["motions"]:
        if r.get("GirlId") != str(g):
            continue
        sid = (r.get("SuitId") or "").strip()          # empty, one id, or a list "[1,7,8,11,26]"
        sids = [x.strip() for x in sid.strip("[]").split(",") if x.strip()]
        if sids and str(mid) not in sids:
            continue
        name = r.get("Name", "")
        mot.setdefault(name, ([], []))[0 if sids else 1].append(r)   # suit rows, then default rows

    clip_info = {}

    def clip_of(logical):
        own_rows, default_rows = mot.get(logical, ([], []))
        r = next((x for x in own_rows + default_rows if x.get("Motion") in clips), None)
        if r is None:
            return None
        c = r["Motion"]
        if c not in clip_info:
            snd = (r.get("Sound") or "").strip()
            clip_info[c] = {"sound": snd, "dontBreak": (r.get("DontBreak") or "").strip() == "1",
                            "ignorePhysics": (r.get("IgnorePhysic") or "").strip()}
        return c

    py = po_yi(tables).get(key)
    po = None
    if py:
        po = dict(py)
        po["animationClip"] = clip_of(py["animation"]) if py.get("animation") else None

    def steps(seq_key):
        cells = T["sequence"].get(seq_key + "_normal") or T["sequence"].get(seq_key)
        if not cells:
            return []
        out = []
        for cell in cells:
            cell = cell.strip()
            if not cell:
                continue
            opts = []
            for part in cell.split(";"):
                nm, _, w = part.partition(",")
                c = clip_of(nm.strip())
                if c:
                    opts.append({"clip": c, "weight": float(w) if w.strip() else 1.0})
            if opts:
                out.append(opts)
        return out

    # rows of this model: its own rows (dressId lists the model id; any screen, e.g. ui_card for pledge cards),
    # then the girl's default rows (empty dressId, main screen) for actions the model has no own row for.
    # Several rows may share an action name (two hand regions): table order is kept.
    rows = [r for r in T["action"] if r.get("id") == str(g)]

    def dress_ids(r):
        return [d.strip() for d in (r.get("dressId") or "").strip().strip("[]").split(",") if d.strip()]

    own = [r for r in rows if str(mid) in dress_ids(r)]
    own_names = {r.get("action") for r in own}
    default = [r for r in rows if not dress_ids(r) and r.get("action") not in own_names and
               (not r.get("activate") or "ui_main" in r.get("activate") or "ui_coffee" in r.get("activate"))]
    if spine:
        default = []
    mine = own + default

    def cells_of(r):
        band = r.get("[26,55]") or r.get("[1,15]") or ""
        return [c.strip() for c in band.split(",")]

    def idle_of(names_):
        # the model's own rows first (a pledge card's ui_shiyue beats the girl's default loop_day)
        for group in (own, default):
            for a in names_:
                for r in group:
                    if r.get("action") == a:
                        st = steps(cells_of(r)[0])
                        if st:
                            return st
        return []

    idle = idle_of(["loop_day", "loop_fulltime", "lose_focus", "ui_shiyue", "ui_card"])
    idle_r = idle_of(["loop_dayR", "loop_fulltimeR", "lose_focusR"])
    actions = []
    for r in mine:
        act = r.get("action", "")
        reg = parse_region(r.get("region", ""))
        if reg and spine:
            reg = [v * SPINE_REGION_UNIT for v in reg]
        if not reg and spine:
            continue
        if not reg:
            rid = (r.get("region") or "").strip()
            if not re.match(r"^[A-Za-z_][\w.]*$", rid):
                continue
            reg = {"drawable": rid}      # region given as a drawable id: hit when the pointer is on it
        drag_param = None
        de = (r.get("dragEvent") or "").strip().strip("[]")
        if de:
            p = [x.strip() for x in de.split(",")]
            if len(p) >= 4:
                try:
                    drag_param = {"dir": p[0], "param": p[1], "factor": float(p[2]), "back": float(p[3])}
                except ValueError:
                    drag_param = None
        cells = cells_of(r)
        ev = r.get("eventType", "") or "pointer"
        a = {"action": act, "explain": r.get("explain", ""), "region": reg, "eventType": ev,
             "lockLevel": int(r.get("lockLevel") or 1), "level": r.get("level", ""),
             "onlyStand": (r.get("onlyStand") or "").strip() == "1", "driving": act.endswith("R"),
             "release": steps(cells[0]) if cells and cells[0] else [],
             "dragRelease": steps(cells[1]) if len(cells) > 1 and cells[1] else [],
             "during": steps(cells[2]) if len(cells) > 2 and cells[2] else [], "dragParam": drag_param}
        if ev == "drag":       # drag-only rows: [drag-release, while-dragging]
            a["dragRelease"], a["during"], a["release"] = a["release"], a["dragRelease"], []
        if a["release"] or a["dragRelease"] or a["during"] or drag_param:
            actions.append(a)
    # table order decides overlaps (head before blank space) [INFER: C# hit order unverified]
    look = []
    lk = {}
    for r in T["look"]:
        if r.get("GirlId") not in ("0", str(g)):
            continue
        sid = (r.get("SuitId") or "").strip()
        if sid and sid != "0" and sid != str(mid):      # look_at.txt: SuitId 0 = every suit
            continue
        lim = parse_region(r.get("DragLimit", "")) if False else None
        try:
            lim = json.loads(r.get("DragLimit") or "null")
        except ValueError:
            lim = None
        p = r.get("Parameter")
        if p and (r.get("GirlId") == str(g) or p not in lk):
            lk[p] = {"param": p, "limit": lim, "dir": int(r.get("Dir") or 1)}
    look = [] if spine else list(lk.values())       # look-at moves Live2D parameters; a skeleton has none
    if not idle:
        idle = fallback["idle"]
    return {"source": "tables", "idle": idle, "idleR": idle_r, "actions": actions, "look": look,
            "clipInfo": clip_info, "stand": stand, "poYi": po}
