"""Twin Horizons Live2D viewer: browse every girl's Live2D model as the game plays it, extract models, export loop
videos.

One entry point (Python 3.10+ with UnityPy, Pillow and numpy):

    python l2d_viewer.py serve   --game DIR [--open]                 web UI at http://127.0.0.1:4330
    python l2d_viewer.py list    --game DIR [--girl 04] [--find TEXT]   catalog, one model per line
    python l2d_viewer.py extract --game DIR girl04/l2d8001 [--out DIR]  Cubism files (model3, physics3, motion3)
    python l2d_viewer.py export  --game DIR girl04/l2d8001 [--out DIR]  loop video (.webm, alpha) + gate report
    python l2d_viewer.py prepare --game DIR [--force] [--clear]         unpack every model once
    python l2d_viewer.py patches list | status KEY | apply KEY ID | revert KEY ID | default KEY
                                                  | check ID --key KEY             asset fixes (PATCHES.md)
    python l2d_viewer.py check   DIR                                    rerun the gates on an export folder
    python l2d_viewer.py setup   [--core FILE] [--framework-src DIR]    install the Cubism Core and Framework

--game is the game folder the unpack tool made (env TH_GAME): <game>/data, <game>/game.apk (optional, it holds a few
Live2D models) and <game>/extra/pc/cards.json (optional, card names). --data, --apk and --cards replace single parts.
Everything the tool writes goes to work/ in the tool folder (--cache, L2D_VIEWER_CACHE); the Cubism runtime files
go to work/vendor/ (see README.md).
"""
import argparse
import json
import math
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import catalog  # noqa: E402
import classic  # noqa: E402
import game_data  # noqa: E402
import patching  # noqa: E402

WORK = os.environ.get("L2D_VIEWER_CACHE") or os.path.join(HERE, "work")
VENDOR = os.path.join(HERE, "work", "vendor")
DEFAULTS = {
    "game": os.environ.get("TH_GAME") or None,
    "cache": WORK,
    "core": os.path.join(VENDOR, "live2dcubismcore.min.js"),
    "framework": os.path.join(VENDOR, "framework"),
    "shaders": os.path.join(VENDOR, "shaders"),
    "ffmpeg": shutil.which("ffmpeg") or "ffmpeg",
    "node": shutil.which("node") or "node",
}

_extract_lock = threading.Lock()


def add_common(ap):
    ap.add_argument("--game", default=DEFAULTS["game"],
                    help="the game folder (data/, game.apk, extra/pc/cards.json); default $TH_GAME")
    ap.add_argument("--data", "--bundles", dest="bundles", default=None,
                    help="game data folder (setting.u, lang.u, l2d/girlNN/*.u); default <game>/data")
    ap.add_argument("--apk", default=None,
                    help="the game APK (default <game>/game.apk), optional: the Live2D models only it holds "
                         "(custom girl Neptune, girl27; outfit girl07/l2d9101), copied to --apk-bundles on start")
    ap.add_argument("--apk-bundles", default=None, help="where those models go (default <cache>/bundles-apk)")
    ap.add_argument("--cards", default=None,
                    help="card table JSON (default <game>/extra/pc/cards.json), optional: card and outfit names")
    ap.add_argument("--classic", default=None,
                    help="the classic client's APK (default $TH_CLASSIC, else an .apk in <game>/extra/classic), optional: "
                         "its Live2D models (needs the .NET SDK 10)")
    ap.add_argument("--cache", default=DEFAULTS["cache"], help="where tables, extracted models and exports go")
    ap.add_argument("--tables", default=None,
                    help="folder of plain-text game tables (default: <cache>/tables, written from --data and --cards)")


def resolve_game(args):
    """Fill --data, --apk and --cards from --game where they are not given. A missing optional part stays empty."""
    game = args.game
    if game:
        if args.bundles is None:
            args.bundles = os.path.join(game, "data")
        if args.apk is None:
            apk = os.path.join(game, "game.apk")
            args.apk = apk if os.path.isfile(apk) else ""
        if args.cards is None:
            cards = os.path.join(game, "extra", "pc", "cards.json")
            args.cards = cards if os.path.isfile(cards) else ""
    args.apk = args.apk or ""
    args.cards = args.cards or ""


def bundle_roots(args):
    return [args.bundles] + ([args.apk_bundles] if getattr(args, "apk_bundles", "") else [])


APK_L2D = re.compile(r"assets/l2d/(girl\d+)/(l2d\w+\.u)$")


def import_apk_bundles(args):
    """Copy the Live2D bundles of the game APK that --data lacks into --apk-bundles (once; again when the
    APK entry's size differs). Returns the keys copied now."""
    if not getattr(args, "apk", "") or not os.path.isfile(args.apk) or not getattr(args, "apk_bundles", ""):
        return []
    import zipfile
    done = []
    with zipfile.ZipFile(args.apk) as z:
        for info in z.infolist():
            m = APK_L2D.match(info.filename)
            if not m or not catalog.valid_key(m.group(1) + "/" + m.group(2)[:-2]) \
                    or os.path.isfile(os.path.join(args.bundles, "l2d", m.group(1), m.group(2))):
                continue
            dst = os.path.join(args.apk_bundles, "l2d", m.group(1), m.group(2))
            if os.path.isfile(dst) and os.path.getsize(dst) == info.file_size:
                continue
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with z.open(info) as src, open(dst + ".tmp", "wb") as out:
                shutil.copyfileobj(src, out)
            os.replace(dst + ".tmp", dst)
            done.append(m.group(1) + "/" + m.group(2)[:-2])
    return done


def model_dir(args, key):
    return os.path.join(args.cache, "models", key)


class _cache_lock:
    """Cross-process lock for one model folder: the viewer, an export subprocess and the CLI may extract the same
    model at once (the threading lock covers one process only). Exclusive-create of <folder>.lock; a lock older
    than 10 minutes is left over from a killed process and is taken over."""

    def __init__(self, folder, wait=300.0):
        self.path, self.wait = folder + ".lock", wait
        self.token = "%d-%s" % (os.getpid(), os.urandom(8).hex())

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        t0 = time.time()
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                try:
                    os.write(fd, self.token.encode("ascii"))
                finally:
                    os.close(fd)
                return self
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.path) > 600:
                        os.remove(self.path)
                        continue
                except OSError:
                    continue
                if time.time() - t0 > self.wait:
                    raise TimeoutError("model folder locked: " + self.path)
                time.sleep(0.2)

    def __exit__(self, *exc):
        # remove the lock only when it is still ours: a stale-lock takeover by another process wrote its own token
        try:
            with open(self.path, "r", encoding="ascii") as f:
                mine = f.read() == self.token
            if mine:
                os.remove(self.path)
        except (OSError, ValueError):
            pass


def model_keys(args):
    """Every key the page lists: Live2D models, Spine models, title screens (in that order)."""
    import spine_catalog
    return ([g + "/" + s for g, s, _ in catalog.scan(bundle_roots(args))]
            + [g + "/" + s for g, s, _ in spine_catalog.scan(bundle_roots(args), args.cache)]
            + ["title/" + n for n in spine_catalog.TITLES] + classic.keys(args))


def key_format(key):
    """live2d, spine, title, rig (a Unity sprite rig, unity_rig.py), image (a still picture, oath_stars.py) or classic
    (a Cubism 2 model of the classic client, classic.py)."""
    import oath_stars
    import spine_catalog
    if classic.is_key(key):
        return "classic"
    if oath_stars.is_key(key):
        return "image"
    if spine_catalog.is_rig_key(key):
        return "rig"
    return "title" if spine_catalog.is_title_key(key) else "spine" if spine_catalog.is_spine_key(key) else "live2d"


