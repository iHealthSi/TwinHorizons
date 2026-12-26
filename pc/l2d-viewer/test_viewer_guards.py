"""Checks of the viewer's request guards and of gates.mjs (seam and webm gates) on small synthetic data.

    python -m unittest test_viewer_guards.py

Needs node, ffmpeg (libvpx-vp9) and ffprobe on PATH for the gate tests; no game data.
"""
import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import unittest.mock
from http.server import ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import l2d_viewer  # noqa: E402


class GameFolder(unittest.TestCase):
    """--game fills --data, --apk and --cards; a part that is not there stays empty; explicit flags win."""

    def resolve(self, game, **kw):
        args = types.SimpleNamespace(game=game, bundles=kw.get("bundles"), apk=kw.get("apk"), cards=kw.get("cards"))
        l2d_viewer.resolve_game(args)
        return args

    def test_parts_of_the_game_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "extra", "pc"))
            for rel in ("game.apk", os.path.join("extra", "pc", "cards.json")):
                open(os.path.join(tmp, rel), "w").close()
            a = self.resolve(tmp)
            self.assertEqual(a.bundles, os.path.join(tmp, "data"))
            self.assertEqual(a.apk, os.path.join(tmp, "game.apk"))
            self.assertEqual(a.cards, os.path.join(tmp, "extra", "pc", "cards.json"))

    def test_missing_optional_parts_stay_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self.resolve(tmp)
            self.assertEqual((a.apk, a.cards), ("", ""))

    def test_explicit_flags_win(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self.resolve(tmp, bundles="D", apk="A.apk", cards="C.json")
            self.assertEqual((a.bundles, a.apk, a.cards), ("D", "A.apk", "C.json"))

    def test_no_game_no_data(self):
        self.assertIsNone(self.resolve(None).bundles)


class RuntimeHelp(unittest.TestCase):
    def test_missing_parts_say_where_to_get_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            msg = l2d_viewer.runtime_help(os.path.join(tmp, "core.js"), os.path.join(tmp, "fw"))
            self.assertIn("https://www.live2d.com/en/sdk/download/web/", msg)
            self.assertIn("https://github.com/Live2D/CubismWebFramework", msg)
            self.assertIn("licence", msg)

    def test_nothing_missing_nothing_said(self):
        with tempfile.TemporaryDirectory() as tmp:
            core, fw = os.path.join(tmp, "core.js"), os.path.join(tmp, "fw")
            os.makedirs(fw)
            open(core, "w").close()
            open(os.path.join(fw, "live2dcubismframework.js"), "w").close()
            self.assertEqual(l2d_viewer.runtime_help(core, fw), "")


class ExportArgs(unittest.TestCase):
    def test_good_body(self):
        flags = l2d_viewer.export_args({"key": "girl04/l2d8001", "seconds": 6, "height": 1600, "fps": 30,
                                        "motion": "Mgirl04_stand", "hide": ["D_PSD_01", "ArtMesh 2"],
                                        "keepScenery": True})
        self.assertEqual(flags, ["--seconds", "6.0", "--fps", "30", "--height", "1600", "--motion", "Mgirl04_stand",
                                 "--hide", "D_PSD_01,ArtMesh 2", "--no-auto-hide"])

    def test_patches_are_not_an_export_flag(self):
        # the export renders the model as its patches stand (POST /api/patch), so a body field changes nothing
        self.assertEqual(l2d_viewer.export_args({"key": "girl11/l2d00", "variant": "skin"}), [])

    def test_many_hidden_layers(self):
        # the Layers panel can hide every mesh of a large model (girl05/l2d08: 874)
        flags = l2d_viewer.export_args({"key": "girl05/l2d08", "hide": ["D_%d" % i for i in range(900)]})
        self.assertEqual(flags[0], "--hide")
        self.assertEqual(len(flags[1].split(",")), 900)

    def test_spine_scene_flags(self):
        # Spine models, cards and titles export too; their scene parts are switched off one by one
        self.assertEqual(l2d_viewer.export_args({"key": "title/sky", "background": True, "logo": False, "effects": False}),
                         ["--no-logo", "--no-effects"])
        self.assertEqual(l2d_viewer.export_args({"key": "girl04/2da3022", "background": False}), ["--no-background"])

    def test_defaults_left_out(self):
        self.assertEqual(l2d_viewer.export_args({"key": "girl04/l2d8001", "seconds": 0, "width": None}), [])

    def test_refused(self):
        bad = [
            {"key": "../x"},
            {"key": 5},
            {"key": "girl04/l2d8001", "fps": 10 ** 400},
            {"key": "girl04/l2d8001", "seconds": 1e400},
            {"key": "girl04/l2d8001", "seconds": 600},
            {"key": "girl04/l2d8001", "seconds": "6"},
            {"key": "girl04/l2d8001", "seconds": True},
            {"key": "girl04/l2d8001", "seconds": float("nan")},
            {"key": "girl04/l2d8001", "fps": 0.5},
            {"key": "girl04/l2d8001", "fps": 30.5},
            {"key": "girl04/l2d8001", "height": 100000},
            {"key": "girl04/l2d8001", "motion": "--out=C:/x"},
            {"key": "girl04/l2d8001", "motion": "a/b"},
            {"key": "girl04/l2d8001", "motion": 5},
            {"key": "girl04/l2d8001", "hide": ["a,b"]},
            {"key": "girl04/l2d8001", "hide": "a"},
            {"key": "girl04/l2d8001", "hide": ["-x"]},
            {"key": "girl04/l2d8001", "hide": ["x"] * 4097},
        ]
        for body in bad:
            with self.assertRaises(ValueError, msg=repr(body)[:80]):
                l2d_viewer.export_args(body)


class LocalRequests(unittest.TestCase):
    """A live server on a free port; requests with other Host or Origin headers are refused."""

    @classmethod
    def setUpClass(cls):
        class H(l2d_viewer.Handler):
            jobs = {}
            args = types.SimpleNamespace(cache=tempfile.mkdtemp(), bundles=tempfile.mkdtemp(), tables=None,
                                         apk="", apk_bundles="")

            def log_message(self, *a):
                pass
        cls.H = H
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.H.args.cache, ignore_errors=True)
        shutil.rmtree(cls.H.args.bundles, ignore_errors=True)

    def req(self, method, path, headers=None, body=None, gui=True):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.putrequest(method, path, skip_host=True)
        for k, v in (headers if headers is not None else {"Host": "127.0.0.1:%d" % self.port}).items():
            c.putheader(k, v)
        if method == "POST" and gui:
            c.putheader("X-TH-GUI", "1")
        data = json.dumps(body).encode() if body is not None else b""
        c.putheader("Content-Length", str(len(data)))
        c.endheaders(data)
        r = c.getresponse()
        out = (r.status, json.loads(r.read() or b"{}"))
        c.close()
        return out

    def test_custom_outfit(self):
        import io
        import zipfile
        from pathlib import Path

        def binary(path):
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            try:
                conn.request("GET", path)
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                return response.read()
            finally:
                conn.close()

        base, key = "girl02/l2d01", "girl02/l2d17_trial"
        page = "textures/texture_00.png"
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.multiple(self.H.args, bundles=tmp, cache=tmp):
            root = Path(tmp)
            bundle = root / "l2d" / (base + ".u")
            bundle.parent.mkdir(parents=True)
            bundle.write_bytes(bytes(18000))
            source = root / "models" / base
            variant = root / "custom" / key
            for folder, data in [(source, b"original"), (variant, b"replacement")]:
                (folder / "textures").mkdir(parents=True)
                (folder / page).write_bytes(data)
            (variant / "custom.json").write_text(json.dumps({"base": base, "name": "Trial"}))
            (source / "extract.json").write_text(json.dumps({"model3": "rig.model3.json", "textures": [page],
                                                             "motions": {"test_stand": {}, "test_nod": {}}}))
            (source / "animator.json").write_text("{}")
            (source / "rig.moc3").write_bytes(b"native")
            (variant / "rig.moc3").write_bytes(b"ignore")
            status, cat = self.req("GET", "/api/catalog")
            self.assertEqual(status, 200)
            rows = {m["key"]: m for m in cat["models"]}
            self.assertEqual(rows[key]["kind"], "Custom")
            self.assertEqual(rows[key]["customBase"], base)
            self.assertIn(base, rows)
            with unittest.mock.patch.object(l2d_viewer, "ensure_extracted", return_value=str(source)) as ensure:
                with unittest.mock.patch.object(l2d_viewer.catalog, "behaviour", return_value={"actions": ["nod"]}) as beh:
                    status, payload = self.req("GET", "/api/model/" + key)
                    self.assertEqual(status, 200)
                    self.assertEqual(ensure.call_args.args[1], base)
                    self.assertEqual(beh.call_args.args[0], base)
                    self.assertEqual(payload["behaviour"]["actions"], ["nod"])
                    self.assertEqual(payload["base"], "/models/" + key + "/")
                    self.assertEqual(payload["key"], key)
                with zipfile.ZipFile(io.BytesIO(binary("/api/zip/" + key))) as archive:
                    self.assertEqual(archive.read(key.replace("/", "-") + "/" + page), b"replacement")
            self.assertEqual(binary(payload["base"] + "rig.moc3"), b"native")
            self.assertEqual(binary(payload["base"] + page), b"replacement")
            self.assertEqual(binary("/models/" + base + "/" + page), b"original")
            (variant / "custom.json").write_text(json.dumps({"base": "../l2d01", "name": "Bad"}))
            self.assertIsNone(l2d_viewer.catalog.custom_variant(tmp, tmp, key))

    def test_own_host_passes(self):
        self.assertEqual(self.req("GET", "/api/job/none")[0], 404)   # past the guard, no such job
        self.assertEqual(self.req("GET", "/api/job/none", {"Host": "localhost:%d" % self.port})[0], 404)

    def test_other_host_refused(self):
        self.assertEqual(self.req("GET", "/api/job/none", {"Host": "evil.example:%d" % self.port})[0], 403)
        self.assertEqual(self.req("GET", "/api/job/none", {})[0], 403)

    def test_sec_fetch_site(self):
        for site, code in (("cross-site", 403), ("same-site", 403), ("same-origin", 404), ("none", 404)):
            h = {"Host": "127.0.0.1:%d" % self.port, "Sec-Fetch-Site": site}
            self.assertEqual(self.req("GET", "/api/job/none", h)[0], code, site)

    def test_post_needs_gui_header(self):
        h = {"Host": "127.0.0.1:%d" % self.port}
        self.assertEqual(self.req("POST", "/api/export", h, {"key": "girl04/l2d8001", "seconds": 3600}, gui=False)[0], 403)
        self.assertEqual(self.req("POST", "/api/export", h, {"key": "girl04/l2d8001", "seconds": 3600})[0], 400)

    def test_cross_site_post_refused(self):
        h = {"Host": "127.0.0.1:%d" % self.port, "Origin": "https://evil.example"}
        self.assertEqual(self.req("POST", "/api/export", h, {"key": "girl04/l2d8001"})[0], 403)
        h["Origin"] = "null"
        self.assertEqual(self.req("POST", "/api/export", h, {"key": "girl04/l2d8001"})[0], 403)

    def test_bad_export_values_refused(self):
        h = {"Host": "127.0.0.1:%d" % self.port, "Origin": "http://127.0.0.1:%d" % self.port}
        code, body = self.req("POST", "/api/export", h, {"key": "girl04/l2d8001", "seconds": 3600})
        self.assertEqual(code, 400)
        self.assertIn("seconds", body["error"])
        self.assertEqual(self.req("POST", "/api/export", h, [1, 2])[0], 400)

    def test_settings_cache_prepare_clear(self):
        h = {"Host": "127.0.0.1:%d" % self.port}
        os.makedirs(os.path.join(self.H.args.cache, "models", "girl04", "l2d01"), exist_ok=True)
        code, st = self.req("GET", "/api/cache", h)
        self.assertEqual(code, 200)
        self.assertTrue({"models", "unpacked", "bytes", "prepare"} <= set(st))
        code, st = self.req("POST", "/api/prepare", h, {})
        self.assertEqual(code, 200)
        for _ in range(50):                                   # no bundles here: the run ends at once
            if self.req("GET", "/api/cache", h)[1]["prepare"]["state"] != "running":
                break
            time.sleep(0.05)
        self.assertEqual(self.req("GET", "/api/cache", h)[1]["prepare"]["state"], "done")
        code, st = self.req("POST", "/api/clear", h, {})
        self.assertEqual(code, 200)
        self.assertFalse(os.path.exists(os.path.join(self.H.args.cache, "models")))
        h2 = {"Host": "127.0.0.1:%d" % self.port, "Origin": "https://evil.example"}
        self.assertEqual(self.req("POST", "/api/clear", h2, {})[0], 403)

    def test_bad_content_length_refused(self):
        for value in ("x", "-5"):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            c.putrequest("POST", "/api/export", skip_host=True)
            c.putheader("Host", "127.0.0.1:%d" % self.port)
            c.putheader("X-TH-GUI", "1")
            c.putheader("Content-Length", value)
            c.endheaders()
            r = c.getresponse()
            self.assertEqual(r.status, 400, value)
            c.close()

    def test_patch_endpoints(self):
        h = {"Host": "127.0.0.1:%d" % self.port}
        code, body = self.req("GET", "/api/patches", h)
        self.assertEqual(code, 200)
        self.assertEqual([p["id"] for p in body["patches"]], ["base-body-clips", "skin-tone", "base-body-blush"])
        self.assertEqual(body["errors"], [])
        for bad in ({"key": "../x", "id": "skin-tone", "on": True}, {"key": "girl11/l2d00", "id": "nope", "on": True},
                    {"key": "girl11/l2d00", "id": "skin-tone", "on": "yes"}):
            self.assertEqual(self.req("POST", "/api/patch", h, bad)[0], 400, bad)
        self.H.jobs["x"] = {"id": "x", "state": "running"}        # an export reads model folders without the lock
        try:
            code, body = self.req("POST", "/api/patch", h, {"key": "girl11/l2d00", "id": "skin-tone", "on": False})
        finally:
            del self.H.jobs["x"]
        self.assertEqual(code, 409)
        self.assertFalse(os.path.exists(os.path.join(self.H.args.cache, "patch-choices.json")))   # nothing stored
        h2 = {"Host": "127.0.0.1:%d" % self.port, "Origin": "https://evil.example"}
        self.assertEqual(self.req("POST", "/api/patch", h2, {"key": "girl11/l2d00", "id": "skin-tone"})[0], 403)

    def test_second_export_refused_while_one_runs(self):
        h = {"Host": "127.0.0.1:%d" % self.port}
        self.H.jobs["x"] = {"id": "x", "state": "running"}
        try:
            code, body = self.req("POST", "/api/export", h, {"key": "girl04/l2d8001"})
        finally:
            del self.H.jobs["x"]
        self.assertEqual(code, 409)


