#!/usr/bin/env python3
"""Story viewer and translation editor for Twin Horizons (main story, event stories, stage talk, phone chats).

Reads the game data (read-only), shows every story cutscene the way the game lists it, the lines shown during a stage,
and the private chats and moments of the phone with every reply branch, lets a translator rewrite the
text, and shows the tag of each line: original English, machine translated, human translated or custom (text written
for a line the game holds no text for). The tag is set by the tool, never by hand.

  python story_editor.py --game <game folder>
      the folder the unpack tool made: data/, game.apk, extra/pc/, extra/classic/, release.json (env TH_GAME)

  --game DIR        the game folder. The flags below override single parts of it.
  --data DIR        the game data folder (default: <game>/data)
  --work DIR        where the editor writes everything: cache, edits.json, export, vendor (env TH_STORY_WORK;
                    default: work next to this file)
  --lang FILE       text table to show and to patch (default: <data>/lang.u)
  --official FILE   an official English text table, or an .obb/.apk/.zip that holds assets/lang.u; may be given more
                    than once. A line that equals an official text is tagged "original English".
                    Default: every table in <game>/extra/pc/official/
  --source FILE     the Chinese text table shown next to the English: a table file, or an .apk/.obb/.zip that holds
                    assets/_lang_bundle.bin or assets/lang.u; ARCHIVE::MEMBER picks the member.
                    Default: <game>/game.apk when it holds one, else the data folder or the archive.
  --archive FILE    .obb or .zip with assets/<path>: used for every file the data folder does not have
  --stage-calls FILE  the stage talk list (default: <game>/extra/pc/stage-calls.json): the stage talk as the phone
                    build shows it. A line a stage calls with no row or no text is shown with the phone build's key
                    and its text "MESSAGE NOT FOUND [<key>]"; rows no stage calls go to "No stage calls these" under
                    Event stories
  --stage-texts FILE  the text written for stage talk that no version of the game has text for (default:
                    <game>/extra/pc/stage-texts.json): shown with its speakers in place of "MESSAGE NOT FOUND", tag
                    "custom", with the reason of each talk next to the line
  --classic DIR     the classic client folder (default: <game>/extra/classic): text.json (required), and
                    translation-en.json, official-en.json, art/ (all optional). Shows the tab "Classic" with its
                    scenes, tables, English, official English, pictures, music and character poses. Edits of its lines
                    are saved under keys "classic.*" in edits.json; Export lang.u skips them
  --vgmstream FILE  vgmstream-cli: decodes the game's music and sounds. Default: <work>/vendor/vgmstream
                    (start.py offers the download), then PATH. --ffmpeg FILE|off: WAV -> Ogg
  --l2d-viewer DIR  the Live2D viewer (default ../l2d-viewer): its unpack of the models (--l2d-cache, default
                    <viewer>/work) is used first, and Unpack > Characters runs its unpack of every model
  --prepare KINDS   unpack what the stories use (all, or pictures,characters,audio), then exit
  --port N          default 4310          --open     open the page in the default browser
  --rebuild         read the data again   --export   write <work>/export/lang.u and story-edits.json, then exit

Nothing outside the work folder is written. See README.md in this folder.
"""
import argparse
import collections
import datetime
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import game_audio  # noqa: E402
import l2d_bundle  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, "work")
CFG = {"data": None, "archive": None, "lang": None, "official": [], "source": None, "calls": None, "written": None, "label": "data",
       "classic": None, "classic_en": None, "classic_official": None, "classic_art": None,
       "vgmstream": None, "ffmpeg": None, "l2d_viewer": None, "l2d_cache": None}   # set by configure()
CLASSIC = "classic."      # text keys of the classic client; its scene ids start with "classic/"
SEED = 0x166920ED
CACHE_VERSION = 16
TAGS = ("original", "machine", "human", "custom", "untagged", "untranslated", "missing")
SOURCE_MEMBERS = ("assets/_lang_bundle.bin", "assets/lang.u")   # Chinese table first
OLD_PREFIX = re.compile(r"^[a-z]{2,6}1(?=[./])")   # an older text file names keys and scene ids "<name>1.x", "<name>1/x"
NAME_FIELDS = ("id", "k", "p", "keys", "titleKey", "labelKey")


def set_work(path):
    """Moves everything the editor writes into one folder (--work, TH_STORY_WORK)."""
    global WORK, AUDIO_DIR, CORE_FILE
    WORK = os.path.abspath(path)
    AUDIO_DIR = os.path.join(WORK, "cache", "audio")
    CORE_FILE = os.path.join(WORK, "vendor", "live2dcubismcore.min.js")

CJK = re.compile(r"[぀-ヿ㐀-䶿一-鿿豈-﫿가-힯]")
CJK_WORD = re.compile(r"[㐀-䶿一-鿿]{2,}|[ぁ-ゖァ-ヺ]{3,}")
HAN = re.compile(r"[㐀-䶿一-鿿]")
LATIN = re.compile(r"[A-Za-z]")
RUN = re.compile(r"[A-Za-z0-9_./\-]+")


def is_cjk_text(v):
    """True when the value holds a Chinese or Japanese word (an emoticon such as (ゝω☆) does not count)."""
    if not v or not CJK.search(v):
        return False
    return bool(CJK_WORD.search(v)) or (bool(HAN.search(v)) and not LATIN.search(v))


# ------------------------------------------------------------------ bundle access
def swap(data):
    """Byte swap of setting.u and lua.u. The routine is its own inverse."""
    d = bytearray(data)
    for i in range(2, len(d), 4):
        j = i - 1
        if SEED % j < j // 3:
            d[j], d[i] = d[i], d[j]
    return bytes(d)


def data_path(*parts):
    return os.path.join(CFG["data"], *parts) if CFG["data"] else None


def archive_read(rel):
    """A file of the fallback archive (assets/<rel>), or None."""
    if not CFG["archive"]:
        return None
    try:
        with zipfile.ZipFile(CFG["archive"]) as z:
            return z.read("assets/" + rel)
    except KeyError:
        return None


def game_file(rel):
    """Bytes of a game data file: from the data folder, else from the archive, else None."""
    q = data_path(*rel.split("/"))
    if q and os.path.exists(q):
        with open(q, "rb") as f:
            return f.read()
    return archive_read(rel)


def source_of(rel):
    """Where a game data file comes from: a path, or ('zip', archive, member)."""
    q = data_path(*rel.split("/"))
    if q and os.path.exists(q):
        return q
    if CFG["archive"]:
        return ("zip", CFG["archive"], "assets/" + rel)
    sys.exit("%s is not in the game data folder %s" % (rel, CFG["data"]))


def table_source(path):
    """A lang.u file, or an archive (.obb, .apk, .zip) that holds assets/lang.u."""
    if path.lower().endswith((".obb", ".apk", ".zip")):
        return ("zip", path, "assets/lang.u")
    return path


def source_table(path):
    """The Chinese table: ARCHIVE::MEMBER, an archive (first of SOURCE_MEMBERS it holds) or a lang.u file."""
    if "::" in path:
        arc, member = path.split("::", 1)
        return ("zip", arc, member)
    if path.lower().endswith((".obb", ".apk", ".zip")):
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
        for m in SOURCE_MEMBERS:
            if m in names:
                return ("zip", path, m)
        sys.exit("%s holds no %s" % (path, " or ".join(SOURCE_MEMBERS)))
    return path


def default_source():
    """_lang_bundle.bin of the data folder or the archive, else None."""
    q = data_path("_lang_bundle.bin")
    if q and os.path.exists(q):
        return q
    if CFG["archive"]:
        with zipfile.ZipFile(CFG["archive"]) as z:
            if "assets/_lang_bundle.bin" in z.namelist():
                return CFG["archive"] + "::assets/_lang_bundle.bin"
    return None


def read_source(spec):
    """spec = a file path, or ('zip', archive, member)."""
    if isinstance(spec, tuple):
        with zipfile.ZipFile(spec[1]) as z:
            return z.read(spec[2])
    with open(spec, "rb") as f:
        return f.read()


def source_stamp(spec):
    p = spec[1] if isinstance(spec, tuple) else spec
    st = os.stat(p)
    return [p if not isinstance(spec, tuple) else p + "::" + spec[2], st.st_size, int(st.st_mtime)]


def source_name(spec):
    return spec if isinstance(spec, str) else spec[1] + "::" + spec[2]