def rig_current(out, bundle):
    """True when out holds this rig extractor version's output of the current bundle."""
    import unity_rig
    try:
        with open(os.path.join(out, "extract.json"), encoding="utf-8") as f:
            rep = json.load(f)
        return rep.get("extractorVersion") == unity_rig.VERSION and rep.get("type") == "rig" \
            and os.path.getmtime(os.path.join(out, "extract.json")) >= os.path.getmtime(bundle)
    except (OSError, ValueError):
        return False


def spine_current(out, bundle):
    """True when out holds this Spine extractor version's output of the current bundle."""
    import unity_spine
    try:
        with open(os.path.join(out, "extract.json"), encoding="utf-8") as f:
            rep = json.load(f)
        return rep.get("extractorVersion") == unity_spine.EXTRACTOR_VERSION \
            and os.path.getmtime(os.path.join(out, "extract.json")) >= os.path.getmtime(bundle)
    except (OSError, ValueError):
        return False


def title_current(out):
    """True when out holds a title made with the current layout (spine_catalog.TITLE_VERSION)."""
    import spine_catalog
    try:
        with open(os.path.join(out, "extract.json"), encoding="utf-8") as f:
            return json.load(f).get("extractorVersion") == spine_catalog.TITLE_VERSION
    except (OSError, ValueError):
        return False


def title_spine(key):
    import spine_catalog
    t = spine_catalog.TITLES[key.split("/")[1]]
    return "girl1002/2da%02d" % t["suit"] if "suit" in t else None


def stale_layout(rep):
    """extract.json of an older viewer that fixed base bodies inside the extractor's files (before patches)."""
    return any(k in rep for k in ("borrowed", "variants", "baseBody"))


def extract_current(out, bundle):
    """True when out holds this extractor version's output of the current bundle."""
    import unity_l2d
    marker = os.path.join(out, "extract.json")
    try:
        with open(marker, encoding="utf-8") as f:
            rep = json.load(f)
        return rep.get("extractorVersion") == unity_l2d.EXTRACTOR_VERSION and not stale_layout(rep) \
            and os.path.getmtime(marker) >= os.path.getmtime(bundle)
    except (OSError, ValueError):
        return False


def is_current(args, key, choices=None):
    """True when the model's cache folder is current: extractor output of the current bundle, and the wanted
    patches applied (patching.in_sync)."""
    out = model_dir(args, key)
    fmt = key_format(key)
    if fmt == "classic":
        return classic.current(args, out)
    if fmt == "image":
        import oath_stars
        return oath_stars.current(out)
    if fmt == "rig":
        import spine_catalog
        bundle = spine_catalog.picture_bundle(bundle_roots(args), spine_catalog.RIGS[key])
        return bool(bundle) and rig_current(out, bundle)
    if fmt == "spine":
        import spine_catalog
        bundle = spine_catalog.bundle_path(bundle_roots(args), key)
        return bool(bundle) and spine_current(out, bundle)
    if fmt == "title":
        sk = title_spine(key)
        return title_current(out) and (not sk or is_current(args, sk))
    bundle = catalog.find_bundle(bundle_roots(args), key)
    if not bundle or not extract_current(out, bundle):
        return False
    return patching.in_sync(out, key, patching.load_choices(args.cache) if choices is None else choices)


def cache_status(args):
    keys = model_keys(args)
    choices = patching.load_choices(args.cache)
    size = 0
    for sub in ("models", "thumbs"):
        for root, _, files in os.walk(os.path.join(args.cache, sub)):
            for f in files:
                try:
                    size += os.path.getsize(os.path.join(root, f))
                except OSError:
                    pass
    return {"models": len(keys), "unpacked": sum(1 for k in keys if is_current(args, k, choices)), "bytes": size,
            "cache": os.path.abspath(args.cache)}


class Prepare:
    """Unpack every model once, in the background (the Settings menu, or the first-run offer). One run at a time;
    a model opened meanwhile waits only for the model being unpacked (the extract lock)."""
    lock = threading.Lock()
    state = {"state": "idle", "done": 0, "total": 0, "current": "", "errors": [], "force": False, "seconds": 0}
    stop = False

    @classmethod
    def start(cls, args, force=False):
        with cls.lock:
            if cls.state["state"] == "running":
                return False
            cls.stop = False
            cls.state = {"state": "running", "done": 0, "total": 0, "current": "", "errors": [], "force": force,
                         "seconds": 0}
        threading.Thread(target=cls.run, args=(args, force), daemon=True).start()
        return True

    @classmethod
    def run(cls, args, force):
        t0 = time.time()
        st = cls.state
        try:
            keys = model_keys(args)
            st["total"] = len(keys)
            for k in keys:
                if cls.stop:
                    st["state"] = "stopped"
                    return
                st["current"] = k
                try:
                    if force or not is_current(args, k):
                        ensure_extracted(args, k, force=force)
                except Exception as e:   # one broken bundle must not stop the rest
                    st["errors"].append("%s: %s: %s" % (k, type(e).__name__, e))
                st["done"] += 1
                st["seconds"] = round(time.time() - t0, 1)
            st["state"] = "done"
        except Exception as e:
            st["errors"].append("%s: %s" % (type(e).__name__, e))
            st["state"] = "failed"
        finally:
            if st["state"] == "running":   # a BaseException ended the thread: never leave the page waiting on it
                st["errors"].append("the unpack stopped at %s" % (st["current"] or "start"))
                st["state"] = "failed"
            st["current"] = ""
            st["seconds"] = round(time.time() - t0, 1)


def clear_cache(args):
    """Delete the unpacked models and thumbnails (not the tables, the APK bundles or the exports)."""
    for sub in ("models", "thumbs"):
        shutil.rmtree(os.path.join(args.cache, sub), ignore_errors=True)


def ensure_extracted(args, key, force=False):
    """Extract the bundle of key (girlNN/l2dSUIT) into the cache once, then bring its patches to the wanted set
    (patching.sync: base bodies get their outfit's clips, Lida's base body its skin tone; PATCHES.md). Returns the
    folder; patching.model_record(folder) is what to show."""
    fmt = key_format(key)
    if fmt != "live2d":
        return ensure_spine(args, key, fmt, force)
    import unity_l2d
    bundle = catalog.find_bundle(bundle_roots(args), key)
    if not bundle:
        raise FileNotFoundError("no bundle %s in %s" % (key, bundle_roots(args)))
    out = model_dir(args, key)
    with _extract_lock, _cache_lock(out):
        if force or not extract_current(out, bundle):
            tmp = out + ".tmp"
            shutil.rmtree(tmp, ignore_errors=True)
            try:
                unity_l2d.extract(bundle, tmp)
            except BaseException:
                shutil.rmtree(tmp, ignore_errors=True)
                raise
            shutil.rmtree(out, ignore_errors=True)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            os.replace(tmp, out)
        patching.sync(out, key, bundle, patching.load_choices(args.cache))
        ensure_backdrop(args, key, out)
    return out


def ensure_backdrop(args, key, out):
    """A Live2D skin with a background prefab in the suit table (Eksistere's EX City, the vow skins): backdrop.json
    and its pictures (spine_catalog.extract_live2d_backdrop); "backdrop.none" (holding CARD_VERSION) = none."""
    import spine_catalog
    js, none = os.path.join(out, "backdrop.json"), os.path.join(out, "backdrop.none")
    for p in (js, none):
        try:
            with open(p, encoding="utf-8") as f:
                body = f.read()
            if (json.loads(body).get("version") if p == js else int(body.strip())) == spine_catalog.CARD_VERSION:
                return
        except (OSError, ValueError, AttributeError):
            pass
    tables = getattr(args, "tables", None)
    prefab = spine_catalog.suit_bg_prefab(tables, key)
    try:
        scene = prefab and spine_catalog.extract_live2d_backdrop(bundle_roots(args), key, out, prefab,
                                                                 spine_catalog.suit_screen_scale(tables, key))
    except Exception as e:          # a broken prefab must not stop the model from opening
        print("backdrop of %s not read: %s: %s" % (key, type(e).__name__, e))
        scene = None
    if scene:
        if os.path.isfile(none):
            os.remove(none)
    else:
        if os.path.isfile(js):
            os.remove(js)
        with open(none, "w", encoding="utf-8") as f:
            f.write(str(spine_catalog.CARD_VERSION))


