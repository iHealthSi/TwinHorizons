"""Game audio for the story editor: which file a scene's music or sound cue plays, and that file as something a
browser can play.

Game (Wwise, bank version 134):
  A scene line `play music 1063` / `play sound 6022` names a key of settinggen/audio/audio.asset (key -> Wwise event
  name, for example "Play_Bgm_Fight_010"). settinggen/audio/soundbanksinfo.txt maps the event id (fnv1 of the name)
  to its bank. The bank (<Name>.bnk) holds the event, its actions and the sound objects; each sound or music track
  names a source id: a .wem file inside the bank (DIDX/DATA) or a streamed <id>.wem file.
  Banks and streamed files are loose files in <data>/AutoAudio/Android/ or TextAssets in <data>/wwisedata/**/*.u.
Classic client (Unity 5.4): a music prefab's AudioClip is an FSB5 file, kept as <art>/audio/<name>.fsb.

Decoding: vgmstream-cli (Wwise Vorbis and FSB5) writes WAV; ffmpeg, when given, turns the WAV into Ogg Vorbis.
"""
import collections
import itertools
import os
import struct
import subprocess
import threading

PLAY_ACTION = 0x0403                       # CAkActionPlay
DECODE_TIMEOUT = 60                        # seconds for one vgmstream or ffmpeg run
FOLLOW_TYPES = {2, 5, 6, 9, 10, 11, 12, 13}  # Sound, RanSeq, Switch, Layer, MusicSegment, MusicTrack, MusicSwitch, MusicRanSeq
CONTAINER_TYPES = {5, 6, 9, 10, 12, 13}


def fnv1(name):
    """Wwise short id of a name: 32-bit FNV-1 of the lower-case UTF-8 bytes.
    h = 2166136261; for each byte c: h = (h * 16777619) mod 2**32, then h ^= c.
    fnv1("Play_UI_Bgm_Main") == 1992107145."""
    h = 2166136261
    for c in name.lower().encode("utf-8"):
        h = (h * 16777619) % 2**32
        h ^= c
    return h


def bank_sections(raw):
    """Chunks of a .bnk file -> {tag: body bytes}. A chunk is a 4-byte ASCII tag (decode as latin-1), a u32 LE body
    size, then the body. Read chunks from offset 0 until fewer than 8 bytes remain; a body cut short by the end of
    the data is kept as the bytes that are there. A later chunk with the same tag replaces the earlier one."""
    out = {}
    pos = 0
    n = len(raw)
    while pos + 8 <= n:
        tag = raw[pos:pos + 4].decode("latin-1")
        size = struct.unpack("<I", raw[pos + 4:pos + 8])[0]
        body = raw[pos + 8:pos + 8 + size]
        out[tag] = body
        pos += 8 + size
    return out


def hirc_objects(hirc):
    """Body of the HIRC chunk -> {object id: (object type, body)}. Layout: u32 LE count, then count objects, each:
    u8 type, u32 LE size, u32 LE id, then (size - 4) body bytes. `body` is the bytes after the id. Stop early when
    an object has a size below 4 or would run past the end of the data (keep the objects read before it)."""
    out = {}
    if len(hirc) < 4:
        return out
    count = struct.unpack("<I", hirc[:4])[0]
    pos = 4
    n = len(hirc)
    for _ in range(count):
        if pos + 9 > n:
            break
        typ = hirc[pos]
        size = struct.unpack("<I", hirc[pos + 1:pos + 5])[0]
        oid = struct.unpack("<I", hirc[pos + 5:pos + 9])[0]
        if size < 4 or pos + 9 + (size - 4) > n:
            break
        body = hirc[pos + 9:pos + 9 + (size - 4)]
        out[oid] = (typ, body)
        pos += 9 + (size - 4)
    return out