def atomic_write(path, data):
    """Writes bytes to <path>.tmp, then renames: a reader never sees a half written file."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "wb") as f:
        f.write(data)
    os.replace(path + ".tmp", path)


def load_env(data):
    import UnityPy
    try:
        env = UnityPy.load(data)
        if env.objects:
            return env
    except Exception:
        pass
    return UnityPy.load(swap(data))


ENV_CACHE = collections.OrderedDict()      # (path, mtime_ns) -> loaded bundle; the last 4 bundles stay decompressed
ENV_CACHE_MAX = 4
ENV_LOCK = threading.Lock()


def load_env_file(path):
    """load_env of a bundle file, from a small LRU keyed by path and modification time."""
    key = (path, os.stat(path).st_mtime_ns)
    with ENV_LOCK:
        env = ENV_CACHE.get(key)
        if env is not None:
            ENV_CACHE.move_to_end(key)
            return env
    with open(path, "rb") as fh:
        env = load_env(fh.read())
    with ENV_LOCK:
        ENV_CACHE[key] = env
        ENV_CACHE.move_to_end(key)
        while len(ENV_CACHE) > ENV_CACHE_MAX:
            ENV_CACHE.popitem(last=False)
    return env


def text_assets(data, prefix):
    """{path below prefix (lower case): text} for every TextAsset of a bundle (its bytes or its loaded env)."""
    env = load_env(data) if isinstance(data, (bytes, bytearray)) else data
    path_of = {obj.path_id: path for path, obj in env.container.items()}
    out = {}
    for o in env.objects:
        if o.type.name != "TextAsset":
            continue
        p = path_of.get(o.path_id, "").lower()
        if not p.startswith(prefix):
            continue
        a = o.read()
        s = a.m_Script
        b = s.encode("utf-8", "surrogateescape") if isinstance(s, str) else bytes(s)
        if b.startswith(b"\xef\xbb\xbf"):
            b = b[3:]
        try:
            t = b.decode("utf-8")
        except UnicodeDecodeError:
            t = b.decode("gbk", "replace")
        out[p[len(prefix):]] = t
    return out


# ------------------------------------------------------------------ language table (FileLangContent)
def lang_object(env):
    for o in env.objects:
        if o.type.name == "MonoBehaviour":
            return o
    sys.exit("lang.u: no language object")


def lang_parse(d):
    """-> (head bytes up to the key array, keys, values)"""
    def length(pos):
        if pos + 4 > len(d):
            raise ValueError("lang.u: damaged file (length field at %d is cut off)" % pos)
        n = struct.unpack_from("<i", d, pos)[0]
        if not 0 <= n <= len(d) - pos - 4:
            raise ValueError("lang.u: damaged file (length %d at %d does not fit)" % (n, pos))
        return n

    def rstr(pos):
        n = length(pos)
        pos += 4
        s = d[pos:pos + n]
        return s, pos + (n + 3) // 4 * 4

    _, pos = rstr(28)
    head = d[:pos]
    arrays = []
    while pos + 4 <= len(d) and len(arrays) < 2:
        n = length(pos)
        pos += 4
        if n > (len(d) - pos) // 4:                      # every string takes at least its 4 length bytes
            raise ValueError("lang.u: damaged file (%d strings at %d do not fit)" % (n, pos))
        arr = []
        for _ in range(n):
            s, pos = rstr(pos)
            arr.append(s.decode("utf-8", "surrogateescape"))
        arrays.append(arr)
    if len(arrays) != 2 or len(arrays[0]) != len(arrays[1]) or pos != len(d):
        sys.exit("lang.u: unexpected layout")
    return head, arrays[0], arrays[1]


def lang_pack(head, keys, values):
    def texts(items):
        out = [struct.pack("<i", len(items))]
        for s in items:
            b = s.encode("utf-8", "surrogateescape")
            out.append(struct.pack("<i", len(b)) + b + b"\0" * (-len(b) % 4))
        return b"".join(out)

    return head + texts(keys) + texts(values)


def lang_table(spec):
    _, k, v = lang_parse(lang_object(load_env(read_source(spec))).get_raw_data())
    return dict(zip(k, v))


# ------------------------------------------------------------------ tables
def rows_of(text):
    lines = [l.split("\t") for l in text.replace("\r\n", "\n").split("\n") if l.strip()]
    if len(lines) < 3:
        return {}, []
    hdr = lines[2]
    ix = {}
    for i, h in enumerate(hdr):
        ix.setdefault(h.strip(), i)
    rows = [r + [""] * (len(hdr) - len(r)) for r in lines[3:]]
    return ix, rows


# ------------------------------------------------------------------ cartoon script interpreter
FUNC = re.compile(r"^\s*function\s+(\w+)\s*\(([^)]*)\)")
CALL = re.compile(r"^call\s+(\w+)\s*(.*)$")
SECTION = re.compile(r"^section\s+(\S+)")


def strip_comment(line):
    i = line.find("--")
    return (line[:i] if i >= 0 else line).strip()


def parse_functions(text):
    funcs = {}
    cur = None
    for raw in text.replace("\r", "").split("\n"):
        m = FUNC.match(raw)
        if m:
            params = [p for p in re.split(r"[,\s]+", m.group(2).strip()) if p]
            cur = (params, [])
            funcs[m.group(1)] = cur
            continue
        line = strip_comment(raw)
        if cur is not None:
            if line == "end":
                cur = None
            elif line:
                cur[1].append(line)
    return funcs


def expand(line, funcs, depth=0):
    """A script line -> flat list of primitive commands (function calls replaced by their bodies)."""
    m = CALL.match(line)
    if not m or m.group(1) not in funcs or depth > 6:
        return [line]
    params, body = funcs[m.group(1)]
    a = m.group(2).strip()
    if a.startswith("(") and a.endswith(")"):
        a = a[1:-1]
    args = [x for x in re.split(r"[,\s]+", a) if x]  # the scripts mix commas and spaces
    table = dict(zip(params, args))
    out = []
    for b in body:
        if table:
            b = re.sub(r"(?<![\w.])(" + "|".join(re.escape(p) for p in table) + r")(?![\w.])",
                       lambda mm: table[mm.group(1)], b)
        out += expand(b, funcs, depth + 1)
    return out


class Texts:
    """Key lookup over the language tables."""

    def __init__(self, cur, official):
        self.cur, self.official = cur, official
        self.all = set(cur)
        for t in official:
            self.all.update(t)
        self.prefixes = set(k.split(".", 1)[0] for k in self.all if "." in k)

    def key_tokens(self, line):
        out = []
        for m in RUN.finditer(line):
            t = m.group(0).strip("./-")
            if "." not in t or t.split(".", 1)[0] not in self.prefixes:
                continue
            if t in self.all:
                out.append(t)
            elif not re.search(r"\.(png|prefab|txt|jpg|mp4|mat|bytes|u|json|lua|wav|ogg|anim|asset|tga|bnk)$", t.lower()):
                out.append(t)  # a key the tables do not have: the game shows the raw key
        return out


def image_attrs(tokens):
    """order N / scale S / position X Y / size W H -> {o, s, x, y, w, h}"""
    out = {}
    need = {"order": ("o",), "scale": ("s",), "position": ("x", "y"), "size": ("w", "h")}
    i = 0
    while i < len(tokens):
        names = need.get(tokens[i])
        if names:
            try:
                vals = [float(v) for v in tokens[i + 1:i + 1 + len(names)]]
            except ValueError:
                vals = []
            if len(vals) == len(names):
                out.update(zip(names, vals))
                i += len(names)
        i += 1
    return out


def parse_scene(text, funcs, texts):
    """-> list of sections {name, steps}. Step types: line, cg, text, title, choice, goto, img, note, bgm, sfx.
    bgm {"id": audio key, "" = silence}: the music from here on. sfx {"id": audio key, "" = stop the sounds}."""
    sections = []
    cur = None
    speaker = "-1"
    pending = []
    images = {}

    def add(step):
        nonlocal cur
        if cur is None:
            cur = {"name": "0", "steps": []}
            sections.append(cur)
        cur["steps"].append(step)

    for raw in text.replace("\r", "").split("\n"):
        line = strip_comment(raw)
        if not line:
            continue
        m = SECTION.match(line)
        if m:
            cur = {"name": m.group(1), "steps": []}
            sections.append(cur)
            continue
        for cmd in expand(line, funcs):
            w = cmd.split()
            if not w:
                continue
            a, b = w[0], (w[1] if len(w) > 1 else "")
            if a == "set" and b == "speaker" and len(w) > 2:
                speaker = w[2]
            elif a == "play" and b == "onebyone" and len(w) > 3:
                add({"t": "line", "sp": speaker, "k": w[3]})
            elif a == "play" and b.startswith("textfade") and len(w) > 3:
                add({"t": "cg", "sp": "-1", "k": w[3]})
            elif a == "set" and b == "history" and len(w) > 3:
                if cur:
                    for st in reversed(cur["steps"]):
                        if st.get("k") == w[2]:
                            if st["t"] == "cg":
                                st["sp"] = w[3]
                            break
            elif a == "set" and b == "title" and len(w) > 2:
                add({"t": "title", "k": w[2]})
            elif a == "if" and b == "choice" and "goto" in w:
                pending.append({"k": w[2], "to": w[-1]})
            elif a == "wait" and b == "choice":
                add({"t": "choice", "opts": pending})
                pending = []
            elif a == "goto" and b == "section" and len(w) > 2:
                add({"t": "goto", "to": w[2]})
            elif a == "load" and b == "rawimage" and len(w) > 4 and w[3] == "as":
                name = w[4]
                images[name] = w[2]
                st = {"t": "img", "op": "load", "n": name, "p": w[2], "full": "fullscreen" in w[5:]}
                st.update(image_attrs(w[5:]))
                add(st)
            elif a == "load" and b == "live2d" and len(w) > 5 and w[4] == "as":
                images[w[5]] = "live2d"
                add({"t": "img", "op": "load", "n": w[5], "l2d": [w[2], w[3]]})
            elif a == "set" and b in ("order", "scale", "position", "size") and len(w) > 3 and w[2] in images:
                at = image_attrs([b] + w[3:])
                if at:
                    add(dict({"t": "img", "op": "attr", "n": w[2]}, **at))
            elif a == "play" and b in ("moveto", "scale") and len(w) > 3 and w[2] in images:
                at = image_attrs(["position" if b == "moveto" else "scale"] + w[3:])
                if at:
                    try:  # the last number is the time the move or zoom takes
                        at["d"] = float(w[5 if b == "moveto" else 4])
                    except (IndexError, ValueError):
                        pass
                    add(dict({"t": "img", "op": "attr", "n": w[2]}, **at))
            elif a == "set" and b in ("show", "hide"):
                for name in w[2:]:
                    if name in images:
                        add({"t": "img", "op": b, "n": name})
            elif a in ("set", "play") and b == "fade" and len(w) > 3 and w[2] in images:
                try:
                    add({"t": "img", "op": "show" if float(w[3]) > 0 else "hide", "n": w[2]})
                except ValueError:
                    pass
            elif a == "delete" and b in images:
                add({"t": "img", "op": "hide", "n": b})
            elif a == "play" and b == "movie" and len(w) > 2:
                add({"t": "note", "x": "video " + w[2]})
            elif a == "play" and b in ("music", "sound") and len(w) > 2:
                add({"t": "bgm" if b == "music" else "sfx", "id": "" if w[2] == "stop" else w[2]})
            elif (a == "set" and b in ("music", "sound") and w[2:3] == ["stop"]) or (a == "setmusic" and b == "stop"):
                add({"t": "sfx" if b == "sound" else "bgm", "id": ""})
            elif a == "play" and b in ("live2dvoice", "voice"):
                pass
            else:
                for k in texts.key_tokens(cmd):
                    add({"t": "text", "k": k, "cmd": " ".join(w[:2])})
    if pending:
        add({"t": "choice", "opts": pending})
    return sections


# ------------------------------------------------------------------ stage talk, private chats, moments
STORYMSG_ASSET = "language/ignore/storymsg.asset"
STAGE_KEY = re.compile(r"(?:New)?Level(\d+)_(\d+)_")
IMAGE_VALUE = re.compile(r"^[A-Za-z0-9_/.\-]+\.(?:png|jpg)$", re.I)
NO_ICON = "common_bg_fangkuai"          # the grey square some rows give instead of a face


def story_msg_rows(env, log=print):
    """The stage message table of setting.u (language/ignore/storymsg.asset, class FileStroyMsgInfo: a list of Key,
    Index, Content, Picture, Shake). During a stage the game shows the lines of one Key in Index order, each with the
    avatar of Picture. -> [(key, index, text key, picture)]; [] when the bundle has no such table."""
    path_of = {obj.path_id: path for path, obj in env.container.items()}
    for o in env.objects:
        if o.type.name != "MonoBehaviour" or not path_of.get(o.path_id, "").lower().endswith("/" + STORYMSG_ASSET):
            continue
        d = o.get_raw_data()

        def rstr(pos):
            n = struct.unpack_from("<i", d, pos)[0]
            if n < 0 or pos + 4 + n > len(d):
                raise ValueError("bad string at byte %d" % pos)
            return d[pos + 4:pos + 4 + n].decode("utf-8", "replace"), pos + 4 + (n + 3) // 4 * 4

        try:
            _, pos = rstr(28)                       # m_GameObject, m_Enabled, m_Script, m_Name
            count = struct.unpack_from("<i", d, pos)[0]
            pos += 4
            rows = []
            for _ in range(count):
                key, pos = rstr(pos)
                idx = struct.unpack_from("<i", d, pos)[0]
                content, pos = rstr(pos + 4)
                pic, pos = rstr(pos)
                _, pos = rstr(pos)                  # Shake
                rows.append((key, idx, "_StoryMsg." + content, pic))
            if pos != len(d):
                raise ValueError("%d bytes left over" % (len(d) - pos))
            return rows
        except (struct.error, ValueError) as ex:
            log("storymsg.asset: unexpected layout (%s); the stage talk of that table is left out" % ex)
            return []
    return []


def phone_contacts(tables):
    """PhoneMsg/NpcIdList.txt: npc id -> (name key, head icon or None)."""
    ix, rows = rows_of(tables.get("phonemsg/npcidlist.txt", ""))
    out = {}
    for r in rows:
        try:
            nid = int(r[ix["ID"]])
        except (ValueError, KeyError):
            continue
        head = r[ix["Head"]].strip()
        out[nid] = (r[ix["Name"]].strip(), head if head and NO_ICON not in head.lower() else None)
    return out


def contact_sp(contacts, nid):
    """The speaker value of a phone contact: its name key, else the id (speaker_name looks the id up)."""
    return contacts[nid][0] if nid in contacts and contacts[nid][0] else str(nid)


def zh_icon_map(head_zh):
    """{Chinese name: [icons of that person]} from HeadIconName.txt."""
    out = {}
    for i, n in head_zh.items():
        if n:
            out.setdefault(n, []).append(i)
    return out


def contact_head_map(contacts):
    """{head icon (lower case): (position, name)} of the first phone contact with that face and a name."""
    out = {}
    for pos, (name, head) in enumerate(contacts.values()):
        if head and name:
            out.setdefault(head.lower(), (pos, name))
    return out


def icon_speaker(icon, contacts, names):
    """The speaker of a stage message, from its avatar -> (speaker value, Chinese name when no text key names it).
    names: {"head_zh": icon -> Chinese name (HeadIconName.txt), "zh_ui": Chinese name -> ui.* text key,
    "boss": icon -> name text key (boss tables), "npc": "npcN" -> contact name key, "unknown": name key or None}.
    The game names a stage message speaker only by the avatar; the name comes from the first of: girl icon, the
    protagonist, a phone contact with that face, a ui.* text whose Chinese is the HeadIconName name, the boss name of
    that icon, "Unknown" (the name the phone gives a speaker with no face) [INFER: the game shows no name]."""
    low = icon.strip().lower()
    m = re.search(r"icon_n_girl(\d+)(?:_\d+)?\.png$", low)
    if m:
        return m.group(1), None
    head_zh = names["head_zh"]
    zh = head_zh.get(low)
    if zh == "主角":                                    # HeadIconName.txt: "the protagonist", the player's manager
        return "playername", None
    zh_icons = names.get("zh_icons")
    if zh_icons is None:                                # a names dict from outside speaker_names: build the map now
        zh_icons = zh_icon_map(head_zh)
    same = zh_icons.get(zh) or [low]                    # another icon of the same person
    heads = names.get("contact_heads")
    if heads is None:
        heads = contact_head_map(contacts)
    found = min((heads[i] for i in same if i in heads), default=None)    # the first contact in table order
    if found:
        return found[1], None
    m = re.search(r"icon_n_(npc\d+)\.png$", low)
    if m and m.group(1) in names["npc"]:
        return names["npc"][m.group(1)], None
    if zh and zh in names["zh_ui"]:
        return names["zh_ui"][zh], None
    if low in names["boss"]:
        return names["boss"][low], None
    base = re.sub(r"[（(].*$", "", zh or "")              # "Bearer (Jumping Spider)" -> "Bearer"
    if base and base in names["zh_ui"]:
        return names["zh_ui"][base], None
    return names["unknown"] or "-1", zh


def talk_family(key):
    """Stage messages that belong to no main stage are grouped by the word after "Level": Concert, Boss, Ghost ..."""
    k = re.sub(r"^(?:New)?Level_?", "", key)
    m = re.match(r"[A-Za-z]+", k)
    f = m.group(0).lower() if m else key
    return "concert" if f.startswith("concert") else f


def speaker_names(tables, chinese, has_text):
    """The tables icon_speaker reads (see there)."""
    names = {"head_zh": {}, "zh_ui": {}, "boss": {}, "npc": {}, "unknown": None, "zh_icons": {}, "contact_heads": None}
    hix, hrows = rows_of(tables.get("language/ignore/headiconname.txt", ""))
    if "icon" in hix and "name" in hix:
        for r in hrows:
            names["head_zh"][r[hix["icon"]].strip().lower()] = r[hix["name"]].strip()
    names["zh_icons"] = zh_icon_map(names["head_zh"])
    for k in sorted((k for k in chinese if k.startswith("ui.")), key=lambda k: (k.count("."), len(k), k)):
        names["zh_ui"].setdefault(chinese[k].strip(), k)
    for path, text in sorted(tables.items()):            # boss tables: BossIcon_small + Name (a text key)
        if "BossIcon_small" not in text[:4000]:
            continue
        ix, rows = rows_of(text)
        if "BossIcon_small" not in ix or "Name" not in ix:
            continue
        for r in rows:
            icon, n = r[ix["BossIcon_small"]].strip().lower(), r[ix["Name"]].strip()
            key = next((k for k in (n, "tower." + n) if n and has_text(k)), None)
            if icon and key:
                names["boss"].setdefault(icon, key)
    ix, rows = rows_of(tables.get("phonemsg/npcidlist.txt", ""))
    if {"DESC", "Name", "Head"} <= set(ix):
        for r in rows:
            desc, name, head = r[ix["DESC"]].strip(), r[ix["Name"]].strip(), r[ix["Head"]].strip()
            if desc and name:
                names["npc"].setdefault(desc, name)
            if NO_ICON in head.lower() and name and not names["unknown"]:
                names["unknown"] = name               # the phone's name for a contact with no face: "Unknown"
    return names


PLACEHOLDER = "MESSAGE NOT FOUND [%s]"        # the phone build's text for a stage line with no text 
NO_TEXT = PLACEHOLDER.split("%")[0]
PHONE_NO_FACE = "UI/Common/common_bg_fangkuai.png"
UNUSED_TALK = "unused"                       # group of the stage talk rows that no stage calls


def stage_talk(tables, env, has_text, contacts, chinese=None, log=print, calls=None, text_of=None, written=None):
    """Stage messages (StoryMsg and GirlMsg) -> ({(chapter, stage) or family: [section]}, statistics, phone texts).
    A section is one trigger key: {"name", "steps": [{"t": "msg", "sp", "k", "icon"}]}.
    Level<chapter>_<stage>_<n> names the main stage chapter-stage, n = the trigger number in that stage [INFER from
    the key names and the text]. The stage state machines (PlayMaker, map/level*.u) show them with the actions
    Game_ShowStoryMessage (StoryMsg) and Game_ShowMessage (GirlMsg).

    calls (--stage-calls): the stage talk list of the phone build's data:
    {"storyCalls": {key: [map]}, "girlCalls": {key: [map]}, "storyMissing": [key], "girlMissing": [key]}. With it the
    talk is shown as the phone build shows it:
    - a StoryMsg key that a stage calls with no row: the line _StoryMsg.<key>.1.Content, avatar of the GirlMsg row
      of the same key; a GirlMsg key that a stage calls with no row: the line _GirlMsg.<key>.Msg, with the first
      StoryMsg line of the same key (its avatar) when that key has StoryMsg rows, else with no face;
    - a line with no text in any table: "MESSAGE NOT FOUND [<key>]", the phone build's text;
    - a row that no stage calls: group UNUSED_TALK, not under its stage [INFER: the call scan does not decode the
      parameter order; no Lua file of the client reads these tables].
    written (--stage-texts): {"faces": {speaker: avatar}, "story": {key: {"why", "lines": [[speaker, text]]}}, "girl":
    the same with one line}: the text written for keys the game has no text for. Its lines take the place of the rows
    of the key (one line per row, avatar of its speaker).
    phone texts: {text key: (text, "placeholder", "copied" or "custom", reason of a custom text)}, the texts the phone
    build gives keys with no text."""
    names = speaker_names(tables, chinese or {}, has_text)
    names["contact_heads"] = contact_head_map(contacts)
    calls = calls or {}
    story_calls, girl_calls = calls.get("storyCalls"), calls.get("girlCalls")
    phone_texts = {}
    written = written or {}
    faces, custom = written.get("faces", {}), {}
    for part, form in (("story", "_StoryMsg.%s.%d.Content"), ("girl", "_GirlMsg.%s.Msg")):
        for key, e in written.get(part, {}).items():
            custom[part, key] = [(n, form % ((key, n) if part == "story" else key), faces.get(sp) or PHONE_NO_FACE)
                                 for n, (sp, _) in enumerate(e["lines"], 1)]
            for (_, tkey, _), (_, text) in zip(custom[part, key], e["lines"]):
                phone_texts[tkey] = (text, "custom", e.get("why", ""))

    def step(tkey, pic):
        sp, zh = icon_speaker(pic, contacts, names)
        st = {"t": "msg", "sp": sp, "k": tkey}
        if pic and NO_ICON not in pic.lower():
            st["icon"] = pic
        if zh:
            st["spZh"] = zh
        return st

    def placeholder(tkey, key):
        if calls and not has_text(tkey) and tkey not in phone_texts:
            phone_texts[tkey] = (PLACEHOLDER % key, "placeholder")

    msgs = collections.OrderedDict()
    rows = story_msg_rows(env, log)
    for key, idx, tkey, pic in rows:
        msgs.setdefault(key, []).append((idx, tkey, pic))
    gix, grows = rows_of(tables.get("language/ignore/girlmsg.txt", ""))
    girl_rows = []
    if {"key", "IconPath", "Msg"} <= set(gix):
        girl_rows = [(r[gix["key"]].strip(), "_GirlMsg." + r[gix["Msg"]].strip(), r[gix["IconPath"]].strip())
                     for r in grows if r[gix["key"]].strip()]
    girl_rows = [(key, tkey, custom["girl", key][0][2] if ("girl", key) in custom else pic) for key, tkey, pic in girl_rows]
    girl_icon = {key: pic for key, _, pic in girl_rows}
    added_story, added_girl = set(), set()
    for part, key in custom:
        if part == "story":
            if key not in msgs:
                added_story.add(key)
            msgs[key] = custom[part, key]
    for key in calls.get("storyMissing", []):
        if key not in msgs:                         # the phone build adds the row (Index 1)
            tkey = "_StoryMsg.%s.1.Content" % key
            msgs[key] = [(1, tkey, girl_icon.get(key) or PHONE_NO_FACE)]
            added_story.add(key)
            placeholder(tkey, key)
    sections = []
    for key, v in msgs.items():
        name = key + (" (custom text)" if ("story", key) in custom else
                      " (added by the phone build)" if key in added_story else "")
        sections.append((key, name, [step(t, p) for _, t, p in sorted(v, key=lambda x: x[0])],
                         story_calls is not None and key not in story_calls))
    girl = dead = 0
    no_text = set(calls.get("girlNoText", []))      # the rows the phone build gives a placeholder
    for key, tkey, pic in girl_rows:
        # one text per row: its Msg column (the stage 1-0 rows NewLevel1_0_<n> hold the texts Level1_0_<n>.Msg_new)
        if ("girl", key) in custom:
            sections.append((key, key + " (tip, custom text)", [step(tkey, pic)], False))
            continue
        if has_text(tkey):
            girl += 1
        else:
            dead += 1                               # no text in any table or version
            if key in no_text:
                placeholder(tkey, key)
        sections.append((key, key + (" (tip)" if has_text(tkey) else " (tip, no text in any version)"),
                         [step(tkey, pic)], girl_calls is not None and key not in girl_calls))
    for key in calls.get("girlMissing", []):
        if key in girl_icon:
            continue
        tkey = "_GirlMsg.%s.Msg" % key              # the phone build adds the row
        if ("girl", key) in custom:
            added_girl.add(key)
            sections.append((key, key + " (tip, custom text)", [step(tkey, custom["girl", key][0][2])], False))
            continue
        stock = [] if key in added_story else msgs.get(key, [])
        if stock:                                   # same text as the first StoryMsg line, same avatar
            _, first, pic = min(stock, key=lambda r: r[0])
            text = text_of(first) if text_of else None
            if not has_text(tkey):
                phone_texts[tkey] = (text, "copied") if text else (PLACEHOLDER % key, "placeholder")
        else:
            pic = PHONE_NO_FACE
            placeholder(tkey, key)
        added_girl.add(key)
        sections.append((key, key + " (tip, added by the phone build)", [step(tkey, pic)], False))
    groups = collections.OrderedDict()
    for n, (key, name, steps, unused) in enumerate(sections):
        m = STAGE_KEY.match(key)
        g = UNUSED_TALK if unused else (int(m.group(1)), int(m.group(2))) if m else talk_family(key)
        tail = re.findall(r"\d+", key)
        groups.setdefault(g, []).append((int(tail[-1]) if tail else 0, n, {"name": name, "steps": steps}))
    groups = collections.OrderedDict((g, [s for _, _, s in sorted(v, key=lambda x: x[:2])]) for g, v in groups.items())
    stats = {"storyRows": len(rows), "girlRows": girl, "girlNoText": dead, "addedStory": len(added_story),
             "addedGirl": len(added_girl), "unused": len(groups.get(UNUSED_TALK, [])),
             "custom": sum(v[1] == "custom" for v in phone_texts.values()),
             "placeholders": sum(v[1] == "placeholder" for v in phone_texts.values())}
    return groups, stats, phone_texts


def letter_rows_old(text):
    """PhoneMsg/LetterInfo.txt (older layout: Info1..Info10, ';' between the lines of a column, ',' between the lines
    of the branches) -> {id: (npc id, [row])}. Port of PhoneMsgLogic:LoadLetterInfoConfig (phonemsglogic.lua).
    A row: {"type": 0 npc / 1 player / 2 player choice, "info": [line ids], "num": [branch numbers], "flag": 0/1/2}."""
    ix, rows = rows_of(text)
    out = collections.OrderedDict()
    for r in rows:
        try:
            lid, npc = int(r[ix["ID"]]), int(r[ix["NpcId"]])
        except (ValueError, KeyError):
            continue
        tmp = []
        for k in range(1, 11):
            col = ix.get("Info%d" % k)
            if col is None:
                continue
            for v in r[col].split(";"):
                if v != "":
                    tmp.append(v.split(","))
        single, branch, dobranch, sub = [], [[], [], []], False, {}
        types = r[ix["InfoType"]].split(";") if r[ix["InfoType"]].strip() else []

        def flush():
            for b in branch:
                single.extend(b)

        for j, v in enumerate(types):
            try:
                itype = int(v)
            except ValueError:
                continue
            cur = tmp[j] if j < len(tmp) else None
            row = {"type": itype, "flag": 0, "num": [], "info": []}
            if dobranch and (itype == 2 or (cur is not None and len(cur) == 1)):
                dobranch = False
                flush()
            add = True
            if itype == 2 and cur:
                branch, dobranch, sub = [[], [], []], True, {}
                keep = []
                for k, x in enumerate(cur, 1):
                    if x != "0":
                        sub[k] = len(keep) + 1
                        row["num"].append(len(keep) + 1)
                        keep.append(x)
                cur = keep
            elif cur and len(cur) > 1:
                for k, x in enumerate(cur, 1):
                    ins = branch[k - 1] if k <= 3 else None
                    if x == "0" or x == "NULL":
                        if ins:
                            ins[-1]["flag"] = 2
                        continue
                    b = {"type": itype, "flag": 2 if j == len(types) - 1 else 1, "info": [x], "num": [sub.get(k, k)]}
                    if ins:
                        ins[-1]["flag"] = 0
                    if ins is not None:
                        ins.append(b)
                add = False
            elif j == len(types) - 1:
                row["flag"] = 2
            if add:
                row["info"] = cur or []
                single.append(row)
        if dobranch:
            flush()
        out[lid] = (npc, single)
    return out


def letter_rows_new(text):
    """PhoneMsg/LetterInfoNew.txt: one row per line -> {id: (npc id, [row])} (rows as letter_rows_old)."""
    ix, rows = rows_of(text)
    out = collections.OrderedDict()
    for r in rows:
        try:
            lid = int(r[ix["ID"]])
        except (ValueError, KeyError):
            continue
        try:
            npc = int(r[ix["NpcId"]])
        except ValueError:
            npc = out[lid][0] if lid in out else 0

        def num(v):
            try:
                return int(v)
            except ValueError:
                return 0

        row = {"type": num(r[ix["InfoType"]]), "flag": num(r[ix["InfoFlag"]]),
               "info": [v.strip() for v in r[ix["Info"]].split(",") if v.strip()],
               "num": [num(v) for v in r[ix["InfoNum"]].split(",") if v.strip()]}
        out.setdefault(lid, (npc, []))[1].append(row)
    return out


def chat_steps(rows, npc_sp, npc_icon, image_of):
    """Letter rows -> steps. msg {sp, k or img, me (player line), br (branch number), end (1 back to the main
    conversation, 2 the conversation ends)}, choice {opts: [{k, to: branch number}]}."""
    steps = []
    for row in rows:
        info = [v for v in row["info"] if v and v != "0"]
        if row["type"] == 2:
            nums = row["num"] or list(range(1, len(info) + 1))
            steps.append({"t": "choice", "opts": [{"k": "topicinfo." + v, "to": n} for v, n in zip(info, nums)]})
            continue
        br = row["num"][0] if row["num"] else None
        for v in info:
            if v == "NULL":                         # the branch ends here
                for st in reversed(steps):
                    if st.get("br") == br:
                        st["end"] = 2
                        break
                continue
            st = {"t": "msg", "sp": "playername" if row["type"] else npc_sp}
            if row["type"]:
                st["me"] = 1
            elif npc_icon:
                st["icon"] = npc_icon
            img = image_of("topicinfo." + v) if "image" in v else None
            if img:
                st["img"] = img                     # a sticker: the table holds a picture path, not text
            else:
                st["k"] = "topicinfo." + v
            if br:
                st["br"] = br
            steps.append(st)
        if row["flag"] and steps and steps[-1]["t"] == "msg":
            steps[-1]["end"] = row["flag"]
    return steps


def moment_steps(r, ix, contacts, image_of):
    """One BBSInfo.txt row (a moment: a post and up to 30 replies) -> steps. post {sp, k, pic}; title {k} when the
    title differs from the post; msg {sp, k, to: speaker replied to}; choice {opts} for the player's reply (the player
    picks one of up to three texts; the replies after it are the same for every pick)."""
    try:
        npc = int(r[ix["NpcId"]])
    except ValueError:
        npc = 0

    def who(n):
        return "playername" if n == 0 else contact_sp(contacts, n)

    def icon(n):
        return contacts.get(n, (None, None))[1] if n else None

    def line(st, v):
        img = image_of("topicinfo." + v) if "image" in v else None
        st.update({"img": img} if img else {"k": "topicinfo." + v})
        return st

    steps = []
    title, post = r[ix["Title"]].strip(), r[ix["TopicInfo"]].strip()
    if title and title != post:
        steps.append({"t": "title", "k": "topicinfo." + title})
    st = line({"t": "post", "sp": who(npc)}, post or title)
    if icon(npc):
        st["icon"] = icon(npc)
    pic = r[ix["InfoImage"]].strip()
    if pic:
        st["pic"] = pic
    steps.append(st)
    for i in range(1, 31):
        if "ReplyId%d" % i not in ix:
            break
        a, b = r[ix["ReplyId%d" % i]].strip(), r[ix["ReplyInfo%d" % i]].strip()
        if not a and not b:
            continue
        ids = [int(x) for x in re.findall(r"-?\d+", a)] or [0]
        vals = [v.strip() for v in b.split(",")]
        if ids[0] == 0 and len(vals) > 1:
            st = {"t": "choice", "opts": [{"k": "topicinfo." + v, "to": n} for n, v in enumerate(vals, 1) if v and v != "0"]}
        else:
            st = line({"t": "msg", "sp": who(ids[0])}, vals[0])
            if ids[0] == 0:
                st["me"] = 1
            elif icon(ids[0]):
                st["icon"] = icon(ids[0])
        if len(ids) > 1:
            st["to"] = who(ids[1])
        steps.append(st)
    return npc, steps


def trigger_labels(text, after_what):
    """LetterEvent.txt / BBSEvent.txt -> {id: short text that says when the game sends it}."""
    ix, rows = rows_of(text)
    out = {}
    for r in rows:
        try:
            tid = int(r[ix["ID"]])
        except (ValueError, KeyError):
            continue
        t = r[ix.get("LimitType1", 1)].strip().split(",")[0]
        nums = re.findall(r"\d+", r[ix.get("LimitInfo1", 2)].split(",")[0])
        if t == "8" and len(nums) >= 2:
            out[tid] = "after stage %s-%s" % (nums[0], nums[1])
        elif t == "3" and nums:
            out[tid] = "affection level %s" % nums[0]
        elif t == "2" and nums:
            out[tid] = "after %s #%s" % (after_what, nums[0])
        elif t == "6":
            out[tid] = "with a card"
        elif t == "1" and r[ix.get("LimitInfo1", 2)].strip():
            out[tid] = "after scene " + r[ix.get("LimitInfo1", 2)].strip()
    return out


def phone_scenes(tables, contacts, image_of):
    """Private chats and moments -> (scenes, nav groups)."""
    scenes, chats, moments = {}, collections.OrderedDict(), collections.OrderedDict()
    when_letter = trigger_labels(tables.get("phonemsg/letterevent.txt", ""), "chat")
    when_bbs = trigger_labels(tables.get("phonemsg/bbsevent.txt", ""), "moment")
    letters = letter_rows_old(tables.get("phonemsg/letterinfo.txt", ""))
    for lid, v in letter_rows_new(tables.get("phonemsg/letterinfonew.txt", "")).items():
        if lid in letters:                          # the game appends the rows of the new table to the old ones
            letters[lid] = (letters[lid][0], letters[lid][1] + v[1])
        else:
            letters[lid] = v
    for lid, (npc, rows) in letters.items():
        steps = chat_steps(rows, contact_sp(contacts, npc), contacts.get(npc, (None, None))[1], image_of)
        if not any("k" in s or s.get("opts") for s in steps):
            continue
        sid = "phone/chat/%d" % lid
        sec = [{"name": "0", "steps": steps}]
        scenes[sid] = {"kind": "chat", "sections": sec, "keys": scene_keys(sec)}
        chats.setdefault(npc, []).append({"id": sid, "when": when_letter.get(lid, "")})
    ix, rows = rows_of(tables.get("phonemsg/bbsinfo.txt", ""))
    if {"ID", "NpcId", "Title", "TopicInfo", "InfoImage"} <= set(ix):
        for r in rows:
            try:
                mid = int(r[ix["ID"]])
            except ValueError:
                continue
            npc, steps = moment_steps(r, ix, contacts, image_of)
            sid = "phone/moment/%d" % mid
            sec = [{"name": "0", "steps": steps}]
            scenes[sid] = {"kind": "moment", "sections": sec, "keys": scene_keys(sec)}
            moments.setdefault(npc, []).append({"id": sid, "when": when_bbs.get(mid, "")})
    order = lambda m: sorted(m, key=lambda n: (n == 0, n > 100, n))
    nav = [{"kind": "chat", "npc": n, "sp": contact_sp(contacts, n), "scenes": chats[n]} for n in order(chats)]
    nav += [{"kind": "moment", "npc": n, "sp": "playername" if n == 0 else contact_sp(contacts, n), "scenes": moments[n]}
            for n in order(moments)]
    return scenes, nav


def scene_keys(sections):
    keys = []
    for s in sections:
        for st in s["steps"]:
            if "k" in st:
                keys.append(st["k"])
            for o in st.get("opts", []):
                keys.append(o["k"])
    return list(dict.fromkeys(keys))


# ------------------------------------------------------------------ build the data set
def sources_for(setname=None):
    """The files the story data is made of (name -> path or archive member)."""
    src = collections.OrderedDict([("com", source_of("com.u")), ("setting", source_of("setting.u")),
                                   ("lang", CFG["lang"] or source_of("lang.u"))])
    for n, f in enumerate(CFG["official"]):
        src["official%d" % n] = table_source(f)
    if CFG["source"]:
        src["source"] = source_table(CFG["source"])
    if CFG["calls"]:
        src["calls"] = CFG["calls"]
    if CFG["written"]:
        src["written"] = CFG["written"]
    return src


def active_set():
    return CFG["label"]


def build(setname, log=print):
    src = sources_for(setname)
    log("reading language tables ...")
    cur = lang_table(src["lang"])
    official = [lang_table(v) for k, v in src.items() if k.startswith("official")]
    chinese = lang_table(src["source"]) if "source" in src else {}
    texts = Texts(cur, official)
    log("reading cartoon scripts (com.u) ...")
    scripts = text_assets(read_source(src["com"]), "assets/_game/settinggen/cartoon/")
    scripts = {k[:-4]: v for k, v in scripts.items() if k.endswith(".txt")}
    funcs = parse_functions(scripts.get("functions", ""))
    log("reading tables (setting.u) ...")
    setting_env = load_env(read_source(src["setting"]))
    tables = text_assets(setting_env, "assets/_game/settinggen/")

    scenes = {}
    # ---- stage talk (avatar + line during a stage), private chats and moments of the phone
    def has_text(k):
        return k in cur or k in chinese or any(k in t for t in official)

    def image_of(k):
        """A sticker line holds a picture path instead of text."""
        for t in [cur, chinese] + official:
            v = (t.get(k) or "").strip()
            if IMAGE_VALUE.match(v):
                return v
        return None

    contacts = phone_contacts(tables)
    calls = None
    if "calls" in src:
        with open(src["calls"], encoding="utf-8") as f:
            calls = json.load(f)
    written = None
    if "written" in src:
        with open(src["written"], encoding="utf-8") as f:
            written = json.load(f)
    talk, talk_stats, phone_texts = stage_talk(tables, setting_env, has_text, contacts, chinese, log, calls,
                                               lambda k: cur.get(k) or next((t[k] for t in official if t.get(k)), None),
                                               written)
    del setting_env
    log("stage talk: %(storyRows)d StoryMsg rows, %(girlRows)d GirlMsg rows with text, %(girlNoText)d without" % talk_stats)
    if calls:
        log("stage talk as the phone build shows it: %(addedStory)d StoryMsg and %(addedGirl)d GirlMsg rows added, "
            "%(placeholders)d placeholder texts, %(custom)d custom lines, %(unused)d rows no stage calls" % talk_stats)
    phone, phone_nav = phone_scenes(tables, contacts, image_of)
    scenes.update(phone)

    def talk_scene(g):
        sid = "talk/%d-%d" % g if isinstance(g, tuple) else "talk/" + g
        scenes[sid] = {"kind": "talk", "sections": talk[g], "keys": scene_keys(talk[g])}
        return sid

    def scene(sid):
        sid = sid.strip().lower()
        if sid.endswith(".txt"):
            sid = sid[:-4]
        if sid not in scenes:
            if sid not in scripts:
                return None
            sec = parse_scene(scripts[sid], funcs, texts)
            scenes[sid] = {"sections": sec, "keys": scene_keys(sec)}
        return sid

    used = set()
    # ---- main story: the stage map (map/chapter.txt) plus the interludes of the story archive (guide/riki.txt)
    ix, rows = rows_of(tables.get("map/chapter.txt", ""))
    chapters = collections.OrderedDict()
    placed = set()
    for r in rows:
        try:
            ch, idx, diff = int(r[ix["Chapter"]]), int(r[ix["Index"]]), int(r[ix["Difficult"]])
        except (ValueError, KeyError):
            continue
        if diff != 1 or ch >= 100 or not (r[ix["StoryID"]].strip() or (ch, idx) in talk):
            continue
        ids = [s.strip() for s in re.split(r"[;,|]", r[ix["StoryID"]]) if s.strip()]
        stype = r[ix["StoryType"]].strip()
        when = {"1": ["Before the stage"], "2": ["After the stage"], "3": ["Before the stage", "After the stage"]}.get(stype, [])
        items = []
        for i, s in enumerate(ids):
            sid = scene(s)
            label = when[i] if i < len(when) else "Scene %d" % (i + 1)
            items.append({"id": sid or s.lower(), "label": label, "missing": sid is None})
            if sid:
                used.add(sid)
        if (ch, idx) in talk and (ch, idx) not in placed:
            placed.add((ch, idx))
            items.insert(sum(1 for it in items if it["label"] == "Before the stage"),
                         {"id": talk_scene((ch, idx)), "label": "During the stage", "missing": False})
        chapters.setdefault(ch, []).append({"n": idx, "nameKey": "map.Level%d_%d.name" % (ch, idx), "scenes": items})
    rix, rrows = rows_of(tables.get("guide/riki.txt", ""))
    events = collections.OrderedDict()
    interludes = collections.defaultdict(list)
    for r in rrows:
        if r[rix.get("Type", 0)].strip() != "6":
            continue
        sid = scene(r[rix["Extension1"]])
        if not sid:
            continue
        used.add(sid)
        hidden = "4" in re.findall(r"-?\d+", r[rix["IgnoreList"]]) or r[rix["IgnoreList"]].strip() == "-1"
        try:
            p, l = int(r[rix["P"]]), int(r[rix["L"]])
        except ValueError:
            p, l = -1, 0
        ext2, ext3 = r[rix["Extension2"]].strip(), r[rix["Extension3"]].strip()
        if sid.startswith("main"):
            m = re.match(r"(\d+),(\d+)", ext2)
            ch, st = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
            interludes[ch].append({"after": st, "id": sid, "titleKey": "ui." + ext3, "hidden": hidden})
        else:
            ev = events.setdefault(p, {"p": p, "nameKey": ext2, "hidden": hidden, "scenes": []})
            ev["hidden"] = ev["hidden"] and hidden
            ev["scenes"].append({"l": l, "id": sid, "titleKey": ext3})
    main = []
    for ch, stages in chapters.items():
        parts = [k for k in ("ui.chapter.normal.%d" % ch, "ui.chapter.normal.%d1" % ch, "ui.chapter.normal.%d2" % ch) if k in cur]
        for it in interludes.get(ch, []):
            pos = max([i for i, s in enumerate(stages) if s["n"] is not None and s["n"] <= it["after"]] + [-1]) + 1
            while pos < len(stages) and stages[pos]["n"] is None:
                pos += 1
            stages.insert(pos, {"n": None, "nameKey": it["titleKey"], "interlude": True,
                                "scenes": [{"id": it["id"], "label": "Interlude", "missing": False}]})
        main.append({"ch": ch, "titleKeys": parts, "stages": stages})
    for ch in sorted(set(interludes) - set(chapters)):
        main.append({"ch": ch, "titleKeys": [], "stages": [
            {"n": None, "nameKey": it["titleKey"], "interlude": True,
             "scenes": [{"id": it["id"], "label": "Interlude", "missing": False}]} for it in interludes[ch]]})
    ev_list = []
    for p in sorted(events):
        ev = events[p]
        ev["scenes"].sort(key=lambda s: s["l"])
        ev_list.append(ev)
    # ---- stage talk of stages that are not main stages: events, bosses, modes, and stages the stage map no longer has
    other_talk = []
    for g in talk:
        if g in placed:
            continue
        if g == UNUSED_TALK:
            label = "No stage calls these (the game does not show them)"
        else:
            label = ("Chapter %d stage %d (not in the stage map)" % g) if isinstance(g, tuple) else g[:1].upper() + g[1:]
        other_talk.append({"id": talk_scene(g), "label": label})
    other_talk.sort(key=lambda x: (x["label"].startswith("Chapter"), x["label"]))
    # ---- scripts of the story folders that neither table lists
    unlisted = collections.OrderedDict()
    for sid in sorted(scripts):
        top = sid.split("/")[0]
        if "/" not in sid or sid in used:
            continue
        if top.startswith("main") or top.startswith("activity") or top == "1stanniversaryblessing":
            if scene(sid):
                unlisted.setdefault(top, []).append({"id": sid, "label": sid.split("/")[-1]})
    unlisted = [{"folder": f, "scenes": s} for f, s in unlisted.items()]

    keys = set()
    for s in scenes.values():
        keys.update(s["keys"])
        for sec in s["sections"]:
            for st in sec["steps"]:
                for sp in (st.get("sp"), st.get("to")):
                    if sp and "." in sp:
                        keys.add(sp)
    for c in main:
        keys.update(c["titleKeys"])
        keys.update(s["nameKey"] for s in c["stages"])
    for e in ev_list:
        keys.add(e["nameKey"])
        keys.update(s["titleKey"] for s in e["scenes"])
    names = {}
    for k in cur:
        m = re.match(r"(?:ui\.npcid\.(\d+)\.name|_GirlInfo\.(\d+)\.(?:NickName|GirlName))$", k)
        if m:
            names[k] = cur[k]
    # Chinese line: the source table, else a Chinese value of the shown table or of a table given with --official
    def file_label(spec):
        return os.path.basename(source_name(spec).split("::")[0])

    official_specs = [v for k, v in src.items() if k.startswith("official")]
    tables = [(cur, file_label(src["lang"]))] + [(t, file_label(s)) for t, s in zip(official, official_specs)]
    source_label = file_label(src["source"]) if "source" in src else None
    def chinese_of(k):
        """-> (Chinese value, file it comes from when that is not --source) or (None, None)"""
        v = chinese.get(k)
        if not is_cjk_text(v):
            hit = next(((t[k], name) for t, name in tables if is_cjk_text(t.get(k))), None)
            if hit:
                return hit
        return (v or None), None

    zh, zh_from = {}, {}
    for k in keys:
        v, origin = chinese_of(k)
        if v:
            zh[k] = v
        if origin:
            zh_from[k] = origin
    names_zh = {k: v for k, v in ((k, chinese_of(k)[0]) for k in names) if v}

    def shown(k):
        """The text of the table; a placeholder of the phone build in it counts as no text when there is a custom one."""
        v = cur.get(k)
        return v if v and not (k in phone_texts and v.startswith(NO_TEXT)) else phone_texts[k][0] if k in phone_texts else None
    data = {
        "version": CACHE_VERSION, "set": setname,
        "stamps": [source_stamp(s) for s in src.values()],
        "sources": {k: source_name(v) for k, v in src.items()},
        "official": [os.path.basename(source_name(v).split("::")[0]) for k, v in src.items() if k.startswith("official")],
        "nav": {"main": main, "events": ev_list, "unlisted": unlisted, "talk": other_talk, "phone": phone_nav},
        "talkStats": talk_stats,
        "scenes": scenes,
        "texts": {k: [shown(k)] + [t.get(k) for t in official] for k in sorted(keys)},
        "phoneTexts": {k: v for k, v in phone_texts.items() if k in keys and (v[1] == "custom" or not cur.get(k))},
        "names": names,
        "namesZh": names_zh,
        "source": zh,
        "sourceFrom": zh_from,          # keys whose Chinese line comes from another table than --source
        "sourceName": source_label or ("Chinese values of the text tables" if zh else None),
    }
    return data


# ------------------------------------------------------------------ classic client (the 2017 client)
def classic_audio_step(st):
    """A talk row's music cue ("music Prefab/Music/<name>.prefab", "music -1") -> a bgm step with the audio
    key classic:<prefab path in lower case>; Prefab/Other/... (rain) loops like music in the game's talk."""
    if st.get("t") != "note" or not st.get("x", "").startswith("music "):
        return st
    v = st["x"][6:].strip().replace("\\", "/")
    if v == "-1":
        return {"t": "bgm", "id": ""}
    return {"t": "bgm", "id": "classic:" + re.sub(r"\.prefab$", "", v.lower()), "label": v}


