#!/usr/bin/env python3
"""One-step launcher for the story editor.

Run it (or story-editor.cmd). It does everything the first time:
  1. makes a private Python environment in <work>/venv,
  2. installs the packages from requirements.txt if they are missing,
  3. asks for the game folder once and remembers it (<work>/config.json),
  4. tells you how to get the two Live2D files that characters need (it never downloads them),
  5. offers to download vgmstream once (needed only to play the game's music and sounds),
  6. starts the editor and opens the page.
Next runs skip every step that is already done. Extra options go to story_editor.py
(for example: --official <table> --rebuild --port 4311). Everything it writes goes into the work folder
(--work DIR, env TH_STORY_WORK; default: work next to this file). The game folder: --game DIR or env TH_GAME.
"""
import hashlib
import io
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORE_PAGE = "https://www.live2d.com/en/sdk/download/web/"
CORE_DIRECT = "https://cubism.live2d.com/sdk-web/cubismcore/live2dcubismcore.min.js"
FRAMEWORK_PAGE = "https://github.com/Live2D/CubismWebFramework"
MARKER_FILES = ("setting.u", "lang.u")
VGM_RELEASE = "r2168"           # pinned: a later release is new code (sha256 of each zip from the release page)
VGM_ZIPS = {
    "win64": ("vgmstream-win64.zip", "692d45070852a35c1fa42726aa3c9de528e44eec925d37d99b1074256b99a229"),
    "linux": ("vgmstream-linux.zip", "2dfdfddda68e0e36e62f20dc050a4e45f4bc3318c7efeadf8a063df646d57c84"),
    "mac": ("vgmstream-mac.zip", "91fb9da354211acf41c3ea5626c003df1562900be90cb84ad3db278165b43dcb"),
}


def set_work(path):
    """Moves everything this launcher writes into one folder."""
    global WORK, VENV, CONFIG, CORE, FRAMEWORK, VGM_DIR
    WORK = Path(path).expanduser().resolve()
    VENV = WORK / "venv"
    CONFIG = WORK / "config.json"
    CORE = WORK / "vendor" / "live2dcubismcore.min.js"
    FRAMEWORK = WORK / "vendor" / "framework"
    VGM_DIR = WORK / "vendor" / "vgmstream"


set_work(HERE / "work")


def say(text):
    print("[story-editor] " + text, flush=True)


def venv_python():
    return VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def run(cmd, **kw):
    return subprocess.run([str(c) for c in cmd], **kw)


def ensure_venv():
    py = venv_python()
    if py.exists() and run([py, "-c", "import sys"], capture_output=True).returncode == 0:
        return py
    say("Creating the Python environment (first run only) ...")
    if VENV.exists():
        shutil.rmtree(VENV, ignore_errors=True)
    WORK.mkdir(parents=True, exist_ok=True)
    r = run([sys.executable, "-m", "venv", VENV])
    if r.returncode != 0 or not py.exists():
        sys.exit("Could not create the environment. On Linux install the 'python3-venv' package, then run again.")
    return py


def ensure_packages(py):
    ok = run([py, "-c", "import UnityPy"], capture_output=True).returncode == 0
    if ok:
        return
    say("Installing the required packages (UnityPy) ...")
    r = run([py, "-m", "pip", "install", "--disable-pip-version-check", "-r", HERE / "requirements.txt"])
    if r.returncode != 0:
        sys.exit("Package install failed (see the messages above). Check the internet connection and run again.")
    if run([py, "-c", "import UnityPy"], capture_output=True).returncode != 0:
        sys.exit("UnityPy still cannot be imported after the install.")


def load_config():
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_config(cfg):
    WORK.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def looks_like_data(folder):
    return folder.is_dir() and all((folder / f).exists() for f in MARKER_FILES)


def game_args(path):
    """--game <folder> for a game folder (it holds data/setting.u and data/lang.u), --data <folder> for a data
    folder, else None."""
    folder = Path(path).expanduser()
    if looks_like_data(folder / "data"):
        return ["--game", str(folder.resolve())]
    if looks_like_data(folder):
        return ["--data", str(folder.resolve())]
    return None


def ask_game_folder(cfg):
    say("Which folder holds the game? It is the folder the unpack tool made (it has a data folder inside).")
    say("A data folder (it holds setting.u and lang.u) works too.")
    while True:
        try:
            text = input("Game folder: ").strip().strip('"')
        except EOFError:
            sys.exit("No game folder given. Start again with: --game <folder>")
        found = game_args(text) if text else None
        if found:
            cfg["game"] = found
            save_config(cfg)
            return found
        say("That folder has no data/setting.u and data/lang.u, and no setting.u and lang.u. Try again (Ctrl+C to quit).")


