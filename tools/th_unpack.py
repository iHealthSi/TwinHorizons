"""Twin Horizons unpack tool for a PC: make your PC id, then unpack your game files into one game folder that the PC
tools read. No phone is needed.

You need: an activation code with a PC part, the password of your PC id, and your game files (the full file, update
files, extra files for the PC tools). Needs Python 3.10+ and the `cryptography` package.

Commands:
  id                       make your PC id from a password (asked twice). Send the PC id to the publisher with your
                           name. Your activation code then also opens on a PC with that password, on any PC.
  info FILE...             what each game file is (no code needed)
  unpack FILE... --code CODE --out GAME
                           unpack the given files into the game folder GAME, in any order: the full file, or update
                           files on top of an unpacked folder, and extra files. Files already there and whole are kept.
                           CODE: the activation code, or a text file that holds it. The password is asked for.
  check --game GAME        check every unpacked file against the publisher's signed list

Game folder:
  data/            the game data            game.apk        the game app
  extra/<id>/      one folder per extra file
  release.json     what was unpacked; manifest.json + manifest.sig: the publisher's signed list of the data
"""
from __future__ import annotations
import argparse, base64, datetime, getpass, hashlib, io, json, os, re, shutil, sys, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
try:
    import th_pack as tp  # noqa: E402
except ImportError as e:
    sys.exit('%s\nThis tool needs the cryptography package: %s -m pip install cryptography' % (e, sys.executable))

PUBLISHER = HERE.parent / 'loader' / 'res' / 'raw' / 'publisher.der'
EXTRA_ID = re.compile(r'[a-z][a-z0-9-]{0,31}')
STATE = '.state.json'          # size, mtime and SHA-256 of files this tool wrote: a re-run need not hash them again


def say(*parts):
    print(*parts, flush=True)


# ---------- inputs ----------

def ask_password(prompt, twice=False, file=None):
    if file:
        return Path(file).read_text(encoding='utf8').rstrip('\r\n')
    if sys.stdin is not None and sys.stdin.isatty():
        text = getpass.getpass(prompt + ': ')
        if twice and getpass.getpass('Type it again: ') != text:
            sys.exit('the two passwords differ')
        return text
    try:  # no console (for example a toolset tab): a small window
        import tkinter as tk
        from tkinter import simpledialog
    except ImportError:
        sys.exit('no console to ask for the password: give --password-file')
    root = tk.Tk()
    root.withdraw()
    text = simpledialog.askstring('Twin Horizons', prompt, show='*', parent=root)
    if twice and text is not None and simpledialog.askstring('Twin Horizons', 'Type it again', show='*', parent=root) != text:
        root.destroy()
        sys.exit('the two passwords differ')
    root.destroy()
    if text is None:
        sys.exit('no password given')
    return text


def read_code(value):
    if not value:
        sys.exit('give your activation code with --code (the code, or a text file that holds it)')
    p = Path(value)
    try:
        if len(value) < 400 and p.is_file():
            value = p.read_text(encoding='utf8')
    except OSError:
        pass
    return ''.join(value.split())


def open_keys(a):
    """{key id: content key}, the name inside the code (or 'publisher' with --keys)."""
    if a.keys:
        return tp.load_keys(a.keys), 'publisher'
    code = read_code(a.code)
    if not code.startswith('THA3-') or not tp.code_needs_password(code):
        try:
            tp.open_pc_code(code, '')
        except ValueError as e:
            sys.exit(str(e))
    for attempt in range(3):
        password = ask_password('Password of your PC id', file=a.password_file)
        try:
            return tp.open_pc_code(code, password)
        except ValueError as e:
            if 'wrong password' in str(e) and not a.password_file and attempt < 2:
                say(str(e) + ': try again')
                continue
            sys.exit(str(e))


# ---------- the game files ----------