def classic_stamps():
    return [source_stamp(p) for p in (CFG["classic"], CFG["classic_en"], CFG["classic_official"]) if p and os.path.exists(p)]


def classic_paths(folder):
    return {"text": os.path.join(folder, "text.json"), "en": os.path.join(folder, "translation-en.json"),
            "official": os.path.join(folder, "official-en.json"), "art": os.path.join(folder, "art")}


def classic_names(v, field=None):
    """Older text files name the keys and scene ids with another prefix: renames them to classic.* and classic/*
    (dict keys, and the values of the fields that hold a key, a scene id or a picture path)."""
    if isinstance(v, str):
        if field in NAME_FIELDS and OLD_PREFIX.match(v):
            return OLD_PREFIX.sub("classic", v)
        return v
    if isinstance(v, list):
        return [classic_names(x, field) for x in v]
    if isinstance(v, dict):
        out = {}
        for k, x in v.items():
            if k == "g1":                                  # the character of a picture step
                k = "classic"
            elif OLD_PREFIX.match(k):
                k = OLD_PREFIX.sub("classic", k)
            out[k] = classic_names(x, k)
        return out
    return v


def attach_classic(data):
    """Puts the classic text file into the data set: scenes classic/..., text keys classic.*, the English of the
    translation file and the official match file, the Chinese as the source line. Read at each start and whenever one
    of its files changes (never cached)."""
    for k in [k for k in data["scenes"] if k.startswith("classic/")]:
        del data["scenes"][k]
    for name in ("texts", "source"):
        for k in [k for k in data.get(name, {}) if k.startswith(CLASSIC)]:
            del data[name][k]
    data["classicStamps"] = classic_stamps()
    data["classicInfo"], data["nav"]["classic"] = {}, []
    if not CFG["classic"] or not os.path.exists(CFG["classic"]):
        return data

    def items(p):
        if not p or not os.path.exists(p):
            return {}
        with open(p, encoding="utf-8") as f:
            return json.load(f).get("items", {})
    with open(CFG["classic"], encoding="utf-8") as f:
        g = classic_names(json.load(f))
    en, official = items(CFG["classic_en"]), items(CFG["classic_official"])
    data.setdefault("source", {})
    for k, u in g["units"].items():
        zh = u["zh"]
        machine, off = en.get(zh), official.get(zh)
        data["texts"][k] = [off or machine or zh]
        data["source"][k] = zh
        data["classicInfo"][k] = {"m": machine, "o": off, "file": u["file"], "dev": bool(u.get("dev")),
                                  "same": bool(u.get("noTranslate")) or not is_cjk_text(zh)}
    for sid, s in g["scenes"].items():
        data["scenes"][sid] = dict(s, kind="cutscene")      # dialogue with choices and jumps: the script and play views
        for sec in s.get("sections", []):
            sec["steps"] = [classic_audio_step(st) for st in sec["steps"]]
    data["nav"]["classic"] = g["nav"]
    data["classicApk"] = g.get("apk", {}).get("name", "")
    return data