def explain_cubism():
    """Characters need two things from Live2D. Their licences do not let us ship them: only say where to get them."""
    if not CORE.exists():
        say("Characters need the Live2D Cubism Core (live2dcubismcore.min.js). Live2D publishes it under its own")
        say("licence, which does not let us ship it, so this editor never downloads it. Get it here:")
        say("  " + CORE_PAGE + "  (the file is in the Cubism SDK for Web)")
        say("  direct file: " + CORE_DIRECT)
        say("Put it at: " + str(CORE))
        say("The editor uses it from the next start. Without it the characters checkbox does nothing.")
    if not FRAMEWORK.is_dir() or not any(FRAMEWORK.iterdir()):
        say("Characters play their idle motion with the Cubism Web Framework (the framework and shaders folders in")
        say("  " + str(CORE.parent) + "). Source: " + FRAMEWORK_PAGE)
        say("The setup step of the Live2D viewer (../l2d-viewer) builds it. Without it characters stand in their start pose.")


def vgm_platform():
    if os.name == "nt":
        return "win64" if platform.machine().endswith("64") else None
    return {"linux": "linux", "darwin": "mac"}.get(sys.platform)


def vgm_installed():
    return any((VGM_DIR / n).is_file() for n in ("vgmstream-cli.exe", "vgmstream-cli")) or shutil.which("vgmstream-cli")


def unzip_into(raw, folder):
    """Extracts a zip into folder; refuses a member that would land outside it."""
    folder = folder.resolve()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for info in z.infolist():
            target = (folder / info.filename).resolve()
            if target != folder and folder not in target.parents:
                raise ValueError("unsafe path in the zip: %s" % info.filename)
        folder.mkdir(parents=True, exist_ok=True)
        z.extractall(folder)
    for n in ("vgmstream-cli",):
        f = folder / n
        if f.is_file():
            f.chmod(f.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def offer_vgmstream(cfg):
    if vgm_installed() or cfg.get("vgmstream") == "no":
        return
    plat = vgm_platform()
    if not plat:
        say("Music and sounds need vgmstream-cli; there is no ready build for this system. Install it, then start")
        say("the editor with --vgmstream <vgmstream-cli>.")
        return
    name, digest = VGM_ZIPS[plat]
    url = "https://github.com/vgmstream/vgmstream/releases/download/%s/%s" % (VGM_RELEASE, name)
    say("The game's music and sounds play after vgmstream decodes them (open source, ISC licence, about 5 MB):")
    say(url)
    try:
        answer = input("Download it now into the vendor folder of the work folder? [y/N]: ").strip().lower()
    except EOFError:
        answer = ""
    if answer != "y":
        cfg["vgmstream"] = "no"
        save_config(cfg)
        say("Skipped. The editor works without sound. Delete config.json in the work folder to be asked again.")
        return
    try:
        with urllib.request.urlopen(url, timeout=120) as resp:
            raw = resp.read()
        got = hashlib.sha256(raw).hexdigest()
        if got != digest:
            say("Download refused: its sha256 is %s, the release says %s. Nothing was written." % (got, digest))
            return
        unzip_into(raw, VGM_DIR)
        say("vgmstream saved.")
    except Exception as exc:  # network and zip errors vary
        say("Download failed (%s). Unpack %s into %s by hand." % (exc, url, VGM_DIR))
        return
    if not shutil.which("ffmpeg"):
        say("No ffmpeg on PATH: the editor keeps the sounds as WAV files (larger cache). With ffmpeg it keeps Ogg.")


def option_value(args, name):
    for n, a in enumerate(args):
        if a == name and n + 1 < len(args):
            return args[n + 1]
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    return None


def main():
    if sys.version_info < (3, 10):
        sys.exit("Python 3.10 or newer is needed. This is %s." % sys.version.split()[0])
    args = sys.argv[1:]
    work = option_value(args, "--work") or os.environ.get("TH_STORY_WORK")
    if work:
        set_work(work)
    py = ensure_venv()
    ensure_packages(py)
    cfg = load_config()

    has_game = any(option_value(args, f) for f in ("--game", "--data")) or os.environ.get("TH_GAME")
    if not has_game:
        found = game_args(cfg["game"][1]) if cfg.get("game") else None
        args = (found or ask_game_folder(cfg)) + args
    if not option_value(args, "--work"):
        args = ["--work", str(WORK)] + args
    if "--open" not in args and "--export" not in args and "--no-open" not in args:
        args.append("--open")
    args = [a for a in args if a != "--no-open"]
    explain_cubism()
    if "--vgmstream" not in args:
        offer_vgmstream(cfg)

    say("Starting. Page: http://127.0.0.1:4310 (Ctrl+C stops it).")
    env = dict(os.environ, PYTHONUTF8="1")
    try:
        rc = run([py, "-X", "utf8", HERE / "story_editor.py"] + args, env=env).returncode
    except KeyboardInterrupt:
        rc = 0
    sys.exit(rc)


if __name__ == "__main__":
    main()
