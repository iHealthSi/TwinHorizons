"""Loop-video export: model idle clip + hair physics -> PNG frames -> VP9 .webm with alpha -> gates.

Spine models, animated cards and title screens (keys girlNN/2daXX, title/NAME) take the same path: their clip is an
exact loop (no physics); a card or title shows its scene (background, logo, the Sky title's particles) unless
--no-background / --no-logo / --no-effects. The particles restart every video length with the same random numbers
(particles.js periodic mode), after a warm-up of whole video lengths, so the last frame meets the first.

Called as `l2d_viewer.py export girlNN/l2dSUIT`. Steps, each printed as one line:
  1. extract the bundle (cached), with its patches      PATCHES ... / EXTRACT ...
  2. serve the viewer files on a private port           SERVE ...
  3. render.mjs: warm-up, measure, render frames        MEASURE / HIDE / FRAME / RENDER OK|FAIL
  4. ffmpeg: frames -> <name>.webm (+ <name>.png)       ENCODE OK|FAIL
  5. gates.mjs: seam, margin, background, ...           GATE <name> PASS|FAIL|INFO {numbers}
  6. report.json, then the last line: EXPORT OK <dir>  or  EXPORT FAIL <reason>

Loop length: whole periods of the idle clip (the clip is a seamless loop in Unity), at least --seconds
(default 6 s). Physics is not periodic at first: it runs at least `--warmup-periods` clip periods (default 8), then
loop by loop until the parameters repeat exactly after p loops (render.mjs, PERIOD line), and the video holds a whole
number of those cycles (up to --max-seconds). The seam gate wants the extra frame equal to frame 0 (exact by default;
--seam-max-diff N allows RGBA values to differ by up to N).
"""
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import threading
import types
from http.server import ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
WARMUP_PERIODS = 8


def say(s):
    print(s, flush=True)


def find_playwright(node):
    """Folder that holds node_modules/playwright (global npm root)."""
    try:
        root = subprocess.run(["npm.cmd" if os.name == "nt" else "npm", "root", "-g"], capture_output=True,
                              text=True, timeout=60).stdout.strip()
        if root and os.path.isdir(os.path.join(root, "playwright")):
            return root
    except Exception:
        pass
    guess = os.path.join(os.environ.get("APPDATA", ""), "npm", "node_modules")
    return guess if os.path.isdir(os.path.join(guess, "playwright")) else ""


