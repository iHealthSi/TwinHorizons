"""Twin Horizons save tool for a PC: back the phone's save up, put a stored save on the phone, wipe it.

The save is one file in the game's private storage: files/<server folder>/data/state.json, with copies in
files/<server folder>/data/backups/ (state-YYYYMMDD.json: the game's daily copies; before-*.json and broken-*.json:
copies made by Manage saves). The tool finds the server folder on the phone (the game makes it at its first start). The tool reads and writes them with `adb shell run-as app.twinhorizons.game`, so it needs
USB debugging on the phone. On the phone itself, Manage saves (on the start screen) does the same without a PC.

Commands:
  status                can the tool reach the save, is there one; and the saves on the PC
  list                  the saves on the PC
  backup [--label L]    copy the phone's save and its copies to the PC. The game may run.
  push <save>           put a PC save on the phone. <save>: a folder name from `list`, a part of one, or a .json file
  wipe                  remove the save on the phone; the game makes a new one at its next start

push and wipe stop the game first and always back the phone's save up to the PC before they change it.
Saves on the PC: <store>/<time>[-label]/state.json (+ info.json, phone-copies/).
"""
from __future__ import annotations
import argparse, hashlib, json, os, re, shlex, subprocess, sys, time
from pathlib import Path

PACKAGE = 'app.twinhorizons.game'
DATA_DIR = re.compile(r'files/[A-Za-z0-9._-]+/data')   # relative to the app's private folder, where run-as starts
DAILY = re.compile(r'state-\d{8}\.json')
SAFE_NAME = re.compile(r'[A-Za-z0-9._-]+')
TEMP = '/data/local/tmp/th-save-in-%d-%d.json' % (os.getpid(), time.time_ns())
sha = lambda b: hashlib.sha256(b).hexdigest()


class Phone:
    def __init__(self, adb, package, serial=None):
        self.adb, self.package, self.serial = adb, package, serial
        self._data = None

    # The save folder on the phone, found at first use (check() finds it early).
    data = property(lambda self: self._data or self.locate())
    save = property(lambda self: self.data + '/state.json')
    copies_dir = property(lambda self: self.data + '/backups')

    def run(self, *args, binary=False):
        route = ['-s', self.serial] if self.serial else []
        try:
            r = subprocess.run([self.adb, *route, *args], capture_output=True, timeout=120)
        except FileNotFoundError:
            sys.exit('adb not found: %s (give its path with --adb)' % self.adb)
        out = r.stdout if binary else r.stdout.decode('utf8', 'replace').replace('\r\n', '\n')
        return r.returncode, out, r.stderr.decode('utf8', 'replace')

    def app(self, command):
        """Run a shell command as the game, inside its private folder."""
        code, out, err = self.run('shell', 'run-as %s sh -c %s; echo __rc=$?' % (self.package, shlex.quote(command)))
        m = re.search(r'__rc=(\d+)\s*$', out)
        return (int(m.group(1)) if m else 1), (out[:m.start()] if m else out + err)

    def check(self):
        code, out, err = self.run('get-state')
        if code or 'device' not in out:
            sys.exit('no phone on adb (%s). Turn on USB debugging and allow this PC.' % (out + err).strip())
        code, out, _ = self.run('shell', 'pm path ' + self.package)
        if 'package:' not in out:
            sys.exit(self.package + ' is not installed on the phone')
        code, out = self.app('echo ok')
        if code or 'ok' not in out:
            sys.exit('the tool cannot reach the save: %s\nUse Manage saves on the phone instead.' % out.strip())
        self.locate()

    def locate(self):
        """Find files/<server folder>/data. One such folder: it. Several: the one that holds the save."""
        code, out = self.app('ls -d files/*/data 2>/dev/null')
        found = [d for d in out.split() if DATA_DIR.fullmatch(d)]
        if len(found) > 1:
            found = [d for d in found if self.app('test -f %s/state.json && echo yes || echo no' % d)[1].strip() == 'yes']
        if len(found) != 1:
            sys.exit("cannot find the game's save folder on the phone (%s). Start the game once, then try again."
                     % (', '.join(found) or 'none found'))
        self._data = found[0]
        return self._data

    def has_save(self):
        # A failed adb call must not look like "no save": push and wipe go ahead on that answer.
        out = self.app('test -f %s && echo yes || echo no' % self.save)[1].strip()
        if out not in ('yes', 'no'):
            sys.exit('cannot tell whether the phone has a save (raw output: %r): stopped, nothing changed' % out)
        return out == 'yes'

    def read(self, path):
        code, out, err = self.run('exec-out', 'run-as', self.package, 'cat', path, binary=True)
        if code:
            sys.exit('cannot read %s: %s' % (path, err))
        return out

    def copies(self):
        # A failed listing must not look like "no copies": push and wipe delete daily copies next.
        code, out = self.app('if [ -d %s ]; then ls %s; else echo __none; fi' % (self.copies_dir, self.copies_dir))
        if code == 0 and out.strip() == '__none':
            return []
        names = out.split()
        if code or '__none' in names or any(not SAFE_NAME.fullmatch(n) for n in names):
            sys.exit('cannot list the save copies on the phone (raw output: %r): stopped, nothing changed' % out)
        return [n for n in names if n.endswith('.json')]

    def stop(self):
        self.run('shell', 'am', 'force-stop', self.package)
        time.sleep(1)

    def model(self):
        return self.run('shell', 'getprop', 'ro.product.model')[1].strip()


