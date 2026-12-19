"""Checks of th_save.py that need no phone, no adb and no APK. Plain python, no pytest:

    python tools/test_th_save.py

The adb program is replaced by FakeAdb, which answers the commands that th_save.py sends
(it keeps the private folder of the app in memory). Every run uses a temp --store folder.
FakeAdb notes, at each change of the phone's data, whether the store already held the save and
every save copy that the phone had at that moment.
"""
import contextlib, io, json, re, shlex, subprocess, sys, tempfile, traceback
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import th_save as st

DATA = 'files/server/data'
SAVE, COPIES = DATA + '/state.json', DATA + '/backups'

S1, S2, S3 = b'{"players": {"a": 1}}\n', b'{"players": {"b": 2}}\n', b'{"players": {"c": 3}}\n'
D1, D2 = b'{"players": {"d": 4}}\n', b'{"players": {"e": 5}}\n'
B1, K1 = b'{"players": {"f": 6}}\n', b'{"players": {"g": 7}}\n'
DAY1, DAY2 = 'state-20261201.json', 'state-20261202.json'
BEFORE, BROKEN = 'before-push-20261201-000000.json', 'broken-20261130-120000.json'


class FakeAdb:
    """Stands in for subprocess.run([adb, ...]). The phone: one save, some save copies, a temp file."""

    def __init__(self, save=None, copies=None, store=None):
        self.save, self.copies, self.temp, self.store = save, dict(copies or {}), None, store
        self.calls, self.events, self.backed_up, self.serials, self.app_commands = [], [], [], [], []
        self.debuggable, self.probe_garbage, self.extra_names = True, False, []
        self.data_dirs = None  # None: only DATA
        self.list_fails, self.read_fails, self.push_fails, self.corrupt_after_copy = False, set(), False, False

    # -- what the store holds -------------------------------------------------------------------
    def store_holds_phone(self):
        if not self.store.is_dir():
            return self.save is None and not self.copies
        saves = [p.read_bytes() for p in self.store.rglob('state.json')]
        kept = [p.read_bytes() for p in self.store.rglob('*.json') if p.parent.name == 'phone-copies']
        return (self.save is None or self.save in saves) and all(d in kept for d in self.copies.values())

    def change(self, what):
        self.events.append(what)
        self.backed_up.append(self.store_holds_phone())

    # -- the adb program ------------------------------------------------------------------------
    def __call__(self, argv, capture_output=True, timeout=None, **kw):
        argv = list(argv)
        if argv[1:2] == ['-s']:
            self.serials.append(argv[2])
            del argv[1:3]
        self.calls.append(list(argv[1:]))
        code, out, err = self.answer(list(argv[1:]))
        return subprocess.CompletedProcess(argv, code, out if isinstance(out, bytes) else out.encode(), err.encode())

    def answer(self, a):
        if a == ['get-state']:
            return 0, 'device\n', ''
        if a[0] == 'shell' and a[1].startswith('pm path'):
            return 0, 'package:/data/app/x/base.apk\n', ''
        if a[:3] == ['shell', 'am', 'force-stop']:
            self.events.append('stop')
            return 0, '', ''
        if a[:3] == ['shell', 'getprop', 'ro.product.model']:
            return 0, 'Test phone\r\n', ''
        if a[:3] == ['shell', 'rm', '-f']:
            self.temp = None
            return 0, '', ''
        if a[0] == 'push':
            if self.push_fails:
                return 1, '', 'adb: error: failed to copy'
            self.change('adb-push')
            self.temp = Path(a[1]).read_bytes()
            return 0, 'pushed\n', ''
        if a[:3] == ['exec-out', 'run-as', st.PACKAGE] and a[3] == 'cat':
            path = a[4]
            if path in self.read_fails:
                return 1, b'', 'cat: error'
            if path == SAVE and self.save is not None:
                return 0, self.save, ''
            if path.startswith(COPIES + '/') and path.rsplit('/', 1)[1] in self.copies:
                return 0, self.copies[path.rsplit('/', 1)[1]], ''
            return 1, b'', 'cat: %s: No such file' % path
        if a[0] == 'shell' and a[1].startswith('run-as '):
            m = re.fullmatch(r'run-as (\S+) sh -c (.*); echo __rc=\$\?', a[1], re.S)
            assert m, a
            package, quoted = m.groups()
            command = shlex.split(quoted)
            assert len(command) == 1 and quoted == shlex.quote(command[0]), a   # one shlex-quoted word
            if not self.debuggable:
                return 1, 'run-as: package not debuggable: ' + package + '\n', ''
            self.app_commands.append(command[0])
            return 0, self.app(command[0]), ''
        raise AssertionError('unexpected adb call: %r' % (a,))

    def app(self, cmd):
        if cmd == 'echo ok':
            return 'ok\n__rc=0\n'
        if cmd == 'ls -d files/*/data 2>/dev/null':
            dirs = [DATA] if self.data_dirs is None else self.data_dirs
            return '\n'.join(dirs) + '\n__rc=%d\n' % (0 if dirs else 1)
        m = re.fullmatch(r'test -f (files/[^/]+/data)/state\.json && echo yes \|\| echo no', cmd)
        if m and m.group(1) != DATA:
            return 'no\n__rc=0\n'
        if cmd == 'test -f %s && echo yes || echo no' % SAVE:
            if self.probe_garbage:
                return 'run-as: Could not set capabilities\n__rc=0\n'
            return ('yes' if self.save is not None else 'no') + '\n__rc=0\n'
        if cmd == 'if [ -d %s ]; then ls %s; else echo __none; fi' % (COPIES, COPIES):
            if self.list_fails:
                return 'ls: error\n__rc=1\n'
            names = sorted(self.copies) + self.extra_names
            return ('\n'.join(names) if names else '__none') + '\n__rc=0\n'
        if cmd == 'mkdir -p %s && cp %s %s.pc && mv %s.pc %s' % (DATA, st.TEMP, SAVE, SAVE, SAVE):
            self.change('copy-save')
            self.save = (self.temp + b'x') if self.corrupt_after_copy else self.temp
            return '__rc=0\n'
        if cmd == 'rm -f %s' % SAVE:
            self.change('remove-save')
            self.save = None
            return '__rc=0\n'
        parts = cmd.split(' && ')
        if all(re.fullmatch(r'rm -f %s/(state-\d{8}\.json)' % re.escape(COPIES), p) for p in parts):
            self.change('remove-daily')
            for p in parts:
                self.copies.pop(p.rsplit('/', 1)[1], None)
            return '__rc=0\n'
        raise AssertionError('unexpected app command: %r' % cmd)

    def changed(self):
        return [e for e in self.events if e in ('adb-push', 'copy-save', 'remove-save', 'remove-daily')]