def load_data(setname, rebuild=False, log=print):
    return attach_classic(load_base_data(setname, rebuild, log))


def load_base_data(setname, rebuild=False, log=print):
    cache = os.path.join(WORK, "cache", "story-%s.json" % hashlib.sha1(setname.encode()).hexdigest()[:10])
    src = sources_for(setname)
    stamps = [source_stamp(s) for s in src.values()]
    if not rebuild and os.path.exists(cache):
        try:
            with open(cache, encoding="utf-8") as f:
                data = json.load(f)
            if data.get("version") == CACHE_VERSION and data.get("stamps") == stamps:
                return data
            log("the bundles changed; reading them again")
        except (ValueError, OSError):
            pass
    data = build(setname, log)
    os.makedirs(os.path.dirname(cache), exist_ok=True)
    with open(cache + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(cache + ".tmp", cache)
    return data


# ------------------------------------------------------------------ edits and tags
class Store:
    def __init__(self, data):
        self.data = data
        self.path = os.path.join(WORK, "edits.json")
        self.lock = threading.Lock()
        self.edits = {}
        self.rev = 0                      # bumped at every edit; the memo of nav_payload is valid for one rev
        self._info = {}                   # key -> info(key); a key leaves it when an edit touches that key
        self._nav = None                  # (rev, nav payload)
        self._cache_lock = threading.Lock()
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as f:
                self.edits = json.load(f).get("edits", {})
        # tags are no longer set by hand: drop the old hand tags, and the entries that held only a tag; drop an edit
        # that only repeats the phone build's text of the line (placeholders once saved as edits by hand)
        phone = data.get("phoneTexts", {})
        clean = {k: {f: v for f, v in e.items() if f != "tag"} for k, e in self.edits.items()
                 if "text" in e and not (k in phone and e["text"] == phone[k][0])}
        if clean != self.edits:
            self.edits = clean
            self._write()

    def _write(self):
        atomic_write(self.path, json.dumps({"note": "story editor edits: key -> text / tag", "edits": self.edits},
                                           ensure_ascii=False, indent=1).encode("utf-8"))

    def _touch(self, key=None):
        """An edit changed a key (None: all): forget its cached info and the memo of the navigation."""
        with self._cache_lock:
            if key is None:
                self._info.clear()
            else:
                self._info.pop(key, None)
            self.rev += 1
            self._nav = None

    def nav(self, build):
        """The navigation payload of this rev: built by build(self) once, until the next edit."""
        with self._cache_lock:
            hit, ver = self._nav, self.rev
        if hit and hit[0] == ver:
            return hit[1]
        out = build(self)
        with self._cache_lock:
            if self.rev == ver:
                self._nav = (ver, out)
        return out

    def base(self, key):
        return self.data["texts"].get(key) or [None]

    def info(self, key):
        with self._cache_lock:
            hit, ver = self._info.get(key), self.rev
        if hit is not None:
            return hit
        out = self._compute_info(key)
        with self._cache_lock:
            if self.rev == ver:
                self._info[key] = out
        return out

    def _compute_info(self, key):
        """The line as the page shows it. The tag follows from the text alone:
        missing (no text) > original (equals an official English text, also after an edit) > human (saved edit)
        > custom (text written for a line with no text in the game) > untranslated (Chinese) > untagged (no official
        table given) > machine (any other table text)."""
        if key.startswith(CLASSIC):
            return self.classic_info(key)
        vals = self.base(key)
        cur, refs = vals[0], vals[1:]
        e = self.edits.get(key, {})
        text = e["text"] if "text" in e else cur
        official = [v for v in refs if v and not is_cjk_text(v)]
        source = self.data.get("source", {}).get(key)
        phone = self.data.get("phoneTexts", {}).get(key)
        if text is None or text.startswith(NO_TEXT):
            tag = "missing"
        elif phone and phone[1] == "custom" and text in (cur, phone[0]):
            tag = "custom"
        elif phone and text == phone[0]:
            tag = "original"          # the phone build's text of the line, copied from another line
        elif text in official:
            tag = "original"
        elif "text" in e and e["text"] != cur:
            tag = "human"
        elif is_cjk_text(text):
            tag = "untranslated"
        elif not refs:
            tag = "untagged"          # no official table was given: the tool cannot tell original from machine
        else:
            tag = "machine"
        names = self.data.get("official", [])
        shown = []
        for n, v in enumerate(refs):
            if v and v != text and v != source and v not in [x["text"] for x in shown]:
                shown.append({"label": ("Source text, " if is_cjk_text(v) else "Official text, ") + (names[n] if n < len(names) else "table %d" % (n + 1)),
                              "text": v, "source": is_cjk_text(v)})
        return {"key": key, "text": text, "tag": tag, "edited": "text" in e, "base": cur, "refs": shown,
                "source": source, "sourceFrom": self.data.get("sourceFrom", {}).get(key) or self.data.get("sourceName"),
                "why": phone[2] if phone and phone[1] == "custom" else None, "updated": e.get("updated")}

    def classic_info(self, key):
        """A classic client line: original (the official match, or a line with nothing to translate such as "……") > human (saved
        edit) > untranslated (still Chinese) > machine (the translation file)."""
        g = self.data.get("classicInfo", {}).get(key, {})
        cur = self.base(key)[0]
        e = self.edits.get(key, {})
        text = e["text"] if "text" in e else cur
        source = self.data.get("source", {}).get(key)
        off = g.get("o")
        if text is None:
            tag = "missing"
        elif off and text == off:
            tag = "original"
        elif "text" in e and e["text"] != cur:
            tag = "human"
        elif is_cjk_text(text):
            tag = "untranslated"
        elif g.get("same") and text == source:
            tag = "original"
        else:
            tag = "machine"
        refs = []
        if off and off != text:
            refs.append({"label": "Official text, EN 1.0.9 (same Chinese line in the later game)", "text": off, "source": False})
        if g.get("m") and g["m"] not in (text, off):
            refs.append({"label": "Machine translation", "text": g["m"], "source": False})
        where = "Classic client, " + (g.get("file") or "?") + (" (not shown in the game)" if g.get("dev") else "")
        return {"key": key, "text": text, "tag": tag, "edited": "text" in e, "base": cur, "refs": refs,
                "source": source, "sourceFrom": where, "updated": e.get("updated")}

    def save(self, key, text=None):
        with self.lock:
            e = dict(self.edits.get(key, {}))
            e.pop("tag", None)
            if text is not None:
                if text == self.base(key)[0]:
                    e.pop("text", None)
                else:
                    e["text"] = text
            if "text" in e:
                e["updated"] = datetime.datetime.now().isoformat(timespec="seconds")
                self.edits[key] = e
            else:
                self.edits.pop(key, None)
            self._write()
            self._touch(key)
        return self.info(key)

    def revert(self, key):
        with self.lock:
            self.edits.pop(key, None)
            self._write()
            self._touch(key)
        return self.info(key)

    def counts(self, keys):
        c = collections.Counter(self.info(k)["tag"] for k in keys)
        return {t: c[t] for t in TAGS if c[t]}


def speaker_name(store, sp, chinese=False):
    """The speaker's name; chinese=True: the name of the Chinese table (the English name when it has none)."""
    if sp in (None, "", "-1"):
        return ""
    if sp == "playername":
        return "[玩家]" if chinese else "[Player]"
    if sp.isdigit():
        for names in ([store.data.get("namesZh", {})] if chinese else []) + [store.data["names"]]:
            for k in ("ui.npcid.%s.name" % sp, "_GirlInfo.%s.NickName" % sp, "_GirlInfo.%s.GirlName" % sp):
                if names.get(k):
                    return names[k]
        return "#" + sp
    if "." in sp:
        i = store.info(sp)
        return (chinese and i["source"]) or i["text"] or sp
    return sp


def nav_payload(store):
    return dict(store.nav(_nav_payload))      # a copy: the caller adds keys


def _nav_payload(store):
    d = store.data

    def title(key, fallback=""):
        return (store.info(key)["text"] if key else None) or fallback

    def sc(item, label=None):
        s = d["scenes"].get(item["id"])
        return {"id": item["id"], "label": label or item.get("label", ""), "missing": s is None,
                "lines": len(s["keys"]) if s else 0, "counts": store.counts(s["keys"]) if s else {}}

    main = []
    for c in d["nav"]["main"]:
        names = [title(k) for k in c["titleKeys"]]
        main.append({"title": " / ".join(n for n in names if n) or "Chapter %d" % c["ch"], "ch": c["ch"], "stages": [
            {"title": title(s["nameKey"], s["nameKey"] if s["n"] is None else "Stage %d-%d" % (c["ch"], s["n"])),
             "interlude": s.get("interlude", False),
             "scenes": [sc(x) for x in s["scenes"]]} for s in c["stages"]]})
    events = []
    for e in d["nav"]["events"]:
        events.append({"title": title(e["nameKey"], e["nameKey"] or "Event %s" % e["p"]), "p": e["p"],
                       "hidden": e["hidden"],
                       "scenes": [sc(x, title(x["titleKey"], x["id"].split("/")[-1])) for x in e["scenes"]]})
    unlisted = [{"title": u["folder"], "scenes": [sc(x) for x in u["scenes"]]} for u in d["nav"]["unlisted"]]
    if d["nav"].get("talk"):
        events.append({"title": "Stage talk of other stages", "p": None, "hidden": False, "talk": True,
                       "scenes": [sc(x) for x in d["nav"]["talk"]]})

    def first_text(sid):
        """The first line of a chat or moment, as the list shows it."""
        s = d["scenes"].get(sid) or {"sections": []}
        for sec in s["sections"]:
            for st in sec["steps"]:
                k = st.get("k") or (st["opts"][0]["k"] if st.get("opts") else None)
                t = k and store.info(k)["text"]
                if t:
                    t = re.sub(r"</?(?:color|size|b|i)[^>]*>", "", t).replace("\\n", " ").replace("playername", "[Player]")
                    return t if len(t) <= 64 else t[:62].rstrip() + "…"
        return sid.split("/")[-1]

    phone = []
    for g in d["nav"].get("phone", []):
        phone.append({"kind": g["kind"], "title": speaker_name(store, g["sp"]) or "#%s" % g["npc"], "npc": g["npc"],
                      "scenes": [dict(sc(x, first_text(x["id"])), when=x.get("when", "")) for x in g["scenes"]]})
    seen = collections.Counter((g["kind"], g["title"]) for g in phone)
    for g in phone:
        if seen[(g["kind"], g["title"])] > 1:           # two contacts with one name ("Unknown"): add the contact id
            g["title"] += " #%s" % g["npc"]
    allkeys, gkeys = set(), set()
    for sid, s in d["scenes"].items():
        (gkeys if sid.startswith("classic/") else allkeys).update(s["keys"])

    def classic_label(x):
        t = title(x.get("labelKey")) if x.get("labelKey") else ""
        return x["label"] + (" · " + t if t and t != x["label"] else "")
    classic = [{"part": g["part"], "title": title(g.get("titleKey"), g["title"]),
             "scenes": [sc(x, classic_label(x)) for x in g["scenes"]]} for g in d["nav"].get("classic", [])]
    rev = hashlib.sha1(json.dumps(d["stamps"]).encode()).hexdigest()[:12]
    return {"set": os.path.basename(CFG["data"] or CFG["archive"] or ""), "official": len(d.get("official", [])),
            "source": d.get("sourceName") or ("Classic client Chinese" if classic else None), "rev": rev, "sources": d["sources"],
            "main": main, "events": events, "unlisted": unlisted, "phone": phone, "totals": store.counts(allkeys),
            "classic": classic, "classicTotals": store.counts(gkeys), "classicApk": d.get("classicApk", ""),
            "edits": sum(1 for k in store.edits if not k.startswith(CLASSIC)),
            "classicEdits": sum(1 for k in store.edits if k.startswith(CLASSIC))}


def scene_payload(store, sid):
    s = store.data["scenes"].get(sid)
    if not s:
        return None
    sections = []
    for sec in s["sections"]:
        steps = []
        for st in sec["steps"]:
            st = dict(st)
            if "sp" in st:
                st["name"] = speaker_name(store, st["sp"])
                st["nameZh"] = speaker_name(store, st["sp"], chinese=True) or st.get("spZh", "")
            if "to" in st:
                st["toName"] = speaker_name(store, st["to"])
                st["toNameZh"] = speaker_name(store, st["to"], chinese=True)
            steps.append(st)
        sections.append({"name": sec["name"], "steps": steps})
    audio = {}
    if AUDIO.ready:
        for sec in sections:
            for st in sec["steps"]:
                if st["t"] in ("bgm", "sfx") and st.get("id") and not st["id"].startswith("classic:"):
                    audio[st["id"]] = AUDIO.name(st["id"]) or ""
    return {"id": sid, "kind": s.get("kind", "cutscene"), "sections": sections, "audio": audio,
            "texts": {k: store.info(k) for k in s["keys"]}}


def search(store, q, limit=200):
    q = q.lower()
    out = []
    rank = {"cutscene": 0, "talk": 1}                  # story scenes first, then stage talk, the phone, then the classic client
    for sid, s in sorted(store.data["scenes"].items(),
                         key=lambda x: 3 if x[0].startswith("classic/") else rank.get(x[1].get("kind", "cutscene"), 2)):
        for k in s["keys"]:
            i = store.info(k)
            if q in k.lower() or (i["text"] and q in i["text"].lower()) or (i["source"] and q in i["source"].lower()):
                out.append({"scene": sid, "key": k, "text": i["text"], "tag": i["tag"]})
                if len(out) >= limit:
                    return out
    return out


# ------------------------------------------------------------------ export
EXPORT_LOCK = threading.Lock()


def export(store, log=print):
    """Writes work/export/lang.u (the text table + the edited text) and story-edits.json."""
    with EXPORT_LOCK:
        return _export(store, log)


def _export(store, log):
    src = sources_for(store.data["set"])["lang"]
    with store.lock:                                  # one consistent set of edits for the whole export
        edits = {k: dict(e) for k, e in store.edits.items()}
    env = load_env(read_source(src))
    obj = lang_object(env)
    head, keys, values = lang_parse(obj.get_raw_data())
    pos = {k: i for i, k in enumerate(keys)}
    changed = added = 0
    for k, e in sorted(edits.items()):
        if "text" not in e or k.startswith(CLASSIC):      # classic client lines stay in edits.json
            continue
        if k in pos:
            if values[pos[k]] != e["text"]:
                values[pos[k]] = e["text"]
                changed += 1
        else:
            keys.append(k)
            values.append(e["text"])
            added += 1
    obj.set_raw_data(lang_pack(head, keys, values))
    out = env.file.save(packer="original")
    _, k2, v2 = lang_parse(lang_object(load_env(out)).get_raw_data())
    if k2 != keys or v2 != values:
        sys.exit("lang.u: the saved bundle does not read back")
    d = os.path.join(WORK, "export")
    atomic_write(os.path.join(d, "lang.u"), out)
    rows = [{"key": k, **store.info(k)} for k in sorted(edits) if not k.startswith(CLASSIC)]
    atomic_write(os.path.join(d, "story-edits.json"), json.dumps(
        {"exported": datetime.datetime.now().isoformat(timespec="seconds"), "data": os.path.basename(CFG["data"] or ""),
         "base": source_name(src), "edits": [{"key": r["key"], "text": r["text"], "tag": r["tag"], "was": r["base"]}
                                             for r in rows]}, ensure_ascii=False, indent=1).encode("utf-8"))
    res = {"dir": d, "lang": os.path.join(d, "lang.u"), "bytes": len(out), "entries": len(keys),
           "changed": changed, "added": added}
    log("export: %(changed)d changed, %(added)d added, %(entries)d entries -> %(lang)s" % res)
    return res


# ------------------------------------------------------------------ images (backgrounds, CG, pictures)
IMG_LOCK = threading.Lock()
INDEX_LOCK = threading.Lock()
PER_FILE_DIR = {"card/all": "cardbig", "live2dbg": "l2dbg"}          # one bundle per image: <dir>/<name>_png.u
GROUP_DIR = {"boss": ["boss"], "npc": ["npc"], "type": ["t_ui.u"], "otherbig": ["o_big"], "commonbig": ["c_big"],
             "item": ["item"], "card": ["card"], "phone": ["phone.u"], "riki": ["riki.u"],
             "ui": ["ui_tx/emoji.u"]}                                  # UI/Emoji: the stickers of the phone chats
GROUP_INDEX = {}


def group_index(top):
    """{texture path below textures/ (lower case): [bundle, container path]} for one texture folder."""
    files = []
    for entry in GROUP_DIR.get(top, []):
        q = data_path(entry)
        if os.path.isdir(q):
            files += [os.path.join(q, f) for f in sorted(os.listdir(q)) if f.endswith(".u")]
        elif os.path.exists(q):
            files.append(q)
    stamp = [len(files), max([int(os.path.getmtime(f)) for f in files] + [0])]
    with INDEX_LOCK:
        return _group_index(top, files, stamp)


def _group_index(top, files, stamp):
    hit = GROUP_INDEX.get(top)
    if hit and hit["stamp"] == stamp:
        return hit["index"]
    cache = os.path.join(WORK, "cache", "tex-%s.json" % top)
    if os.path.exists(cache):
        try:
            with open(cache, encoding="utf-8") as f:
                hit = json.load(f)
            if hit.get("stamp") == stamp:
                GROUP_INDEX[top] = hit
                return hit["index"]
        except (ValueError, OSError):
            pass
    index = {}
    for f in files:
        try:
            with open(f, "rb") as fh:                  # indexed once: the bundle need not stay cached
                env = load_env(fh.read())
        except Exception:
            continue
        for c, o in env.container.items():
            if "/textures/" in c and o.type.name == "SpriteAtlas":    # its sprites by name: <atlas folder>/<name>.png
                base = c.split("/textures/", 1)[1].lower().rsplit("/", 1)[0]
                for so in env.objects:
                    if so.type.name == "Sprite":
                        index.setdefault("%s/%s.png" % (base, so.read().m_Name.lower()), [f, c, so.path_id])
                continue
            if "/textures/" not in c or o.type.name not in ("Texture2D", "Sprite"):
                continue
            key = c.split("/textures/", 1)[1].lower()
            if key not in index or o.type.name == "Texture2D":
                index[key] = [f, c]
    hit = {"stamp": stamp, "index": index}
    GROUP_INDEX[top] = hit
    atomic_write(cache, json.dumps(hit).encode("utf-8"))
    return index


def find_texture(key):
    """key = lower-case game path with extension -> UnityPy texture or sprite object (None when not found)."""
    d, name = os.path.split(key)
    stem, ext = name.rsplit(".", 1)
    for folder in dict.fromkeys([d, PER_FILE_DIR.get(d, d)]):
        rel = "%s/%s_%s.u" % (folder, stem, ext)
        data = game_file(rel)
        if data:
            best = None
            for o in load_env(data).objects:
                if o.type.name == "Texture2D":
                    t = o.read()
                    if best is None or t.m_Width * t.m_Height > best.m_Width * best.m_Height:
                        best = t
            if best is not None:
                return best
    top = key.split("/")[0]
    if top in GROUP_DIR:
        hit = group_index(top).get(key)
        if hit:
            env = load_env_file(hit[0])
            if len(hit) > 2:                                          # a sprite of an atlas
                o = next((obj for obj in env.objects if obj.path_id == hit[2]), None)
            else:
                o = next((obj for c, obj in env.container.items() if c == hit[1]), None)
            if o is not None:
                return o.read()
    return None


def picture_bundle(path):
    """The shared bundle a picture comes from, "" when it has none: a bulk unpack goes bundle by bundle, so each
    bundle is decompressed once (the bundle cache keeps only the last few)."""
    key = path.lower()
    if not re.search(r"\.(png|jpg)$", key):
        key += ".png"
    top = key.split("/")[0]
    hit = group_index(top).get(key) if top in GROUP_DIR else None
    return hit[0] if hit else ""


def classic_file(rel):
    """A file of the classic client's picture folder, or None."""
    if not CFG["classic_art"] or not re.match(r"^[a-z0-9_/.\-]+$", rel) or ".." in rel:
        return None
    f = os.path.join(CFG["classic_art"], *rel.split("/"))
    return f if os.path.isfile(f) else None


def classic_image(rel):
    """classic/<path below the art folder> -> (file, content type); a background is a .jpg or a .png."""
    stem = re.sub(r"\.(png|jpg)$", "", rel.lower())
    for ext, ctype in ((".jpg", "image/jpeg"), (".png", "image/png")):
        f = classic_file(stem + ext)
        if f:
            return f, ctype
    return None


def classic_pose(npc, exp):
    """A Live2D character of the classic client in one expression: its info, meshes and the pose (ready made in the
    art folder). An expression the model does not have gives the default pose."""
    if not re.match(r"^[a-z0-9_]+$", npc) or not re.match(r"^[a-z0-9_]*$", exp):
        return None
    info, base = classic_file("l2d/%s/info.json" % npc), classic_file("l2d/%s/base.json" % npc)
    pose = classic_file("l2d/%s/pose/%s.json" % (npc, exp)) if exp else None
    pose = pose or classic_file("l2d/%s/pose/_default.json" % npc)
    if not (info and base and pose):
        return None
    out = {}
    for k, f in (("info", info), ("base", base), ("pose", pose)):
        with open(f, encoding="utf-8") as fh:
            out[k] = json.load(fh)
    out["exp"] = exp if os.path.basename(pose) == exp + ".json" else ""
    return out


def img_base(path):
    """Cache file of a game picture, without the extension (.jpg or .png)."""
    key = path.lower()
    if not re.search(r"\.(png|jpg)$", key):
        key += ".png"
    return os.path.join(WORK, "cache", "img", hashlib.sha1(key.encode()).hexdigest()[:16])


def game_image(path):
    """Game path such as BG/bg_x.png or Boss/body_npc121 -> (cache file, content type), or None."""
    if not re.match(r"^[A-Za-z0-9_/.\-]+$", path) or ".." in path or "/" not in path:
        return None
    if path.lower().startswith("classic/"):
        return classic_image(path[8:])
    key = path.lower()
    if not re.search(r"\.(png|jpg)$", key):
        key += ".png"
    base = img_base(path)
    for ext, ctype in ((".jpg", "image/jpeg"), (".png", "image/png")):
        if os.path.exists(base + ext):
            return base + ext, ctype
    with IMG_LOCK:
        for ext, ctype in ((".jpg", "image/jpeg"), (".png", "image/png")):
            if os.path.exists(base + ext):
                return base + ext, ctype
        tex = find_texture(key)
        if tex is None:
            return None
        img = tex.image
        if img.width > 2048:
            img = img.resize((2048, int(img.height * 2048 / img.width)))
        alpha = img.mode in ("RGBA", "LA") and img.getchannel("A").getextrema()[0] < 255
        ext, ctype, fmt = (".png", "image/png", "PNG") if alpha else (".jpg", "image/jpeg", "JPEG")
        buf = io.BytesIO()
        if alpha:
            img.save(buf, fmt)
        else:
            img.convert("RGB").save(buf, fmt, quality=85)
        os.makedirs(os.path.dirname(base), exist_ok=True)
        with open(base + ext + ".tmp", "wb") as f:
            f.write(buf.getvalue())
        os.replace(base + ext + ".tmp", base + ext)
        return base + ext, ctype


# ------------------------------------------------------------------ music and sound
AUDIO_LOCK = threading.Lock()
AUDIO_KEY = re.compile(r"^(?:\d{1,9}|classic:prefab/[a-z0-9_/]+)$")
AUDIO_DIR = os.path.join(WORK, "cache", "audio")


class AudioToolMissing(Exception):
    pass


def audio_tools():
    """-> (vgmstream-cli command or None, ffmpeg command or None): --vgmstream, else work/vendor/vgmstream (start.py
    downloads it), else PATH; --ffmpeg, else PATH ("off": none, the cache then holds WAV files)."""
    vgm = CFG.get("vgmstream")
    if not vgm:
        for n in ("vgmstream-cli.exe", "vgmstream-cli"):
            f = os.path.join(WORK, "vendor", "vgmstream", n)
            if os.path.isfile(f):
                vgm = f
                break
        else:
            vgm = shutil.which("vgmstream-cli")
    ff = CFG.get("ffmpeg")
    ff = None if ff == "off" else (ff or shutil.which("ffmpeg"))
    return vgm, ff


def audio_status():
    vgm, ff = audio_tools()
    return {"ok": bool(vgm), "ffmpeg": bool(ff),
            "why": "" if vgm else "vgmstream is not installed: run start.py once (it offers the download), or give "
                                  "--vgmstream <vgmstream-cli>"}


def audio_base(key, music):
    """Cache file of an audio key, without the extension (.ogg, or .wav without ffmpeg)."""
    if key.startswith("classic:"):
        return os.path.join(AUDIO_DIR, "classic-" + key[8:].replace("/", "~"))
    return os.path.join(AUDIO_DIR, ("m" if music else "s") + key)


def audio_cached(key, music):
    base = audio_base(key, music)
    for ext, ctype in ((".ogg", "audio/ogg"), (".wav", "audio/wav")):
        if os.path.exists(base + ext):
            return base + ext, ctype
    return None


class AudioLibrary:
    """Music and sound keys of the scripts -> files the browser plays, decoded once into work/cache/audio.
    Game: audio.asset (key -> Wwise event) -> soundbanksinfo.txt (event -> bank) -> the bank's objects
    (game_audio.event_sources) -> the .wem in the bank or streamed in AutoAudio/Android.
    Classic client: classic:prefab/... -> <classic art>/audio/prefab/....fsb."""

    def __init__(self):
        self.ready = False
        self.table, self.event_bank, self.bank_name, self.bad = {}, {}, {}, {}
        self.banks = collections.OrderedDict()      # bank name -> parsed bank or None; the last BANKS_KEPT stay in memory
        self.bank_lock = threading.Lock()
        self.index = None
        self.load_lock = threading.Lock()

    def load(self):
        with self.load_lock:
            if self.ready:
                return
            data = game_file("setting.u")
            if data:
                env = load_env(data)
                try:
                    items = dict(list(env.container.items()))
                except RuntimeError:                     # UnityPy fills the container while it is read
                    items = dict(list(env.container.items()))
                o = items.get("assets/_game/settinggen/audio/audio.asset")
                if o is not None:
                    o = o.deref() if hasattr(o, "deref") else o
                    self.table = game_audio.audio_table(o.get_raw_data())
                sbi = text_assets(env, "assets/_game/settinggen/audio/").get("soundbanksinfo.txt")
                if sbi:
                    j = json.loads(sbi)
                    self.event_bank, self.bank_name = j.get("eventBank", {}), j.get("bankIDName", {})
            self.index = game_audio.AudioIndex(CFG["data"]) if CFG["data"] else None
            self.ready = True

    def name(self, key):
        return self.table.get(key) if self.ready else None

    BANKS_KEPT = 8

    def bank(self, name):
        with self.bank_lock:
            if name in self.banks:
                self.banks.move_to_end(name)
                return self.banks[name]
        raw = self.index.bank(name) if self.index else None
        if raw is None:
            out = None
        else:
            secs = game_audio.bank_sections(raw)
            out = (game_audio.hirc_objects(secs.get("HIRC", b"")), game_audio.bank_media(secs))
        with self.bank_lock:
            self.banks[name] = out
            self.banks.move_to_end(name)
            while len(self.banks) > self.BANKS_KEPT:
                self.banks.popitem(last=False)
        return out

    def source(self, key, music):
        """-> bytes of the .wem to play. Music: the largest file the event plays (the long loop, not an intro or a
        sting); sound: the first."""
        self.load()
        ev = self.table.get(key)
        if not ev or ev == "None":
            raise LookupError("audio key %s is not in audio.asset" % key)
        eid = game_audio.fnv1(ev)
        bid = self.event_bank.get(str(eid))
        bname = self.bank_name.get(str(bid)) if bid is not None else None
        if not bname:
            raise LookupError("no sound bank holds the event %s" % ev)
        b = self.bank(bname)
        if not b:
            raise LookupError("%s.bnk is not in the game data" % bname)
        objs, media = b
        found = []
        for src in game_audio.event_sources(objs, eid, set(media)):
            raw = media.get(src["id"]) if src["embedded"] else self.index.wem(src["id"])
            if raw:
                found.append(raw)
                if not music:
                    break
        if not found:
            raise LookupError("%s plays no audio file the game data has" % ev)
        return max(found, key=len) if music else found[0]

    def file(self, key, music):
        """-> (file, content type) of an audio key; decodes it on the first request."""
        if not AUDIO_KEY.match(key or ""):
            raise LookupError("bad audio key")
        hit = audio_cached(key, music)
        if hit:
            return hit
        if (key, music) in self.bad:
            raise LookupError(self.bad[(key, music)])
        vgm, ff = audio_tools()
        if not vgm:
            raise AudioToolMissing(audio_status()["why"])
        with AUDIO_LOCK:
            hit = audio_cached(key, music)
            if hit:
                return hit
            try:
                if key.startswith("classic:"):
                    f = classic_file("audio/" + key[8:] + ".fsb")
                    if not f:
                        raise LookupError("no classic client sound %s.fsb in its art folder" % key[8:])
                    with open(f, "rb") as fh:
                        src, ext = fh.read(), ".fsb"
                else:
                    src, ext = self.source(key, music), ".wem"
                out = game_audio.decode(src, audio_base(key, music), vgm, ff, ext=ext)
            except (LookupError, RuntimeError, OSError) as ex:
                self.bad[(key, music)] = str(ex)
                raise LookupError(str(ex))
        return out, "audio/ogg" if out.endswith(".ogg") else "audio/wav"


AUDIO = AudioLibrary()


# ------------------------------------------------------------------ unpack (the page's Unpack dialog, --prepare)
def scene_assets(store):
    """What the stories show and play: {"pictures": [path], "characters": [(girl, outfit)], "audio": [(key, music)]}."""
    pics, chars, sounds = set(), set(), set()
    for sc in list(store.data["scenes"].values()):      # a copy: attach_classic may change the scenes meanwhile
        for sec in sc.get("sections", []):
            for st in sec.get("steps", []):
                t = st.get("t")
                if t == "img" and st.get("op") == "load":
                    if st.get("l2d"):
                        try:
                            chars.add((int(st["l2d"][0]), int(st["l2d"][1])))
                        except (TypeError, ValueError):
                            pass
                    elif st.get("p") and not st["p"].lower().startswith("classic/"):
                        pics.add(st["p"])
                elif t in ("bgm", "sfx") and st.get("id"):
                    sounds.add((st["id"], t == "bgm"))
    return {"pictures": sorted(pics), "characters": sorted(chars), "audio": sorted(sounds)}


UNPACK_KINDS = ("pictures", "characters", "audio")


def unpack_kinds():
    """The kinds this editor can unpack."""
    return list(UNPACK_KINDS)


def viewer_script():
    v = CFG.get("l2d_viewer")
    f = os.path.join(v, "l2d_viewer.py") if v else None
    return f if f and os.path.isfile(f) else None


class Unpack:
    """One unpack at a time, in a thread; the page polls GET /api/unpack. Each kind unpacks what the stories use and
    skips what is in the cache already. Characters with the Live2D viewer (--l2d-viewer): the viewer's own bulk
    unpack (l2d_viewer.py prepare: every model, into the cache both tools read)."""
    lock = threading.Lock()
    state = {"state": "idle", "kind": "", "done": 0, "total": 0, "current": "", "errors": [], "seconds": 0}
    stop = False
    t0 = 0.0
    runs = 0

    @classmethod
    def start(cls, store, kind):
        with cls.lock:
            if cls.state["state"] == "running":
                return False
            cls.stop = False
            cls.runs += 1
            cls.state = {"state": "running", "kind": kind, "done": 0, "total": 0, "current": "", "errors": [],
                         "seconds": 0, "id": cls.runs}
        threading.Thread(target=cls.run, args=(store, kind), daemon=True).start()
        return True

    @classmethod
    def run(cls, store, kind, log=None):
        t0, st = time.time(), cls.state
        cls.t0 = t0
        try:
            if kind == "characters" and viewer_script() and CFG["data"]:
                cls.run_viewer(st, log)
            else:
                items = scene_assets(store)[kind]
                if kind == "pictures":
                    items = sorted(items, key=lambda p: (picture_bundle(p), p))
                st["total"] = len(items)
                for it in items:
                    if cls.stop:
                        st["state"] = "stopped"
                        return
                    st["current"] = it if isinstance(it, str) else " ".join(str(x) for x in it)
                    try:
                        if kind == "pictures":
                            if not any(os.path.exists(img_base(it) + e) for e in (".jpg", ".png")) and not game_image(it):
                                raise LookupError("no such picture")
                        elif kind == "characters":
                            if not l2d_cached(*it) and not l2d_model(it[0], it[1]):
                                raise LookupError("no such Live2D model")
                        elif kind == "audio":
                            AUDIO.file(it[0], it[1])
                    except AudioToolMissing as ex:
                        st["errors"].append(str(ex))
                        st["state"] = "failed"
                        return
                    except Exception as ex:              # one broken file must not stop the rest
                        st["errors"].append("%s: %s" % (st["current"], ex))
                    st["done"] += 1
                    st["seconds"] = round(time.time() - t0, 1)
                    if log and (st["done"] % 25 == 0 or st["done"] == st["total"]):
                        log("  %s: %d of %d" % (kind, st["done"], st["total"]))
            if st["state"] == "running":
                st["state"] = "done"
        except Exception as ex:
            st["errors"].append("%s: %s" % (type(ex).__name__, ex))
            st["state"] = "failed"
        finally:
            if st["state"] == "running":
                st["state"] = "failed"
            st["current"], st["seconds"] = "", round(time.time() - t0, 1)

    @classmethod
    def run_viewer(cls, st, log):
        """l2d_viewer.py prepare --data <data> --cache <l2d cache>; its lines "[n/N] key ..." are the progress."""
        cmd = [sys.executable, viewer_script(), "prepare", "--data", CFG["data"]]
        if CFG.get("l2d_cache"):
            cmd += ["--cache", CFG["l2d_cache"]]
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                             errors="replace", cwd=os.path.dirname(viewer_script()))
        last = ""
        for line in p.stdout:
            line = line.strip()
            last = line or last
            m = re.match(r"^\[(\d+)/(\d+)\] (\S+)(.*)$", line)
            if m:
                st["done"], st["total"], st["current"] = int(m.group(1)), int(m.group(2)), m.group(3)
                if "FAILED" in m.group(4):
                    st["errors"].append(line[:300])
            if log and line:
                log("  " + line)
            if cls.stop:
                p.terminate()
                p.wait()
                st["state"] = "stopped"
                return
        if p.wait() and not st["errors"]:
            st["errors"].append(last[:300] or "l2d_viewer.py prepare exited with %d" % p.returncode)
        m = re.search(r"(\d+) of (\d+) models", last) if last.startswith("PREPARE") else None
        if m:                                            # "PREPARE OK 343 of 343 models unpacked, ..."
            st["done"], st["total"] = int(m.group(1)), int(m.group(2))

    @classmethod
    def counts(cls, store):
        """-> {kind: {"total", "done", "note"}} for the dialog."""
        a = scene_assets(store)
        outfits = {}
        chars = [(g, o) for g, o in a["characters"] if o in outfits.setdefault(g, l2d_outfits(g))]
        lack = len(a["characters"]) - len(chars)
        out = {
            "pictures": {"total": len(a["pictures"]),
                         "done": sum(1 for p in a["pictures"] if any(os.path.exists(img_base(p) + e) for e in (".jpg", ".png")))},
            "characters": {"total": len(chars), "done": sum(1 for g, o in chars if l2d_cached(g, o))},
            "audio": {"total": len(a["audio"]), "done": sum(1 for k, m in a["audio"] if audio_cached(k, m))},
        }
        out["characters"]["note"] = ("Unpack runs the Live2D viewer's unpack of every model (%s), which both tools read"
                                     % CFG["l2d_cache"]) if viewer_script() else "this editor's cache (<work>/cache/l2d)"
        if lack:
            out["characters"]["note"] += "; %d outfits the scenes name are not in the game data: a near outfit stands in" % lack
        if not audio_status()["ok"]:
            out["audio"]["note"] = audio_status()["why"]
        return out

    @staticmethod
    def clear(kind):
        """Deletes this editor's cache of one kind (never the Live2D viewer's unpack)."""
        sub = {"pictures": "img", "characters": "l2d", "audio": "audio"}[kind]
        shutil.rmtree(os.path.join(WORK, "cache", sub), ignore_errors=True)
        if kind == "audio":
            AUDIO.bad.clear()
        if kind == "characters":
            L2D_MAP.clear()


