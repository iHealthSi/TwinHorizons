"""Checks of th_unpack.py and the PC parts of th_pack.py (PC id, THA3 codes, extra files). No phone, no game files:
every run builds two tiny releases and an extra file with a throwaway publisher key. Plain python, no pytest:

    python tools/test_th_unpack.py
"""
import contextlib, csv, io, json, shutil, subprocess, sys, tempfile, traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import th_pack as tp  # noqa: E402
import th_unpack as tu  # noqa: E402

from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from cryptography import x509  # noqa: E402
from cryptography.x509.oid import NameOID  # noqa: E402
import datetime  # noqa: E402

PASSWORD = 'correct horse battery'
FAST = (14, 8, 1)       # small scrypt for tests; codes made from a PC id keep the id's parameters


def pack_cli(*argv):
    r = subprocess.run([sys.executable, '-I', str(HERE / 'th_pack.py'), *map(str, argv)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout


def unpack(*argv):
    out, err = io.StringIO(), io.StringIO()
    code = None
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = tu.main([str(a) for a in argv])
        except SystemExit as e:
            code = e.code
    return code, out.getvalue() + err.getvalue()


class World:
    """A publisher (key, keys folder), two releases, an extra file, a PC id and its THA3 code."""

    def __init__(self, t):
        self.t = t
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'test')])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(1).not_valid_before(now).not_valid_after(now + datetime.timedelta(days=1))
                .sign(key, hashes.SHA256()))
        (t / 'pw.txt').write_text('pw')
        (t / 'sign.p12').write_bytes(serialization.pkcs12.serialize_key_and_certificates(
            b'test', key, cert, None, serialization.BestAvailableEncryption(b'pw')))
        (t / 'publisher.der').write_bytes(tp.public_der(key))
        (t / 'password.txt').write_text(PASSWORD)
        self.keys = t / 'keys'
        self.key1 = json.loads(pack_cli('keygen', '--keys', self.keys))['key']
        self.release(1, {'a.txt': b'one', 'dir/b.bin': b'B' * 3000, 'old.txt': b'gone later'}, b'APK1')
        self.pack('r1', 'full1.thpack')
        self.key2 = json.loads(pack_cli('keygen', '--keys', self.keys))['key']
        self.release(2, {'a.txt': b'two', 'dir/b.bin': b'B' * 3000, 'new.txt': b'new'}, b'APK2', previous='r1')
        self.pack('r2', 'full2.thpack')
        self.pack('r2', 'update.thpack', update=True)
        src = t / 'extra-src'
        (src / 'sub').mkdir(parents=True)
        (src / 'names.json').write_text('{"x": 1}')
        (src / 'sub' / 'pic.bin').write_bytes(b'\x00\x01' * 500)
        pack_cli('extra', '--input', src, '--id', 'pc', '--label', 'PC tools', '--key', self.key2, '--sign', t / 'sign.p12',
                 '--password', t / 'pw.txt', '--out', t / 'pc.thpack')
        self.pc_id = tp.make_pc_id(PASSWORD, kdf=FAST)
        self.code = tp.player_code(None, self.pc_id, tp.load_keys(self.keys), 'Tester')
        (t / 'code.txt').write_text(self.code)

    def release(self, seq, files, apk, previous=None):
        inp = self.t / ('in%d' % seq)
        for rel, body in files.items():
            (inp / 'data' / rel).parent.mkdir(parents=True, exist_ok=True)
            (inp / 'data' / rel).write_bytes(body)
        (inp / 'game.apk').write_bytes(apk)
        (inp / 'release.json').write_text(json.dumps({'release': 'th-r%d' % seq, 'sequence': seq,
                                                      'packageName': 'app.example', 'minApkVersionCode': 1}))
        (inp / 'game.json').write_text(json.dumps({'versionCode': seq, 'launcher': 1, 'label': 'X', 'signerSha256': 'ab' * 32}))
        argv = ['release', '--input', inp, '--keys', self.keys, '--key', self.key1 if seq == 1 else self.key2,
                '--sign', self.t / 'sign.p12', '--password', self.t / 'pw.txt', '--out', self.t / ('r%d' % seq)]
        pack_cli(*argv, *(['--previous', self.t / previous] if previous else []))

    def pack(self, folder, out, update=False):
        pack_cli('pack', '--folder', self.t / folder, '--out', self.t / out, *(['--update'] if update else []))

    def run(self, *argv, password=True):
        extra = ['--publisher', self.t / 'publisher.der'] + (['--password-file', self.t / 'password.txt'] if password else [])
        return unpack(argv[0], *extra, *argv[1:])


