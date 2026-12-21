"""Format test: files encrypted by th_pack.py decrypt with the loader's Java code (Thp.java) on a PC JDK, and any
changed byte is refused by both; THA2 and THA3 activation codes made by th_pack.py open with the same RSA-OAEP settings the
loader uses and yields every key. Usage: python test_format.py --java-home JDK"""
import argparse
import hashlib
import io
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import th_pack  # noqa: E402

DRIVER = r'''
import java.io.*; import java.nio.file.*;
import java.security.*; import java.security.spec.*; import javax.crypto.*; import javax.crypto.spec.*;
public class Drive { public static void main(String[] a) throws Exception {
  if (a[0].equals("unpack")) {
    try (InputStream in = new BufferedInputStream(new FileInputStream(a[1]))) {
      app.twinhorizons.loader.ReleaseFile f = app.twinhorizons.loader.ReleaseFile.read(in);
      int cur = Integer.parseInt(a[3]);
      long need = f.bytesNeeded(new File(a[2]), cur);
      long[] last = {-1, -1};
      System.out.println(f.release + " " + f.sequence + " " + f.update + " " + need + " " + String.join(",", f.unpack(in, new File(a[2]), cur, (d, t) -> { last[0] = d; last[1] = t; })));
      System.err.println(last[0] + " " + last[1]);
    } catch (IOException e) { System.out.println("REFUSED " + e.getMessage()); }
    return;
  }
  if (a[0].equals("refuse-index")) { // the loader's check of a new release.thp says no: the old one stays
    try (InputStream in = new BufferedInputStream(new FileInputStream(a[1]))) {
      app.twinhorizons.loader.ReleaseFile f = app.twinhorizons.loader.ReleaseFile.read(in);
      f.unpack(in, new File(a[2]), 0, null, part -> { throw new IOException("not signed"); });
      System.out.println("TAKEN");
    } catch (IOException e) { System.out.println("REFUSED " + e.getMessage()); }
    return;
  }
  if (a[0].equals("ring")) {
    PrivateKey priv = KeyFactory.getInstance("RSA").generatePrivate(new PKCS8EncodedKeySpec(Files.readAllBytes(Paths.get(a[1]))));
    String code = new String(Files.readAllBytes(Paths.get(a[2]))).trim();
    byte[] raw = java.util.Base64.getUrlDecoder().decode(code.substring(5));
    Cipher rsa = Cipher.getInstance("RSA/ECB/OAEPWithSHA-256AndMGF1Padding");
    rsa.init(Cipher.DECRYPT_MODE, priv, new OAEPParameterSpec("SHA-256", "MGF1", MGF1ParameterSpec.SHA1, PSource.PSpecified.DEFAULT));
    boolean v3 = code.startsWith("THA3-");
    byte[] seal = rsa.doFinal(java.util.Arrays.copyOfRange(raw, v3 ? 14 : 0, v3 ? 270 : 256));
    app.twinhorizons.loader.Thp.Ring r = v3 ? app.twinhorizons.loader.Thp.ring3(seal, raw, 270 + ((raw[1] & 2) != 0 ? 143 : 0))
                                            : app.twinhorizons.loader.Thp.ring(seal, raw);
    for (java.util.Map.Entry<String, byte[]> e : r.keys.entrySet()) System.out.println(e.getKey() + " " + app.twinhorizons.loader.Thp.hex(e.getValue()));
    System.out.println("name " + r.name);
    return;
  }
  byte[] key = new byte[32]; String h = new String(Files.readAllBytes(Paths.get(a[0]))).trim();
  for (int i = 0; i < 32; i++) key[i] = (byte) Integer.parseInt(h.substring(2 * i, 2 * i + 2), 16);
  for (int i = 1; i < a.length; i++) {
    try (InputStream in = new BufferedInputStream(new FileInputStream(a[i]))) {
      System.out.println(app.twinhorizons.loader.Thp.decrypt(key, in, null, null));
    } catch (IOException e) { System.out.println("REFUSED " + e.getMessage()); }
  }
}}
'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--java-home', required=True)
    a = ap.parse_args()
    jdk = Path(a.java_home) / 'bin'
    with tempfile.TemporaryDirectory(prefix='thp-test-', dir=HERE.parent) as t:
        t = Path(t)
        key = os.urandom(32)
        (t / 'k.key').write_text(key.hex(), encoding='ascii')
        sizes = [0, 1, (1 << 20) - 1, 1 << 20, (1 << 20) + 1, 3 * (1 << 20) + 12345]
        expect, files = [], []
        rnd = random.Random(7)
        for n in sizes:
            plain = rnd.randbytes(n)
            (t / f'{n}.bin').write_bytes(plain)
            th_pack.encrypt_file(key, t / f'{n}.bin', t / f'{n}.thp')
            files.append(t / f'{n}.thp')
            expect.append(hashlib.sha256(plain).hexdigest())
        big = (t / f'{sizes[-1]}.thp').read_bytes()
        bad = {'flip': bytearray(big), 'cut': big[:-17], 'extra': big + b'\0', 'drop-chunk': big[:th_pack.HEADER] + big[th_pack.HEADER + (1 << 20) + 16:]}
        bad['flip'][th_pack.HEADER + 5000] ^= 1
        for name, data in bad.items():
            (t / f'bad-{name}.thp').write_bytes(bytes(data))
            files.append(t / f'bad-{name}.thp')
            expect.append('REFUSED')
            try:
                th_pack.decrypt_stream(key, io.BytesIO(bytes(data)), None)
                sys.exit(f'python accepted bad-{name}')
            except Exception:
                pass
        for f, e in zip(files[:len(sizes)], expect):
            with open(f, 'rb') as i:
                assert th_pack.decrypt_stream(key, i, None)[1] == e
        classes = t / 'classes'
        (t / 'Drive.java').write_text(DRIVER, encoding='utf8')
        src = HERE.parent / 'loader/src/app/twinhorizons/loader'
        subprocess.run([jdk / 'javac', '-d', classes, src / 'Thp.java', src / 'ReleaseFile.java', t / 'Drive.java'], check=True)
        out = subprocess.run([jdk / 'java', '-cp', classes, 'Drive', t / 'k.key'] + files, capture_output=True, text=True, check=True).stdout.split('\n')
        failures = 0
        for f, e, got in zip(files, expect, out):
            ok = got.startswith('REFUSED') if e == 'REFUSED' else got == e
            failures += not ok
            print(('ok  ' if ok else 'FAIL'), f.name, got[:70])
        # THA2 activation: Python seals, Java (same OAEP settings as the loader's Keystore call) opens.
        from cryptography.hazmat.primitives.asymmetric import rsa as _rsa
        from cryptography.hazmat.primitives import serialization as _ser
        device = _rsa.generate_private_key(public_exponent=65537, key_size=2048)
        (t / 'device.der').write_bytes(device.private_bytes(_ser.Encoding.DER, _ser.PrivateFormat.PKCS8, _ser.NoEncryption()))
        spki = device.public_key().public_bytes(_ser.Encoding.DER, _ser.PublicFormat.SubjectPublicKeyInfo)
        ring = {th_pack.key_id(k): k for k in (os.urandom(32), os.urandom(32), os.urandom(32))}
        code, _ = th_pack.activation('THD1-' + th_pack.b64url(spki), ring, 'Tester')
        (t / 'code.txt').write_text(code, encoding='ascii')
        got = subprocess.run([jdk / 'java', '-cp', classes, 'Drive', 'ring', t / 'device.der', t / 'code.txt'], capture_output=True, text=True, check=True).stdout.split('\n')
        want = sorted(f'{kid.hex()} {k.hex()}' for kid, k in ring.items()) + ['name Tester']
        ok = sorted(got[:3]) + [got[3]] == want
        failures += not ok
        print(('ok  ' if ok else 'FAIL'), 'THA2 activation opens with the loader settings and holds all 3 keys')
        # THA3 with a phone part and a PC part: the loader's code opens the phone part; the PC part opens in Python.
        pc_id = th_pack.make_pc_id('pc password', kdf=(14, 8, 1))
        code3 = th_pack.activation3('THD1-' + th_pack.b64url(spki), pc_id, ring, 'Tester')
        (t / 'code3.txt').write_text(code3, encoding='ascii')
        got = subprocess.run([jdk / 'java', '-cp', classes, 'Drive', 'ring', t / 'device.der', t / 'code3.txt'], capture_output=True, text=True, check=True).stdout.split('\n')
        ok = sorted(got[:3]) + [got[3]] == want and th_pack.open_pc_code(code3, 'pc password') == (ring, 'Tester')
        failures += not ok
        print(('ok  ' if ok else 'FAIL'), 'THA3 activation: the loader opens its phone part, the password its PC part; same 3 keys')
        checks = len(files) + 2
        for ok, label in release_file_checks(t, jdk, classes):
            checks += 1
            failures += not ok
            print(('ok  ' if ok else 'FAIL'), label)
        print(f'{checks - failures}/{checks} passed')
        sys.exit(1 if failures else 0)


def release_file_checks(t, jdk, classes):
    """THR1 release files: th_pack.py writes, the loader's ReleaseFile.java unpacks; damaged files are refused."""
    rel = t / 'rel'
    rel.mkdir()
    rnd = random.Random(11)
    content = {'a.thp': rnd.randbytes((1 << 20) + 5), 'b.thp': b'', 'c.thp': rnd.randbytes(3000), 'release.thp': rnd.randbytes(500)}
    for n, data in content.items():
        (rel / n).write_bytes(data)
    th_pack.write_pack(rel, ['a.thp', 'b.thp', 'c.thp'], 't-2', 2, False, t / 'full.thpack')
    th_pack.write_pack(rel, ['c.thp', 'release.thp'], 't-2', 2, True, t / 'update.thpack')
    full = (t / 'full.thpack').read_bytes()

    last = []  # the last (done, total) the progress callback got

    def unpack(path, folder, current):
        r = subprocess.run([jdk / 'java', '-cp', classes, 'Drive', 'unpack', path, folder, str(current)],
                           capture_output=True, text=True, check=True)
        last[:] = map(int, r.stderr.split())
        return r.stdout.strip()

    def same(folder, names):
        return sorted(p.name for p in folder.iterdir()) == sorted(names) and all((folder / n).read_bytes() == content[n] for n in names)

    total = sum(len(d) for d in content.values())
    got = unpack(t / 'full.thpack', t / 'u1', 0)
    yield got == f't-2 2 false {total} a.thp,b.thp,c.thp,release.thp' and same(t / 'u1', content), 'full release file unpacks byte for byte: ' + got
    yield last == [total, total], f'first open: progress ends at the full size: {last}'
    (t / 'u1' / 'c.thp').write_bytes(b'changed')
    got = unpack(t / 'full.thpack', t / 'u1', 3)
    size = len(content['c.thp'])
    yield last == [size, size] and got == f't-2 2 false {size} c.thp' and (t / 'u1' / 'c.thp').read_bytes() == content['c.thp'], \
        f'one changed file: progress counts only its bytes: {last} {got}'
    got = unpack(t / 'full.thpack', t / 'u1', 2)
    yield got == 't-2 2 false 500 release.thp', 'opened again: only release.thp is written: ' + got
    (t / 'u1' / 'release.thp').write_bytes(b'newer')
    got = unpack(t / 'full.thpack', t / 'u1', 5)
    yield got == 't-2 2 false 0' and (t / 'u1' / 'release.thp').read_bytes() == b'newer', 'an older release file keeps the newer release.thp'
    yield last == [0, 0], f'nothing to write: progress ends with (0, 0): {last}'
    got = unpack(t / 'update.thpack', t / 'u2', 0)
    yield got == 't-2 2 true 3500 c.thp,release.thp' and same(t / 'u2', ['c.thp', 'release.thp']), 'update file unpacks its files only: ' + got
    a = t / 'u1' / 'a.thp'
    damaged = bytearray(a.read_bytes())
    damaged[7] ^= 1
    a.write_bytes(bytes(damaged))
    later = a.stat().st_mtime + 5
    os.utime(a, (later, later))
    got = unpack(t / 'full.thpack', t / 'u1', 2)
    yield got == f't-2 2 false 500 a.thp,release.thp' and a.read_bytes() == content['a.thp'] and (t / 'u1.verified').is_file(), \
        'a damaged file of the right size is written again (its SHA-256 is checked): ' + got
    size = len(content['a.thp']) + 500
    yield last == [size, size], f'a file found damaged by its SHA-256 is added to the total: {last}'
    before = (t / 'u1' / 'release.thp').read_bytes()
    (t / 'u1' / 'release.thp').write_bytes(b'old index')
    got = subprocess.run([jdk / 'java', '-cp', classes, 'Drive', 'refuse-index', t / 'full.thpack', t / 'u1'],
                         capture_output=True, text=True, check=True).stdout.strip()
    names = sorted(p.name for p in (t / 'u1').iterdir())
    yield got == 'REFUSED not signed' and (t / 'u1' / 'release.thp').read_bytes() == b'old index' \
        and not any(n.endswith('.part') for n in names), 'a new release.thp that fails the check leaves the old one: ' + got
    (t / 'u1' / 'release.thp').write_bytes(before)
    try:
        info = th_pack.read_pack(t / 'full.thpack')
        ok = info['sequence'] == 2 and not info['update'] and sorted(info['entries']) == sorted(content)
    except SystemExit:
        ok = False
    yield ok, 'th_pack read_pack reads the full release file'
    flip = bytearray(full)
    flip[len(full) - 600] ^= 1
    bad_name = bytearray(th_pack.PACK_MAGIC + th_pack.struct.pack('>IBH', 1, 0, 3) + b't-1' + th_pack.struct.pack('>I', 1)
                         + th_pack.struct.pack('>H', 8) + b'../x.thp' + th_pack.struct.pack('>Q', 1) + hashlib.sha256(b'x').digest() + b'x')
    huge = bytes(th_pack.PACK_MAGIC + th_pack.struct.pack('>IBH', 1, 0, 3) + b't-1' + th_pack.struct.pack('>I', 2)
                 + th_pack.struct.pack('>H', 5) + b'a.thp' + th_pack.struct.pack('>Q', 1 << 62) + bytes(32)
                 + th_pack.struct.pack('>H', 5) + b'b.thp' + th_pack.struct.pack('>Q', 1 << 62) + bytes(32) + b'x')
    bad = {'flip': bytes(flip), 'huge-size': huge, 'cut': full[:-10], 'extra': full + b'\0', 'path-name': bytes(bad_name), 'not-thr1': rnd.randbytes(5000)}
    for name, data in bad.items():
        path = t / f'bad-{name}.thpack'
        path.write_bytes(data)
        folder = t / f'u-{name}'
        got = unpack(path, folder, 0)
        names = sorted(p.name for p in folder.iterdir()) if folder.exists() else []
        try:
            th_pack.read_pack(path)
            py = False
        except (SystemExit, Exception):
            py = True
        yield got.startswith('REFUSED') and 'release.thp' not in names and not any(n.endswith('.part') for n in names) and py, \
            f'{name}: refused by both, no release.thp, no .part left: {got[:60]} {names}'


if __name__ == '__main__':
    main()