def run(adb, store, *argv):
    """Run th_save.main with the fake adb. Returns (stdout, stderr, exit message or None)."""
    adb.store = store
    out, err, message = io.StringIO(), io.StringIO(), None
    with mock.patch.object(st.subprocess, 'run', adb), mock.patch.object(st.time, 'sleep', lambda s: None), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            st.main(['--store', str(store), *argv])
        except SystemExit as e:
            message = str(e.code)
    return out.getvalue(), err.getvalue(), message


def stored(store):
    return sorted(p.name for p in store.iterdir()) if store.is_dir() else []


def kept_copies(store):
    return sorted(p.read_bytes() for p in store.rglob('*.json') if p.parent.name == 'phone-copies')


def test_list_status_backup_do_not_change_the_phone():
    with tempfile.TemporaryDirectory() as tmp:
        store = Path(tmp) / 'saves'
        adb = FakeAdb(S1, {DAY1: D1})
        out, err, msg = run(adb, store, 'list')
        assert msg is None and adb.calls == [] and not store.exists(), (msg, adb.calls)
        out, err, msg = run(adb, store, 'status')
        assert msg is None and 'NOT on the PC yet' in out and 'copies on the phone: 1' in out, (msg, out)
        assert adb.changed() == [] and 'stop' not in adb.events and not store.exists()
        out, err, msg = run(adb, store, 'backup', '--label', 'chapter 3 / boss')
        assert msg is None and adb.changed() == [] and 'stop' not in adb.events, (msg, adb.events)
        rows = st.saves(store)
        assert len(rows) == 1 and rows[0]['name'].endswith('-chapter-3-boss') and rows[0]['sha256'] == st.sha(S1)
        folder = rows[0]['path'].parent
        assert (folder / 'phone-copies' / DAY1).read_bytes() == D1
        assert json.loads((folder / 'info.json').read_text(encoding='utf8'))['phoneCopies'] == {DAY1: st.sha(D1)}
        assert adb.save == S1 and adb.copies == {DAY1: D1}
        out, err, msg = run(adb, store, 'status')
        assert 'on the PC as' in out and adb.changed() == []
    return 'list, status and backup change nothing on the phone; backup stores the save and the copies'