def saves(store):
    rows = []
    for folder in sorted(p for p in store.iterdir() if (p / 'state.json').is_file()) if store.is_dir() else []:
        body = (folder / 'state.json').read_bytes()
        try:
            info = json.loads((folder / 'info.json').read_text(encoding='utf8')) if (folder / 'info.json').is_file() else {}
            if not isinstance(info, dict):
                raise ValueError('not an object')
        except (ValueError, OSError):
            print('warning: skipping %s: info.json is not valid JSON' % folder.name, file=sys.stderr)
            continue
        rows.append({'name': folder.name, 'bytes': len(body), 'sha256': sha(body), 'label': info.get('label', ''),
                     'path': folder / 'state.json'})
    return rows


def show(rows):
    if not rows:
        print('  (none)')
    for r in rows:
        print('  %-42s %9d bytes  %s  %s' % (r['name'], r['bytes'], r['sha256'][:12], r['label']))


def looks_like_a_save(body):
    try:
        return isinstance(json.loads(body.decode('utf8')), dict)
    except (UnicodeDecodeError, ValueError):
        return False


def new_folder(store, label):
    label = re.sub(r'[^A-Za-z0-9_-]+', '-', label or '').strip('-')
    folder = store / (time.strftime('%Y%m%d-%H%M%S') + ('-' + label if label else ''))
    while folder.exists():  # two backups in one second
        folder = folder.with_name(folder.name + '-b')
    folder.mkdir(parents=True)
    return folder, label


def add_copies(phone, folder):
    """Copy the phone's save copies that folder does not hold yet. Returns (how many were added, all stored copies).
    A copy rewritten under the same name is kept next to the old one as <name>-<sha8>.json."""
    info_path = folder / 'info.json'
    info = json.loads(info_path.read_text(encoding='utf8')) if info_path.is_file() else {}
    stored = dict(info.get('phoneCopies') or {})
    added = 0
    for name in phone.copies():
        copy = phone.read(phone.copies_dir + '/' + name)
        if sha(copy) in stored.values():
            continue
        target = name if name not in stored else '%s-%s.json' % (name[:-5], sha(copy)[:8])
        (folder / 'phone-copies').mkdir(exist_ok=True)
        (folder / 'phone-copies' / target).write_bytes(copy)
        stored[target] = sha(copy)
        added += 1
    if added:
        info['phoneCopies'] = stored
        info_path.write_text(json.dumps(info, indent=2) + '\n', encoding='utf8')
    return added, stored


def backup(phone, store, label, why=''):
    """Copy the phone's save and its copies to the PC. Returns the folder, or None when the phone has neither."""
    info = {'when': time.strftime('%Y-%m-%d %H:%M:%S'), 'reason': why, 'phone': phone.model(), 'package': phone.package}
    if not phone.has_save():
        print('the phone has no save: nothing to back up')
        if not phone.copies():
            return None
        folder, info['label'] = new_folder(store, (label or '') + '-copies-only')
        (folder / 'info.json').write_text(json.dumps(info, indent=2) + '\n', encoding='utf8')
        print('save copies only: %s, added %d copies' % (folder, add_copies(phone, folder)[0]))
        return folder
    body = phone.read(phone.save)
    if not looks_like_a_save(body):
        print('warning: the save on the phone is not a JSON object (%d bytes); it is backed up as it is' % len(body))
    same = [r for r in saves(store) if r['sha256'] == sha(body)]
    if same:
        folder = same[-1]['path'].parent
        added = add_copies(phone, folder)[0]
        print('the phone\'s save is already on the PC as %s, added %d copies' % (folder.name, added))
        return folder
    folder, info['label'] = new_folder(store, label)
    (folder / 'state.json').write_bytes(body)
    info.update({'bytes': len(body), 'sha256': sha(body), 'phoneCopies': {}})
    (folder / 'info.json').write_text(json.dumps(info, indent=2) + '\n', encoding='utf8')
    stored = add_copies(phone, folder)[1]
    assert (folder / 'state.json').read_bytes() == body
    print('backed up: %s (%d bytes, sha256 %s, %d copies)' % (folder, len(body), sha(body)[:12], len(stored)))
    return folder


