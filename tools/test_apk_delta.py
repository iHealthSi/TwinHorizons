"""Tests of the game app delta (THD1): th_pack.apk_delta / apply_delta, and the loader's ApkDelta.java on the same bytes.
Run: py -3.10 -I tools/test_apk_delta.py --java-home <JDK 17+>. Synthetic zips only: no game files."""
import argparse
import hashlib
import os
import random
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import th_pack  # noqa: E402

LOADER = HERE.parent / 'loader' / 'src' / 'app' / 'twinhorizons' / 'loader'
RUNNER = r'''
import app.twinhorizons.loader.ApkDelta;
import app.twinhorizons.loader.ReleaseFile;
import java.io.*;
public class Run {
    public static void main(String[] a) throws Exception {
        if (a[0].equals("header")) {
            try (InputStream in = new FileInputStream(a[1])) { ReleaseFile f = ReleaseFile.read(in); System.out.println(f.update + " " + f.minLoader + " " + f.release); }
            catch (IOException e) { System.out.println("REFUSED " + e.getMessage()); }
            return;
        }
        try (InputStream in = new BufferedInputStream(new FileInputStream(a[1])); OutputStream o = new FileOutputStream(a[4])) {
            System.out.println(ApkDelta.rebuild(new File(a[0]), in, a[2], Long.parseLong(a[3]), o, null));
        } catch (IOException e) { System.out.println("REFUSED " + e.getMessage()); }
    }
}
'''


def make_zip(path, members):
    with zipfile.ZipFile(path, 'w') as z:
        for name, data, method in members:
            z.writestr(zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0)), data, compress_type=method)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--java-home', required=True)
    a = ap.parse_args()
    jdk = Path(a.java_home) / 'bin'
    rnd = random.Random(5)
    big = rnd.randbytes(3 << 20)          # stands for the native libraries: stored, never changes
    lua_old, lua_new = rnd.randbytes(200000), rnd.randbytes(210000)
    results = []
    with tempfile.TemporaryDirectory(prefix='thd-test-', dir=HERE.parent) as t:
        t = Path(t)
        old, new = t / 'old.apk', t / 'new.apk'
        make_zip(old, [('lib/arm64-v8a/libbig.so', big, zipfile.ZIP_STORED), ('assets/lua.u', lua_old, zipfile.ZIP_DEFLATED),
                       ('lib/armeabi-v7a/libbig.so', big[::-1], zipfile.ZIP_STORED), ('classes.dex', b'dex1' * 5000, zipfile.ZIP_DEFLATED)])
        make_zip(new, [('lib/arm64-v8a/libbig.so', big, zipfile.ZIP_STORED), ('assets/lua.u', lua_new, zipfile.ZIP_DEFLATED),
                       ('classes.dex', b'dex2' * 5000, zipfile.ZIP_DEFLATED), ('assets/new.txt', b'hello', zipfile.ZIP_STORED)])
        delta = th_pack.apk_delta(old, new)
        (t / 'd.thd').write_bytes(delta)
        target = new.read_bytes()
        results.append((th_pack.apply_delta(old, delta) == target, 'python: rebuilt APK is byte-identical'))
        results.append((len(delta) < len(target) // 4, f'python: delta {len(delta)} bytes for a {len(target)}-byte APK'))
        for name, bad in (('wrong source', lambda: th_pack.apply_delta(new, delta)),
                          ('flipped byte', lambda: th_pack.apply_delta(old, delta[:-50] + bytes([delta[-50] ^ 1]) + delta[-49:])),
                          ('cut short', lambda: th_pack.apply_delta(old, delta[:-1]))):
            try:
                bad()
                results.append((False, f'python: {name} taken'))
            except ValueError:
                results.append((True, f'python: {name} refused'))
        classes = t / 'classes'
        classes.mkdir()
        (t / 'Run.java').write_text(RUNNER, encoding='utf8')
        subprocess.run([str(jdk / 'javac'), '-encoding', 'UTF-8', '-nowarn', '-d', str(classes), str(LOADER / 'ApkDelta.java'),
                        str(LOADER / 'Thp.java'), str(LOADER / 'ReleaseFile.java'), str(t / 'Run.java')], check=True, capture_output=True)
        # release file header kinds: 1 plain update; 3 update with a minimum loader (loaders before 0.0.7 refuse it)
        folder = t / 'rel'
        folder.mkdir()
        (folder / 'p-1.thp').write_bytes(b'one')
        (folder / 'release.thp').write_bytes(b'index')
        for min_loader, want_py, want_java in ((0, (True, 0), 'true 0 t-9'), (4, (True, 4), 'true 4 t-9')):
            out = t / f'k{min_loader}.thpack'
            th_pack.write_pack(folder, ['p-1.thp'], 't-9', 9, True, out, min_loader=min_loader)
            info = th_pack.read_pack(out)
            results.append(((info['update'], info['minLoader']) == want_py, f'python: update header with min loader {min_loader}: {info["update"]}, {info["minLoader"]}'))
            got = subprocess.run([str(jdk / 'java'), '-cp', str(classes), 'Run', 'header', str(out)], capture_output=True, text=True).stdout.strip()
            results.append((got == want_java, f'java: update header with min loader {min_loader}: {got}'))
        raw = bytearray((t / 'k4.thpack').read_bytes())
        raw[8] = 4   # kind 4 does not exist
        (t / 'k-bad.thpack').write_bytes(bytes(raw))
        got = subprocess.run([str(jdk / 'java'), '-cp', str(classes), 'Run', 'header', str(t / 'k-bad.thpack')], capture_output=True, text=True).stdout.strip()
        results.append((got.startswith('REFUSED') and 'update the loader' in got, f'java: unknown kind refused: {got[:70]}'))
        sha, size = hashlib.sha256(target).hexdigest(), len(target)

        def java(source, d):
            out = t / 'out.apk'
            if out.exists():
                os.remove(out)
            r = subprocess.run([str(jdk / 'java'), '-cp', str(classes), 'Run', str(source), str(d), sha, str(size), str(out)],
                               capture_output=True, text=True, check=True).stdout.strip()
            return r, out.read_bytes() if out.exists() else b''

        got, data = java(old, t / 'd.thd')
        results.append((got == sha and data == target, f'java: rebuilt APK is byte-identical ({got[:16]})'))
        got, _ = java(new, t / 'd.thd')
        results.append((got.startswith('REFUSED'), f'java: wrong installed APK refused: {got[:60]}'))
        flipped = bytearray(delta); flipped[-50] ^= 1
        (t / 'bad.thd').write_bytes(bytes(flipped))
        got, _ = java(old, t / 'bad.thd')
        results.append((got.startswith('REFUSED'), f'java: damaged delta refused: {got[:60]}'))
        (t / 'cut.thd').write_bytes(delta[:-1])
        got, _ = java(old, t / 'cut.thd')
        results.append((got.startswith('REFUSED'), f'java: cut delta refused: {got[:60]}'))
    bad = 0
    for ok, name in results:
        print('PASS' if ok else 'FAIL', name)
        bad += not ok
    print(f'{len(results) - bad}/{len(results)} passed')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