def ensure_spine(args, key, fmt, force=False):
    """Extract a Spine model (unity_spine) or a title screen (its pictures, and the Spine model of its girls) into
    the cache once. Spine models have no patches. Returns the folder."""
    import spine_catalog
    import unity_spine
    out = model_dir(args, key)
    if fmt in ("image", "classic"):
        import oath_stars
        with _extract_lock, _cache_lock(out):
            if force or not (classic.current(args, out) if fmt == "classic" else oath_stars.current(out)):
                tmp = out + ".tmp"
                shutil.rmtree(tmp, ignore_errors=True)
                try:
                    if fmt == "classic":
                        classic.extract(args, key, tmp)
                    else:
                        oath_stars.extract(bundle_roots(args), key, tmp)
                except BaseException:
                    shutil.rmtree(tmp, ignore_errors=True)
                    raise
                shutil.rmtree(out, ignore_errors=True)
                os.makedirs(os.path.dirname(out), exist_ok=True)
                os.replace(tmp, out)
        return out
    if fmt == "rig":
        import unity_rig
        bundle = spine_catalog.picture_bundle(bundle_roots(args), spine_catalog.RIGS[key])
        if not bundle:
            raise FileNotFoundError("no rig bundle %s in %s" % (key, bundle_roots(args)))
        with _extract_lock, _cache_lock(out):
            if force or not rig_current(out, bundle):
                tmp = out + ".tmp"
                shutil.rmtree(tmp, ignore_errors=True)
                try:
                    bd = spine_catalog.RIG_BACKDROPS.get(key)
                    pic = bd and spine_catalog.picture_bundle(bundle_roots(args), bd[0])
                    unity_rig.extract(bundle, tmp, (pic,) + tuple(bd[1:]) if pic else None)
                    spine_catalog.rig_title_scene(bundle_roots(args), key, tmp)
                except BaseException:
                    shutil.rmtree(tmp, ignore_errors=True)
                    raise
                shutil.rmtree(out, ignore_errors=True)
                os.makedirs(os.path.dirname(out), exist_ok=True)
                os.replace(tmp, out)
        return out
    if fmt == "title":
        sk = title_spine(key)
        if sk:
            ensure_spine(args, sk, "spine", force)
        with _extract_lock, _cache_lock(out):
            if force or not title_current(out):
                spine_catalog.extract_title(bundle_roots(args), key.split("/")[1], out)
        return out
    bundle = spine_catalog.bundle_path(bundle_roots(args), key)
    if not bundle:
        raise FileNotFoundError("no Spine bundle %s in %s" % (key, bundle_roots(args)))
    # a torn-clothes skin keeps its other picture in the bundle, but no atlas page names it
    extra = ()
    tables = getattr(args, "tables", None)
    if tables:
        py = catalog.po_yi(tables).get(key)
        if py and py.get("replace"):
            extra = (py["replace"],)
    with _extract_lock, _cache_lock(out):
        if force or not spine_current(out, bundle):
            tmp = out + ".tmp"
            shutil.rmtree(tmp, ignore_errors=True)
            try:
                unity_spine.extract(bundle, tmp, extra)
            except BaseException:
                shutil.rmtree(tmp, ignore_errors=True)
                raise
            shutil.rmtree(out, ignore_errors=True)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            os.replace(tmp, out)
        # the background scene of an animated card (spine_catalog.extract_card_scene) or of a dress-up skin
        # (extract_skin_scene); "card.none" (holding CARD_VERSION) = no background
        card, none = os.path.join(out, "card.json"), os.path.join(out, "card.none")
        try:
            current = load_json(card).get("version") == spine_catalog.CARD_VERSION
        except (OSError, ValueError):
            current = False
        try:
            with open(none, encoding="utf-8") as f:
                current = current or f.read().strip() == str(spine_catalog.CARD_VERSION)
        except OSError:
            pass
        if not current:
            roots, tables = bundle_roots(args), getattr(args, "tables", None)
            if (spine_catalog.extract_card_scene(roots, key, out) is None
                    and spine_catalog.extract_skin_scene(
                        roots, key, out, spine_catalog.suit_bg_prefab(tables, key),
                        spine_catalog.suit_screen_scale(tables, key)) is None):
                with open(none, "w", encoding="utf-8") as f:
                    f.write(str(spine_catalog.CARD_VERSION))
                if os.path.isfile(card):        # an older scene that no longer resolves: not shown any more
                    os.remove(card)
            elif os.path.isfile(none):
                os.remove(none)
    return out


def load_json(path, encoding="utf-8"):
    with open(path, encoding=encoding) as f:
        return json.load(f)


def spine_payload(args, key, d):
    """GET /api/model of a Spine model or a title screen: the files the page's Spine player loads. A title names
    the Spine model of its girls (base, skeleton, atlas) and its pictures."""
    rep = load_json(os.path.join(d, "extract.json"))
    if rep.get("type") == "classic":
        return classic.payload(args, key, d)
    if rep.get("type") == "rig":              # a Unity sprite rig: web/rig-model.js loads rig.json
        out = {"key": key, "format": "rig", "still": bool(rep.get("still")), "base": "/models/" + key + "/",
               "extract": rep,
               "spine": {"animations": rep["animations"]}, "behaviour": spine_behaviour(sorted(rep["animations"]))}
        if os.path.isfile(os.path.join(d, "scene.json")):        # a rig shown as a title (spine_catalog.RIG_TITLES)
            scene = load_json(os.path.join(d, "scene.json"))
            for im in scene["back"] + scene["front"]:
                im["url"] = "/models/" + key + "/" + im["file"]
            out["scene"] = scene
        return out
    if rep.get("type") == "title":
        scene = rep["scene"]
        for im in scene["back"] + scene["front"]:
            im["url"] = "/models/" + key + "/" + im["file"]
        if scene.get("particles"):
            scene["particlesUrl"] = "/models/" + key + "/" + scene["particles"]
        sp = scene.get("spine")
        out = {"key": key, "format": "title", "extract": rep, "scene": scene}
        if sp:
            srep = load_json(os.path.join(model_dir(args, sp["key"]), "extract.json"))
            out.update({"base": "/models/" + sp["key"] + "/", "spine": srep})
            anims = [sp["animation"]] if sp["animation"] in srep["animations"] else sorted(srep["animations"])[:1]
        else:
            anims = []
        out["behaviour"] = spine_behaviour(anims)
        return out
    names = sorted(rep["animations"])
    first = [n for n in names if re.search(r"stand|idle", n, re.I)] or names[:1]
    beh = spine_behaviour(first[:1])
    if getattr(args, "tables", None):
        # a dress-up skin's touches and idle come from the same tables as Live2D (catalog.behaviour, spine=True)
        tb = catalog.behaviour(key, {"motions": names}, None, args.tables, spine=True)
        if tb["actions"]:
            beh = tb
        if tb.get("poYi"):
            beh["poYi"] = tb["poYi"]
    out = {"key": key, "format": "spine", "base": "/models/" + key + "/", "spine": rep, "extract": rep,
           "behaviour": beh}
    if os.path.isfile(os.path.join(d, "card.json")):          # an animated card or a skin: its background and place
        scene = load_json(os.path.join(d, "card.json"))
        for im in scene["back"] + scene["front"]:
            im["url"] = "/models/" + key + "/" + im["file"]
        if scene.get("particles"):
            scene["particlesUrl"] = "/models/" + key + "/" + scene["particles"]
        out["scene"] = scene
    return out