class Inside(unittest.TestCase):
    def test_path_resolving_outside_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root)
            open(os.path.join(root, "a.txt"), "w").close()
            self.assertEqual(l2d_viewer.Handler.inside(root, "a.txt"), os.path.realpath(os.path.join(root, "a.txt")))
            self.assertIsNone(l2d_viewer.Handler.inside(root, "../x"))
            real = os.path.realpath
            outside = os.path.realpath(tmp)
            with unittest.mock.patch("os.path.realpath", lambda p: outside if p.endswith("link") else real(p)):
                self.assertIsNone(l2d_viewer.Handler.inside(root, "link"))


class ExportJobs(unittest.TestCase):
    def test_log_keeps_the_last_64k(self):
        job = {"log": ""}
        for i in range(200):
            l2d_viewer.add_log(job, "%04d " % i + "x" * 1019 + "\n")
        self.assertEqual(len(job["log"]), l2d_viewer.LOG_KEEP)
        self.assertTrue(job["log"].endswith("x" * 1019 + "\n"))
        self.assertIn("0199", job["log"])
        self.assertNotIn("0000", job["log"])

    def test_only_20_finished_jobs_kept(self):
        jobs = {"j%d" % i: {"state": "done"} for i in range(30)}
        jobs["run"] = {"state": "running"}
        l2d_viewer.trim_jobs(jobs)
        self.assertEqual(len(jobs), 21)
        self.assertIn("run", jobs)
        self.assertNotIn("j0", jobs)
        self.assertIn("j29", jobs)

    def test_timeout_kills_the_child_and_fails_the_job(self):
        class Child:
            returncode = None

            def __init__(self, *a, **k):
                self.killed = threading.Event()
                self.stdout = self

            def __iter__(self):
                return self

            def __next__(self):
                self.killed.wait(10)
                raise StopIteration

            def kill(self):
                self.returncode = -9
                self.killed.set()

            def wait(self, timeout=None):
                return self.returncode

            def poll(self):
                return self.returncode
        made = []

        def popen(*a, **k):
            made.append(Child())
            return made[0]
        job = {"id": "x", "state": "running", "log": ""}
        with unittest.mock.patch("subprocess.Popen", popen):
            l2d_viewer.run_export_job(job, ["x"], tempfile.gettempdir(), timeout=0.2)
        self.assertEqual(job["state"], "failed")
        self.assertIn("timed out", job["log"])
        self.assertTrue(made[0].killed.is_set())