def tree(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob('*')) if p.is_file()}


def test_pc_id_and_code():
    pc_id = tp.make_pc_id(PASSWORD, kdf=FAST)
    kdf, salt, public = tp.parse_pc_id(pc_id)
    assert kdf == FAST and len(salt) == 16 and len(public) == 32
    assert tp.make_pc_id(PASSWORD, salt=salt, kdf=FAST) == pc_id          # the same password and salt on any PC
    for bad in (pc_id[:-2], pc_id[:10] + ('A' if pc_id[10] != 'A' else 'B') + pc_id[11:], 'THD1-' + pc_id[5:]):
        try:
            tp.parse_pc_id(bad)
            raise AssertionError('accepted ' + bad)
        except SystemExit:
            pass
    keys = {bytes([i]) * 8: bytes([i]) * 32 for i in range(1, 4)}
    code = tp.activation3(None, pc_id, keys, 'Ann')
    assert code.startswith('THA3-') and tp.code_needs_password(code)
    assert tp.open_pc_code(code, PASSWORD) == (keys, 'Ann')
    for wrong, why in ((code, 'wrong password'), (code[:-8], 'damaged')):
        try:
            tp.open_pc_code(wrong, PASSWORD if why == 'damaged' else 'nope nope')
            raise AssertionError('opened: ' + why)
        except ValueError as e:
            assert why in str(e) or 'not complete' in str(e), e
    return 'PC id: same password + salt = same id on any PC, typos refused; THA3 opens only with the password'


def test_phone_and_pc_in_one_code():
    phone = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    device = 'THD1-' + tp.b64url(phone.public_key().public_bytes(serialization.Encoding.DER,
                                                                  serialization.PublicFormat.SubjectPublicKeyInfo))
    keys = {b'k' * 8: b'K' * 32}
    code = tp.player_code(device, tp.make_pc_id(PASSWORD, kdf=FAST), keys, 'Both')
    raw = tp.unb64url(code[5:])
    assert raw[0] == 3 and raw[1] == 3
    # the phone part: the ring key opens with the phone's device key, as the loader will do it
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    ring_key = phone.decrypt(raw[14:270], padding.OAEP(mgf=padding.MGF1(hashes.SHA1()), algorithm=hashes.SHA256(), label=None))
    head_end = 270 + 143
    ring = AESGCM(ring_key).decrypt(raw[2:14], raw[head_end:], b'THA3' + raw[:head_end])
    assert tp.parse_ring(ring) == (keys, 'Both')
    assert tp.open_pc_code(code, PASSWORD) == (keys, 'Both')
    assert tp.player_code(device, '', keys, 'Phone').startswith('THA2-')      # a phone-only player keeps THA2
    try:
        tp.open_pc_code(tp.player_code(device, '', keys, 'Phone'), PASSWORD)
        raise AssertionError('THA2 opened on a PC')
    except ValueError as e:
        assert 'phone only' in str(e)
    return 'one THA3 code: the phone part opens with the device key, the PC part with the password; THA2 stays phone only'


