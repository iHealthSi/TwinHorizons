"""Build the Twin Horizons loader APK without Gradle: aapt2, javac, D8, zipalign, apksigner.

Usage:
  python build.py --build-tools DIR --android-jar FILE --java-home DIR --keystore FILE --ks-pass-file FILE --out FILE

--build-tools   Android build-tools folder (aapt2, zipalign, apksigner, lib/d8.jar)
--android-jar   android.jar of platform 34 or newer
--java-home     a JDK 17+ (javac, java)
--keystore      PKCS#12 keystore with the loader signing key (alias `loader`)
--ks-pass-file  file with the keystore password
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run(cmd):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f'failed: {cmd[0]}\n{r.stdout}\n{r.stderr}')
    return r.stdout


def tool(folder, name):
    for ext in ('.exe', '.bat', ''):
        p = Path(folder) / (name + ext)
        if p.is_file():
            return p
    sys.exit(f'{name} not found in {folder}')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for flag in ('--build-tools', '--android-jar', '--java-home', '--keystore', '--ks-pass-file', '--out'):
        ap.add_argument(flag, required=True)
    a = ap.parse_args()
    bt, jdk = Path(a.build_tools), Path(a.java_home) / 'bin'
    out = Path(a.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='loader-', dir=out.parent) as temp:
        t = Path(temp)
        run([tool(bt, 'aapt2'), 'compile', '--dir', HERE / 'res', '-o', t / 'res.zip'])
        gen = t / 'gen'
        run([tool(bt, 'aapt2'), 'link', '-I', a.android_jar, '--manifest', HERE / 'AndroidManifest.xml',
             '-o', t / 'base.apk', '--java', gen, t / 'res.zip'])
        classes = t / 'classes'
        classes.mkdir()
        sources = sorted((HERE / 'src').rglob('*.java')) + sorted(gen.rglob('*.java'))
        (t / 'sources.txt').write_text('\n'.join(str(s) for s in sources), encoding='utf8')
        run([jdk / 'javac', '-encoding', 'UTF-8', '--release', '8', '-nowarn', '-classpath', a.android_jar,
             '-d', classes, '@' + str(t / 'sources.txt')])
        class_files = sorted(classes.rglob('*.class'))
        (t / 'classes.txt').write_text('\n'.join(str(c) for c in class_files), encoding='utf8')
        dex = t / 'dex'
        dex.mkdir()
        run([jdk / 'java', '-cp', bt / 'lib' / 'd8.jar', 'com.android.tools.r8.D8', '--release', '--min-api', '26',
             '--lib', a.android_jar, '--output', dex, '@' + str(t / 'classes.txt')])
        with zipfile.ZipFile(t / 'base.apk', 'a', zipfile.ZIP_DEFLATED) as z:
            z.write(dex / 'classes.dex', 'classes.dex')
        run([tool(bt, 'zipalign'), '-f', '-p', '4', t / 'base.apk', t / 'aligned.apk'])
        password = Path(a.ks_pass_file).read_text(encoding='utf8').strip()
        env = dict(os.environ, TH_KS_PASS=password)
        r = subprocess.run([str(tool(bt, 'apksigner')), 'sign', '--ks', a.keystore, '--ks-key-alias', 'loader',
                            '--ks-pass', 'env:TH_KS_PASS', '--key-pass', 'env:TH_KS_PASS', '--out', str(out), str(t / 'aligned.apk')],
                           capture_output=True, text=True, env=dict(env, JAVA_HOME=str(Path(a.java_home)),
                                                                     PATH=str(jdk) + os.pathsep + env.get('PATH', '')))
        if r.returncode:
            sys.exit('apksigner failed\n' + r.stdout + r.stderr)
    idsig = out.with_name(out.name + '.idsig')
    if idsig.exists():
        idsig.unlink()
    print(out, out.stat().st_size)


if __name__ == '__main__':
    main()