class Files:
    """Every given game file: its header, and where each of its parts is."""

    def __init__(self, paths, keys, publisher):
        self.keys, self.publisher = keys, publisher
        self.releases, self.extras, self.parts = [], [], {}
        for path in paths:
            info = tp.read_pack(path, check=False)
            info['path'] = path
            (self.extras if info['extra'] else self.releases).append(info)
            for name, (offset, size) in info['entries'].items():
                if name != 'release.thp':
                    self.parts.setdefault(name, (path, offset, size))

    def open(self, name, where=None):
        path, offset, size = where or self.parts[name]
        return tp.Slice(path, offset, size)

    def key(self, name, where=None):
        with self.open(name, where) as f:
            head = f.read(tp.HEADER)
        if len(head) != tp.HEADER or head[:4] != tp.MAGIC:
            sys.exit('%s: damaged game file: download it again' % name)
        if head[4:12] not in self.keys:
            sys.exit('your activation code does not open this game file: ask the publisher for the code of this version')
        return self.keys[head[4:12]]

    def index(self, info, fmt):
        where = (info['path'],) + info['entries']['release.thp']
        buf = io.BytesIO()
        try:
            with self.open('release.thp', where) as f:
                tp.decrypt_stream(self.key('release.thp', where), f, buf)
            index = json.loads(buf.getvalue())
            body_bytes = base64.b64decode(index['body'])
            tp.verify_sig(self.publisher, body_bytes, base64.b64decode(index['signature']))
        except SystemExit:
            raise
        except Exception:
            sys.exit('%s: damaged, or not from the publisher: download it again' % info['path'])
        if index.get('format') != fmt:
            sys.exit('%s: not the expected kind of game file' % info['path'])
        return json.loads(body_bytes)

    def read_part(self, name, size, sha256):
        """One part in memory (at most 180 MiB), checked against the signed size and SHA-256. In memory, not as a
        temp file: a virus scanner would open a temp archive and scan every member."""
        buf = io.BytesIO()
        try:
            with self.open(name) as f:
                got = tp.decrypt_stream(self.key(name), f, buf)
        except SystemExit:
            raise
        except Exception:
            sys.exit('%s: damaged game file: download it again' % name)
        if got != (size, sha256):
            sys.exit('%s: differs from the signed list: download it again' % name)
        buf.seek(0)
        return buf

    def extract(self, name, size, sha256, out):
        """Write one part, checked against the signed size and SHA-256, to out (via out.part)."""
        tmp = out.with_name(out.name + '.part')
        out.parent.mkdir(parents=True, exist_ok=True)
        try:
            with self.open(name) as f, open(tmp, 'wb') as o:
                got = tp.decrypt_stream(self.key(name), f, o)
        except SystemExit:
            tmp.unlink(missing_ok=True)
            raise
        except Exception:
            tmp.unlink(missing_ok=True)
            sys.exit('%s: damaged game file: download it again' % name)
        if got != (size, sha256):
            tmp.unlink(missing_ok=True)
            sys.exit('%s: differs from the signed list: download it again' % name)
        os.replace(tmp, out)


WINDOWS_RESERVED = {'CON', 'PRN', 'AUX', 'NUL'} | {'%s%d' % (n, i) for n in ('COM', 'LPT') for i in range(1, 10)}


def safe_parts(path):
    parts = path.split('/')
    if (not path or path.startswith('/') or '\\' in path or ':' in path or any(ord(c) < 32 for c in path)
            or any(p in ('', '.', '..') for p in parts)
            or any(p[-1] in (' ', '.') or p.split('.', 1)[0].upper() in WINDOWS_RESERVED for p in parts)):
        sys.exit('unsafe path in the signed list: %r' % path)
    return parts


def write_member(z, member, target, sha256):
    tmp = target.with_name(target.name + '.part')
    target.parent.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256()
    with z.open(member) as src, open(tmp, 'wb') as dst:
        for block in iter(lambda: src.read(1 << 20), b''):
            h.update(block)
            dst.write(block)
    if h.hexdigest() != sha256:
        tmp.unlink(missing_ok=True)
        sys.exit('%s: differs from the signed list' % member)
    os.replace(tmp, target)


class State:
    def __init__(self, game):
        self.path = game / STATE
        try:
            self.rows = json.loads(self.path.read_text(encoding='utf8'))
        except (OSError, ValueError):
            self.rows = {}

    def same(self, rel, file, size, sha256):
        """True when file is whole: same size and SHA-256 (hashed only when this tool did not write it as it is)."""
        try:
            st = file.stat()
        except OSError:
            return False
        if st.st_size != size:
            return False
        row = self.rows.get(rel)
        if row and row == [st.st_size, st.st_mtime_ns, sha256]:
            return True
        if tp.sha_file(file) != sha256:
            return False
        self.note(rel, file, sha256)
        return True

    def note(self, rel, file, sha256):
        st = file.stat()
        self.rows[rel] = [st.st_size, st.st_mtime_ns, sha256]

    def save(self):
        tmp = self.path.with_name(self.path.name + '.tmp')
        tmp.write_text(json.dumps(self.rows, separators=(',', ':')), encoding='utf8')
        os.replace(tmp, self.path)


# ---------- unpack ----------