# ------------------------------------------------------------------ Live2D characters
L2D_LOCK = threading.Lock()
CORE_FILE = os.path.join(WORK, "vendor", "live2dcubismcore.min.js")
CORE_PAGE = "https://www.live2d.com/en/sdk/download/web/"
FRAMEWORK_PAGE = "https://github.com/Live2D/CubismWebFramework"


def l2d_outfits(girl):
    d = data_path("l2d", "girl%02d" % girl)
    have = {}
    if os.path.isdir(d):
        for f in os.listdir(d):
            m = re.match(r"l2d(\d+)\.u$", f)
            if m:
                have[int(m.group(1))] = os.path.join(d, f)
    return have


BAD_LOCK = threading.Lock()


def l2d_bad(add=None):
    """Models the runtime could not take (reported by the page), kept per repair version."""
    with BAD_LOCK:
        return _l2d_bad(add)


def _l2d_bad(add):
    f = os.path.join(WORK, "cache", "l2d-bad.json")
    bad = {}
    if os.path.exists(f):
        try:
            with open(f, encoding="utf-8") as fh:
                bad = json.load(fh)
        except ValueError:
            bad = {}
    if bad.get("repair") != l2d_bundle.VERSION:
        bad = {"repair": l2d_bundle.VERSION, "keys": []}
    if add and add not in bad["keys"]:
        bad["keys"].append(add)
        atomic_write(f, json.dumps(bad).encode("utf-8"))
    return set(bad["keys"])