def test_log_gets_a_pc_column_and_activate_all():
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        keys = t / 'keys'
        pack_cli('keygen', '--keys', keys)
        log = t / 'activations.csv'
        log.write_text('date,name,device,keyIds,deviceCode\n2026-12-01,Old,abc,00,THD1-x\n', encoding='utf8')
        pc_id = tp.make_pc_id(PASSWORD, kdf=FAST)
        code = pack_cli('activate', '--keys', keys, '--name', 'PC only', '--pc-id', pc_id, '--log', log).strip()
        assert tp.open_pc_code(code, PASSWORD)[1] == 'PC only'
        rows = list(csv.DictReader(open(log, newline='', encoding='utf8')))
        assert list(rows[0]) == tp.LOG_FIELDS and rows[0]['name'] == 'Old' and rows[1]['pcId'] == pc_id
        assert rows[1]['device'].startswith('pc-') and (t / 'activations.csv.bak').is_file()
        log.write_text(','.join(tp.LOG_FIELDS) + '\n' + ','.join([rows[1][k] for k in tp.LOG_FIELDS]) + '\n', encoding='utf8')
        out = json.loads(pack_cli('activate-all', '--keys', keys, '--log', log, '--out', t / 'codes.txt'))
        assert out['phones'] == 1
        name, again = (t / 'codes.txt').read_text(encoding='utf8').strip().split('\t')
        assert name == 'PC only' and tp.open_pc_code(again, PASSWORD)[1] == 'PC only'
    return 'an old log gets the pcId column (old file kept as .bak); activate-all renews PC-only players'


def test_unpack_full_update_extra_check():
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        w = World(t)
        game = t / 'game'
        code, out = w.run('info', t / 'full1.thpack', t / 'update.thpack', t / 'pc.thpack', password=False)
        assert code == 0 and 'full file, th-r1' in out and 'update file, th-r2' in out and 'extra file, pc' in out, out
        code, out = w.run('unpack', t / 'full1.thpack', '--code', t / 'code.txt', '--out', game)
        assert code == 0, out
        assert tree(game / 'data') == {'a.txt': b'one', 'dir/b.bin': b'B' * 3000, 'old.txt': b'gone later'}
        assert (game / 'game.apk').read_bytes() == b'APK1'
        assert json.loads((game / 'release.json').read_text())['name'] == 'Tester'
        # the update on top: changed files replaced, removed files gone, the unchanged part not needed
        code, out = w.run('unpack', t / 'update.thpack', t / 'pc.thpack', '--code', w.code, '--out', game)
        assert code == 0, out
        assert tree(game / 'data') == {'a.txt': b'two', 'dir/b.bin': b'B' * 3000, 'new.txt': b'new'}, tree(game / 'data')
        assert (game / 'game.apk').read_bytes() == b'APK2'
        assert tree(game / 'extra' / 'pc') == {'.extra.json': (game / 'extra' / 'pc' / '.extra.json').read_bytes(),
                                               'names.json': b'{"x": 1}', 'sub/pic.bin': b'\x00\x01' * 500}
        assert w.run('check', '--game', game, password=False)[0] == 0
        (game / 'data' / 'a.txt').write_bytes(b'tw0')
        code, out = w.run('check', '--game', game, password=False)
        assert code == 1 and 'a.txt' in out
        # a re-run repairs the changed file and keeps the rest
        code, out = w.run('unpack', t / 'full2.thpack', '--code', w.code, '--out', game)
        assert code == 0 and (game / 'data' / 'a.txt').read_bytes() == b'two', out
        # never back to an older version without --force
        code, out = w.run('unpack', t / 'full1.thpack', '--code', w.code, '--out', game)
        assert code and 'newer version' in str(code) + out
        # release 3: same data, new app. Its update file holds no data part: alone on an empty folder it is refused,
        # on the unpacked folder it only replaces the app
        w.release(3, {'a.txt': b'two', 'dir/b.bin': b'B' * 3000, 'new.txt': b'new'}, b'APK3', previous='r2')
        w.pack('r3', 'update3.thpack', update=True)
        code, out = w.run('unpack', t / 'update3.thpack', '--code', w.code, '--out', t / 'empty')
        assert code and 'give the full file too' in str(code) + out
        code, out = w.run('unpack', t / 'update3.thpack', '--code', w.code, '--out', game)
        assert code == 0 and (game / 'game.apk').read_bytes() == b'APK3' and 'kept 3 files' in out, out
        leftovers = [p for p in game.rglob('*') if p.name.endswith('.part') or p.name.startswith('.unpack')]
        assert not leftovers, leftovers
    return 'unpack: full file, update on top (changes, removals, new app), extra folder, check finds and re-run repairs a change'