def unpack_release(files, game, state, force):
    newest = max(files.releases, key=lambda r: r['sequence'])
    body = files.index(newest, 'twin-horizons-release')
    manifest_bytes, signature = base64.b64decode(body['manifest']), base64.b64decode(body['manifestSignature'])
    try:
        tp.verify_sig(files.publisher, manifest_bytes, signature)
    except Exception:
        sys.exit('the data list is not from the publisher: download the game file again')
    manifest = json.loads(manifest_bytes)
    old = read_json(game / 'release.json')
    if old and old.get('sequence', 0) > body['sequence'] and not force:
        sys.exit('the game folder holds a newer version (%s) than these files (%s): nothing changed (--force to go back)'
                 % (old.get('release'), body['release']))
    say('version %s (%d data files)' % (body['release'], len(manifest['files'])))
    data = game / 'data'
    need = {}
    for row in manifest['files']:
        file = data.joinpath(*safe_parts(row['path']))
        if not state.same('data/' + row['path'], file, row['size'], row['sha256']):
            need.setdefault(row['pack'], []).append(row)
    packs = {p['id']: p for p in manifest['packs']}
    missing = sorted(pid for pid in need if pid + '.thp' not in files.parts)
    if missing:
        sys.exit('%d parts of the data are not in the given files (and not in the game folder yet): give the full '
                 'file too' % len(missing))
    say('kept %d files; %d files to unpack from %d parts' % (len(manifest['files']) - sum(map(len, need.values())),
                                                           sum(map(len, need.values())), len(need)))
    for n, (pid, rows) in enumerate(sorted(need.items()), 1):
        p = packs.get(pid) or sys.exit('the signed list names an unknown part %s' % pid)
        with zipfile.ZipFile(files.read_part(pid + '.thp', p['size'], p['sha256'])) as zf:
            for row in rows:
                target = data.joinpath(*safe_parts(row['path']))
                try:
                    write_member(zf, row['path'], target, row['sha256'])
                except KeyError:
                    sys.exit('%s: not in its part' % row['path'])
                state.note('data/' + row['path'], target, row['sha256'])
        state.save()
        say('  part %d/%d: %d files' % (n, len(need), len(rows)))
    removed = 0
    for path in manifest.get('remove', []):
        file = data.joinpath(*safe_parts(path))
        if file.is_file():
            file.unlink()
            state.rows.pop('data/' + path, None)
            removed += 1
    g = body['game']
    apk = game / 'game.apk'
    if not state.same('game.apk', apk, g['size'], g['sha256']):
        if g['file'] in files.parts:
            files.extract(g['file'], g['size'], g['sha256'], apk)
            state.note('game.apk', apk, g['sha256'])
            say('game app written')
        else:
            have = tp.sha_file(apk) if apk.is_file() else ''
            delta = next((d for d in body.get('apkDeltas', []) if d['sourceSha256'] == have and d['file'] in files.parts), None)
            if delta:   # an update file carries the game app as a delta from the one unpacked before
                tmp = apk.with_name('game.apk.delta')
                try:
                    files.extract(delta['file'], delta['size'], delta['sha256'], tmp)
                    try:
                        data_new = tp.apply_delta(apk, tmp.read_bytes())
                    except ValueError:
                        sys.exit('%s: the game app delta does not fit: download the full file' % delta['file'])
                    if len(data_new) != g['size'] or hashlib.sha256(data_new).hexdigest() != g['sha256']:
                        sys.exit('the rebuilt game app differs from the signed list: download the full file')
                    part = apk.with_name('game.apk.part')
                    part.write_bytes(data_new)
                    os.replace(part, apk)
                finally:
                    tmp.unlink(missing_ok=True)
                state.note('game.apk', apk, g['sha256'])
                say('game app rebuilt from the update')
            else:
                say('note: the game app of this version is not in the given files (the full file has it)')
    state.save()
    (game / 'manifest.json').write_bytes(manifest_bytes)
    (game / 'manifest.sig').write_bytes(signature)
    return body, removed


def unpack_extra(files, info, game, state):
    body = files.index(info, 'twin-horizons-extra')
    eid = body.get('extra', '')
    if not EXTRA_ID.fullmatch(eid):
        sys.exit('%s: bad extra id' % info['path'])
    target, new, old = game / 'extra' / eid, game / 'extra' / ('.%s.new' % eid), game / 'extra' / ('.%s.old' % eid)
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir(parents=True)
    listed = {}
    for p in body['packs']:
        if p['file'] not in info['entries']:
            sys.exit('%s: a part of this extra file is missing: download it again' % info['path'])
        files.parts[p['file']] = (info['path'],) + info['entries'][p['file']]
        with zipfile.ZipFile(files.read_part(p['file'], p['size'], p['sha256'])) as zf:
            for path, sha256 in p['files'].items():
                write_member(zf, path, new.joinpath(*safe_parts(path)), sha256)
                listed[path] = sha256
    (new / '.extra.json').write_text(json.dumps({'extra': eid, 'label': body.get('label', ''), 'files': listed},
                                                indent=1), encoding='utf8')
    shutil.rmtree(old, ignore_errors=True)
    if target.exists():
        os.replace(target, old)
    os.replace(new, target)
    shutil.rmtree(old, ignore_errors=True)
    say('extra "%s" (%s): %d files in %s' % (eid, body.get('label', ''), len(listed), target))


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf8'))
    except (OSError, ValueError):
        return None