def test_backup_of_same_save_reuses_the_folder():
    with tempfile.TemporaryDirectory() as tmp:
        store = Path(tmp) / 'saves'
        adb = FakeAdb(S1, {DAY1: D1})
        run(adb, store, 'backup')
        out, err, msg = run(adb, store, 'backup')
        assert msg is None and 'already on the PC' in out and 'added 0 copies' in out and len(st.saves(store)) == 1, out
        adb.copies[DAY2] = D2
        out, err, msg = run(adb, store, 'backup', '--label', 'again')
        assert 'added 1 copies' in out and len(st.saves(store)) == 1, out
        assert kept_copies(store) == sorted([D1, D2])
    return 'a backup of a save the store holds reuses its folder and adds only the new copies'


def test_backup_stores_only_json_copies():
    with tempfile.TemporaryDirectory() as tmp:
        store = Path(tmp) / 'saves'
        adb = FakeAdb(S1, {DAY1: D1})
        adb.extra_names = ['notes.txt']
        out, err, msg = run(adb, store, 'backup')
        assert msg is None and kept_copies(store) == [D1], (msg, out)
        assert not any(p.name == 'notes.txt' for p in store.rglob('*'))
        adb = FakeAdb(S1, {DAY1: D1})
        adb.extra_names = ['$(touch_x).json']
        out, err, msg = run(adb, store, 'backup')
        assert msg and 'cannot list' in msg and adb.changed() == [], msg
    return 'only *.json names are copies; a name outside SAFE_NAME stops the listing'


def test_serial_is_passed_with_s():
    with tempfile.TemporaryDirectory() as tmp:
        store = Path(tmp) / 'saves'
        f = Path(tmp) / 'pc.json'
        f.write_bytes(S2)
        for argv in (['wipe'], ['push', str(f)], ['status'], ['backup']):
            adb = FakeAdb(S1, {})
            out, err, msg = run(adb, store, '--serial', 'ABC123', *argv)
            assert msg is None, (argv, msg)
            assert adb.serials and set(adb.serials) == {'ABC123'} and len(adb.serials) == len(adb.calls), adb.serials
        adb = FakeAdb(S1, {})
        out, err, msg = run(adb, store, 'status')
        assert msg is None and adb.serials == [], adb.serials
    return '--serial goes to every adb call as -s; without it no -s is sent'


def test_wipe_backs_up_first():
    with tempfile.TemporaryDirectory() as tmp:
        store = Path(tmp) / 'saves'
        adb = FakeAdb(S1, {DAY1: D1, DAY2: D2})
        out, err, msg = run(adb, store, 'wipe')
        assert msg is None, msg
        assert adb.events.index('stop') < adb.events.index('remove-save') < adb.events.index('remove-daily')
        assert adb.backed_up == [True, True], 'the store must hold the save and both copies before the phone loses them'
        assert adb.save is None and adb.copies == {}
        assert len(st.saves(store)) == 1 and st.saves(store)[0]['sha256'] == st.sha(S1)
        assert kept_copies(store) == sorted([D1, D2])
        # a phone with no save and no copies: nothing stored, nothing to lose
        before = stored(store)
        out, err, msg = run(adb, store, 'wipe')
        assert msg is None and stored(store) == before and 'nothing to back up' in out
        # the save is on the PC already, a copy is new: the copy is stored before the wipe
        adb = FakeAdb(S1, {'state-20261203.json': B1})
        out, err, msg = run(adb, store, 'wipe')
        assert msg is None and adb.backed_up == [True, True] and 'already on the PC' in out and len(st.saves(store)) == 1
        assert adb.copies == {}
        # copies only
        adb = FakeAdb(None, {'state-20261204.json': K1})
        out, err, msg = run(adb, store, 'wipe')
        assert msg is None and adb.backed_up == [True, True] and adb.copies == {}, (msg, adb.backed_up)
        assert K1 in kept_copies(store)
    return 'wipe stops the game, stores the save and every copy, then removes them (also copies-only, already-stored)'


