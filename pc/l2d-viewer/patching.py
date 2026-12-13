"""Patches: small pieces of code that fix a model after extraction, and can be switched off again.

A patch never changes a file the extractor wrote. It writes new files only into its own folder
(models/<key>/patches/<patch id>/) and returns overrides: textures and clips that replace or add to the
extractor's, plus fields for the model record. The viewer then composes what it shows:

    extract.json + model3 (extractor output, never changed)
      + the result of each applied patch, in ORDER
      = model.json (what the page, the export, the zip and `extract` read) and, when a patch changed anything,
        <name>.patched.model3.json

Revert = delete the patch's folder and compose again, so a revert is exact. How to write one: PATCHES.md.

Files:
  models/<key>/patch-state.json   result of each patch for this model (applied, not needed, failed) + version
  models/<key>/model.json         the composed model record
  <cache>/patch-choices.json      the user's on/off per model and patch; survives Clear and re-extract
"""
import copy
import hashlib
import importlib.util
import json
import os
import re
import shutil
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PATCH_DIR = os.path.join(HERE, "patches")
ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,47}\Z")
STATE = "patch-state.json"
COMPOSED = "model.json"
CHOICES = "patch-choices.json"
SUBDIR = "patches"
# fields of extract.json and of the composed record a patch's "info" must not set
RESERVED = {"bundle", "model3", "originalModel3", "moc3Bytes", "mocVersion", "textures", "physicsSettings", "motions",
            "roots", "unknownBindings", "warnings", "startValues", "mocEncrypted", "extractorVersion", "patches"}
RESULT_KEYS = {"applied", "reason", "textures", "motions", "info", "details"}

_choices_lock = threading.Lock()
RUNTIME_ERRORS = []      # applies() failures, shown with the load errors (discovery_errors)


class PatchError(Exception):
    pass


class Patch:
    """One patch module. Required: ID, TITLE, DESCRIPTION, apply(ctx). Optional: ORDER (100), DEFAULT (True),
    VERSION (1), applies(key) (every model)."""

    def __init__(self, mod, path):
        self.mod, self.path = mod, path
        self.id = getattr(mod, "ID", None)
        if not isinstance(self.id, str) or not ID_RE.match(self.id):
            raise PatchError("ID must match [a-z0-9][a-z0-9-]* (got %r)" % (self.id,))
        self.title = getattr(mod, "TITLE", "")
        self.description = getattr(mod, "DESCRIPTION", "")
        if not self.title or not isinstance(self.title, str) or not isinstance(self.description, str):
            raise PatchError("TITLE (text) and DESCRIPTION (text) are required")
        self.order = getattr(mod, "ORDER", 100)
        self.default = bool(getattr(mod, "DEFAULT", True))
        self.version = getattr(mod, "VERSION", 1)
        if not isinstance(self.order, int) or not isinstance(self.version, int):
            raise PatchError("ORDER and VERSION must be whole numbers")
        if not callable(getattr(mod, "apply", None)):
            raise PatchError("apply(ctx) is missing")

    def applies(self, key):
        """applies(key) of the module; a patch whose applies() raises applies to no model (and is reported), so
        one broken patch cannot stop every model from loading."""
        f = getattr(self.mod, "applies", None)
        if f is None:
            return True
        try:
            return bool(f(key))
        except Exception as e:
            msg = "%s: applies() raised %s: %s" % (os.path.basename(self.path), type(e).__name__, e)
            if msg not in RUNTIME_ERRORS:
                RUNTIME_ERRORS.append(msg)
            return False

    def summary(self):
        return {"id": self.id, "title": self.title, "description": self.description, "order": self.order,
                "default": self.default, "version": self.version, "file": os.path.basename(self.path)}