def run(args, ensure_extracted):
    import l2d_viewer
    if os.name != "nt" and threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))   # the viewer stops this export: run the finally blocks
    key = args.key
    spine = l2d_viewer.key_format(key) != "live2d"
    girl, suit = key.split("/")
    name = "%s-%s" % (girl, suit if girl == "title" or spine else suit[3:])
    out = os.path.abspath(args.out or os.path.join(args.cache, "exports", name))
    if os.path.isdir(out) and not os.listdir(out):
        os.rmdir(out)                                    # an empty folder is fine
    if os.path.isdir(out) and os.listdir(out):
        if not os.path.isfile(os.path.join(out, ".l2d-export")):
            say("EXPORT FAIL --out %s is not empty and is not an earlier export (no .l2d-export marker)" % out)
            return 2
        shutil.rmtree(out)   # only a folder this tool made (marker) is replaced
    os.makedirs(out)
    open(os.path.join(out, ".l2d-export"), "w").write(key + "\n")
    frames_dir = os.path.join(out, "frames")

    for need, what in ((args.core, "Cubism core"), (args.framework, "framework (run setup)"), (args.shaders, "shaders")):
        if spine and what != "Cubism core":
            continue                                     # the render page loads the core script, nothing more
        if not os.path.exists(need):
            say("EXPORT FAIL missing %s: %s" % (what, need))
            return 2

    try:
        variant = l2d_viewer.catalog.custom_variant(l2d_viewer.bundle_roots(args), args.cache, key)
        source = variant["customBase"] if variant else key
        mdir = ensure_extracted(args, source)
    except FileNotFoundError as e:                       # unknown key: keep the last-line contract
        say("EXPORT FAIL %s" % e)
        return 2
    except Exception as e:                               # e.g. unity_l2d.NoModelError: a bundle with no model
        say("EXPORT FAIL %s: %s" % (type(e).__name__, e))
        return 2
    if spine:
        payload = l2d_viewer.spine_payload(args, key, mdir)
        srep = payload.get("spine") or {}
        anims = srep.get("animations") or {}
        beh = payload.get("behaviour") or {}
        motion = args.motion or (beh["idle"][0][0]["clip"] if beh.get("idle") else None)
        if not motion or motion not in anims:
            idle = [n for n in sorted(anims) if "stand" in n.lower() or "idle" in n.lower()] or sorted(anims)
            motion = args.motion if args.motion in anims else (idle[0] if idle else None)
        if not motion:
            say("EXPORT FAIL no clip (animations: %s)" % ", ".join(sorted(anims)[:10]))
            return 2
        period = float(anims[motion])
        applied, model3, warmup = [], None, 0.0
        scene = {"background": not args.no_background, "logo": not args.no_logo, "effects": not args.no_effects}
        if getattr(args, "aspect", 0):
            scene["aspect"] = args.aspect
        say("PATCHES none (Spine)")
    else:
        r = _live2d_prelude(args, source, mdir)  # resolve idle on the base, serve the variant below
        if isinstance(r, int):
            return r
        motion, period, applied, model3, rep = r
    want = args.seconds or 6.0
    cycles = max(1, math.ceil(want / period - 1e-6))
    frames = cycles * int(round(period * args.fps))   # whole clip periods in steps (render.html: N = round(period*fps))
    if spine:
        say("EXTRACT %s: Spine clip %s (%.3f s) x %d = %d frames at %d fps%s" % (
            key, motion, period, cycles, frames, args.fps,
            "; scene: " + ", ".join(k for k, v in scene.items() if v and (k == "background" or key.startswith("title/")))
            if payload.get("scene") else ""))
    else:
        # whole periods, so frame 0 is clip time 0. This is the minimum: render.mjs goes on loop by loop until the
        # physics repeats exactly (girl06/l2d08 needed 64 loops)
        wp = getattr(args, "warmup_periods", 0) or WARMUP_PERIODS
        warmup = period * max(wp, math.ceil(8.0 / period))
        say("EXTRACT %s: %d motions, %d physics settings; idle clip %s (%.3f s) x %d = %d frames at %d fps"
            % (key, len(rep["motions"]), rep["physicsSettings"], motion, period, cycles, frames, args.fps))
    return _render_encode(args, key, name, out, frames_dir, motion, period, frames, warmup, applied, model3,
                          {"kind": "spine", "key": key, "scene": scene,
                           "opaque": bool(payload.get("scene")) and scene["background"]} if spine else {"kind": "live2d"})


def _live2d_prelude(args, key, mdir):
    """(motion, period, applied patches, model3, extract record) of a Live2D export, or an exit code."""
    import catalog
    import patching
    rep = patching.model_record(mdir)             # extract.json + the model's applied patches
    anim = json.load(open(os.path.join(mdir, "animator.json"), encoding="utf-8"))
    beh = catalog.behaviour(key, rep, anim, args.tables)
    motion = args.motion or beh.get("stand") or (beh["idle"][0][0]["clip"] if beh["idle"] else None)
    if not motion or motion not in rep["motions"]:
        say("EXPORT FAIL no idle clip (motions: %s)" % ", ".join(sorted(rep["motions"])[:10]))
        return 2
    model3 = rep["model3"]
    applied = [{"id": p["id"], "version": p["version"]} for p in rep.get("patches", []) if p.get("state") == "applied"]
    say("PATCHES " + (", ".join("%s v%d" % (p["id"], p["version"]) for p in applied) or "none")
        + (" (switch with: patches apply|revert %s <id>)" % key if rep.get("patches") else ""))
    period = float(rep["motions"][motion]["duration"])
    return motion, period, applied, model3, rep