def l2d_model(girl, clothes, avoid=()):
    """Extracts the moc3 file and the textures of a Live2D model into the cache. When the outfit of the script is
    absent or the runtime failed on it, the nearest other outfit stands in. Outfit 0 never stands in: it is the bare
    base body. -> info or None"""
    have = l2d_outfits(girl)
    bad = l2d_bad() | {"%d_%d" % (girl, o) for o in avoid}     # avoid only filters this request: POST /api/l2d/bad keeps a model
    order = [clothes] + sorted((o for o in have if o != clothes and o != 0), key=lambda o: (abs(o - clothes), o))
    for use in order:
        if "%d_%d" % (girl, use) in bad:
            continue
        info = l2d_extract(girl, use, have)
        if info:
            info["standin"] = use != clothes
            return info
    return None


L2D_TABLES = {}


def l2d_tables():
    """The text tables of setting.u that say what a model idles with (live2d/action, sequence, motions)."""
    if "t" not in L2D_TABLES:
        data = game_file("setting.u")
        t = text_assets(data, "assets/_game/settinggen/live2d/") if data else {}
        L2D_TABLES["t"] = {"action": t.get("action.txt", ""), "sequence": t.get("sequence.txt", ""),
                           "motions": t.get("motions.txt", "")}
    return L2D_TABLES["t"]