def spine_behaviour(idle):
    """A Spine model plays its stand (or idle, else first) animation in a loop; no table drives Spine touches."""
    return {"source": "spine", "idle": [[{"clip": idle[0], "weight": 1}]] if idle else [], "idleR": [],
            "actions": [], "look": [], "clipInfo": {}}


def model_payload(args, key, d):
    """What GET /api/model and POST /api/patch answer: the composed model record (extract.json + patches)."""
    if key_format(key) != "live2d":
        return spine_payload(args, key, d)
    rep = patching.model_record(d)
    rep.setdefault("patches", [])
    anim = load_json(os.path.join(d, "animator.json"))
    out = {"key": key, "base": "/models/" + key + "/", "model3": rep["model3"], "extract": rep, "animator": anim,
           "behaviour": catalog.behaviour(key, rep, anim, args.tables)}
    if os.path.isfile(os.path.join(d, "backdrop.json")):     # a skin's background (ensure_backdrop), model units
        scene = load_json(os.path.join(d, "backdrop.json"))
        for im in scene["back"]:
            im["url"] = "/models/" + key + "/" + im["file"]
        if scene.get("particles"):
            scene["particlesUrl"] = "/models/" + key + "/" + scene["particles"]
        out["backdrop"] = scene
    return out


def custom_file(args, variant, rel):
    """Only texture pages can come from the local outfit, never scripts, clips or rig data."""
    if variant and catalog.TEXTURE.fullmatch(rel):
        p = Handler.inside(os.path.join(args.cache, "custom"), variant["key"] + "/" + rel)
        if p and os.path.isfile(p):
            return p
    return None


def busy_job(handler):
    """The running job that reads model folders without the folder lock (an export or the bulk unpack), or None."""
    if Prepare.state["state"] == "running":
        return "the bulk unpack"
    run = [j["id"] for j in handler.jobs.values() if j["state"] == "running"]
    return ("export " + run[0]) if run else None


# ------------------------------------------------------------------------------------------------ web server
# POST /api/export limits (the page offers 1-60 s and 256-4096 px). 0 or absent = the export default.
EXPORT_LIMITS = {"seconds": (0.5, 60, float), "fps": (1, 60, int), "width": (64, 4096, int), "height": (64, 4096, int)}
# clip names and drawable ids from a request: no leading "-" (would read as a flag), no control characters,
# no comma (the --hide list separator), no path separators
SAFE_NAME = re.compile(r"[^\-\x00-\x1f,/\\][^\x00-\x1f,/\\]{0,127}\Z")


def export_args(body):
    """Checked export flags from a POST /api/export body; raises ValueError with the reason."""
    key = body.get("key")
    if not isinstance(key, str) or not catalog.valid_key(key):
        raise ValueError("bad model key")
    out = []
    for k, (lo, hi, typ) in EXPORT_LIMITS.items():
        v = body.get(k)
        if v is None or v == 0:
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)) or (isinstance(v, float) and not math.isfinite(v)):
            raise ValueError("%s: not a number" % k)
        if not lo <= v <= hi or (typ is int and v != int(v)):
            raise ValueError("%s: %s outside %s..%s" % (k, v, lo, hi) + (" (whole number)" if typ is int else ""))
        out += ["--" + k, str(typ(v))]
    motion = body.get("motion")
    if motion:
        if not isinstance(motion, str) or not SAFE_NAME.match(motion):
            raise ValueError("motion: bad clip name")
        out += ["--motion", motion]
    hide = body.get("hide") or []
    # the Layers panel sends every hidden mesh; models have up to ~900 meshes (girl05/l2d08: 874)
    if not isinstance(hide, list) or len(hide) > 4096 or not all(isinstance(h, str) and SAFE_NAME.match(h) for h in hide):
        raise ValueError("hide: list of at most 4096 drawable ids")
    if hide:
        out += ["--hide", ",".join(hide)]
    if body.get("keepScenery") is True:
        out += ["--no-auto-hide"]
    for k, flag in (("background", "--no-background"), ("logo", "--no-logo"), ("effects", "--no-effects")):
        if body.get(k) is False:
            out.append(flag)
    a = body.get("aspect")
    if a is not None:
        if isinstance(a, bool) or not isinstance(a, (int, float)) or not 1.0 <= a <= 3.0:
            raise ValueError("aspect: screen width / height, 1 to 3")
        out += ["--aspect", "%.6f" % a]
    return out


EXPORT_TIMEOUT = 70 * 60   # seconds for one whole export: longer than its stages together (2 x 30 min + gates),
                           # so export.py's own stage limits fire first and clean up its children
LOG_KEEP = 64 * 1024
JOBS_KEEP = 20


def add_log(job, text):
    """Append to a job's log and keep only the last LOG_KEEP characters."""
    log = job["log"] + text
    job["log"] = log[-LOG_KEEP:] if len(log) > LOG_KEEP else log


def trim_jobs(jobs):
    """Drop the oldest finished jobs beyond JOBS_KEEP (call with the jobs lock held)."""
    done = [k for k, j in jobs.items() if j["state"] != "running"]
    for k in done[:max(0, len(done) - JOBS_KEEP)]:
        del jobs[k]


def run_export_job(job, cmd, out, timeout=None):
    """Run the export subprocess for a job; kill it on timeout or any error; the job always ends done or failed."""
    from export import kill_tree
    timeout = EXPORT_TIMEOUT if timeout is None else timeout
    state = "failed"
    p = None
    timed_out = []
    timer = None
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             encoding="utf-8", errors="replace")

        def expire():
            timed_out.append(True)
            kill_tree(p)
        timer = threading.Timer(timeout, expire)
        timer.daemon = True
        timer.start()
        for line in p.stdout:
            add_log(job, line)
        p.wait()
        if timed_out:
            add_log(job, "\nEXPORT FAIL timed out after %d s\n" % timeout)
        else:
            state = "done" if p.returncode == 0 else "failed"
            rp = os.path.join(out, "report.json")
            if os.path.isfile(rp):
                job["report"] = json.load(open(rp, encoding="utf-8"))
    except Exception as e:
        add_log(job, "\nEXPORT FAIL %s: %s\n" % (type(e).__name__, e))
    finally:
        if timer:
            timer.cancel()
        if p is not None and p.poll() is None:
            try:
                kill_tree(p)
                p.wait(timeout=30)
            except Exception:
                pass
        job["state"] = state   # never left "running": that would block every later export


