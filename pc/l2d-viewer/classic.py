"""The Live2D models of the classic client (the older game of the same series, Cubism 2 format).

Cubism's web runtime reads only the later format, so these models do not go through it. The classic client's own
Live2D library, taken from your APK, computes the poses: classic_pose/ (a small .NET program, built once into the
cache) bakes a clip to a file of meshes, and web/classic-model.js plays it. A clip is baked when the page first asks
for it.

Source: --classic FILE (or TH_CLASSIC, or an .apk in <game>/extra/classic/), the classic client's APK. Keys are
classic/<model>. Names, idle sequence and touch reactions come from the tables in that APK.

What the page shows for a model:
  * its clips, and its faces (expressions) as clips named "face: ..." on top of the standing clip;
  * the idle sequence of the main screen (table live2daction, first level band), else the standing clip;
  * the touches of head, face, nose and hands. The other touch zones of the table, and the clips that only they play,
    are left out on purpose.
"""
import glob
import json
import lzma
import os
import re
import shutil
import struct
import subprocess
import threading
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
VERSION = 2
GROUP = "classic"
KEY_RE = re.compile(r"^classic/[a-z]{2,32}$")
MEMBER = re.compile(r"^assets/assets_content_artwork_live2d_([a-z]{2,32})\.u$")
MANAGED = "assets/bin/Data/Managed/"
LIBRARY = ("Live2DUnity.dll", "UnityEngine.dll")
TABLES = {"actions": "live2daction/action_list.txt", "loops": "live2daction/loop_list.txt",
          "names": "language/npcinfo.txt"}
# models whose own name the name table does not have: the speaker that the story shows with them
SPEAKERS = {"laoban": "dashu", "lianjunshangwei": "michael", "meishaonv": "huyao", "maqiduo": "macchi"}
TOUCHES = re.compile(r"^(ui_coffee_)?touch_(head|face|nose|hand_[lr]|yanjing)$")
LEFT_OUT = re.compile(r"^M(breast|leg)_")
FACE = "face: "
CLIP_FILE = re.compile(r"^clips/\d{1,4}\.bin$")
_lock = threading.Lock()


def is_key(key):
    return bool(KEY_RE.match(key or ""))


def find_apk(args):
    """The classic client's APK, or "" when there is none."""
    given = getattr(args, "classic", None) or os.environ.get("TH_CLASSIC") or ""
    if given:
        return given if os.path.isfile(given) else ""
    game = getattr(args, "game", None)
    hits = sorted(glob.glob(os.path.join(glob.escape(game), "extra", "classic", "*.apk"))) if game else []
    return hits[0] if hits else ""


def stamp(apk):
    st = os.stat(apk)
    return "%d;%d:%d" % (VERSION, st.st_size, int(st.st_mtime))


# ------------------------------------------------------------------------------------------------ bundles
def unwrap(raw):
    """The Unity bundle inside its LZMA wrapper (13 bytes of header, then the stream), or the bytes as they are."""
    if raw[:7] == b"UnityFS":
        return raw
    if len(raw) < 14 or raw[0] >= 225:
        raise ValueError("not a bundle")
    props, (dict_size, size) = raw[0], struct.unpack_from("<IQ", raw, 1)
    filt = [{"id": lzma.FILTER_LZMA1, "dict_size": dict_size, "lc": props % 9, "lp": props // 9 % 5, "pb": props // 45}]
    data = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=filt).decompress(raw[13:], max_length=size)
    if len(data) != size:
        raise ValueError("the bundle is cut short")
    return data


def assets(raw):
    """{path in lower case: object} of a bundle, by its own list of assets."""
    import UnityPy
    objects = list(UnityPy.load(unwrap(raw)).objects)
    by_id = {o.path_id: o for o in objects}
    out = {}
    for o in objects:
        if o.type.name == "AssetBundle":
            for path, info in o.read().m_Container:
                hit = by_id.get(info.asset.m_PathID)
                if hit is not None and (path.lower() not in out or hit.type.name in ("TextAsset", "Texture2D")):
                    out[path.lower()] = hit
    return out


def text_bytes(obj):
    s = obj.read().m_Script
    return s.encode("utf-8", "surrogateescape") if isinstance(s, str) else bytes(s)


def rows(raw):
    """A tab table as dicts (column names in the first line)."""
    lines = raw.decode("utf-8-sig", "replace").splitlines()
    names = lines[0].split("\t") if lines else []
    return [dict(zip(names, ln.split("\t"))) for ln in lines[1:] if ln.strip()]


# ------------------------------------------------------------------------------------------------ list
def index(args):
    """{"stamp", "models": {name: shown name}, "actions": rows, "loops": rows} of the APK, kept in the cache."""
    apk = find_apk(args)
    if not apk:
        return None
    path, now = os.path.join(args.cache, "classic", "index.json"), stamp(apk)
    try:
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
        if old.get("stamp") == now:
            return old
    except (OSError, ValueError):
        pass
    with zipfile.ZipFile(apk) as z:
        models = sorted(m.group(1) for m in map(MEMBER.match, z.namelist()) if m)
        files = assets(z.read("assets/setting.u")) if models else {}
    table = {k: next((rows(text_bytes(o)) for p, o in files.items() if p.endswith(rel)), []) for k, rel in TABLES.items()}
    # the text column is called Chinese in every APK; an English one holds the English text there
    names = {r.get("Index", ""): r.get("Chinese", "").strip() for r in table["names"]}
    out = {"stamp": now, "actions": table["actions"], "loops": table["loops"],
           "models": {m: names.get(m) or names.get(SPEAKERS.get(m, "")) or m.capitalize() for m in models}}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, threading.get_ident())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    os.replace(tmp, path)
    return out