def bank_media(sections):
    """Media inside a bank -> {source id: wem bytes}. DIDX is a list of 12-byte records (u32 LE id, u32 LE offset,
    u32 LE size); each record's bytes are DATA[offset:offset + size]. A record that runs past the end of DATA is
    left out. No DIDX or no DATA -> {}."""
    didx = sections.get("DIDX")
    data = sections.get("DATA")
    if didx is None or data is None:
        return {}
    out = {}
    pos = 0
    n = len(didx)
    while pos + 12 <= n:
        sid = struct.unpack("<I", didx[pos:pos + 4])[0]
        offset = struct.unpack("<I", didx[pos + 4:pos + 8])[0]
        size = struct.unpack("<I", didx[pos + 8:pos + 12])[0]
        if offset + size <= len(data):
            out[sid] = data[offset:offset + size]
        pos += 12
    return out


def parent_id(typ, body):
    """DirectParentID of a container (bank version 134), or None. Body (after the id): u8 music flags (music types
    10, 12, 13 only), u8 override parent FX, u8 FX count n, when n > 0: u8 bypass bits + n * 7 bytes, u8 override
    attachment, u32 override bus, then u32 DirectParentID. Seen on the game's banks: offset 8 in music containers."""
    p = 1 if typ in (10, 12, 13) else 0
    if len(body) < p + 2:
        return None
    n = body[p + 1]
    q = p + 2 + ((1 + 7 * n) if n else 0) + 1 + 4
    return struct.unpack_from("<I", body, q)[0] if q + 4 <= len(body) else None


def event_sources(objs, event_id, media_ids=()):
    """The sources an event plays, in walk order, each source once:
    [{"id": source id, "type": 2 or 11, "obj": id of the Sound or MusicTrack object, "embedded": id in media_ids}].

    objs is hirc_objects() of the event's bank. The walk:
      - The event (objs[event_id], type 4): body = u8 count, then count u32 LE action ids.
      - Each action id that is in objs with type 3: u16 LE action type at body offset 0, u32 LE target id at body
        offset 2. Only actions whose action type == PLAY_ACTION are followed, in the event's order.
      - Visit the target when it is in objs, its type is in FOLLOW_TYPES and it was not visited yet. One visited set
        holds every object visited during this call.
      - Visiting a type 2 (Sound): its source id is the u32 LE at body offset 5. Add it.
      - Visiting a type 11 (MusicTrack): u32 LE count at body offset 1, then count records of 14 bytes; the source id
        of record k is the u32 LE at body offset 5 + 14 * k + 5. Add each, in record order.
      - Visiting a type in CONTAINER_TYPES: for every byte offset i from 0 to len(body) - 4 (both included), v = the
        u32 LE at offset i; when v != the container's own id, v != its parent (parent_id), v is in objs, objs[v] type
        is in FOLLOW_TYPES and v is not visited, visit v at once (depth-first, before looking at offset i + 1). The
        walk goes down only: following the parent would reach every sibling (all fight tracks of a music switch).
      - Sound and MusicTrack bodies are not scanned for other objects.
    An event id that is not in objs, or whose object is not type 4 -> []."""
    out = []
    seen = set()
    visited = set()
    media = set(media_ids)

    def add(sid, typ, obj):
        if sid in seen:
            return
        seen.add(sid)
        out.append({"id": sid, "type": typ, "obj": obj, "embedded": sid in media})

    def visit(v):
        if v in visited:
            return
        o = objs.get(v)
        if o is None:
            return
        typ = o[0]
        if typ not in FOLLOW_TYPES:
            return
        visited.add(v)
        body = o[1]
        if typ == 2:
            if len(body) >= 9:
                add(struct.unpack("<I", body[5:9])[0], 2, v)
        elif typ == 11:
            count = struct.unpack("<I", body[1:5])[0] if len(body) >= 5 else 0
            for k in range(count):
                if 5 + 14 * k + 9 > len(body):
                    break                                # a cut record list: the records that are there
                sid = struct.unpack("<I", body[5 + 14 * k + 5:5 + 14 * k + 9])[0]
                add(sid, 11, v)
        else:
            parent = parent_id(typ, body)
            for i in range(0, len(body) - 3):
                w = struct.unpack("<I", body[i:i + 4])[0]
                if w == v or w == parent:
                    continue
                if w in objs and objs[w][0] in FOLLOW_TYPES and w not in visited:
                    visit(w)

    ev = objs.get(event_id)
    if ev is None or ev[0] != 4:
        return []
    body = ev[1]
    if len(body) < 1:
        return []
    count = body[0]
    for k in range(count):
        off = 1 + 4 * k
        if off + 4 > len(body):
            break
        action_id = struct.unpack("<I", body[off:off + 4])[0]
        a = objs.get(action_id)
        if a is None or a[0] != 3:
            continue
        abody = a[1]
        if len(abody) < 6:
            continue
        action_type = struct.unpack("<H", abody[0:2])[0]
        if action_type != PLAY_ACTION:
            continue
        visit(struct.unpack("<I", abody[2:6])[0])
    return out