def test_push_backs_up_first_and_reads_back():
    with tempfile.TemporaryDirectory() as tmp:
        store = Path(tmp) / 'saves'
        src = Path(tmp) / 'stored'
        (src / 'x-chapter-3').mkdir(parents=True)
        (src / 'x-chapter-3' / 'state.json').write_bytes(S3)
        adb = FakeAdb(S1, {DAY1: D1})
        out, err, msg = run(adb, src, 'push', 'chapter-3')  # a name from --store
        assert msg is None, msg
        assert adb.save == S3 and adb.copies == {}
        assert adb.backed_up == [True, True, True], adb.backed_up
        assert adb.events.index('stop') < adb.events.index('adb-push') < adb.events.index('copy-save')
        assert adb.events.index('copy-save') < adb.events.index('remove-daily')
        assert any(r['sha256'] == st.sha(S1) for r in st.saves(src)), 'the replaced save is on the PC'
        assert D1 in kept_copies(src)
        assert adb.temp is None, 'the temp file on the phone is removed'
        # by file path, phone without a save and without copies
        f = Path(tmp) / 'pc.json'
        f.write_bytes(S2)
        adb = FakeAdb(None, {})
        out, err, msg = run(adb, store, 'push', str(f))
        assert msg is None and adb.save == S2 and adb.backed_up == [True, True] and stored(store) == []
        assert 'no earlier save' in out
        # the write has no rm -rf, and only the daily copy names are removed
        adb = FakeAdb(S1, {DAY1: D1})
        run(adb, store, 'push', str(f))
        assert not any('rm -rf' in c for c in adb.app_commands), adb.app_commands
        # adb push fails: nothing on the phone changes (the backup is already on the PC)
        adb = FakeAdb(S1, {DAY1: D1})
        adb.push_fails = True
        out, err, msg = run(adb, store, 'push', str(f))
        assert msg and 'adb push failed' in msg and adb.save == S1 and adb.copies == {DAY1: D1}
        assert adb.changed() == []
    return 'push: backup first, then copy, then remove daily copies; a failed adb push changes nothing'


def test_push_byte_mismatch_deletes_nothing():
    with tempfile.TemporaryDirectory() as tmp:
        store = Path(tmp) / 'saves'
        f = Path(tmp) / 'pc.json'
        f.write_bytes(S2)
        adb = FakeAdb(S1, {DAY1: D1, BEFORE: B1})
        adb.corrupt_after_copy = True
        out, err, msg = run(adb, store, 'push', str(f))
        assert msg and 'differs' in msg and 'the earlier save is in' in msg, msg
        assert 'remove-daily' not in adb.events and adb.copies == {DAY1: D1, BEFORE: B1}, adb.events
        assert any(r['sha256'] == st.sha(S1) for r in st.saves(store)), 'the replaced save is on the PC'
    return 'a byte mismatch after the copy exits with a message and removes no copy'


def test_push_removes_the_temp_file_and_quotes_the_command():
    with tempfile.TemporaryDirectory() as tmp:
        store = Path(tmp) / 'saves'
        src = Path(tmp) / 'in.json'
        src.write_bytes(S2)
        for flag in ('push_fails', 'corrupt_after_copy', None):
            adb = FakeAdb(S1)
            if flag:
                setattr(adb, flag, True)
            run(adb, store, 'push', str(src))
            assert ['shell', 'rm', '-f', st.TEMP] in adb.calls and adb.temp is None, flag
        # an interrupted adb call: the temp file is removed anyway
        adb = FakeAdb(S1)
        real = adb.answer
        def boom(a):
            if a[0] == 'shell' and a[1].startswith('run-as ') and 'cp ' in a[1]:
                raise KeyboardInterrupt
            return real(a)
        adb.answer = boom
        try:
            run(adb, store, 'push', str(src))
        except KeyboardInterrupt:
            pass
        assert ['shell', 'rm', '-f', st.TEMP] in adb.calls
        # the shell command is one single-quoted word: no expansion on the phone
        phone = st.Phone('adb', st.PACKAGE)
        seen = []
        phone.run = lambda *a, **k: (seen.append(a), (0, '__rc=0\n', ''))[1]
        phone.app('echo $HOME `id` "x"')
        assert seen[0][1] == "run-as %s sh -c 'echo $HOME `id` \"x\"'; echo __rc=$?" % st.PACKAGE, seen
    return 'push removes its temp file on failure and on interrupt; app() passes one shlex-quoted word'