def keys(args):
    try:
        idx = index(args)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, lzma.LZMAError) as e:
        print("classic APK not read: %s: %s" % (type(e).__name__, e), flush=True)
        return []                                        # a broken APK must not empty the whole list
    return ["classic/" + m for m in idx["models"]] if idx else []


def catalog_rows(args):
    """The list rows (catalog.build), the girls of the touch table first."""
    ks = keys(args)
    if not ks:
        return []
    idx = index(args)
    acting = {r.get("name") for r in idx["actions"]}
    out = []
    for key in sorted(ks, key=lambda k: (k.split("/")[1] not in acting, k)):
        name = key.split("/")[1]
        out.append({"key": key, "girl": GROUP, "suit": name, "modelId": -1, "girlName": "", "name": idx["models"][name],
                    "outfit": "", "kind": "Classic model", "card": "", "format": "classic",
                    "extracted": os.path.isfile(os.path.join(args.cache, "models", key, "extract.json")),
                    "thumb": os.path.isfile(os.path.join(args.cache, "thumbs", key + ".png"))})
    return out


# ------------------------------------------------------------------------------------------------ pose program
def pose_program(args):
    """The command that runs classic_pose, built in the cache with the library of the APK (needs the .NET SDK 10)."""
    build = os.path.join(os.path.abspath(args.cache), "classic", "pose")
    app, src = os.path.join(build, "bin", "ClassicPose.dll"), os.path.join(HERE, "classic_pose")
    parts = [os.path.join(src, f) for f in ("ClassicPose.csproj", "Program.cs")]
    dotnet = shutil.which("dotnet")
    if not dotnet:
        raise RuntimeError("the classic models need the .NET SDK 10: https://dotnet.microsoft.com/download")
    if os.path.isfile(app) and all(os.path.getmtime(p) <= os.path.getmtime(app) for p in parts):
        return [dotnet, app]
    os.makedirs(os.path.join(build, "managed"), exist_ok=True)
    os.makedirs(os.path.join(build, "bin"), exist_ok=True)
    for p in parts:
        shutil.copy(p, build)
    with zipfile.ZipFile(find_apk(args)) as z:
        for folder, dll in (("managed", LIBRARY[0]), ("managed", LIBRARY[1]), ("bin", LIBRARY[1])):
            with open(os.path.join(build, folder, dll), "wb") as f:
                f.write(z.read(MANAGED + dll))
    r = subprocess.run([dotnet, "build", "-c", "Release", "-o", "bin", "-nologo", "-v", "q",
                        "-p:Live2DDll=" + os.path.join(build, "managed", LIBRARY[0])],
                       cwd=build, capture_output=True, text=True, errors="replace", timeout=300)
    if r.returncode or not os.path.isfile(app):
        raise RuntimeError("the pose program did not build.\n" + (r.stdout + r.stderr)[-2000:])
    os.utime(app)                                        # an unchanged program keeps its old time: it is current now
    return [dotnet, app]


def run_pose(cmd, folder, job_):
    folder = os.path.abspath(folder)
    path = os.path.join(folder, "job.%d.%d.json" % (os.getpid(), threading.get_ident()))
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(job_, f)
        r = subprocess.run(cmd + [path], cwd=folder, capture_output=True, text=True, errors="replace", timeout=300)
    finally:
        if os.path.exists(path):
            os.remove(path)
    if r.returncode:
        raise RuntimeError("the pose program failed: " + (r.stderr or r.stdout)[-1500:])