def read_string(raw, p):
    """Unity serialized string at offset p -> (text, next offset). i32 LE length n, n UTF-8 bytes; the next offset
    is p + 4 + n rounded up to a multiple of 4. A length below 0 or past the end of the data -> ValueError."""
    if p < 0 or p + 4 > len(raw):
        raise ValueError("string header at %d is outside the data (%d bytes)" % (p, len(raw)))
    n = struct.unpack("<i", raw[p:p + 4])[0]
    if n < 0 or n > len(raw) - p - 4:
        raise ValueError("string length %d at %d does not fit the data (%d bytes)" % (n, p, len(raw)))
    text = raw[p + 4:p + 4 + n].decode("utf-8")
    return text, (p + 4 + n + 3) & ~3


def audio_table(raw):
    """Raw data of settinggen/audio/audio.asset (a MonoBehaviour) -> {key: event name}, both str.
    Layout: 28 header bytes (game object, enabled, script), then the m_Name string, then the key array, then the
    value array. An array is an i32 LE count followed by that many strings (read_string). Pairs keys[i] with
    values[i]; when the arrays differ in length, the extra items are ignored. A count below 0 or too big for the
    data (a string takes at least 4 bytes) -> ValueError."""
    def read_array(pos):
        if pos + 4 > len(raw):
            raise ValueError("array count at %d is outside the data (%d bytes)" % (pos, len(raw)))
        count = struct.unpack("<i", raw[pos:pos + 4])[0]
        pos += 4
        if count < 0 or count > (len(raw) - pos) // 4:
            raise ValueError("array count %d does not fit the data (%d bytes)" % (count, len(raw)))
        items = []
        for _ in range(count):
            s, pos = read_string(raw, pos)
            items.append(s)
        return items, pos

    pos = 28
    _, pos = read_string(raw, pos)
    keys, pos = read_array(pos)
    values, pos = read_array(pos)
    out = {}
    for i in range(min(len(keys), len(values))):
        out[keys[i]] = values[i]
    return out


def bundle_assets(path):
    """{asset name: bytes} of every TextAsset in a Unity bundle file (UnityPy). m_Script that UnityPy gives as str is
    turned back into bytes with encode("utf-8", "surrogateescape")."""
    import UnityPy
    env = UnityPy.load(path)
    out = {}
    for o in env.objects:
        if o.type.name == "TextAsset":
            d = o.read()
            out[d.m_Name] = _script_bytes(d.m_Script)
    return out


def _script_bytes(s):
    return s.encode("utf-8", "surrogateescape") if isinstance(s, str) else bytes(s)


def bundle_names(path):
    """{asset name: path id} of every TextAsset in a Unity bundle file; the payload is not kept."""
    import UnityPy
    env = UnityPy.load(path)
    out = {}
    for o in env.objects:
        if o.type.name == "TextAsset":
            out[o.read().m_Name] = o.path_id
    return out