def discover(folder=PATCH_DIR):
    """(patches sorted by ORDER then ID, errors). Every patches/*.py except names that start with "_"."""
    found, errors, ids = [], [], set()
    if not os.path.isdir(folder):
        return found, errors
    for fn in sorted(os.listdir(folder)):
        if not fn.endswith(".py") or fn.startswith("_"):
            continue
        path = os.path.join(folder, fn)
        try:
            spec = importlib.util.spec_from_file_location("l2d_patch_" + fn[:-3], path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            p = Patch(mod, path)
            if p.id in ids:
                raise PatchError("ID %s is used twice" % p.id)
            ids.add(p.id)
            found.append(p)
        except Exception as e:   # one broken patch file must not stop the viewer
            errors.append("%s: %s: %s" % (fn, type(e).__name__, e))
    found.sort(key=lambda p: (p.order, p.id))
    return found, errors


_cache = {}


def all_patches():
    """The patches of PATCH_DIR, read once per process."""
    if "p" not in _cache:
        _cache["p"] = discover()
    return _cache["p"][0]


def discovery_errors():
    """Patch files that did not load, and patches whose applies() raised (since the process started)."""
    all_patches()
    return _cache["p"][1] + RUNTIME_ERRORS


# ------------------------------------------------------------------------------------------------ choices
def load_choices(cache):
    try:
        with open(os.path.join(cache, CHOICES), encoding="utf-8") as f:
            models = json.load(f)
        models = models.get("models", {}) if isinstance(models, dict) else {}
        return models if isinstance(models, dict) else {}
    except (OSError, ValueError):
        return {}


def set_choice(cache, key, pid, on):
    """on: True / False, or None to go back to the patch's default."""
    with _choices_lock:
        models = load_choices(cache)
        m = models.setdefault(key, {})
        if on is None:
            m.pop(pid, None)
        else:
            m[pid] = bool(on)
        if not m:
            models.pop(key, None)
        os.makedirs(cache, exist_ok=True)
        tmp = os.path.join(cache, CHOICES + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"models": models}, f, indent=1, sort_keys=True)
        os.replace(tmp, os.path.join(cache, CHOICES))


def wanted(p, key, choices):
    """True when patch p should be applied to key: the user's choice, else the patch's default."""
    c = choices.get(key, {}).get(p.id)
    return p.default if c is None else bool(c)