L2D_MAP = {}     # key -> (folder of the Live2D viewer's unpack, {file name the page asks for: file in that folder})


def l2d_viewer_dir(girl, use):
    """The Live2D viewer's unpack of this model (<l2d cache>/models/girlNN/l2dMM, unity_l2d.extract), or None while
    there is none or the viewer is writing it."""
    root = CFG.get("l2d_cache")
    if not root:
        return None
    d = os.path.join(root, "models", "girl%02d" % girl, "l2d%02d" % use)
    if not os.path.isfile(os.path.join(d, "extract.json")) or os.path.exists(d + ".lock"):
        return None
    return d


def l2d_from_viewer(girl, use, d):
    """-> the info l2d_extract gives, for the files of the viewer's unpack (the same moc3, textures, start.json,
    physics and motion3 clips under the viewer's file names; /api/l2d/file maps the names)."""
    key = "%d_%d" % (girl, use)
    try:
        with open(os.path.join(d, "extract.json"), encoding="utf-8") as f:
            rep = json.load(f)
        with open(os.path.join(d, rep["model3"]), encoding="utf-8") as f:
            refs = json.load(f)["FileReferences"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    motions = rep.get("motions") or {}
    idle = l2d_bundle.idle_steps(girl, use, set(motions), l2d_tables())
    idle = [s for s in ([o for o in step if o["clip"] in motions] for step in idle) if s]
    fmap = {"model.moc3": refs.get("Moc", ""), "start.json": "start.json"}
    tex = refs.get("Textures") or []
    for n, t in enumerate(tex):
        fmap["tex%d.png" % n] = t
    if refs.get("Physics"):
        fmap["physics.json"] = refs["Physics"]
    files = {}
    for n, name in enumerate(sorted({o["clip"] for step in idle for o in step})):
        files[name] = "mo%d.json" % n
        fmap[files[name]] = motions[name]["file"]
    if not tex or not all(f and os.path.isfile(os.path.join(d, f)) for f in fmap.values()):
        return None
    L2D_MAP[key] = (d, fmap)
    return {"v": "viewer", "key": key, "girl": girl, "outfit": use, "textures": len(tex),
            "mocBytes": rep.get("moc3Bytes", 0), "encrypted": bool(rep.get("mocEncrypted")),
            "physics": "physics.json" in fmap, "idle": idle, "clips": files, "warnings": rep.get("warnings", []),
            "from": "l2d-viewer"}


def l2d_cached(girl, use):
    """True when the model is unpacked: by the Live2D viewer or in this editor's cache."""
    if l2d_viewer_dir(girl, use):
        return True
    return os.path.exists(os.path.join(WORK, "cache", "l2d", "%d_%d" % (girl, use), "meta.json"))


def l2d_extract(girl, use, have):
    """Unpacks a model into the cache: model.moc3 (unscrambled), tex<N>.png, start.json (prefab parameter values and
    part opacities), physics.json, and the clips of the game's idle as mo<N>.json (motion3). meta.json says what
    plays: idle = steps of weighted clips (as in l2d-viewer catalog.behaviour). The Live2D viewer's unpack of the
    model, when there is one (--l2d-cache), is used instead."""
    vd = l2d_viewer_dir(girl, use)
    if vd:
        info = l2d_from_viewer(girl, use, vd)
        if info:
            return info
    key = "%d_%d" % (girl, use)
    d = os.path.join(WORK, "cache", "l2d", key)
    meta = os.path.join(d, "meta.json")
    want = [3, l2d_bundle.VERSION]

    def cached():
        if os.path.exists(meta):
            with open(meta, encoding="utf-8") as f:
                info = json.load(f)
            if info.get("v") == want:
                return info
        return None

    info = cached()
    if info:
        return info
    with L2D_LOCK:
        info = cached()
        if info:
            return info
        data = game_file("l2d/girl%02d/l2d%02d.u" % (girl, use))
        if data is None:
            return None
        env = load_env(data)
        try:
            b = l2d_bundle.Bundle(env, "girl%02d/l2d%02d.u" % (girl, use))
            moc = b.moc3()
        except l2d_bundle.NoModelError:
            return None
        tex = sorted((c, o) for c, o in env.container.items() if o.type.name == "Texture2D" and "texture_" in c)
        if not tex:
            return None
        names = set()
        for o in b.objs:
            if o.type.name == "AnimationClip":
                try:
                    names.add(o.peek_name())
                except Exception:
                    names.add(o.read_typetree()["m_Name"])
        idle = l2d_bundle.idle_steps(girl, use, names, l2d_tables())
        wanted = sorted({o["clip"] for step in idle for o in step})
        clips = b.clips(b.paths(), set(wanted)) if wanted else {}
        idle = [[o for o in step if o["clip"] in clips] for step in idle]
        idle = [step for step in idle if step]
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "model.moc3"), "wb") as f:
            f.write(moc)
        for n, (_, o) in enumerate(tex):
            o.read().image.save(os.path.join(d, "tex%d.png" % n), "PNG")
        with open(os.path.join(d, "start.json"), "w", encoding="utf-8") as f:
            json.dump(b.start_values(), f)
        phys = b.physics()
        if phys:
            with open(os.path.join(d, "physics.json"), "w", encoding="utf-8") as f:
                json.dump(phys, f)
        files = {}
        for n, name in enumerate(sorted(clips)):
            m = clips[name][1]
            m.pop("_unknownBindings", None)
            files[name] = "mo%d.json" % n
            with open(os.path.join(d, files[name]), "w", encoding="utf-8") as f:
                json.dump(m, f, separators=(",", ":"))
        info = {"v": want, "key": key, "girl": girl, "outfit": use, "textures": len(tex), "mocBytes": len(moc),
                "encrypted": bool(getattr(b, "moc_encrypted", False)), "physics": bool(phys), "idle": idle,
                "clips": files, "warnings": b.warnings}
        with open(meta + ".tmp", "w", encoding="utf-8") as f:
            json.dump(info, f)
        os.replace(meta + ".tmp", meta)
        return info


# ------------------------------------------------------------------ http
RELOAD_LOCK = threading.Lock()


def fresh_store(handler):
    """The store for the game data on disk now. Reads the bundles again when a file changed."""
    with RELOAD_LOCK:
        try:
            setname = active_set()
            src = sources_for(setname)
            stamps = [source_stamp(v) for v in src.values()]
            st = handler.store
            if st is None or st.data["set"] != setname or st.data["stamps"] != stamps:
                Handler.store = Store(load_data(setname, log=lambda *a: None))
                print("game data loaded again", flush=True)
            elif st.data.get("classicStamps") != classic_stamps():
                # a classic client file changed: read only its files again, into a copy, so that requests that read
                # the old store never see a dict change size
                data = dict(st.data)
                for name in ("scenes", "texts", "source", "nav"):
                    data[name] = dict(st.data.get(name, {}))
                attach_classic(data)
                new = Store(data)
                with st.lock:
                    new.edits = {k: dict(e) for k, e in st.edits.items()}
                    Handler.store = new
                print("classic client text loaded again", flush=True)
            Handler.warning = None
        except (Exception, SystemExit) as ex:   # a bundle may be half written during a build: keep the old data
            Handler.warning = "cannot read the game data again: %s" % ex
        return Handler.store


CORE_DIRECT = "https://cubism.live2d.com/sdk-web/cubismcore/live2dcubismcore.min.js"


def cubism_status():
    """Which Live2D files the work folder has; the page explains the missing ones."""
    vendor = os.path.join(WORK, "vendor")
    fw = os.path.join(vendor, "framework")
    return {"core": os.path.isfile(CORE_FILE), "framework": os.path.isdir(fw) and bool(os.listdir(fw)),
            "coreFile": CORE_FILE, "corePage": CORE_PAGE, "coreDirect": CORE_DIRECT,
            "frameworkPage": FRAMEWORK_PAGE, "vendorDir": vendor}