class CacheLock(unittest.TestCase):
    """One extraction per model folder across processes (viewer, export subprocess, CLI)."""

    def test_second_holder_waits_then_times_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(tmp, "models", "girl04", "l2d01")
            with l2d_viewer._cache_lock(folder):
                self.assertTrue(os.path.isfile(folder + ".lock"))
                with self.assertRaises(TimeoutError):
                    with l2d_viewer._cache_lock(folder, wait=0.5):
                        pass
            self.assertFalse(os.path.exists(folder + ".lock"))
            with l2d_viewer._cache_lock(folder, wait=0.5):     # free again
                pass

    def test_stale_lock_is_taken_over(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(tmp, "m")
            open(folder + ".lock", "w").close()
            old = os.path.getmtime(folder + ".lock") - 3600
            os.utime(folder + ".lock", (old, old))
            with l2d_viewer._cache_lock(folder, wait=0.5):
                pass


class BundleRoots(unittest.TestCase):
    """Bundles the data folder lacks (custom Neptune, girl27) come from the game APK into a second root."""

    def test_apk_import_and_two_roots(self):
        import zipfile
        import catalog
        pad = b"\0" * catalog.MIN_MODEL_BUNDLE      # scan() leaves out bundles too small to hold a model
        with tempfile.TemporaryDirectory() as tmp:
            main, extra, apk = os.path.join(tmp, "main"), os.path.join(tmp, "extra"), os.path.join(tmp, "r.apk")
            os.makedirs(os.path.join(main, "l2d", "girl04"))
            with open(os.path.join(main, "l2d", "girl04", "l2d01.u"), "wb") as f:
                f.write(b"main" + pad)
            with zipfile.ZipFile(apk, "w") as z:
                z.writestr("assets/l2d/girl04/l2d01.u", b"apk copy of a bundle main has" + pad)
                z.writestr("assets/l2d/girl27/l2d01.u", b"neptune" + pad)
                z.writestr("assets/l2d/girl27/notes.txt", b"not a bundle")
                z.writestr("assets/other/girl27/l2d02.u", b"not under l2d")
            args = types.SimpleNamespace(bundles=main, apk=apk, apk_bundles=extra)
            self.assertEqual(l2d_viewer.import_apk_bundles(args), ["girl27/l2d01"])
            self.assertEqual(l2d_viewer.import_apk_bundles(args), [])                 # once
            roots = l2d_viewer.bundle_roots(args)
            self.assertEqual([(g, s) for g, s, _ in catalog.scan(roots)], [("girl04", "l2d01"), ("girl27", "l2d01")])
            self.assertEqual(catalog.find_bundle(roots, "girl04/l2d01"), os.path.join(main, "l2d", "girl04", "l2d01.u"))
            self.assertEqual(catalog.find_bundle(roots, "girl27/l2d01"), os.path.join(extra, "l2d", "girl27", "l2d01.u"))
            self.assertIsNone(catalog.find_bundle(roots, "girl27/l2d02"))
            args.apk = ""
            self.assertEqual(l2d_viewer.import_apk_bundles(args), [])                 # '' = off

    def test_bundle_without_model_is_left_out(self):
        """l2d/girl111/l2d999.u of the game data is 363 bytes with no model; it stopped the bulk unpack."""
        import catalog
        pad = b"\0" * catalog.MIN_MODEL_BUNDLE
        with tempfile.TemporaryDirectory() as tmp:
            first, second = os.path.join(tmp, "a"), os.path.join(tmp, "b")
            for root, name, data in ((first, "l2d999.u", b"tiny"), (first, "l2d01.u", b"tiny"),
                                     (second, "l2d01.u", pad), (first, "l2d02.u", pad)):
                os.makedirs(os.path.join(root, "l2d", "girl111"), exist_ok=True)
                with open(os.path.join(root, "l2d", "girl111", name), "wb") as f:
                    f.write(data)
            rows = catalog.scan([first, second])
            self.assertEqual([(g, s) for g, s, _ in rows], [("girl111", "l2d01"), ("girl111", "l2d02")])
            self.assertEqual(rows[0][2], os.path.join(second, "l2d", "girl111", "l2d01.u"))   # the real one wins


class PrepareRun(unittest.TestCase):
    """The bulk unpack (Settings) must end in a final state and go on after a model that fails."""

    def run_prepare(self, fail):
        args = types.SimpleNamespace()
        done = []

        def fake_extract(a, key, force=False):
            if key == "girl111/l2d999":
                raise fail
            done.append(key)

        with unittest.mock.patch.object(l2d_viewer, "model_keys", lambda a: ["girl01/l2d01", "girl111/l2d999",
                                                                             "girl113/l2d01"]), \
                unittest.mock.patch.object(l2d_viewer, "is_current", lambda a, k, c=None: False), \
                unittest.mock.patch.object(l2d_viewer, "ensure_extracted", fake_extract):
            l2d_viewer.Prepare.state = {"state": "idle"}
            self.assertTrue(l2d_viewer.Prepare.start(args))
            for _ in range(100):
                if l2d_viewer.Prepare.state["state"] != "running":
                    break
                time.sleep(0.05)
        return l2d_viewer.Prepare.state, done

    def test_model_error_is_recorded_and_the_rest_unpacked(self):
        import unity_l2d
        st, done = self.run_prepare(unity_l2d.NoModelError("no CubismMoc in l2d999.u"))
        self.assertEqual(st["state"], "done")
        self.assertEqual(done, ["girl01/l2d01", "girl113/l2d01"])
        self.assertEqual(st["done"], 3)
        self.assertIn("girl111/l2d999: NoModelError", st["errors"][0])

    def test_system_exit_never_leaves_it_running(self):
        st, done = self.run_prepare(SystemExit("from a library"))
        self.assertEqual(st["state"], "failed")
        self.assertIn("girl111/l2d999", st["errors"][-1])
        self.assertEqual(st["current"], "")


FF = shutil.which("ffmpeg")
NODE = shutil.which("node")


@unittest.skipUnless(FF and NODE and shutil.which("ffprobe"), "node, ffmpeg or ffprobe missing")
class Gates(unittest.TestCase):
    """gates.mjs on a 64x48 loop of 6 frames: an opaque square moving on a transparent background."""
    W, H, N = 64, 48, 6

    @classmethod
    def setUpClass(cls):
        from PIL import Image
        cls.tmp = tempfile.mkdtemp()
        cls.frames = os.path.join(cls.tmp, "frames")
        os.makedirs(cls.frames)
        cls.Image = Image
        for i in range(cls.N + 1):                # frame N = frame 0: the seam frame
            cls.frame(i % cls.N).save(os.path.join(cls.frames, "f_%05d.png" % i))
        with open(os.path.join(cls.frames, "render.json"), "w") as f:
            json.dump({"width": cls.W, "height": cls.H, "frames": cls.N, "fps": 6}, f)
        cls.good = cls.encode(cls.frames, "good.webm")
        # same loop, but from frame 3 on the alpha plane is opaque everywhere
        bad_frames = os.path.join(cls.tmp, "bad")
        os.makedirs(bad_frames)
        for i in range(cls.N):
            im = cls.frame(i)
            if i >= 3:
                im.putalpha(255)
            im.save(os.path.join(bad_frames, "f_%05d.png" % i))
        cls.bad = cls.encode(bad_frames, "bad.webm")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def frame(cls, i):
        im = cls.Image.new("RGBA", (cls.W, cls.H), (0, 0, 0, 0))
        x = 12 + 4 * i
        for y in range(14, 34):
            for xx in range(x, x + 20):
                im.putpixel((xx, y), (200, 80, 120, 255))
        return im

    @classmethod
    def encode(cls, frames, name):
        out = os.path.join(cls.tmp, name)
        subprocess.run([FF, "-v", "error", "-y", "-framerate", "6", "-start_number", "0",
                        "-i", os.path.join(frames, "f_%05d.png"), "-frames:v", str(cls.N),
                        "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0", "-crf", "18",
                        "-auto-alt-ref", "0", "-metadata:s:v:0", "alpha_mode=1", out], check=True)
        return out

    def gates(self, webm, *extra):
        r = subprocess.run([NODE, os.path.join(HERE, "gates.mjs"), "--frames", self.frames, "--webm", webm,
                            "--ffmpeg", FF, *extra], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])["gates"]

    def set_seam_pixel(self, rgba):
        im = self.frame(0)
        im.putpixel((30, 20), rgba)
        im.save(os.path.join(self.frames, "f_%05d.png" % self.N))

    def tearDown(self):
        self.frame(0).save(os.path.join(self.frames, "f_%05d.png" % self.N))

    def test_exact_loop_passes(self):
        g = self.gates(self.good)
        self.assertTrue(g["seam"]["pass"], g["seam"])
        self.assertEqual(g["seam"]["maxDiff"], 0)
        self.assertTrue(g["webm"]["pass"], g["webm"])
        self.assertEqual(g["webm"]["decodedFrames"], self.N)

    def test_seam_off_by_one_fails_unless_allowed(self):
        self.set_seam_pixel((201, 80, 120, 255))
        g = self.gates(self.good)
        self.assertFalse(g["seam"]["pass"])
        self.assertEqual((g["seam"]["maxDiff"], g["seam"]["valuesDiffering"]), (1, 1))
        self.assertTrue(self.gates(self.good, "--seam-max-diff", "1")["seam"]["pass"])

    def test_detached_piece_is_reported_not_failed(self):
        # a piece apart from the body in one frame only (floating flowers, fish, tail blades in the game's models)
        p = os.path.join(self.frames, "f_%05d.png" % 2)
        im = self.frame(2)
        for y in range(37, 45):
            for x in range(4, 10):
                im.putpixel((x, y), (200, 80, 120, 255))
        im.save(p)
        try:
            r = subprocess.run([NODE, os.path.join(HERE, "gates.mjs"), "--frames", self.frames, "--ffmpeg", FF],
                               capture_output=True, text=True)
            out = json.loads(r.stdout.strip().splitlines()[-1])
        finally:
            self.frame(2).save(p)
        t = out["gates"]["tearing"]
        self.assertTrue(t["info"])
        self.assertEqual(t["framesWithTornPiece"], 1)
        self.assertTrue(out["pass"], out["gates"])

    def test_alpha_lost_after_frame_0_fails(self):
        g = self.gates(self.bad)["webm"]
        self.assertFalse(g["pass"])
        self.assertGreaterEqual(g["maxSolidShareDriftFrame"], 3)
        self.assertGreater(g["maxSolidShareDrift"], 0.5)


if __name__ == "__main__":
    unittest.main()