def cmd_unpack(a):
    paths = [Path(p) for p in a.files]
    for p in paths:
        if not p.is_file():
            sys.exit('%s: not found' % p)
    keys, name = open_keys(a)
    files = Files(paths, keys, Path(a.publisher).read_bytes())
    game = Path(a.out)
    game.mkdir(parents=True, exist_ok=True)
    state = State(game)
    if files.releases:
        body, removed = unpack_release(files, game, state, a.force)
        (game / 'release.json').write_text(json.dumps({
            'release': body['release'], 'sequence': body['sequence'], 'name': name,
            'game': {k: body['game'].get(k) for k in ('sha256', 'versionCode', 'label')},
            'unpacked': datetime.datetime.now().isoformat(timespec='seconds')}, indent=1), encoding='utf8')
        say('data ready: %s (%d old files removed)' % (game / 'data', removed))
    elif not (game / 'release.json').is_file():
        say('note: no full file given and the game folder has no game data yet')
    for info in files.extras:
        unpack_extra(files, info, game, state)
    say('done: %s' % game)


def cmd_check(a):
    game = Path(a.game)
    manifest_bytes, signature = (game / 'manifest.json').read_bytes(), (game / 'manifest.sig').read_bytes()
    try:
        tp.verify_sig(Path(a.publisher).read_bytes(), manifest_bytes, signature)
    except Exception:
        sys.exit('manifest.json is not the publisher\'s signed list')
    bad = []
    rows = json.loads(manifest_bytes)['files']
    for row in rows:
        file = game / 'data' / Path(*safe_parts(row['path']))
        if not file.is_file() or file.stat().st_size != row['size'] or tp.sha_file(file) != row['sha256']:
            bad.append(row['path'])
    for listing in sorted((game / 'extra').glob('*/.extra.json')):
        for path, sha256 in json.loads(listing.read_text(encoding='utf8'))['files'].items():
            file = listing.parent / Path(*safe_parts(path))
            if not file.is_file() or tp.sha_file(file) != sha256:
                bad.append('extra/%s/%s' % (listing.parent.name, path))
    for path in bad[:20]:
        say('differs or missing: ' + path)
    say('%d data files checked, %d differ or are missing' % (len(rows), len(bad)))
    return 1 if bad else 0


def cmd_info(a):
    for p in a.files:
        info = tp.read_pack(p, check=False)
        kind = 'extra file' if info['extra'] else ('update file' if info['update'] else 'full file')
        say('%s: %s, %s%s, %d parts' % (p, kind, info['release'], '' if info['extra'] else ' (sequence %d)' % info['sequence'],
                                       len(info['entries']) - 1))


def cmd_id(a):
    say('Your PC id comes from a password. Use one you do not use anywhere else, at least 8 characters.')
    say('You need the same password every time you unpack. A lost password means a new PC id and a new code.')
    password = ask_password('New password for your PC id', twice=True, file=a.password_file)
    if len(password) < 8:
        sys.exit('the password needs at least 8 characters')
    say('')
    say('Your PC id (send it to the publisher, with your name):')
    say(tp.make_pc_id(password))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--publisher', default=str(PUBLISHER), help=argparse.SUPPRESS)
    common.add_argument('--password-file', help='read the password from this file (for scripts)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('id', parents=[common])
    s = sub.add_parser('info', parents=[common]); s.add_argument('files', nargs='+')
    s = sub.add_parser('unpack', parents=[common])
    s.add_argument('files', nargs='+'); s.add_argument('--out', required=True)
    s.add_argument('--code'); s.add_argument('--keys', help=argparse.SUPPRESS)  # the publisher's key folder
    s.add_argument('--force', action='store_true', help='allow going back to an older version')
    s = sub.add_parser('check', parents=[common]); s.add_argument('--game', required=True)
    a = ap.parse_args(argv)
    return {'id': cmd_id, 'info': cmd_info, 'unpack': cmd_unpack, 'check': cmd_check}[a.cmd](a) or 0


if __name__ == '__main__':
    sys.exit(main())