STAGE_TIMEOUT = 30 * 60   # seconds for the render stage and for the encode stage
GATES_TIMEOUT = 5 * 60


def kill_tree(p):
    """Stops a child and everything it started (node's browser, ffmpeg): on Windows kill() stops only the child."""
    if p is None or p.poll() is not None:
        return
    pid = getattr(p, "pid", None)
    if os.name == "nt":
        if pid:
            try:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, timeout=30)
            except (OSError, subprocess.SubprocessError):
                pass
    else:
        # Not a new session plus killpg: that would also keep Ctrl+C in the viewer's console from reaching the
        # children. SIGTERM lets node close its browser and export.py run its cleanup (see run); then SIGKILL.
        try:
            p.terminate()
            p.wait(timeout=5)
            return
        except Exception:
            pass
    try:
        p.kill()
    except OSError:
        pass


def _kill(p):
    if p is not None and p.poll() is None:
        try:
            kill_tree(p)
            p.wait(timeout=30)
        except Exception:
            pass


def _watch(p, flag, timeout):
    def expire():
        flag.append(True)
        kill_tree(p)
    t = threading.Timer(timeout, expire)
    t.daemon = True
    t.start()
    return t


def _render_encode(args, key, name, out, frames_dir, motion, period, frames, warmup, applied, model3, kind):
    import l2d_viewer
    # private server (same handler as the viewer)
    class H(l2d_viewer.Handler):
        pass
    H.args = args
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), H)
    kids = []
    try:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return _stages(args, key, name, out, frames_dir, motion, period, frames, warmup, applied, model3, kind,
                       srv, kids)
    except Exception as e:
        say("EXPORT FAIL %s: %s" % (type(e).__name__, e))
        return 1
    finally:
        for k in kids:
            _kill(k)
        srv.shutdown()