# ------------------------------------------------------------------------------------------------ context
class Ctx:
    """What a patch's apply(ctx) gets. Read the extractor's files; write only through path()."""

    def __init__(self, patch_id, key, out, rep, bundle, shared):
        self.id = patch_id
        self.key = key
        self.girl, self.suit = key.split("/")
        self.out = out                                    # the model folder (extractor output)
        self.rep = copy.deepcopy(rep)                     # extract.json, never another patch's result
        self.bundle = bundle                              # the model's .u file
        self.girl_dir = os.path.dirname(bundle)           # the girl's other bundles (same root)
        self.dir = os.path.join(out, SUBDIR, patch_id)    # this patch's own folder
        self.shared = shared                              # dict shared by the patches of one sync (scans)
        self._start = None

    @property
    def start(self):
        """start.json of the extractor: prefab start values {"Parameters": {id: v}, "Parts": {id: v}}."""
        if self._start is None:
            self._start = read_json(os.path.join(self.out, "start.json"))
        return self._start

    def original(self, rel):
        """Absolute path of a file the extractor wrote (rel as in extract.json, e.g. 'motions/X.motion3.json')."""
        p = os.path.normpath(os.path.join(self.out, rel))
        if not p.startswith(os.path.normpath(self.out) + os.sep):
            raise PatchError("outside the model folder: " + rel)
        return p

    def rel(self, name):
        """The model-relative path of a file in this patch's folder ('patches/<id>/<name>')."""
        name = name.replace("\\", "/").lstrip("/")
        if ".." in name.split("/"):
            raise PatchError("bad file name: " + name)
        return "%s/%s/%s" % (SUBDIR, self.id, name)

    def path(self, name):
        """Absolute path for a new file in this patch's folder (parent folders are made)."""
        p = os.path.join(self.out, *self.rel(name).split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        return p

    def clip_rel(self, clip):
        """Model-relative path for a clip file in this patch's folder. The page names a clip after its file, so a
        clip file must carry the clip's name: use this for every clip a patch writes."""
        return self.rel("motions/%s.motion3.json" % safe(clip))

    def clip_path(self, clip):
        return self.path("motions/%s.motion3.json" % safe(clip))


def read_json(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def write_json(p, obj, **kw):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, **(kw or {"indent": 1}))
    os.replace(tmp, p)


# ------------------------------------------------------------------------------------------------ apply
def check_result(res, ctx):
    """Raise PatchError when a patch result breaks the contract (PATCHES.md, "What apply returns")."""
    if not isinstance(res, dict) or not isinstance(res.get("applied"), bool):
        raise PatchError('apply must return a dict with "applied": true or false')
    extra = set(res) - RESULT_KEYS
    if extra:
        raise PatchError("unknown result fields: " + ", ".join(sorted(extra)))
    try:                                   # the result is stored in patch-state.json and model.json
        json.dumps(res, allow_nan=False)
    except (TypeError, ValueError) as e:
        raise PatchError("the result must be plain JSON (dict, list, text, number, bool, null): %s" % e)
    if not res["applied"]:
        if not isinstance(res.get("reason"), str) or not res["reason"]:
            raise PatchError('"applied": false needs a "reason"')
        for k in ("textures", "motions", "info"):
            if res.get(k):
                raise PatchError('"applied": false must not carry "%s"' % k)
        return
    own = SUBDIR + "/" + ctx.id + "/"
    originals = set(ctx.rep["textures"]) | {m["file"] for m in ctx.rep["motions"].values()}

    def ok_file(rel, what):
        if not isinstance(rel, str):
            raise PatchError("%s: file must be text" % what)
        if "\\" in rel or ":" in rel or ".." in rel.split("/"):
            raise PatchError("%s: %s: use the path ctx.rel() gives (forward slashes, no '..')" % (what, rel))
        if not (rel.startswith(own) or rel in originals):
            raise PatchError("%s: %s is neither in %s nor an extractor file" % (what, rel, own))
        if not os.path.isfile(os.path.join(ctx.out, *rel.split("/"))):
            raise PatchError("%s: no file %s" % (what, rel))

    tex = res.get("textures") or {}
    if not isinstance(tex, dict):
        raise PatchError('"textures" must be {index: file}')
    for i, rel in tex.items():
        if not isinstance(i, str) or not i.isdigit() or int(i) >= len(ctx.rep["textures"]):
            raise PatchError("textures: no texture %s (model has %d)" % (i, len(ctx.rep["textures"])))
        ok_file(rel, "texture %s" % i)
    mot = res.get("motions") or {}
    if not isinstance(mot, dict):
        raise PatchError('"motions" must be {clip name: entry or null}')
    for name, e in mot.items():
        if not isinstance(name, str) or not name or "/" in name:
            raise PatchError("motions: bad clip name %r" % (name,))
        if e is None:
            continue
        if not isinstance(e, dict) or isinstance(e.get("duration"), bool) \
                or not isinstance(e.get("duration"), (int, float)) or not isinstance(e.get("loop", True), bool):
            raise PatchError('motion %s: entry needs "file", "duration" (seconds) and "loop" (bool)' % name)
        ok_file(e.get("file"), "motion " + name)
        base = e["file"].rsplit("/", 1)[-1]
        if base != safe(name) + ".motion3.json":
            # the page names a clip after its file (runtime.js), so the file name must be the clip name
            raise PatchError("motion %s: file must be named %s.motion3.json (got %s); use ctx.clip_path()"
                             % (name, safe(name), base))
    info = res.get("info") or {}
    if not isinstance(info, dict):
        raise PatchError('"info" must be a dict')
    bad = set(info) & RESERVED
    if bad:
        raise PatchError("info: reserved fields " + ", ".join(sorted(bad)))


def safe(name):
    """A clip name as a file name: the same rule as unity_l2d.safe."""
    return "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in name)


def run_patch(p, key, out, rep, bundle, shared):
    """Apply one patch into a clean folder; returns the state entry. A failing patch leaves no files."""
    d = os.path.join(out, SUBDIR, p.id)
    shutil.rmtree(d, ignore_errors=True)
    ctx = Ctx(p.id, key, out, rep, bundle, shared)
    t0 = time.time()
    try:
        res = p.mod.apply(ctx)
        check_result(res, ctx)
    except Exception as e:
        shutil.rmtree(d, ignore_errors=True)
        msg = "%s: %s" % (type(e).__name__, e)
        if os.path.exists(d):              # Windows keeps a file the patch left open; the next run clears it
            msg += " (files left in %s/%s: close every file you open, use 'with open(...)')" % (SUBDIR, p.id)
        return {"version": p.version, "applied": False, "failed": msg, "seconds": round(time.time() - t0, 2)}
    if not res["applied"]:
        shutil.rmtree(d, ignore_errors=True)
    entry = {"version": p.version, "seconds": round(time.time() - t0, 2)}
    entry.update(res)
    return entry


def revert(out, pid):
    shutil.rmtree(os.path.join(out, SUBDIR, pid), ignore_errors=True)


def load_state(out):
    try:
        return read_json(os.path.join(out, STATE))
    except (OSError, ValueError):
        return {}


def desired(key, choices, plist):
    """[(patch, on)] for the patches that apply to key."""
    return [(p, wanted(p, key, choices)) for p in plist if p.applies(key)]


LISTED = ("id", "title", "description", "version", "default", "on")


def listing(p, on):
    return {"id": p.id, "title": p.title, "description": p.description, "version": p.version, "default": p.default,
            "on": on}


def listing_current(out, rows):
    """True when model.json lists exactly these patches, with today's texts, versions and on/off (a patch added,
    removed or renamed since the model was composed makes it stale). A model no patch applies to has no
    model.json: model_record falls back to extract.json."""
    p = os.path.join(out, COMPOSED)
    if not rows:
        return not os.path.isfile(p)
    try:
        rec = read_json(p)
    except (OSError, ValueError):
        return False
    return [listing(q, on) for q, on in rows] == [{k: x.get(k) for k in LISTED} for x in rec.get("patches", [])]


def in_sync(out, key, choices, plist=None):
    """True when the model folder holds exactly the wanted patches at their current versions, composed."""
    plist = all_patches() if plist is None else plist
    st = load_state(out)
    rows = desired(key, choices, plist)
    want = {p.id: p.version for p, on in rows if on}
    have = {pid: e.get("version") for pid, e in st.items()}
    return want == have and listing_current(out, rows)


def sync(out, key, bundle, choices, plist=None):
    """Bring the model folder to the wanted patches: revert those switched off or of an old version, apply the
    missing ones, compose. The caller holds the model folder lock. Returns the composed record."""
    plist = all_patches() if plist is None else plist
    rep = read_json(os.path.join(out, "extract.json"))
    st = load_state(out)
    rows = desired(key, choices, plist)
    want = {p.id: p for p, on in rows if on}
    changed = False
    for pid in list(st):
        if pid not in want or st[pid].get("version") != want[pid].version:
            revert(out, pid)
            del st[pid]
            changed = True
    shared = {}
    for pid, p in want.items():
        if pid not in st:
            st[pid] = run_patch(p, key, out, rep, bundle, shared)
            changed = True
    composed = os.path.join(out, COMPOSED)
    if changed or not listing_current(out, rows):
        write_json(os.path.join(out, STATE), st)
        if not rows:                                   # no patch applies (any more): show the extractor output
            for f in (composed, os.path.join(out, rep["model3"][:-len(".model3.json")] + ".patched.model3.json")):
                if os.path.exists(f):
                    os.remove(f)
            return rep
        return compose(out, rep, st, rows)
    return model_record(out)


def compose(out, rep, st, rows):
    """extract.json + the applied patches (in ORDER) -> model.json and, when anything changed,
    <name>.patched.model3.json."""
    rec = copy.deepcopy(rep)
    textures = list(rep["textures"])
    motions = dict(rep["motions"])
    touched = False
    items = []
    for p, on in rows:
        e = st.get(p.id) if on else None
        item = listing(p, on)
        if not on:
            item["state"] = "off"
        elif e is None:
            item["state"] = "off"
        elif e.get("failed"):
            item.update(state="failed", reason=e["failed"])
        elif not e.get("applied"):
            item.update(state="not needed", reason=e.get("reason", ""))
        else:
            item["state"] = "applied"
            for i, rel in (e.get("textures") or {}).items():
                textures[int(i)] = rel
            for name, m in (e.get("motions") or {}).items():
                if m is None:
                    motions.pop(name, None)
                else:
                    motions[name] = m
            rec.update(e.get("info") or {})
            touched = True
        items.append(item)
    rec["textures"], rec["motions"], rec["patches"] = textures, motions, items
    rec["originalModel3"] = rep["model3"]
    patched = rep["model3"][:-len(".model3.json")] + ".patched.model3.json"
    pp = os.path.join(out, patched)
    if touched:
        m3 = read_json(os.path.join(out, rep["model3"]))
        names = sorted(motions)
        m3["FileReferences"]["Textures"] = textures
        m3["FileReferences"]["Motions"] = {
            "Idle": [{"File": motions[n]["file"]} for n in names if n.lower().endswith("_stand")],
            "All": [{"File": motions[n]["file"]} for n in names],
        }
        write_json(pp, m3)
        rec["model3"] = patched
    elif os.path.exists(pp):
        os.remove(pp)
    write_json(os.path.join(out, COMPOSED), rec)
    return rec


def model_record(out):
    """The composed record of a model folder (model.json); extract.json when nothing was composed yet."""
    p = os.path.join(out, COMPOSED)
    return read_json(p if os.path.isfile(p) else os.path.join(out, "extract.json"))


# ------------------------------------------------------------------------------------------------ check
def _hashes(out):
    h = {}
    for root, dirs, files in os.walk(out):
        rel_root = os.path.relpath(root, out).replace("\\", "/")
        if rel_root == SUBDIR or rel_root.startswith(SUBDIR + "/"):
            continue
        for fn in files:
            rel = (fn if rel_root == "." else rel_root + "/" + fn)
            if rel in (STATE, COMPOSED) or rel.endswith(".patched.model3.json"):
                continue
            with open(os.path.join(root, fn), "rb") as f:
                h[rel] = hashlib.sha256(f.read()).hexdigest()
    return h


def check(p, key, out, bundle):
    """Contract check of one patch on a fresh extraction in out: apply, compose, revert. Returns (ok, message)."""
    before = _hashes(out)
    rep = read_json(os.path.join(out, "extract.json"))
    rows = [(p, True)]
    st = {p.id: run_patch(p, key, out, rep, bundle, {})}
    e = st[p.id]
    if e.get("failed"):
        return False, "apply failed: " + e["failed"]
    rec = compose(out, rep, st, rows)
    if _hashes(out) != before:
        changed = sorted(k for k in set(before) | set(_hashes(out)) if before.get(k) != _hashes(out).get(k))
        return False, "extractor files changed: " + ", ".join(changed[:5])
    for root, _, files in os.walk(out):
        for fn in files:
            rel = os.path.relpath(os.path.join(root, fn), out).replace("\\", "/")
            if rel.startswith(SUBDIR + "/") and not rel.startswith("%s/%s/" % (SUBDIR, p.id)):
                return False, "file outside the patch folder: " + rel
    if e.get("applied"):
        m3 = read_json(os.path.join(out, rec["model3"]))
        refs = list(m3["FileReferences"]["Textures"]) + [x["File"] for x in m3["FileReferences"]["Motions"]["All"]]
        missing = [r for r in refs if not os.path.isfile(os.path.join(out, *r.split("/")))]
        if missing:
            return False, "composed model3 names missing files: " + ", ".join(missing[:5])
        what = "applied: %d texture(s), %d clip(s), %d file(s) in %s/%s" % (
            len(e.get("textures") or {}), len(e.get("motions") or {}),
            sum(len(f) for _, _, f in os.walk(os.path.join(out, SUBDIR, p.id))), SUBDIR, p.id)
    else:
        what = "not needed: " + e["reason"]
    revert(out, p.id)
    rec = compose(out, rep, {}, rows)
    if rec["model3"] != rep["model3"] or _hashes(out) != before:
        return False, "revert did not restore the extractor output"
    if os.path.exists(os.path.join(out, SUBDIR, p.id)):
        return False, "revert left the patch folder"
    return True, what