def test_refusals():
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        w = World(t)
        (t / 'bad.txt').write_text('not the password')
        code, out = unpack('unpack', '--publisher', t / 'publisher.der', '--password-file', t / 'bad.txt',
                           t / 'full1.thpack', '--code', w.code, '--out', t / 'g1')
        assert code and 'wrong password' in str(code) + out
        # a code made before the second key cannot open the second release
        old = tp.player_code(None, w.pc_id, {k: v for k, v in tp.load_keys(w.keys).items() if k == tp.key_id(tp.load_key(w.key1))}, 'Old')
        code, out = w.run('unpack', t / 'full2.thpack', '--code', old, '--out', t / 'g2')
        assert code and 'code of this version' in str(code) + out
        # one changed byte in a part: refused, nothing half-written
        broken = t / 'broken.thpack'
        shutil.copyfile(t / 'full1.thpack', broken)
        b = bytearray(broken.read_bytes())
        b[len(b) // 2] ^= 1
        broken.write_bytes(bytes(b))
        code, out = w.run('unpack', broken, '--code', w.code, '--out', t / 'g3')
        assert code and ('damaged' in str(code) + out or 'differs' in str(code) + out), (code, out)
        assert not [p for p in (t / 'g3').rglob('*.part')]
        # another publisher: refused
        other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        (t / 'other.der').write_bytes(tp.public_der(other))
        code, out = unpack('unpack', '--publisher', t / 'other.der', '--password-file', t / 'password.txt',
                           t / 'full1.thpack', '--code', w.code, '--out', t / 'g4')
        assert code and 'not from the publisher' in str(code) + out
    return 'wrong password, a code without the new key, a changed byte and another publisher are refused'


def test_pack_limits_and_clean_errors():
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        (t / 'a.thp').write_bytes(b'x')
        (t / 'release.thp').write_bytes(b'y')
        out = t / 'o.thpack'

        def refused(call):
            try:
                call()
            except SystemExit as e:
                return str(e.code)
            return None

        assert refused(lambda: tp.write_pack(t, ['a.thp'], '', 1, False, out))
        assert refused(lambda: tp.write_pack(t, ['a.thp'], 'r' * 65, 1, False, out))
        assert refused(lambda: tp.write_pack(t, ['a.thp', 'a.thp'], 'r', 1, False, out))
        assert refused(lambda: tp.write_pack(t, ['a.thp'] * 10001, 'r', 1, False, out))
        tp.write_pack(t, ['a.thp'], 'r' * 64, 1, False, out)
        assert tp.read_pack(out)['release'] == 'r' * 64
        # a damaged header is a clean refusal, never a struct.error or a huge loop
        good = out.read_bytes()
        digest = b'\0' * 32
        head = lambda kind, rid, count: tp.PACK_MAGIC + tp.struct.pack('>IBH', 1, kind, len(rid)) + rid + tp.struct.pack('>I', count)
        row = tp.struct.pack('>H', 5) + b'a.thp' + tp.struct.pack('>Q', 0) + digest
        bad = {'empty': b'', 'magic-only': tp.PACK_MAGIC, 'cut-in-fixed': good[:9], 'cut-in-row': good[:len(good) - 40],
               'kind-2': head(2, b'r', 1) + row, 'no-release': head(0, b'', 1) + row, 'long-release': head(0, b'r' * 65, 1) + row,
               'count-0': head(0, b'r', 0), 'count-huge': head(0, b'r', 4294967295) + row,
               'count-10001': head(0, b'r', 10001) + row, 'duplicate': head(0, b'r', 2) + row + row,
               'size-huge': head(0, b'r', 1) + tp.struct.pack('>H', 5) + b'a.thp' + tp.struct.pack('>Q', (1 << 36) + 1) + digest}
        for name, data in bad.items():
            path = t / ('bad-%s.thpack' % name)
            path.write_bytes(data)
            for check in (True, False):
                msg = refused(lambda: tp.read_pack(path, check=check))
                assert msg, (name, check)
    return 'write_pack and read_pack keep the loader limits (release 1-64 bytes, 1-10000 files, kind, duplicates, size); damaged headers refuse cleanly'


def test_csv_cells_and_device_key():
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        log = t / 'log.csv'
        for i, bad in enumerate(('=1+1', '+1', '-1', '@x', '\tx', '\rx')):
            tp.log_activation(log, bad, 'dev', {b'\0' * 8: b'k' * 32}, '', 'pc')
            name = list(csv.reader(open(log, newline='', encoding='utf8')))[-1][1]
            assert name == "'" + bad, (bad, name)
            assert tp.csv_text(name) == bad, (bad, name)       # activate-all reads the name back unchanged
        tp.log_activation(log, 'Plain name', 'dev', {b'\0' * 8: b'k' * 32}, '', 'pc')
        assert list(csv.reader(open(log, newline='', encoding='utf8')))[-1][1] == 'Plain name'
        keys = {b'\0' * 8: b'k' * 32}

        def code_of(public):
            return 'THD1-' + tp.b64url(public.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo))

        from cryptography.hazmat.primitives.asymmetric import ec
        weak = code_of(rsa.generate_private_key(public_exponent=65537, key_size=1024).public_key())
        curve = code_of(ec.generate_private_key(ec.SECP256R1()).public_key())
        strong = code_of(rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key())
        for fn in (lambda c: tp.activation(c, keys, 'n'), lambda c: tp.activation3(c, '', keys, 'n')):
            for bad in (weak, curve, 'THD1-' + tp.b64url(b'not a key')):
                try:
                    fn(bad)
                except SystemExit as e:
                    assert 'device code' in str(e.code), e.code
                else:
                    raise AssertionError('accepted a bad device key')
            fn(strong)
    return 'log cells that start with = + - @ TAB CR get a leading quote; a device code must hold an RSA key of 2048 bits or more'