class Handler(BaseHTTPRequestHandler):
    store = None
    warning = None

    def log_message(self, fmt, *args):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8", cache=False):
        if not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=86400" if cache else "no-store")
        self.end_headers()
        self.wfile.write(body)

    def guarded(self):
        # DNS-rebinding and cross-site protection: same rule as save_gui.py
        port = self.server.server_address[1]
        allowed = ("127.0.0.1:%d" % port, "localhost:%d" % port)
        if self.headers.get("Host") not in allowed:
            self.send(403, {"error": "bad Host header"})
            return False
        origin = self.headers.get("Origin")
        if origin and origin.split("://", 1)[-1] not in allowed:
            self.send(403, {"error": "bad Origin"})
            return False
        site = self.headers.get("Sec-Fetch-Site")       # a browser sets it: a request from another site is refused
        if site is not None and site not in ("same-origin", "none"):
            self.send(403, {"error": "bad Sec-Fetch-Site"})
            return False
        return True

    def do_GET(self):
        if not self.guarded():
            return
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        try:
            if u.path in ("/", "/index.html"):
                with open(os.path.join(HERE, "index.html"), "rb") as f:
                    return self.send(200, f.read(), "text/html; charset=utf-8")
            if u.path == "/favicon.ico":
                return self.send(204, b"", "image/x-icon", cache=True)
            if u.path == "/api/nav":
                p = nav_payload(fresh_store(self))
                p["warning"] = Handler.warning
                p["audio"] = audio_status()
                p["cubism"] = cubism_status()
                return self.send(200, p)
            if u.path == "/api/audio":
                try:
                    f, ctype = AUDIO.file(q.get("id", [""])[0], q.get("kind", ["bgm"])[0] != "sfx")
                except AudioToolMissing as ex:
                    return self.send(503, {"error": str(ex)})
                except LookupError as ex:
                    return self.send(404, {"error": str(ex)})
                with open(f, "rb") as fh:
                    return self.send(200, fh.read(), ctype, cache=True)
            if u.path == "/api/unpack":
                return self.send(200, {"kinds": Unpack.counts(self.store), "job": Unpack.state})
            if u.path == "/api/scene":
                p = scene_payload(self.store, q.get("id", [""])[0])
                return self.send(200, p) if p else self.send(404, {"error": "no such scene"})
            if u.path == "/l2d-worker.js":
                with open(os.path.join(HERE, "l2d-worker.js"), "rb") as fh:
                    return self.send(200, fh.read(), "text/javascript; charset=utf-8")
            if u.path in ("/l2d-live.js", "/l2d-shim.js"):
                with open(os.path.join(HERE, u.path[1:]), "rb") as fh:
                    return self.send(200, fh.read(), "text/javascript; charset=utf-8")
            if u.path.startswith(("/fw/", "/shaders/")):      # the Cubism Web Framework build in <work>/vendor
                root = os.path.abspath(os.path.join(WORK, "vendor", "framework" if u.path.startswith("/fw/") else "shaders"))
                f = os.path.abspath(os.path.join(root, urllib.parse.unquote(u.path.split("/", 2)[2])))
                if not f.startswith(root + os.sep) or not os.path.isfile(f):
                    return self.send(404, {"error": "Cubism Web Framework not installed", "file": root, "url": FRAMEWORK_PAGE})
                with open(f, "rb") as fh:
                    return self.send(200, fh.read(), "text/javascript; charset=utf-8" if f.endswith(".js") else "text/plain; charset=utf-8", cache=True)
            if u.path == "/vendor/live2dcubismcore.min.js":
                if not os.path.exists(CORE_FILE):
                    return self.send(404, {"error": "Cubism Core not installed", "file": CORE_FILE, "url": CORE_PAGE})
                with open(CORE_FILE, "rb") as fh:
                    return self.send(200, fh.read(), "text/javascript; charset=utf-8", cache=True)
            if u.path == "/api/l2d":
                try:
                    girl, clothes = int(q.get("girl", [""])[0]), int(q.get("clothes", [""])[0])
                except ValueError:
                    return self.send(400, {"error": "girl and clothes must be numbers"})
                avoid = tuple(int(x) for x in re.findall(r"\d+", q.get("avoid", [""])[0]))
                info = l2d_model(girl, clothes, avoid)
                return self.send(200, info) if info else self.send(404, {"error": "no such Live2D model"})
            if u.path == "/api/l2d/file":
                key, name = q.get("key", [""])[0], q.get("f", [""])[0]
                if not re.match(r"^\d+_\d+$", key) or not re.match(r"^(model\.moc3|start\.json|physics\.json|tex\d+\.png|mo\d+\.json)$", name):
                    return self.send(400, {"error": "bad file"})
                hit = L2D_MAP.get(key)
                if hit and name in hit[1]:
                    root = os.path.normpath(hit[0])
                    f = os.path.normpath(os.path.join(root, hit[1][name]))
                    if not f.startswith(root + os.sep):
                        return self.send(400, {"error": "bad file"})
                else:
                    f = os.path.join(WORK, "cache", "l2d", key, name)
                if not os.path.exists(f):
                    return self.send(404, {"error": "not extracted"})
                with open(f, "rb") as fh:
                    return self.send(200, fh.read(), "image/png" if name.endswith(".png") else "application/json" if name.endswith(".json") else "application/octet-stream", cache=True)
            if u.path == "/api/search":
                return self.send(200, search(self.store, q.get("q", [""])[0]))
            if u.path == "/api/classic/l2d":
                out = classic_pose(q.get("npc", [""])[0], q.get("exp", [""])[0])
                return self.send(200, out, cache=True) if out else self.send(404, {"error": "no such character"})
            if u.path in ("/api/img", "/api/bg"):
                f = game_image(q.get("path", [""])[0])
                if not f:
                    return self.send(404, {"error": "no such image"})
                with open(f[0], "rb") as fh:
                    return self.send(200, fh.read(), f[1], cache=True)
            self.send(404, {"error": "not found"})
        except Exception as ex:  # report, keep serving
            self.send(500, {"error": "%s: %s" % (type(ex).__name__, ex)})

    def do_POST(self):
        if not self.guarded():
            return
        if self.headers.get("X-TH-Story") != "1":        # a plain cross-site form cannot set this header
            return self.send(403, {"error": "missing X-TH-Story header"})
        u = urllib.parse.urlparse(self.path)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n < 0 or n > 20_000_000:
                return self.send(413 if n > 0 else 400, {"error": "bad body size"})
            body = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
            if u.path == "/api/save":
                key = body.get("key")
                if not isinstance(key, str) or not key:
                    return self.send(400, {"error": "key is required"})
                text = body.get("text")
                if text is not None and not isinstance(text, str):
                    return self.send(400, {"error": "text must be a string"})
                return self.send(200, self.store.save(key, text))      # the tag follows from the text
            if u.path == "/api/l2d/bad":                  # the page saw that the runtime cannot draw this outfit
                girl, outfit = body.get("girl"), body.get("outfit")
                if type(girl) is not int or type(outfit) is not int or girl < 0 or outfit < 0:
                    return self.send(400, {"error": "girl and outfit must be numbers"})
                l2d_bad("%d_%d" % (girl, outfit))
                return self.send(200, {"ok": True})
            if u.path == "/api/revert":
                return self.send(200, self.store.revert(body.get("key", "")))
            if u.path == "/api/export":
                return self.send(200, export(self.store, log=lambda *a: None))
            if u.path == "/api/unpack":
                kind, act = body.get("kind"), body.get("action")
                if act == "stop":
                    Unpack.stop = True
                    return self.send(200, {"job": Unpack.state})
                if kind not in unpack_kinds():
                    return self.send(400, {"error": "kind must be one of " + ", ".join(unpack_kinds())})
                if act == "clear":
                    if Unpack.state["state"] == "running":
                        return self.send(409, {"error": "an unpack is running"})
                    Unpack.clear(kind)
                elif act == "start":
                    if not Unpack.start(self.store, kind):
                        return self.send(409, {"error": "an unpack is running"})
                else:
                    return self.send(400, {"error": "action must be start, stop or clear"})
                return self.send(200, {"kinds": Unpack.counts(self.store), "job": Unpack.state})
            self.send(404, {"error": "not found"})
        except SystemExit as ex:
            self.send(500, {"error": str(ex)})
        except Exception as ex:
            self.send(500, {"error": "%s: %s" % (type(ex).__name__, ex)})


def configure_classic(folder):
    """The classic client folder: text.json (required), translation-en.json, official-en.json, art/ (optional).
    No folder or no text.json: the page shows nothing of the classic client."""
    CFG.update(classic=None, classic_en=None, classic_official=None, classic_art=None)
    if not folder:
        return
    p = classic_paths(folder)
    if not os.path.isfile(p["text"]):
        print("Classic client: no text.json in %s; the tab Classic stays hidden" % folder, flush=True)
        return
    CFG.update(classic=p["text"], classic_en=p["en"], classic_official=p["official"], classic_art=p["art"])
    for name, what in (("en", "our English"), ("official", "the official English"), ("art", "pictures and music")):
        if not os.path.exists(p[name]):
            print("Classic client: no %s (%s); the tab works without it" % (os.path.basename(p[name]), what), flush=True)


def archive_has(apk, member):
    try:
        with zipfile.ZipFile(apk) as z:
            return member in z.namelist()
    except (OSError, zipfile.BadZipFile):
        return False


def configure(a):
    game = a.game or os.environ.get("TH_GAME")
    if game and not os.path.isdir(game):
        sys.exit("The game folder does not exist: " + game)
    game = os.path.abspath(game) if game else None
    set_work(a.work or os.environ.get("TH_STORY_WORK") or os.path.join(HERE, "work"))
    data = a.data or (os.path.join(game, "data") if game else None)
    if not data and not a.archive:
        sys.exit("Give the game folder: --game <folder> (or set TH_GAME), or the data folder: --data <folder>.\n" + __doc__)
    if data and not os.path.isdir(data):
        sys.exit("The game data folder does not exist: %s%s" % (data, " (it is data/ in the game folder)" if game else ""))

    def part(flag, *rel):
        """A file or folder of the game folder, when it is there and no flag names one."""
        if flag or not game:
            return None
        f = os.path.join(game, *rel)
        return f if os.path.exists(f) else None
    official = list(a.official or [])
    if not official:
        folder = part(None, "extra", "pc", "official")
        official = sorted(os.path.join(folder, n) for n in os.listdir(folder) if n.endswith(".u")) if folder else []
        if game and not official:
            print("No official English tables (extra/pc/official/*.u): lines are not tagged original English", flush=True)
    calls = a.stage_calls or part(None, "extra", "pc", "stage-calls.json")
    if game and not calls:
        print("No stage talk list (extra/pc/stage-calls.json): the stage talk shows only the rows the data has", flush=True)
    written = a.stage_texts or part(None, "extra", "pc", "stage-texts.json")
    classic = a.classic or part(None, "extra", "classic")
    source = a.source
    if not source and game and archive_has(os.path.join(game, "game.apk"), "assets/_lang_bundle.bin"):
        source = os.path.join(game, "game.apk") + "::assets/_lang_bundle.bin"
    src_arc, _, src_member = (source or "").partition("::")
    for f in [data, a.archive, a.lang, src_arc, calls, written, classic] + official:
        if f and not os.path.exists(f):
            sys.exit("not found: " + f)
    configure_classic(classic)
    CFG.update(data=os.path.abspath(data) if data else None, archive=os.path.abspath(a.archive) if a.archive else None,
               lang=os.path.abspath(a.lang) if a.lang else None, official=[os.path.abspath(f) for f in official])
    CFG["source"] = (os.path.abspath(src_arc) + ("::" + src_member if src_member else "")) if src_arc else default_source()
    if CFG["source"]:
        source_table(CFG["source"])     # stops here when the archive holds no Chinese table
    CFG["calls"] = os.path.abspath(calls) if calls else None
    CFG["written"] = os.path.abspath(written) if written else None
    for f in (a.vgmstream, a.ffmpeg if a.ffmpeg != "off" else None, a.l2d_viewer, a.l2d_cache):
        if f and not os.path.exists(f) and not shutil.which(f):
            sys.exit("not found: " + f)
    CFG["vgmstream"] = a.vgmstream
    CFG["ffmpeg"] = a.ffmpeg
    viewer = a.l2d_viewer or os.path.join(HERE, "..", "l2d-viewer")
    CFG["l2d_viewer"] = os.path.abspath(viewer) if os.path.isfile(os.path.join(viewer, "l2d_viewer.py")) else None
    cache = a.l2d_cache or os.environ.get("L2D_VIEWER_CACHE") or (os.path.join(CFG["l2d_viewer"], "work") if CFG["l2d_viewer"] else None)
    CFG["l2d_cache"] = os.path.abspath(cache) if cache else None
    CFG["label"] = "|".join(str(x) for x in (CFG["data"], CFG["archive"], CFG["lang"], CFG["official"], CFG["source"])
                            + tuple(CFG[k] for k in ("calls", "written") if CFG[k]))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--game", help="the game folder made by the unpack tool (env TH_GAME): data/, game.apk, extra/")
    ap.add_argument("--data", help="game data folder (default: <game>/data)")
    ap.add_argument("--work", help="folder for everything the editor writes (env TH_STORY_WORK; default: work next "
                                   "to this file)")
    ap.add_argument("--lang", help="text table to show and to patch (default: <data>/lang.u)")
    ap.add_argument("--official", action="append", help="official English table, or .obb/.apk/.zip with assets/lang.u "
                                                        "(default: every table in <game>/extra/pc/official/)")
    ap.add_argument("--source", help="Chinese text table: a table file, or .apk/.obb/.zip with assets/_lang_bundle.bin "
                                     "or assets/lang.u (ARCHIVE::MEMBER picks one; default: <game>/game.apk)")
    ap.add_argument("--archive", help=".obb or .zip with assets/<path>, for files the data folder does not have")
    ap.add_argument("--stage-calls", help="the stage talk list: show the stage talk as the phone build shows it "
                                          "(default: <game>/extra/pc/stage-calls.json)")
    ap.add_argument("--stage-texts", help="the text written for stage talk the game has no text for, tag \"custom\" "
                                          "(default: <game>/extra/pc/stage-texts.json)")
    ap.add_argument("--classic", help="the classic client folder with text.json, translation-en.json, "
                                      "official-en.json and art/ (default: <game>/extra/classic)")
    ap.add_argument("--vgmstream", help="vgmstream-cli that decodes the game's music and sounds (default: "
                                        "work/vendor/vgmstream, then PATH)")
    ap.add_argument("--ffmpeg", help="ffmpeg that turns the decoded WAV into Ogg Vorbis (default: PATH; off: keep WAV)")
    ap.add_argument("--l2d-viewer", help="the Live2D viewer folder (default: ../l2d-viewer next to this tool): its "
                                         "unpack of the Live2D models is used, and Unpack runs its unpack")
    ap.add_argument("--l2d-cache", help="the Live2D viewer's cache (default: L2D_VIEWER_CACHE, else <viewer>/work)")
    ap.add_argument("--prepare", metavar="KINDS", help="unpack what the stories use, then exit: all, or a comma list "
                                                       "of pictures, characters, audio")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT") or 4310))
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--export", action="store_true")
    ap.add_argument("--open", action="store_true", help="open the page in the default browser")
    a = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    configure(a)
    setname = active_set()
    data = load_data(setname, a.rebuild)
    store = Store(data)
    print("%d scenes, %d text keys, %d edits" % (len(data["scenes"]), len(data["texts"]), len(store.edits)))
    if a.export:
        export(store)
        return
    if a.prepare:
        kinds = unpack_kinds() if a.prepare == "all" else tuple(k.strip() for k in a.prepare.split(","))
        bad = [k for k in kinds if k not in unpack_kinds()]
        if bad:
            sys.exit("--prepare: cannot unpack %s (can: all, %s)" % (", ".join(bad), ", ".join(unpack_kinds())))
        errors = 0
        for k in kinds:
            print("unpack %s ..." % k, flush=True)
            Unpack.state = {"state": "running", "kind": k, "done": 0, "total": 0, "current": "", "errors": [], "seconds": 0}
            Unpack.run(store, k, log=lambda *x: print(*x, flush=True))
            st = Unpack.state
            for e in st["errors"][:20]:
                print("  error: " + e)
            errors += len(st["errors"])
            print("  %s: %s, %d of %d in %.0f s, %d errors" % (k, st["state"], st["done"], st["total"], st["seconds"],
                                                              len(st["errors"])), flush=True)
        print("PREPARE OK" if not errors else "PREPARE DONE WITH %d ERRORS" % errors)
        sys.exit(1 if errors else 0)
    threading.Thread(target=AUDIO.load, daemon=True).start()      # the audio table, for the cue names
    Handler.store = store
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    print("story editor: http://127.0.0.1:%d  (Ctrl+C to stop)" % a.port, flush=True)
    if a.open:
        import webbrowser
        threading.Timer(0.5, webbrowser.open, ["http://127.0.0.1:%d" % a.port]).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