def bundle_asset(path, path_id):
    """Bytes of one TextAsset of a Unity bundle file, found by its path id."""
    import UnityPy
    env = UnityPy.load(path)
    for o in env.objects:
        if o.path_id == path_id:
            return _script_bytes(o.read().m_Script)
    return None


class AudioIndex:
    """Where the Wwise banks and streamed .wem files of a game data folder are.

    AudioIndex(data_dir, load_bundle=None): reads nothing yet. load_bundle(path) -> {asset name: bytes}; None means
    the UnityPy readers bundle_names and bundle_asset (a name list, then one asset on demand).
    - Loose files: the files directly in <data_dir>/AutoAudio/Android whose names end in .bnk or .wem (not files in
      its subfolders). Listed on the first lookup, once.
    - Bundles: every file whose name ends in .u anywhere under <data_dir>/wwisedata. They are scanned only when a
      lookup finds nothing among the loose files: then every bundle not scanned yet is scanned, in sorted path
      order, once each for the life of the index. Only the asset names and where they live are kept, never the
      payload. A lookup that hits a bundle asset reads that one asset from its bundle; the last 16 payloads read are
      kept (a custom load_bundle is called again for that bundle).
    - Names compare case-insensitively. Loose files win over bundle assets; among bundles the first in sorted path
      order wins. A missing folder is the same as an empty one.
    - Safe to call from several threads.
    bank(name) -> bytes of "<name>.bnk", or None.
    wem(source_id) -> bytes of "<source_id>.wem" (source_id an int), or None."""

    CACHE_MAX = 16

    def __init__(self, data_dir, load_bundle=None):
        self._data_dir = data_dir
        if load_bundle is None:
            self._scan, self._fetch = bundle_names, lambda path, name, key: bundle_asset(path, key)
        else:
            self._scan = lambda path: {n: n for n in load_bundle(path)}
            self._fetch = lambda path, name, key: load_bundle(path).get(key)
        self._lock = threading.RLock()
        self._loose = None            # lower-case name -> path (names only: the folder holds hundreds of MB)
        self._where = {}              # lower-case asset name -> (bundle path, key of the asset in it)
        self._cache = collections.OrderedDict()   # lower-case asset name -> bytes, least recently used first
        self._read = set()            # bundles scanned (or failed) already
        self.errors = []              # "<bundle>: <error>" of bundles that could not be read

    def _list_loose(self):
        if self._loose is None:
            self._loose = {}
            aa = os.path.join(self._data_dir, "AutoAudio", "Android")
            try:
                names = os.listdir(aa)
            except OSError:
                names = []
            for f in names:
                p = os.path.join(aa, f)
                if f.lower().endswith((".bnk", ".wem")) and os.path.isfile(p):
                    self._loose[f.lower()] = p
        return self._loose

    def _load_bundles(self):
        root = os.path.join(self._data_dir, "wwisedata")
        paths = []
        for dirpath, dirnames, filenames in os.walk(root):
            for f in filenames:
                if f.lower().endswith(".u"):
                    paths.append(os.path.join(dirpath, f))
        for p in sorted(paths):
            if p in self._read:
                continue
            self._read.add(p)
            try:
                names = self._scan(p)
            except Exception as e:                       # one broken bundle must not hide the others
                self.errors.append("%s: %s" % (p, e))
                continue
            for name, key in names.items():
                self._where.setdefault(name.lower(), (p, key))

    def _bundle_get(self, want):
        if want in self._cache:
            self._cache.move_to_end(want)
            return self._cache[want]
        if want not in self._where:
            self._load_bundles()
        hit = self._where.get(want)
        if hit is None:
            return None
        try:
            data = self._fetch(hit[0], want, hit[1])
        except Exception as e:
            self.errors.append("%s: %s" % (hit[0], e))
            return None
        if data is not None:
            self._cache[want] = data
            while len(self._cache) > self.CACHE_MAX:
                self._cache.popitem(last=False)
        return data

    def _get(self, want):
        with self._lock:
            p = self._list_loose().get(want)
            if p:
                try:
                    with open(p, "rb") as fh:
                        return fh.read()
                except OSError:
                    pass
            return self._bundle_get(want)

    def bank(self, name):
        return self._get("{}.bnk".format(name.lower()))

    def wem(self, source_id):
        return self._get("{}.wem".format(source_id))