def test_safe_parts_and_state_save():
    for bad in ('CON', 'nul', 'dir/NUL.txt', 'a/com1.bin', 'LPT9.x.y', 'x/aux', 'a.', 'a /b', 'dir/b ', 'dir./b'):
        try:
            tu.safe_parts(bad)
        except SystemExit:
            continue
        raise AssertionError('accepted ' + bad)
    for good in ('a.txt', 'dir/b.bin', 'console.txt', 'COM10', 'COM', 'nullable/x', 'com1x.txt'):
        assert tu.safe_parts(good) == good.split('/')
    with tempfile.TemporaryDirectory() as tmp:
        game = Path(tmp)
        st = tu.State(game)
        st.rows = {'a': [1, 2, 'x']}
        replaced = []
        real = tu.os.replace
        tu.os.replace = lambda a, b: (replaced.append((Path(a).name, Path(b).name)), real(a, b))[1]
        try:
            st.save()
        finally:
            tu.os.replace = real
        assert replaced == [(tu.STATE + '.tmp', tu.STATE)], replaced
        assert sorted(p.name for p in game.iterdir()) == [tu.STATE] and tu.State(game).rows == {'a': [1, 2, 'x']}
    return 'safe_parts refuses Windows device names and a trailing dot or space; State.save writes a .tmp file and renames it'


TESTS = [v for k, v in sorted(globals().items(), key=lambda kv: kv[1].__code__.co_firstlineno
                                if callable(kv[1]) and hasattr(kv[1], '__code__') else 0) if k.startswith('test_')]

if __name__ == '__main__':
    passed = 0
    for t in TESTS:
        try:
            print('ok', t(), flush=True)
            passed += 1
        except Exception:
            print('FAIL', t.__name__)
            traceback.print_exc(limit=-3, file=sys.stdout)
    print('%d/%d passed' % (passed, len(TESTS)))
    sys.exit(0 if passed == len(TESTS) else 1)