class Handler(BaseHTTPRequestHandler):
    server_version = "th-l2d/1"
    args = None
    jobs = {}
    jobs_lock = threading.Lock()

    def local_request(self):
        """Host must name this server, and a browser Origin, when sent, too: a page on another site (or a DNS name
        rebound to 127.0.0.1) cannot read the API or start exports."""
        port = self.server.server_address[1]
        hosts = {"127.0.0.1:%d" % port, "localhost:%d" % port}
        if port == 80:   # browsers leave the default port out of Host and Origin
            hosts |= {"127.0.0.1", "localhost"}
        if (self.headers.get("Host") or "") not in hosts:
            return False
        site = self.headers.get("Sec-Fetch-Site")   # a cross-site <img> must not reach the GET routes that write the cache
        if site is not None and site not in ("same-origin", "none"):
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in {"http://" + h for h in hosts}

    def log_message(self, fmt, *a):
        if "/api/" in (self.path or ""):
            sys.stderr.write("%s %s\n" % (self.address_string(), fmt % a))

    def send_json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path, cache=False):
        if not os.path.isfile(path):
            return self.send_json(404, {"error": "not found", "path": self.path})
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        if path.endswith((".js", ".mjs")):
            ctype = "text/javascript; charset=utf-8"
        elif path.endswith(".moc3"):
            ctype = "application/octet-stream"
        elif path.endswith((".vert", ".frag")):
            ctype = "text/plain; charset=utf-8"
        with open(path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "max-age=3600" if cache else "no-cache")
        self.end_headers()
        self.wfile.write(data)

    @staticmethod
    def inside(root, rel):
        p = os.path.realpath(os.path.join(root, rel))
        return p if p.startswith(os.path.realpath(root) + os.sep) else None

    def do_GET(self):
        a = self.args
        u = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(u.path)
        q = urllib.parse.parse_qs(u.query)
        if not self.local_request():
            return self.send_json(403, {"error": "not a local request"})
        try:
            if path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
                return
            if path in ("/", "/index.html"):
                return self.send_file(os.path.join(HERE, "web", "index.html"))
            if path.startswith("/web/"):
                p = self.inside(os.path.join(HERE, "web"), path[5:])
                return self.send_file(p) if p else self.send_json(403, {"error": "outside"})
            if path == "/core/live2dcubismcore.min.js":
                if not os.path.isfile(a.core):
                    return self.send_json(404, {"error": "Cubism Core missing", "file": a.core,
                                                "help": runtime_help(a.core, a.framework)})
                return self.send_file(a.core, cache=True)
            if path.startswith("/fw/"):
                p = self.inside(a.framework, path[4:])
                return self.send_file(p, cache=True) if p else self.send_json(403, {"error": "outside"})
            if path.startswith("/shaders/"):
                p = self.inside(a.shaders, path[9:])
                return self.send_file(p, cache=True) if p else self.send_json(403, {"error": "outside"})
            if path == "/api/runtime":
                return self.send_json(200, {"help": runtime_help(a.core, a.framework)})
            if path == "/api/catalog":
                return self.send_json(200, catalog.build(bundle_roots(a), a.cache, a.tables, classic.catalog_rows(a)))
            if path.startswith("/api/model/"):
                key = path[len("/api/model/"):].strip("/")
                if not catalog.valid_key(key):
                    return self.send_json(400, {"error": "bad model key"})
                variant = catalog.custom_variant(bundle_roots(a), a.cache, key)
                source = variant["customBase"] if variant else key
                d = ensure_extracted(a, source, force="force" in q)
                payload = model_payload(a, source, d)
                if variant:
                    if not any(custom_file(a, variant, t) for t in payload["extract"]["textures"]):
                        return self.send_json(400, {"error": "No custom texture matches this rig"})
                    payload.update(key=key, base="/models/" + key + "/", customBase=source)
                return self.send_json(200, payload)
            if path == "/api/patches":
                return self.send_json(200, {"patches": [p.summary() for p in patching.all_patches()],
                                            "errors": patching.discovery_errors()})
            if path.startswith("/models/"):
                rel = path[len("/models/"):]
                parts = rel.split("/", 2)
                if len(parts) == 3:
                    variant = catalog.custom_variant(bundle_roots(a), a.cache, parts[0] + "/" + parts[1])
                    if variant:
                        page = custom_file(a, variant, parts[2])
                        if page:
                            return self.send_file(page)
                        rel = variant["customBase"] + "/" + parts[2]
                    classic.ensure_clip(a, parts[0] + "/" + parts[1], parts[2])
                p = self.inside(os.path.join(a.cache, "models"), rel)
                return self.send_file(p) if p else self.send_json(403, {"error": "outside"})
            if path.startswith("/api/thumb/"):
                key = path[len("/api/thumb/"):].strip("/")
                if not catalog.valid_key(key):
                    return self.send_json(400, {"error": "bad model key"})
                p = catalog.thumbnail(a.bundles, a.cache, key)
                return self.send_file(p, cache=True) if p else self.send_json(404, {"error": "no thumbnail"})
            if path.startswith("/api/zip/"):
                key = path[len("/api/zip/"):].strip("/")
                if not catalog.valid_key(key):
                    return self.send_json(400, {"error": "bad model key"})
                import io
                import zipfile
                variant = catalog.custom_variant(bundle_roots(a), a.cache, key)
                d = ensure_extracted(a, variant["customBase"] if variant else key)
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                    for root, _, files in os.walk(d):
                        for fn in files:
                            full = os.path.join(root, fn)
                            rel = os.path.relpath(full, d).replace("\\", "/")
                            z.write(custom_file(a, variant, rel) or full, os.path.join(key.replace("/", "-"), rel))
                data = buf.getvalue()
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition", 'attachment; filename="%s.zip"' % key.replace("/", "-"))
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if path == "/api/cache":
                return self.send_json(200, dict(cache_status(a), prepare=Prepare.state))
            if path.startswith("/api/job/"):
                j = self.jobs.get(path[len("/api/job/"):])
                return self.send_json(200, j) if j else self.send_json(404, {"error": "no such job"})
            if path.startswith("/exports/"):
                p = self.inside(os.path.join(a.cache, "exports"), path[len("/exports/"):])
                return self.send_file(p) if p else self.send_json(403, {"error": "outside"})
            return self.send_json(404, {"error": "not found"})
        except FileNotFoundError as e:
            return self.send_json(404, {"error": str(e)})
        except Exception as e:
            traceback.print_exc()
            return self.send_json(500, {"error": "%s: %s" % (type(e).__name__, e)})

    def do_POST(self):
        a = self.args
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self.send_json(400, {"error": "bad Content-Length"})
        if n < 0 or n > 20_000_000:
            return self.send_json(413 if n > 0 else 400, {"error": "bad body size"})
        # read the body before any refusal: a socket closed with unread data is reset on Windows, and the client
        # then sees a broken connection instead of the 403
        raw = self.rfile.read(n) or b""
        if not self.local_request():
            return self.send_json(403, {"error": "not a local request"})
        if self.headers.get("X-TH-GUI") != "1":
            return self.send_json(403, {"error": "missing X-TH-GUI header"})
        if self.path.startswith("/api/thumb/"):
            key = self.path[len("/api/thumb/"):].strip("/")
            head = b"data:image/png;base64,"
            if not catalog.valid_key(key) or not raw.startswith(head):
                return self.send_json(400, {"error": "bad thumbnail"})
            import base64
            import binascii
            try:
                png = base64.b64decode(raw[len(head):], validate=True)
            except (binascii.Error, ValueError):
                return self.send_json(400, {"error": "bad thumbnail"})
            if not png.startswith(b"\x89PNG\r\n\x1a\n"):
                return self.send_json(400, {"error": "bad thumbnail"})
            p = os.path.join(a.cache, "thumbs", key + ".png")
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p + ".tmp", "wb") as f:                  # a failed write keeps the old thumbnail
                f.write(png)
            os.replace(p + ".tmp", p)
            return self.send_json(200, {"ok": True})
        try:
            body = json.loads(raw or b"{}")
            if not isinstance(body, dict):
                raise ValueError("not an object")
        except ValueError as e:
            return self.send_json(400, {"error": "bad JSON: %s" % e})
        if self.path == "/api/prepare":            # Settings: unpack every model (force: again)
            if not Prepare.start(a, force=body.get("force") is True):
                return self.send_json(409, {"error": "already unpacking"})
            return self.send_json(200, Prepare.state)
        if self.path == "/api/prepare/stop":
            Prepare.stop = True
            return self.send_json(200, Prepare.state)
        if self.path == "/api/patch":              # Patches panel: switch one patch of one model
            key, pid, on = body.get("key"), body.get("id"), body.get("on")
            if not isinstance(key, str) or not catalog.valid_key(key):
                return self.send_json(400, {"error": "bad model key"})
            if key_format(key) != "live2d":
                return self.send_json(400, {"error": "Spine models and title screens have no patches"})
            if not isinstance(pid, str) or pid not in {p.id for p in patching.all_patches()}:
                return self.send_json(400, {"error": "unknown patch"})
            if on not in (True, False, None):
                return self.send_json(400, {"error": "on: true, false or null (the default)"})
            job = busy_job(self)                   # an export or the bulk unpack reads model folders unlocked
            if job:
                return self.send_json(409, {"error": job + " is running"})
            if not catalog.find_bundle(bundle_roots(a), key):
                return self.send_json(404, {"error": "no bundle " + key})
            try:
                patching.set_choice(a.cache, key, pid, on)
                return self.send_json(200, model_payload(a, key, ensure_extracted(a, key)))
            except Exception as e:                 # e.g. the model folder lock timed out
                traceback.print_exc()
                return self.send_json(500, {"error": "%s: %s" % (type(e).__name__, e)})
        if self.path == "/api/clear":              # Settings: delete the unpacked models and thumbnails
            if busy_job(self) is not None:
                return self.send_json(409, {"error": "an unpack or export is running"})
            with _extract_lock:
                clear_cache(a)
            return self.send_json(200, cache_status(a))
        if self.path == "/api/reveal":             # export done: show its video in Explorer
            try:
                jid = json.loads(raw or b"{}").get("id")
            except ValueError:
                return self.send_json(400, {"error": "bad json"})
            job = self.jobs.get(jid) if isinstance(jid, str) else None
            webm = ((job or {}).get("report") or {}).get("webm")
            root = os.path.realpath(os.path.join(a.cache, "exports"))
            if not webm or not os.path.isfile(webm) or not os.path.realpath(webm).startswith(root + os.sep):
                return self.send_json(404, {"error": "no finished export with that id"})
            if os.name != "nt":
                return self.send_json(501, {"error": "reveal needs Windows Explorer", "path": webm})
            subprocess.Popen(["explorer.exe", "/select," + os.path.normpath(webm)])
            return self.send_json(200, {"ok": True, "path": webm})
        if self.path == "/api/export":
            try:
                flags = export_args(body)
            except (ValueError, TypeError, OverflowError) as e:
                return self.send_json(400, {"error": str(e)})
            key = body["key"]
            with self.jobs_lock:   # one export at a time: each one runs a browser and ffmpeg
                busy = [j["id"] for j in self.jobs.values() if j["state"] == "running"]
                if busy:
                    return self.send_json(409, {"error": "an export is running: " + busy[0]})
                jid = "%s-%d" % (key.replace("/", "-"), int(time.time()))
                out = os.path.join(a.cache, "exports", jid)
                cmd = ([sys.executable, os.path.abspath(__file__), "export", key, "--out", out,
                       "--data", a.bundles, "--apk", a.apk or "", "--cards", getattr(a, "cards", "") or "", "--apk-bundles", a.apk_bundles,
                       "--cache", a.cache, "--core", a.core, "--framework", a.framework, "--shaders", a.shaders]
                       + (["--tables", a.tables] if a.tables else []) + flags)
                job = {"id": jid, "key": key, "state": "running", "log": "", "out": "/exports/" + jid + "/"}
                self.jobs[jid] = job
                trim_jobs(self.jobs)

            def run():
                run_export_job(job, cmd, out)

            threading.Thread(target=run, daemon=True).start()
            return self.send_json(200, job)
        return self.send_json(404, {"error": "not found"})