def remove_daily(phone):
    """Remove the daily copies of the replaced save (they are on the PC now), so the game never mixes two saves."""
    names = [n for n in phone.copies() if DAILY.fullmatch(n)]
    if not names:
        return
    code, out = phone.app(' && '.join('rm -f %s/%s' % (phone.copies_dir, n) for n in names))
    if code:
        sys.exit('could not remove the old daily copies on the phone: ' + out)


def cmd_status(a, phone):
    phone.check()
    if phone.has_save():
        body = phone.read(phone.save)
        known = [r['name'] for r in saves(a.store) if r['sha256'] == sha(body)]
        print('phone (%s): save of %d bytes, sha256 %s, %s' % (phone.model(), len(body), sha(body)[:12],
              'on the PC as ' + known[-1] if known else 'NOT on the PC yet'))
    else:
        print('phone (%s): no save; the game makes a new one at its next start' % phone.model())
    print('save copies on the phone: %d' % len(phone.copies()))
    print('saves on the PC (%s):' % a.store)
    show(saves(a.store))


def cmd_list(a, phone):
    print('saves on the PC (%s):' % a.store)
    show(saves(a.store))


def cmd_backup(a, phone):
    phone.check()
    backup(phone, a.store, a.label)


def pick(a):
    path = Path(a.save)
    if path.is_file():
        return path
    rows = saves(a.store)
    hits = [r for r in rows if r['name'] == a.save] or [r for r in rows if a.save in r['name'] or a.save == r['label']]
    if len(hits) != 1:
        print('saves on the PC:'); show(rows)
        sys.exit('"%s" names %d saves: give one folder name' % (a.save, len(hits)))
    return hits[0]['path']


def cmd_push(a, phone):
    source = pick(a)
    body = source.read_bytes()
    if not looks_like_a_save(body):
        sys.exit('%s is not a JSON object: not a save of this game' % source)
    phone.check()
    phone.stop()
    previous = backup(phone, a.store, 'before-push', why='before push of ' + source.parent.name)
    try:
        code, out, err = phone.run('push', str(source), TEMP)
        if code:
            sys.exit('adb push failed: ' + out + err)
        # Copy as the game, then rename: the game never sees a half-written file.
        code, out = phone.app('mkdir -p %s && cp %s %s.pc && mv %s.pc %s' % (phone.data, TEMP, phone.save, phone.save, phone.save))
    finally:
        phone.run('shell', 'rm', '-f', TEMP)   # the plaintext save must not stay in the shared temp folder
    if code:
        sys.exit('could not write the save on the phone: ' + out)
    kept = 'the earlier save is in %s' % previous if previous else 'there was no earlier save on the phone'
    if phone.read(phone.save) != body:
        sys.exit('the save on the phone differs from %s after the copy; %s' % (source, kept))
    remove_daily(phone)
    print('on the phone now: %s (%d bytes, sha256 %s); %s. Start the game.' % (source, len(body), sha(body)[:12], kept))


def cmd_wipe(a, phone):
    phone.check()
    phone.stop()
    backup(phone, a.store, 'before-wipe', why='before wipe')
    code, out = phone.app('rm -f %s' % phone.save)
    if code or phone.has_save():
        sys.exit('could not remove the save on the phone: ' + out)
    remove_daily(phone)
    print('the phone has no save now. The game makes a new one at its next start.')


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--adb', default=os.environ.get('TH_ADB') or 'adb', help='path of adb (default: TH_ADB, else adb on PATH)')
    p.add_argument('--serial', help='adb device serial, when more than one device is connected')
    p.add_argument('--package', default=PACKAGE, help=argparse.SUPPRESS)
    p.add_argument('--store', type=Path, default=Path(os.environ.get('TH_SAVES') or 'saves'),
                   help='folder of the saves on the PC (default: TH_SAVES, else ./saves)')
    sub = p.add_subparsers(dest='command', required=True)
    sub.add_parser('status').set_defaults(run=cmd_status)
    sub.add_parser('list').set_defaults(run=cmd_list)
    s = sub.add_parser('backup'); s.add_argument('--label', default=''); s.set_defaults(run=cmd_backup)
    s = sub.add_parser('push'); s.add_argument('save'); s.set_defaults(run=cmd_push)
    sub.add_parser('wipe').set_defaults(run=cmd_wipe)
    a = p.parse_args(argv)
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+', a.package):
        sys.exit('not an Android package name: %r' % a.package)
    a.run(a, Phone(a.adb, a.package, a.serial))


if __name__ == '__main__':
    main()