def _stages(args, key, name, out, frames_dir, motion, period, frames, warmup, applied, model3, kind, srv, kids):
    port = srv.server_address[1]
    say("SERVE http://127.0.0.1:%d" % port)

    job = {"url": "http://127.0.0.1:%d" % port, "base": "/models/%s/" % key, "model3": model3,
           "motion": motion, "fps": args.fps, "frames": frames, "warmup": warmup,
           "warmupMaxLoops": getattr(args, "warmup_max_loops", 256), "maxSeconds": getattr(args, "max_seconds", 30),
           "width": args.width, "height": args.height, "margin": 0 if kind.get("opaque") else 0.02,
           "hide": [h for h in args.hide.split(",") if h], "autoHide": not args.no_auto_hide,
           "out": frames_dir, "playwright": find_playwright(args.node), **kind}
    jf = os.path.join(out, "job.json")
    json.dump(job, open(jf, "w"), indent=1)
    say("STAGE render")
    rp = subprocess.Popen([args.node, os.path.join(HERE, "render.mjs"), "--job", jf], text=True, encoding="utf-8",
                          errors="replace", stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    kids.append(rp)
    rtimeout = []
    rtimer = _watch(rp, rtimeout, STAGE_TIMEOUT)
    rlines = []
    for ln in rp.stdout:   # streamed: the page shows FRAME n/N while the frames are written
        ln = ln.rstrip("\n")
        rlines.append(ln)
        if ln.startswith(("MEASURE", "HIDE", "PERIOD", "RENDER", "FRAME")):
            say(ln)
    rp.wait()
    rtimer.cancel()
    if rtimeout:
        say("EXPORT FAIL render timed out after %d s" % STAGE_TIMEOUT)
        return 1
    p = types.SimpleNamespace(returncode=rp.returncode, stdout="\n".join(rlines))
    if p.returncode or "RENDER OK" not in p.stdout:
        say(p.stdout[-2000:])
        say("EXPORT FAIL render")
        return 1
    render = json.load(open(os.path.join(frames_dir, "render.json"), encoding="utf-8"))
    # the renderer may lengthen the loop to a whole number of physics periods (render.mjs, PERIOD)
    frames = render["frames"]
    cycles = frames // int(round(period * args.fps))

    webm = os.path.join(out, name + ".webm")
    png = os.path.join(out, name + ".png")
    enc = [args.ffmpeg, "-v", "error", "-y", "-framerate", str(args.fps), "-start_number", "0",
           "-i", os.path.join(frames_dir, "f_%05d.png"), "-frames:v", str(frames),
           "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0", "-crf", "18", "-row-mt", "1",
           "-auto-alt-ref", "0", "-cpu-used", "3", "-metadata:s:v:0", "alpha_mode=1", webm]
    say("STAGE encode")
    ep = subprocess.Popen(enc[:1] + ["-progress", "pipe:1", "-nostats"] + enc[1:], text=True, encoding="utf-8",
                          errors="replace", stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    kids.append(ep)
    etimeout = []
    etimer = _watch(ep, etimeout, STAGE_TIMEOUT)
    err = []
    t = threading.Thread(target=lambda: err.append(ep.stderr.read()), daemon=True)
    t.start()
    for ln in ep.stdout:
        if ln.startswith("frame="):
            say("ENCODING %s/%d" % (ln.strip().split("=", 1)[1], frames))
    ep.wait()
    t.join()
    etimer.cancel()
    if etimeout:
        say("EXPORT FAIL encode timed out after %d s" % STAGE_TIMEOUT)
        return 1
    if ep.returncode or not os.path.isfile(webm):
        say("ENCODE FAIL " + "".join(err)[-800:])
        say("EXPORT FAIL encode")
        return 1
    shutil.copyfile(os.path.join(frames_dir, "f_00000.png"), png)
    say("ENCODE OK %s (%.1f MB)" % (webm, os.path.getsize(webm) / 1e6))

    say("STAGE gates")
    try:
        g = subprocess.run([args.node, os.path.join(HERE, "gates.mjs"), "--frames", frames_dir, "--webm", webm,
                        "--ffmpeg", args.ffmpeg, "--seam-max-diff", str(getattr(args, "seam_max_diff", 0) or 0)]
                           + (["--opaque"] if kind.get("opaque") else []),
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=GATES_TIMEOUT)
    except subprocess.TimeoutExpired:
        say("EXPORT FAIL gates timed out after %d s" % GATES_TIMEOUT)
        return 1
    try:
        gates = json.loads(g.stdout.strip().splitlines()[-1])
    except Exception:
        say("GATES FAIL " + (g.stdout + g.stderr)[-1500:])
        say("EXPORT FAIL gates")
        return 1
    for gname, v in gates["gates"].items():
        detail = {k: x for k, x in v.items() if k != "pass"}
        verdict = "INFO" if v.get("info") else "PASS" if v["pass"] else "FAIL"
        detail.pop("info", None)
        say("GATE %-10s %s %s" % (gname, verdict, json.dumps(detail, ensure_ascii=False)))
    report = {"key": key, "webm": webm, "png": png, "motion": motion, "period": period, "cycles": cycles,
              "frames": frames, "fps": args.fps, "warmup": render.get("warmup", warmup),
              "physicsPeriod": render.get("physicsPeriod"), "patches": applied, "model3": model3, "kind": kind["kind"],
              "width": render["width"],
              "height": render["height"], "hidden": render["hidden"], "sceneryRule": render["sceneryRule"],
              "gates": gates["gates"], "pass": gates["pass"]}
    json.dump(report, open(os.path.join(out, "report.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    if not args.keep_frames and gates["pass"]:
        shutil.rmtree(frames_dir, ignore_errors=True)
    if gates["pass"]:
        say("EXPORT OK " + out)
        return 0
    say("EXPORT FAIL gates: " + ", ".join(k for k, v in gates["gates"].items() if not v["pass"]))
    return 1