def test_before_and_broken_copies_survive():
    with tempfile.TemporaryDirectory() as tmp:
        store = Path(tmp) / 'saves'
        f = Path(tmp) / 'pc.json'
        f.write_bytes(S2)
        start = {DAY1: D1, DAY2: D2, BEFORE: B1, BROKEN: K1}
        for argv in (['push', str(f)], ['wipe']):
            adb = FakeAdb(S1, start)
            out, err, msg = run(adb, store, *argv)
            assert msg is None, (argv, msg)
            assert adb.copies == {BEFORE: B1, BROKEN: K1}, (argv, adb.copies)
            removing = [c for c in adb.app_commands if c.startswith('rm -f ' + COPIES)]
            assert len(removing) == 1 and BEFORE not in removing[0] and BROKEN not in removing[0], removing
            assert all(DAY in removing[0] for DAY in (DAY1, DAY2))
            assert not any('rm -rf' in c for c in adb.app_commands)
            assert B1 in kept_copies(store) and K1 in kept_copies(store), 'every copy is on the PC first'
    return 'before-* and broken-* copies stay on the phone after push and wipe; only state-*.json are removed'


def test_daily_copies_are_removed_after_push():
    with tempfile.TemporaryDirectory() as tmp:
        store = Path(tmp) / 'saves'
        f = Path(tmp) / 'pc.json'
        f.write_bytes(S2)
        adb = FakeAdb(S1, {DAY1: D1, DAY2: D2})
        out, err, msg = run(adb, store, 'push', str(f))
        assert msg is None and adb.save == S2 and adb.copies == {}, (msg, adb.copies)
        assert adb.backed_up[:2] == [True, True] and kept_copies(store) == sorted([D1, D2])
        assert 'rm -f %s/%s && rm -f %s/%s' % (COPIES, DAY1, COPIES, DAY2) in adb.app_commands
    return 'the daily copies are on the PC, then removed from the phone, after a push'


def test_push_refusals_make_no_adb_call():
    with tempfile.TemporaryDirectory() as tmp:
        store = Path(tmp) / 'saves'
        adb = FakeAdb(S1)
        bad = Path(tmp) / 'bad.json'
        bad.write_bytes(b'[1, 2]')
        out, err, msg = run(adb, store, 'push', str(bad))
        assert msg and 'not a JSON object' in msg and adb.calls == []
        out, err, msg = run(adb, store, 'push', 'no-such-save')
        assert msg and 'names 0 saves' in msg and adb.calls == []
        assert adb.save == S1
    return 'push of a file that is no save and of an unknown name is refused before any adb call'


def test_failed_read_is_not_no_save():
    with tempfile.TemporaryDirectory() as tmp:
        store = Path(tmp) / 'saves'
        f = Path(tmp) / 'pc.json'
        f.write_bytes(S2)
        for command in (('wipe',), ('push', str(f)), ('backup',)):
            # 1. the save probe answers garbage (adb hiccup, run-as error)
            adb = FakeAdb(S1, {DAY1: D1})
            adb.probe_garbage = True
            out, err, msg = run(adb, store, *command)
            assert msg and 'cannot tell' in msg, (command, msg)
            assert adb.changed() == [] and adb.save == S1 and adb.copies == {DAY1: D1}
            # 2. the copies listing fails
            adb = FakeAdb(S1, {DAY1: D1})
            adb.list_fails = True
            out, err, msg = run(adb, store, *command)
            assert msg and 'cannot list' in msg, (command, msg)
            assert adb.changed() == [] and adb.save == S1 and adb.copies == {DAY1: D1}
            # 3. reading the save fails
            adb = FakeAdb(S1, {DAY1: D1})
            adb.read_fails = {SAVE}
            out, err, msg = run(adb, store, *command)
            assert msg and 'cannot read' in msg, (command, msg)
            assert adb.changed() == [] and adb.save == S1
            # 4. reading one copy fails
            adb = FakeAdb(S1, {DAY1: D1})
            adb.read_fails = {COPIES + '/' + DAY1}
            out, err, msg = run(adb, store, *command)
            assert msg and 'cannot read' in msg, (command, msg)
            assert adb.changed() == [] and adb.copies == {DAY1: D1}
    return 'garbage probe, failed listing, failed read: wipe, push and backup stop and change nothing on the phone'


def test_non_json_phone_save_is_backed_up_with_a_warning():
    with tempfile.TemporaryDirectory() as tmp:
        store = Path(tmp) / 'saves'
        adb = FakeAdb(b'\xff\xfe not json', {DAY1: D1})
        out, err, msg = run(adb, store, 'backup')
        assert msg is None and 'warning' in out and 'not a JSON object' in out, (msg, out)
        rows = st.saves(store)
        assert len(rows) == 1 and rows[0]['path'].read_bytes() == b'\xff\xfe not json'
        assert kept_copies(store) == [D1] and adb.changed() == []
        # wipe and push also go on and keep the bytes
        f = Path(tmp) / 'pc.json'
        f.write_bytes(S2)
        adb = FakeAdb(b'[1, 2]', {})
        out, err, msg = run(adb, store, 'push', str(f))
        assert msg is None and 'warning' in out and adb.save == S2, (msg, out)
        assert any(r['path'].read_bytes() == b'[1, 2]' for r in st.saves(store))
    return 'a phone save that is not a JSON object is backed up as it is, with a warning'