_part_counter = itertools.count()


def decode(src, out_base, vgmstream, ffmpeg=None, ext=".wem"):
    """Turns an audio file (bytes) into a file a browser plays and returns its path.
    vgmstream and ffmpeg are command prefixes: a str (one program) or a list of str (program and first arguments).
    1. Write src to a temporary input file that ends in ext. Make the folder of out_base when it is missing.
    2. Run vgmstream + ["-o", <part>.wav, input].
    3. With ffmpeg: run ffmpeg + ["-y", "-loglevel", "error", "-i", <part>.wav, "-c:a", "libvorbis", "-q:a", "5",
       <part>.ogg], delete the part .wav, rename the part .ogg to out_base + ".ogg" and return that. Without ffmpeg:
       rename the part .wav to out_base + ".wav" and return that.
    <part> and the input are names that no other call shares: out_base + ".part-<pid>-<thread>-<counter>".
    The final name appears only when its file is complete (a reader that finds it never gets half a file).
    The input file is deleted in every case, also on error. A run that exits non-zero, or that leaves no output file
    -> RuntimeError whose message holds the last 500 characters of that run's stderr; then no .wav, .ogg or .part
    file is left behind. A run that takes more than 60 seconds is stopped -> RuntimeError. Runs use subprocess.run
    with capture_output=True and no shell."""
    tag = "%s.part-%d-%d-%d" % (out_base, os.getpid(), threading.get_ident(), next(_part_counter))
    input_path = tag + ext
    folder = os.path.dirname(out_base)
    if folder:
        os.makedirs(folder, exist_ok=True)

    def stderr_text(r):
        return r.stderr.decode("utf-8", "replace")[-500:]

    def run(cmd):
        try:
            return subprocess.run(cmd, capture_output=True, timeout=DECODE_TIMEOUT)
        except subprocess.TimeoutExpired:
            raise RuntimeError("%s did not finish within %d seconds" % (cmd[0], DECODE_TIMEOUT))
        except OSError as e:                             # the program is missing or cannot start
            raise RuntimeError("%s: %s" % (cmd[0], e))

    wav, ogg = tag + ".wav", tag + ".ogg"
    outputs = (out_base + ".wav", out_base + ".ogg", wav, ogg)
    try:
        for p in outputs[:2]:                            # an old output must not pass as this run's output
            if os.path.exists(p):
                os.remove(p)
        with open(input_path, "wb") as f:
            f.write(src)
        cmd = [vgmstream] if isinstance(vgmstream, str) else list(vgmstream)
        r = run(cmd + ["-o", wav, input_path])
        if r.returncode != 0 or not os.path.exists(wav):
            raise RuntimeError(stderr_text(r))
        if ffmpeg is not None:
            fcmd = [ffmpeg] if isinstance(ffmpeg, str) else list(ffmpeg)
            r = run(fcmd + ["-y", "-loglevel", "error", "-i", wav, "-c:a", "libvorbis", "-q:a", "5", ogg])
            if r.returncode != 0 or not os.path.exists(ogg):
                raise RuntimeError(stderr_text(r))
            os.remove(wav)
            os.replace(ogg, out_base + ".ogg")
            return out_base + ".ogg"
        os.replace(wav, out_base + ".wav")
        return out_base + ".wav"
    except Exception:
        for p in outputs:
            if os.path.exists(p):
                os.remove(p)
        raise
    finally:
        if os.path.exists(input_path):
            os.remove(input_path)