# ------------------------------------------------------------------------------------------------ extraction
def motion_seconds(raw):
    """Length of a Cubism 2 motion file: the longest value list, at its $fps."""
    fps, longest = 30.0, 0
    for ln in raw.decode("utf-8", "replace").splitlines():
        ln = ln.strip()
        if ln.startswith("$fps="):
            fps = float(ln[5:]) or 30.0
        elif "=" in ln and ln[0] not in "#$":
            longest = max(longest, len([v for v in ln.split("=", 1)[1].split(",") if v.strip()]))
    return max(longest / fps, 1 / 30)


def plain(name):
    """The file name of an asset path, safe to join: letters, digits, dot, dash and underscore."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    return re.sub(r"[^A-Za-z0-9._-]", "_", base).lstrip(".") or "file"


def current(args, out):
    try:
        with open(os.path.join(out, "extract.json"), encoding="utf-8") as f:
            return json.load(f).get("stamp") == stamp(find_apk(args))
    except (OSError, ValueError, AttributeError):
        return False


def extract(args, key, out):
    """Write the model's files (src/), its texture pages, base.json and extract.json into the new folder out."""
    name, apk = key.split("/")[1], find_apk(args)
    if not apk:
        raise FileNotFoundError("no classic APK (--classic FILE)")
    with zipfile.ZipFile(apk) as z:
        try:
            files = assets(z.read("assets/assets_content_artwork_live2d_%s.u" % name))
        except KeyError:
            raise FileNotFoundError("no model %s in the classic APK" % name) from None
    cmd = pose_program(args)
    set_path = next(p for p in files if p.endswith(name + ".model.json"))
    setting = json.loads(text_bytes(files[set_path]).decode("utf-8-sig"))
    root = set_path.rsplit("/", 1)[0] + "/"

    def get(rel):
        """The asset of a path in the model file; binary files carry .bytes behind their name."""
        low = (root + (rel or "")).lower()
        return files.get(low) or files.get(low + ".bytes")

    # the first dress that is in the APK (the model file also names dresses the client never shipped)
    dress, model = next(((int(k), m) for k, m in sorted(setting["models"].items()) if get(m["model"])), (0, None))
    if model is None:
        raise FileNotFoundError("the APK holds no mesh file for " + name)
    src = os.path.join(out, "src")
    os.makedirs(src)
    os.makedirs(os.path.join(out, "clips"))

    def keep(rel):
        obj = get(rel) if rel else None
        if obj is None:
            return None
        with open(os.path.join(src, plain(rel)), "wb") as f:
            f.write(text_bytes(obj))
        return plain(rel)

    pages, warnings = [], []
    for n, rel in enumerate(model["textures"]):
        obj = get(rel)
        if obj is None:
            raise FileNotFoundError("texture %s is missing" % rel)
        obj.read().image.convert("RGBA").save(os.path.join(out, "tex%d.png" % n))
        pages.append("tex%d.png" % n)
    clips = {}
    for m in setting.get("motions", []):
        if LEFT_OUT.match(m["name"]) or m["name"] in clips:
            continue
        f = keep(m["file"])
        if f:
            with open(os.path.join(src, f), "rb") as h:
                clips[m["name"]] = {"motion": f, "expression": None, "duration": motion_seconds(h.read())}
        else:
            warnings.append("no motion file " + m["file"])
    stand = next((c for c in ("Mstand", "Mnormal") if c in clips), next(iter(clips), None))
    if stand is None:
        raise FileNotFoundError("the APK holds no motion for " + name)
    for e in setting.get("expressions", []):
        f = keep(e["file"])
        if f:
            clips.setdefault(FACE + e["name"].removeprefix("E"), dict(clips[stand], expression=f))
        else:
            warnings.append("no expression file " + e["file"])
    for n, c in enumerate(clips.values()):
        c["file"] = "clips/%d.bin" % n
    own = bool(model.get("custom_params"))
    defaults = [[p["id"], p["value"]] for p in setting.get("default_params", [])
                if (p.get("model", 0) == dress if own else p.get("model", 0) <= 0)]
    rep = {"type": "classic", "stamp": stamp(apk), "pages": pages, "moc": keep(model["model"]),
           "physics": keep(model.get("physics")), "defaults": defaults, "stand": stand, "clips": clips,
           "warnings": warnings}
    run_pose(cmd, out, job(out, rep, [clips[stand]], base=True))
    with open(os.path.join(out, "base.json"), encoding="utf-8") as f:
        base = json.load(f)
    rep["canvas"], rep["meshes"] = base["canvas"], len(base["meshes"])
    with open(os.path.join(out, "extract.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    return rep


def job(d, rep, clips, base=False):
    """The job file of classic_pose for some clips of the model folder d."""
    def path(*parts):
        return os.path.abspath(os.path.join(d, *parts))
    return {"moc": path("src", rep["moc"]), "physics": path("src", rep["physics"]) if rep["physics"] else None,
            "defaults": rep["defaults"], "base": path("base.json") if base else None,
            "clips": [{"motion": path("src", c["motion"]), "out": path(*c["file"].split("/")),
                       "expression": path("src", c["expression"]) if c["expression"] else None} for c in clips]}


def ensure_clip(args, key, rel):
    """Bake the clip file rel ("clips/N.bin") of an extracted model when it is not there yet."""
    if not is_key(key) or not CLIP_FILE.match(rel):
        return
    d = os.path.join(args.cache, "models", key)
    path, record = os.path.join(d, *rel.split("/")), os.path.join(d, "extract.json")
    if os.path.isfile(path) or not os.path.isfile(record):
        return
    with _lock:
        if os.path.isfile(path):
            return
        with open(record, encoding="utf-8") as f:
            rep = json.load(f)
        clip = next((c for c in rep["clips"].values() if c["file"] == rel), None)
        if clip:
            run_pose(pose_program(args), d, job(d, rep, [clip]))


# ------------------------------------------------------------------------------------------------ behaviour
def behaviour(name, rep, idx):
    """The idle sequence and the touches in the form of catalog.behaviour. Regions are in canvas pixels, y up."""
    clips, height = rep["clips"], rep["canvas"][1]
    loops = {r["key"]: r for r in idx["loops"] if r.get("key")}
    band = next((k for k in (idx["actions"][0] if idx["actions"] else {}) if re.match(r"^\[\d+,\d+\]$", k)), "")

    def cells(loop):
        """[(name, weight)] of a loop row."""
        out = []
        for n in range(1, 26):
            part = [x.strip() for x in (loops.get(loop, {}).get("action%d" % n) or "").split(",") if x.strip()]
            if part:
                out.append((part[0], int(part[1]) if len(part) > 1 and part[1].isdigit() else 1))
        return out

    def options(items):
        """Weighted clips. A name that starts with L is another row: one of its clips plays."""
        out = []
        for n, w in items:
            out += [{"clip": c, "weight": cw} for c, cw in (cells(n) if n.startswith("L") else [(n, w)]) if c in clips]
        return out

    mine = {r["action"]: r for r in idx["actions"] if r.get("name") == name and r.get("action")}
    row = mine.get("ui_main_loop") or mine.get("ui_diy_loop") or {}
    idle = [s for s in (options([c]) for c in cells(row.get(band, ""))) if s]
    actions = []
    for action, r in mine.items():
        if not TOUCHES.match(action):
            continue
        play, region = options(cells(r.get(band, ""))), r.get("region", "").strip()
        if region.startswith("["):
            b = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", region)]
            where = [b[0], b[1], height - b[3], height - b[2]] if len(b) == 4 else None
        else:
            where = {"drawable": region} if region else None
        if play and where:
            actions.append({"action": action, "explain": "", "region": where, "eventType": "pointer", "lockLevel": 0,
                            "level": 0, "onlyStand": False, "driving": False, "release": [play], "dragRelease": [],
                            "during": [], "dragParam": None})
    actions.sort(key=lambda a: a["action"].startswith("ui_coffee_"))      # the big head zone of the other screen last
    # the client takes no touch while a reaction plays
    busy = {o["clip"] for a in actions for step in a["release"] for o in step}
    return {"source": "classic", "idle": idle or [[{"clip": rep["stand"], "weight": 1}]], "idleR": [],
            "actions": actions, "look": [], "clipInfo": {c: {"dontBreak": True} for c in sorted(busy)}}


def payload(args, key, d):
    """GET /api/model of a classic model: what web/classic-model.js loads."""
    with open(os.path.join(d, "extract.json"), encoding="utf-8") as f:
        rep = json.load(f)
    lengths = {n: c["duration"] for n, c in rep["clips"].items()}
    return {"key": key, "format": "classic", "base": "/models/" + key + "/",
            "extract": {k: rep[k] for k in ("type", "pages", "canvas", "meshes", "warnings", "stand")},
            "clips": {n: {"file": c["file"], "duration": c["duration"]} for n, c in rep["clips"].items()},
            "spine": {"animations": lengths}, "behaviour": behaviour(key.split("/")[1], rep, index(args))}