def test_package_name_and_debuggable():
    with tempfile.TemporaryDirectory() as tmp:
        store = Path(tmp) / 'saves'
        for bad in ('x"; touch /sdcard/pwn; echo "', 'com.example.app extra', 'nodots', 'com..app', '1com.app', '',
                    'com.example.app;reboot', 'com.example.app$(id)'):
            adb = FakeAdb(S1)
            out, err, msg = run(adb, store, '--package', bad, 'wipe')
            assert msg and 'not an Android package name' in msg, bad
            assert adb.calls == [], (bad, adb.calls)
        # a release build: run-as fails, the tool stops before it changes anything
        adb = FakeAdb(S1, {DAY1: D1})
        adb.debuggable = False
        out, err, msg = run(adb, store, 'wipe')
        assert msg and 'not debuggable' in msg and adb.changed() == [] and adb.save == S1
    return '--package with shell characters is refused before any adb call; a release build stops before a change'


def test_save_folder_is_found_on_the_phone():
    with tempfile.TemporaryDirectory() as tmp:
        store = Path(tmp) / 'saves'
        # no server folder yet (the game never started): every command stops before a change
        for argv in (('status',), ('backup',), ('wipe',)):
            adb = FakeAdb(S1)
            adb.data_dirs = []
            out, err, msg = run(adb, store, *argv)
            assert msg and 'Start the game once' in msg and adb.changed() == [], (argv, msg)
        # two server folders: the one that holds the save
        adb = FakeAdb(S1, {DAY1: D1})
        adb.data_dirs = ['files/other/data', DATA]
        out, err, msg = run(adb, store, 'backup')
        assert msg is None and stored(store) and kept_copies(store) == [D1], (msg, out)
        # a listed name with shell characters is never used
        adb = FakeAdb(S1)
        adb.data_dirs = ['files/x;reboot/data']
        out, err, msg = run(adb, store, 'wipe')
        assert msg and 'Start the game once' in msg and adb.changed() == []
    return 'the save folder is found on the phone; none or an unsafe name stops before a change; of two, the one with the save'


def test_add_copies_keeps_both_versions():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / 'clash'
        folder.mkdir()
        old, new = b'{"players": {"g": 7}}\n', b'{"players": {"g": 8}}\n'
        a = FakeAdb(S1, {DAY1: old}, store=Path(tmp))
        b = FakeAdb(S1, {DAY1: new}, store=Path(tmp))
        with mock.patch.object(st.subprocess, 'run', a):
            assert st.add_copies(st.Phone('adb', st.PACKAGE), folder)[0] == 1
            assert st.add_copies(st.Phone('adb', st.PACKAGE), folder)[0] == 0
        with mock.patch.object(st.subprocess, 'run', b):
            added, copies = st.add_copies(st.Phone('adb', st.PACKAGE), folder)
        rewritten = '%s-%s.json' % (DAY1[:-5], st.sha(new)[:8])
        assert added == 1 and set(copies) == {DAY1, rewritten}
        assert (folder / 'phone-copies' / DAY1).read_bytes() == old
        assert (folder / 'phone-copies' / rewritten).read_bytes() == new
        assert set(json.loads((folder / 'info.json').read_text(encoding='utf8'))['phoneCopies']) == set(copies)
    return 'a copy the game rewrote under the same name: both versions are kept as <name>-<sha8>.json'


TESTS = [v for k, v in sorted(globals().items(), key=lambda kv: kv[1].__code__.co_firstlineno if callable(kv[1]) and hasattr(kv[1], '__code__') else 0)
         if k.startswith('test_')]


if __name__ == '__main__':
    passed = 0
    for t in TESTS:
        try:
            print('ok', t())
            passed += 1
        except Exception:
            print('FAIL', t.__name__)
            traceback.print_exc(limit=-2, file=sys.stdout)
    print('%d/%d passed' % (passed, len(TESTS)))
    sys.exit(0 if passed == len(TESTS) else 1)