def start_usage(args):
    """Make the unused-model list (usage.py) in the background: a few minutes, once per game folder."""
    def run():
        try:
            import usage
            cat = catalog.build(bundle_roots(args), args.cache, args.tables)
            setting = os.path.join(args.bundles, "setting.u") if args.bundles else None
            usage.make(cat["models"], bundle_roots(args), setting, args.cache,
                       log=lambda s: print(s, flush=True))
        except Exception as e:          # the list works without the marks
            print("usage: not made: %s" % e, file=sys.stderr, flush=True)
    threading.Thread(target=run, daemon=True).start()


def cmd_serve(args):
    Handler.args = args
    start_usage(args)
    msg = runtime_help(args.core, args.framework)
    if msg:
        print("note: the Live2D runtime is not complete, models will not draw.\n" + msg, file=sys.stderr, flush=True)
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print("Twin Horizons Live2D viewer: http://127.0.0.1:%d  (Ctrl+C to stop)" % args.port, flush=True)
    if args.open:
        import webbrowser
        webbrowser.open("http://127.0.0.1:%d/" % args.port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


def cmd_list(args):
    cat = catalog.build(bundle_roots(args), args.cache, args.tables, classic.catalog_rows(args))
    rows = cat["models"]
    if args.girl:
        g = args.girl if args.girl.startswith("girl") else "girl%02d" % int(args.girl)
        rows = [r for r in rows if g in (r["girl"], r.get("group"))]
    if args.find:
        t = args.find.lower()
        rows = [r for r in rows if t in json.dumps(r, ensure_ascii=False).lower()]
    for r in rows:
        print("%-16s %-24s %-28s %s" % (r["key"], r.get("girlName", ""), r.get("name", ""), r.get("kind", "")))
    print("%d models" % len(rows))


def cmd_extract(args):
    if args.no_patches:   # the bundle as it is: no patch (a base body without the borrowed clips)
        import unity_l2d
        if not args.out:
            sys.exit("FAIL: --no-patches needs --out")
        if os.path.exists(args.out) and os.listdir(args.out):
            sys.exit("FAIL: --out %s is not empty" % args.out)
        bundle = catalog.find_bundle(bundle_roots(args), args.key)
        if not bundle:
            sys.exit("FAIL: no bundle " + args.key)
        try:
            rep = unity_l2d.extract(bundle, args.out)
        except unity_l2d.NoModelError as e:
            sys.exit("FAIL: %s" % e)
        print("EXTRACT OK %s -> %s (%d motions, %d physics settings, %d warnings)"
              % (args.key, args.out, len(rep["motions"]), rep["physicsSettings"], len(rep["warnings"])))
        return 0
    import unity_l2d
    import unity_spine
    try:
        d = ensure_extracted(args, args.key, force=True)
    except (FileNotFoundError, unity_l2d.NoModelError, unity_spine.NotSpine) as e:
        sys.exit("FAIL: %s" % e)
    if args.out:
        if os.path.exists(args.out) and os.listdir(args.out):
            sys.exit("FAIL: --out %s is not empty" % args.out)
        shutil.copytree(d, args.out, dirs_exist_ok=True)
        d = args.out
    if key_format(args.key) != "live2d":
        rep = load_json(os.path.join(d, "extract.json"))
        what = ("Spine %s, %d animations, %d pages, %d warnings" % (rep["spine"], len(rep["animations"]), len(rep["pages"]),
                len(rep["warnings"]))) if rep.get("type") == "spine" else (
                    "classic model, %d clips, %d meshes" % (len(rep["clips"]), rep["meshes"])
                    if rep.get("type") == "classic" else "title screen pictures")
        print("EXTRACT OK %s -> %s (%s)" % (args.key, d, what))
        return 0
    rep = patching.model_record(d)
    applied = [p["id"] for p in rep.get("patches", []) if p.get("state") == "applied"]
    print("EXTRACT OK %s -> %s (%d motions, %d physics settings, %d warnings; model file %s; patches: %s)"
          % (args.key, d, len(rep["motions"]), rep["physicsSettings"], len(rep["warnings"]), rep["model3"],
             ", ".join(applied) or "none"))


def print_patch_status(key, rep, state=None):
    rows = rep.get("patches") or []
    if not rows:
        print("%s: no patch applies" % key)
    for p in rows:
        print("%-14s %-18s v%-3d %-11s %s%s" % (key, p["id"], p["version"], p["state"], p["title"],
                                                (" (" + p["reason"] + ")") if p.get("reason") else ""))
        det = ((state or {}).get(p["id"]) or {}).get("details")
        if det:
            text = json.dumps(det, ensure_ascii=False)
            print("%14s details: %s" % ("", text if len(text) <= 300 else text[:297] + "..."))


def cmd_patches(args):
    """patches list | status KEY | apply KEY ID | revert KEY ID | default KEY [ID] | check ID --key KEY."""
    plist = patching.all_patches()
    if args.patch_cmd == "list":
        for p in plist:
            print("%-18s order %-4d %-11s v%-3d %s" % (p.id, p.order, "default on" if p.default else "default off",
                                                       p.version, p.title))
            print("%18s %s" % ("", p.description))
        for e in patching.discovery_errors():
            print("BROKEN " + e)
        print("%d patches in %s" % (len(plist), patching.PATCH_DIR))
        return 1 if patching.discovery_errors() else 0
    if not catalog.valid_key(args.key):
        sys.exit("bad model key " + args.key)
    ids = {p.id: p for p in plist}
    pid = getattr(args, "id", None)
    if pid and pid not in ids:
        sys.exit("unknown patch %s (patches list)" % pid)
    if args.patch_cmd == "check":
        bundle = catalog.find_bundle(bundle_roots(args), args.key)
        if not bundle:
            print("PATCH FAIL no bundle " + args.key)
            return 1
        if not ids[pid].applies(args.key):
            print("PATCH FAIL %s does not apply to %s (applies())" % (pid, args.key))
            return 1
        import unity_l2d
        tmp = os.path.join(args.cache, "patch-check")
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            unity_l2d.extract(bundle, tmp)
            ok, msg = patching.check(ids[pid], args.key, tmp, bundle)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        print(("PATCH OK %s %s: " if ok else "PATCH FAIL %s %s: ") % (pid, args.key) + msg)
        return 0 if ok else 1
    if args.patch_cmd in ("apply", "revert", "default"):
        targets = [pid] if pid else [p.id for p in plist]
        for t in targets:
            patching.set_choice(args.cache, args.key, t, {"apply": True, "revert": False}.get(args.patch_cmd))
    out = ensure_extracted(args, args.key)
    rep = patching.model_record(out)
    print_patch_status(args.key, rep, patching.load_state(out))
    if pid:
        row = next((p for p in rep.get("patches", []) if p["id"] == pid), None)
        if args.patch_cmd == "apply" and (not row or row["state"] != "applied"):
            return 1
        if args.patch_cmd == "revert" and row and row["state"] == "applied":
            return 1
    return 0


def cmd_export(args):
    import export
    return export.run(args, ensure_extracted)


def cmd_prepare(args):
    """Unpack every model once (--force: again), so the page opens each model at once. Last line: PREPARE OK."""
    if args.clear:
        clear_cache(args)
        print("CLEARED " + os.path.join(args.cache, "models"))
    keys = model_keys(args)
    t0, errors = time.time(), []
    for n, k in enumerate(keys, 1):
        try:
            if args.force or not is_current(args, k):
                ensure_extracted(args, k, force=args.force)
                print("[%d/%d] %s (%.0f s)" % (n, len(keys), k, time.time() - t0), flush=True)
        except Exception as e:
            errors.append(k)
            print("[%d/%d] %s FAILED %s: %s" % (n, len(keys), k, type(e).__name__, e), flush=True)
    st = cache_status(args)
    print("PREPARE %s %d of %d models unpacked, %.0f MB, %.0f s%s" % (
        "OK" if not errors else "DONE WITH ERRORS", st["unpacked"], st["models"], st["bytes"] / 1e6,
        time.time() - t0, (": " + ", ".join(errors)) if errors else ""))
    return 1 if errors else 0


def cmd_check(args):
    """Files-only check of an export folder: report says pass, the .webm decodes as VP9 with alpha and has the
    reported frame count, the .png exists. Last line: CHECK OK ... or CHECK FAIL <why>."""
    rp = os.path.join(args.dir, "report.json")
    if not os.path.isfile(rp):
        print("CHECK FAIL no report.json in " + args.dir)
        return 1
    rep = json.load(open(rp, encoding="utf-8"))
    bad = [k for k, v in rep.get("gates", {}).items() if not v.get("pass")]
    for f in (rep.get("webm"), rep.get("png")):
        if not f or not os.path.isfile(f):
            print("CHECK FAIL missing file " + str(f))
            return 1
    probe = shutil.which("ffprobe") or "ffprobe"
    r = subprocess.run([probe, "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries",
                        "stream=codec_name,width,height,nb_read_frames:stream_tags", "-of", "json", rep["webm"]],
                       capture_output=True, text=True)
    try:
        st = json.loads(r.stdout)["streams"][0]
    except Exception:
        print("CHECK FAIL ffprobe could not read " + rep["webm"])
        return 1
    tags = {k.lower(): v for k, v in (st.get("tags") or {}).items()}
    if st.get("codec_name") != "vp9" or str(tags.get("alpha_mode")) != "1":
        print("CHECK FAIL not VP9 with alpha: %s alpha_mode=%s" % (st.get("codec_name"), tags.get("alpha_mode")))
        return 1
    if int(st.get("nb_read_frames", 0)) != rep["frames"]:
        print("CHECK FAIL frames %s, report says %s" % (st.get("nb_read_frames"), rep["frames"]))
        return 1
    if bad or not rep.get("pass"):
        print("CHECK FAIL gates: " + ", ".join(bad))
        return 1
    print("CHECK OK %s %dx%d %d frames %.2f s" % (rep["webm"].replace("\\", "/"), st["width"], st["height"],
                                                  rep["frames"], rep["frames"] / rep["fps"]))
    return 0


CORE_NAME = "live2dcubismcore.min.js"
CORE_URL = "https://www.live2d.com/en/sdk/download/web/"
FRAMEWORK_URL = "https://github.com/Live2D/CubismWebFramework"


def runtime_help(core, framework):
    """What is missing of the Cubism runtime, in words; "" when both parts are there."""
    lines = []
    if not os.path.isfile(core):
        lines.append("Cubism Core is missing. Download it from the official page %s (the file %s) and run "
                     "`setup --core FILE`, or copy the file to %s." % (CORE_URL, CORE_NAME, core))
    if not os.path.isfile(os.path.join(framework, "live2dcubismframework.js")):
        lines.append("Cubism Framework is missing. Clone %s, then run `setup --framework-src <clone>`; "
                     "the built modules go to %s." % (FRAMEWORK_URL, framework))
    if lines:
        lines.append("Live2D's licence does not let this project ship either part, so every player gets them "
                     "from Live2D. Both stay in the work folder and out of git.")
    return "\n".join(lines)


def cmd_setup(args):
    if not args.core and not args.framework_src:
        msg = runtime_help(DEFAULTS["core"], args.framework)
        print(msg or "Cubism Core and Framework are in place.")
        return 0 if not msg else 1
    if args.core:
        if not os.path.isfile(args.core):
            sys.exit("FAIL: --core: no file " + args.core)
        os.makedirs(os.path.dirname(DEFAULTS["core"]), exist_ok=True)
        shutil.copyfile(args.core, DEFAULTS["core"])
        print("Core copied to " + DEFAULTS["core"])
    if args.framework_src:
        src = os.path.abspath(args.framework_src)
        if os.path.isfile(os.path.join(src, "src", "live2dcubismframework.ts")):
            src = os.path.join(src, "src")          # a clone folder: use its src/
        r = subprocess.run([args.node, os.path.join(HERE, "build_framework.mjs"), "--src", src,
                            "--out", args.framework])
        if r.returncode:
            sys.exit("FAIL: framework build. --framework-src is a clone of " + FRAMEWORK_URL)
        # the WebGL shaders sit next to src/ in the framework repository (Shaders/WebGL)
        shaders = os.path.join(os.path.dirname(src), "Shaders", "WebGL")
        if not os.path.isdir(shaders):
            sys.exit("FAIL: no Shaders/WebGL next to " + src)
        shutil.copytree(shaders, args.shaders, dirs_exist_ok=True)
    msg = runtime_help(DEFAULTS["core"], args.framework)
    print(msg or "SETUP OK")
    return 0 if not msg else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve")
    add_common(s)
    s.add_argument("--port", type=int, default=4330)
    s.add_argument("--open", action="store_true", help="open the page in the default browser")
    for k in ("core", "framework", "shaders"):
        s.add_argument("--" + k, default=DEFAULTS[k])
    s.set_defaults(fn=cmd_serve)

    s = sub.add_parser("list")
    add_common(s)
    s.add_argument("--girl")
    s.add_argument("--find")
    s.set_defaults(fn=cmd_list)

    s = sub.add_parser("extract")
    add_common(s)
    s.add_argument("key", help="girlNN/l2dSUIT, e.g. girl04/l2d8001")
    s.add_argument("--out", help="copy the model folder here (must be empty or new)")
    s.add_argument("--no-patches", action="store_true",
                   help="the bundle as it is, without patches (a base body l2d00 then keeps its single test clip)")
    s.set_defaults(fn=cmd_extract)

    s = sub.add_parser("patches", help="asset fixes applied after extraction (PATCHES.md)")
    ps = s.add_subparsers(dest="patch_cmd", required=True)
    t = ps.add_parser("list", help="every patch: id, order, default, version, title")
    t.set_defaults(fn=cmd_patches)
    for name, hlp in (("status", "the patches of one model"), ("apply", "switch a patch on for one model"),
                      ("revert", "switch a patch off for one model (its files are removed)"),
                      ("default", "back to the patch defaults for one model (one patch or all)")):
        t = ps.add_parser(name, help=hlp)
        add_common(t)
        t.add_argument("key", help="girlNN/l2dSUIT")
        if name in ("apply", "revert"):
            t.add_argument("id", help="patch id (patches list)")
        elif name == "default":
            t.add_argument("id", nargs="?", help="patch id; all patches when left out")
        t.set_defaults(fn=cmd_patches)
    t = ps.add_parser("check", help="apply, compose and revert one patch on a fresh extraction: PATCH OK or FAIL")
    add_common(t)
    t.add_argument("id", help="patch id")
    t.add_argument("--key", required=True, help="a model the patch applies to, e.g. girl11/l2d00")
    t.set_defaults(fn=cmd_patches)

    s = sub.add_parser("export")
    add_common(s)
    s.add_argument("key", help="girlNN/l2dSUIT, e.g. girl04/l2d8001")
    s.add_argument("--out", help="output folder (default <cache>/exports/<girl>-<suit>)")
    s.add_argument("--motion", help="clip to loop (default: the model's idle clip)")
    s.add_argument("--seconds", type=float, default=0, help="loop length (default: whole idle cycles, ~6 s)")
    s.add_argument("--fps", type=int, default=60)
    s.add_argument("--width", type=int, default=0, help="output width (default: fit 1600 px height)")
    s.add_argument("--height", type=int, default=1600)
    s.add_argument("--hide", default="", help="comma list of drawable ids to hide (scenery)")
    s.add_argument("--no-auto-hide", action="store_true", help="keep drawables the scenery rule would hide")
    s.add_argument("--keep-frames", action="store_true")
    s.add_argument("--no-background", action="store_true", help="Spine card or title: the girl alone, no scene")
    s.add_argument("--aspect", type=float, default=0,
                   help="title: screen width / height (default 2340/1080, the Galaxy S24+); the login canvas keeps "
                        "its height (720) and grows or shrinks in width")
    s.add_argument("--no-logo", action="store_true", help="title: leave the logo out")
    s.add_argument("--no-effects", action="store_true", help="title: leave the petals and light out")
    s.add_argument("--warmup-periods", type=int, default=8,
                   help="minimum clip periods of physics warm-up; the warm-up then goes on until the physics repeats")
    s.add_argument("--warmup-max-loops", type=int, default=256,
                   help="give up waiting for the physics to repeat after this many clip loops")
    s.add_argument("--max-seconds", type=float, default=30,
                   help="longest video when the physics cycle spans several clip loops")
    s.add_argument("--seam-max-diff", type=int, default=0,
                   help="seam gate: largest RGBA difference allowed between the extra frame and frame 0 (default 0)")
    s.add_argument("--port", type=int, default=0, help="port of the private render server (0 = any)")
    for k in ("core", "framework", "shaders", "ffmpeg", "node"):
        s.add_argument("--" + k, default=DEFAULTS[k])
    s.set_defaults(fn=cmd_export)

    s = sub.add_parser("prepare", help="unpack every model once")
    add_common(s)
    s.add_argument("--force", action="store_true", help="unpack again even when the cache is current")
    s.add_argument("--clear", action="store_true", help="delete the unpacked models and thumbnails first")
    s.set_defaults(fn=cmd_prepare)

    s = sub.add_parser("check")
    s.add_argument("dir")
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("setup")
    s.add_argument("--core", help="the file %s from the official Cubism Core for Web download" % CORE_NAME)
    s.add_argument("--framework-src", help="a clone of CubismWebFramework (or its src folder)")
    s.add_argument("--framework", default=DEFAULTS["framework"])
    s.add_argument("--shaders", default=DEFAULTS["shaders"])
    s.add_argument("--node", default=DEFAULTS["node"])
    s.set_defaults(fn=cmd_setup)

    args = ap.parse_args()
    if hasattr(args, "bundles"):                     # the commands that read game data
        resolve_game(args)
        if not args.bundles or not os.path.isdir(os.path.join(args.bundles, "l2d")):
            sys.exit("Give the game folder: --game <folder made by the unpack tool> (or set TH_GAME), or "
                     "--data <folder with setting.u, lang.u and l2d/>."
                     + ("" if not args.bundles else " No l2d/ in " + args.bundles))
        if args.apk and not os.path.isfile(args.apk):
            sys.exit("--apk: no file " + args.apk)
        if args.cards and not os.path.isfile(args.cards):
            sys.exit("--cards: no file " + args.cards)
        args.apk_bundles = args.apk_bundles or os.path.join(args.cache, "bundles-apk")
        if args.tables is None:
            args.tables = game_data.materialize(args.bundles, os.path.join(args.cache, "tables"), args.cards or None,
                                                log=lambda s: print("tables: " + s, file=sys.stderr))
        try:
            for k in import_apk_bundles(args):
                print("APK bundle copied: " + k, file=sys.stderr)
        except Exception as e:   # a broken APK must not stop the viewer: the data folder's bundles still work
            print("APK bundles skipped (%s): %s" % (args.apk, e), file=sys.stderr)
    rc = args.fn(args)
    sys.exit(rc or 0)


if __name__ == "__main__":
    main()
