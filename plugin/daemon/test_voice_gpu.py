"""Voice on an NVIDIA machine: whisper.cpp's pinned CUDA build, checked by sha256 before it is unpacked, run as
whisper-server, and the CPU whenever it is missing, doesn't match, won't start or finds no GPU. No real GPU, no
download: the build is a zip made here and fetched from a file:// URL, and whisper-server is a small Python stand-in.
Run: python3 -m unittest discover -s plugin/daemon -k voice_gpu"""
import hashlib
import io
import json
import os
import stat
import sys
import tempfile
import textwrap
import unittest
import urllib.error
import urllib.request
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
if "peerlinkd" not in sys.modules:
    os.environ["PEERLINK_HOME"] = tempfile.mkdtemp(prefix="peerlink-voice-gpu-test-")

import peerlinkd as d  # noqa: E402
import voice  # noqa: E402
import peerlink_dictate as helper  # noqa: E402

PCM = b"\x00\x00" * 1600  # a tenth of a second of silence


def quiet(fn, *a, **kw):
    """fn's result, with the helper's events and helper.log lines kept: (result, events, log)."""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        got = fn(*a, **kw)
    evs = [json.loads(ln) for ln in out.getvalue().splitlines() if ln.strip()]
    return got, evs, err.getvalue()


def make_zip(folder, files, top="Release/"):
    path = os.path.join(folder, "whisper-cublas-test-bin-x64.zip")
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name if name.startswith(("..", "/")) else top + name, data)
    with open(path, "rb") as f:
        return path, hashlib.sha256(f.read()).hexdigest()


def build_for(zip_path, sha, version="v9.9.9", server="whisper-server.exe"):
    return {"version": version, "file": os.path.basename(zip_path), "bytes": os.path.getsize(zip_path),
            "sha256": sha, "top": "Release/", "server": server, "dir": f"whisper.cpp-{version}-cuda",
            "url": "file://" + ("/" if os.name == "nt" else "") + zip_path.replace(os.sep, "/")}


FILES = {"whisper-server.exe": b"MZ server", "whisper.dll": b"whisper", "ggml-cuda.dll": b"cuda" * 100}
PLATFORM = ("win32", "AMD64")


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.src = tempfile.mkdtemp()

    def pin(self, *builds):
        return mock.patch.dict(helper.CUDA_BUILDS, {PLATFORM: list(builds)}, clear=True)

    def install(self, kind="gpu"):
        steps = []
        got, _, log = quiet(helper.install_gpu, self.home, kind, *PLATFORM, step=steps.append)
        return got, steps, log

    def test_a_matching_build_is_unpacked_into_the_helpers_own_bin(self):
        zp, sha = make_zip(self.src, FILES)
        build = build_for(zp, sha)
        with self.pin(build):
            (backend, why), steps, log = self.install()
            self.assertEqual((backend, why), ("CUDA", ""))
            server, found = helper.gpu_server(self.home, *PLATFORM)
        self.assertEqual(server, os.path.join(self.home, "bin", build["dir"], "whisper-server.exe"))
        self.assertIs(found, build)
        self.assertEqual(sorted(os.listdir(os.path.join(self.home, "bin"))), [build["dir"]], "the zip is gone")
        self.assertIn("backend: installed whisper.cpp's CUDA build v9.9.9", log)
        self.assertTrue(any("fetching whisper.cpp's CUDA build" in s for s in steps), steps)

    def test_a_build_that_doesnt_match_its_sha256_is_never_unpacked_and_whisper_stays_on_the_cpu(self):
        zp, sha = make_zip(self.src, FILES)
        with self.pin(build_for(zp, "0" * 64)):
            (backend, why), steps, log = self.install()
            self.assertEqual(helper.gpu_server(self.home, *PLATFORM), ("", None))
        self.assertEqual(backend, "CPU")
        self.assertIn("checksum", why)
        self.assertIn("backend: the CUDA build wasn't installed", log)
        self.assertIn("Whisper runs on the CPU", log)
        self.assertEqual(os.listdir(os.path.join(self.home, "bin")), [], "nothing unpacked, nothing left behind")

    def test_a_response_longer_than_the_pin_is_cut_off_and_never_kept(self):
        zp, sha = make_zip(self.src, FILES)
        build = {**build_for(zp, sha), "bytes": 10}
        with self.pin(build):
            (backend, why), _, _ = self.install()
        self.assertEqual(backend, "CPU")
        self.assertIn("longer than its pinned 10 bytes", why)
        self.assertEqual(os.listdir(os.path.join(self.home, "bin")), [], "no partial file is left")

    def test_a_file_that_would_leave_the_build_folder_is_refused(self):
        zp, sha = make_zip(self.src, {**FILES, "Release/../../evil.exe": b"x"}, top="")
        with self.pin(build_for(zp, sha)):
            (backend, why), _, _ = self.install()
        self.assertEqual(backend, "CPU")
        self.assertIn("shouldn't", why)
        self.assertFalse(os.path.exists(os.path.join(self.home, "evil.exe")))
        self.assertEqual(os.listdir(os.path.join(self.home, "bin")), [])

    def test_a_build_without_whisper_server_is_refused(self):
        zp, sha = make_zip(self.src, {"whisper.dll": b"w"})
        with self.pin(build_for(zp, sha)):
            (backend, why), _, _ = self.install()
        self.assertEqual(backend, "CPU")
        self.assertIn("no whisper-server.exe", why)

    def test_a_changed_file_in_the_build_is_no_longer_used(self):
        zp, sha = make_zip(self.src, FILES)
        build = build_for(zp, sha)
        with self.pin(build):
            self.install()
            with open(os.path.join(self.home, "bin", build["dir"], "whisper.dll"), "wb") as f:
                f.write(b"wHisper")  # same size, other bytes
            _, _, log = quiet(helper.gpu_server, self.home, *PLATFORM)
            self.assertEqual(quiet(helper.gpu_server, self.home, *PLATFORM)[0], ("", None))
        self.assertIn("whisper.dll has changed", log)

    def test_a_disk_too_full_leaves_the_cpu_and_fetches_nothing(self):
        zp, sha = make_zip(self.src, FILES)
        with self.pin(build_for(zp, sha)), mock.patch.object(helper, "free_bytes", lambda folder: 1000), \
                mock.patch.object(helper, "fetch", side_effect=AssertionError("fetched")):
            (backend, why), _, _ = self.install()
        self.assertEqual(backend, "CPU")
        self.assertIn("not enough free disk space", why)

    def test_only_a_gpu_machine_with_a_pinned_build_fetches_one(self):
        zp, sha = make_zip(self.src, FILES)
        with self.pin(build_for(zp, sha)), mock.patch.object(helper, "fetch", side_effect=AssertionError("fetched")):
            for kind in ("cpu", "apple"):
                self.assertEqual(self.install(kind)[0], ("CPU", ""), kind)
            got, _, log = quiet(helper.install_gpu, self.home, "gpu", "linux", "x86_64")
        self.assertEqual(got[0], "CPU")
        self.assertIn("no CUDA build for this system", got[1])
        self.assertFalse(os.path.exists(os.path.join(self.home, "bin")))

    def test_an_update_keeps_the_build_an_earlier_version_installed_until_the_new_one_is_here(self):
        old_zip, old_sha = make_zip(self.src, FILES)
        old = build_for(old_zip, old_sha, version="v1.0.0")
        with self.pin(old):
            self.install()
        new_src = tempfile.mkdtemp()
        new_zip, new_sha = make_zip(new_src, {**FILES, "whisper.dll": b"newer"})
        new = build_for(new_zip, new_sha, version="v2.0.0")
        with self.pin(new, old):
            server, build = helper.gpu_server(self.home, *PLATFORM)
            self.assertIs(build, old, "the new pin isn't fetched yet: the old build stays in use, not the CPU")
            self.assertEqual(self.install()[0], ("CUDA", ""))
            self.assertIs(helper.gpu_server(self.home, *PLATFORM)[1], new)
        self.assertEqual(os.listdir(os.path.join(self.home, "bin")), [new["dir"]], "the old build is removed")

    def test_installing_again_keeps_a_build_already_here(self):
        zp, sha = make_zip(self.src, FILES)
        with self.pin(build_for(zp, sha)):
            self.install()
            with mock.patch.object(helper, "fetch", side_effect=AssertionError("fetched again")):
                self.assertEqual(self.install()[0], ("CUDA", ""))

    def test_the_real_pin_is_an_upstream_release_asset_at_a_fixed_version(self):
        import re
        self.assertTrue(helper.CUDA_BUILDS)
        for key, builds in helper.CUDA_BUILDS.items():
            for b in builds:
                self.assertRegex(b["url"], r"^https://github\.com/ggml-org/whisper\.cpp/releases/download/v\d+\.\d+\.\d+/"
                                 + re.escape(b["file"]) + "$", key)
                self.assertNotIn("latest", b["url"])
                self.assertRegex(b["sha256"], r"^[0-9a-f]{64}$")
                self.assertGreater(b["bytes"], 0)
                self.assertNotIn(os.sep, b["dir"])
        self.assertEqual(helper.cuda_builds("linux", "x86_64"), [])
        self.assertEqual(helper.cuda_builds("darwin", "arm64"), [])

    def test_the_install_records_the_backend_and_never_fails_on_the_gpu_part(self):
        import subprocess
        tmp = tempfile.mkdtemp()
        open(os.path.join(tmp, "py"), "w").close()
        zp, sha = make_zip(self.src, FILES)
        real_fetch = helper.fetch

        def fetch(url, dest, sha256, progress=None, size=0):
            if url.startswith("file:"):
                return real_fetch(url, dest, sha256, progress, size)
            open(dest, "w").close()
        with self.pin(build_for(zp, "f" * 64)), mock.patch.object(helper, "machine", lambda: "gpu"), \
                mock.patch.object(helper.sys, "platform", PLATFORM[0]), \
                mock.patch.object(helper.platform, "machine", lambda: PLATFORM[1]), \
                mock.patch.object(helper, "py_version", lambda p: (3, 12)), \
                mock.patch.object(helper, "venv_python", lambda home: os.path.join(home, "py")), \
                mock.patch.object(helper, "fetch", fetch), \
                mock.patch.object(helper, "run_step", lambda argv, step, limit: subprocess.CompletedProcess(argv, 0, "", "")):
            _, evs, _ = quiet(helper.main, ["install", "--home", tmp])
        self.assertEqual(evs[-1], {"event": "installed"}, evs)
        with open(os.path.join(tmp, "installed.json")) as f:
            mark = json.load(f)
        self.assertEqual(mark["gpu"], "CPU")
        self.assertIn("checksum", mark["gpu_why"])


# Like whisper-server v1.9.2 (examples/server/server.cpp): every route, /load included, is registered as
# request_path + route, and anything else is a 404.
FAKE_SERVER = textwrap.dedent('''
    import json, os, sys, threading, time
    from http.server import BaseHTTPRequestHandler, HTTPServer
    mode = open(sys.argv[0] + ".mode").read().strip()
    args = sys.argv[1:]
    port = int(args[args.index("--port") + 1])
    prefix = args[args.index("--request-path") + 1] if "--request-path" in args else ""
    with open(sys.argv[0] + ".argv", "w") as f:
        json.dump(args, f)
    if mode == "exit":
        sys.exit(1)
    print("the request path is " + prefix, flush=True)  # a server line that names it must not reach the log

    def device():
        if mode == "late":
            time.sleep(0.5)
        print("whisper_backend_init_gpu: " + ("no GPU found" if mode == "nogpu" else "using CUDA0 backend"), flush=True)
        if mode == "failinit":
            print("whisper_backend_init_gpu: failed to initialize CUDA0 backend", flush=True)

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def route(self):
            return self.path[len(prefix):] if self.path.startswith(prefix + "/") else None

        def do_GET(self):
            self.send_response(200 if self.route() == "/health" else 404)
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            if self.route() not in ("/inference", "/load"):
                self.send_response(404)
                self.end_headers()
                return
            if self.route() == "/load":
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"Load was successful!")
                return
            ok = b'name="file"' in body and b"RIFF" in body and b"json" in body
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"text": " hello from the gpu"} if ok else {"error": "bad request"}).encode())
            self.wfile.flush()
            if mode == "die":  # answers one utterance, then dies
                os._exit(0)

    server = HTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=device, daemon=True).start()
    server.serve_forever()
''')


@unittest.skipIf(os.name == "nt", "the stand-in whisper-server is a shell script")
class ServerTest(unittest.TestCase):
    """whisper-server's start, its device line, and every way it can fail back to the CPU."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.server = os.path.join(self.dir, "whisper-server")
        with open(self.server + ".py", "w") as f:
            f.write(FAKE_SERVER)
        with open(self.server, "w") as f:
            f.write(f'#!/bin/sh\nexec "{sys.executable}" "{self.server}.py" "$@"\n')
        os.chmod(self.server, os.stat(self.server).st_mode | stat.S_IXUSR)
        self.model = os.path.join(self.dir, "ggml-test.bin")
        open(self.model, "w").close()

    def mode(self, m):
        # The stand-in reads its mode beside argv[0], which is the .py file.
        with open(self.server + ".py.mode", "w") as f:
            f.write(m)

    def engine(self):
        with mock.patch.object(helper, "gpu_server", lambda home, *a, **k: (self.server, {"version": "v9.9.9"})), \
                mock.patch.object(helper, "Whisper", lambda path: (lambda pcm: "on the cpu")):
            return quiet(helper.transcriber, self.model, home=self.dir, kind="gpu")

    def test_the_cuda_build_is_used_kept_loaded_and_says_its_device(self):
        self.mode("ok")
        engine, _, log = self.engine()
        try:
            self.assertEqual((engine.backend, engine.why), ("CUDA", ""))
            self.assertEqual(engine.server.device, "CUDA0")
            self.assertEqual(quiet(engine, PCM)[0], "hello from the gpu")
            self.assertEqual(quiet(engine, PCM)[0], "hello from the gpu", "one server for every utterance")
        finally:
            engine.close()
        self.assertFalse(engine.server.alive(), "it goes with the helper")
        self.assertIn("backend: CUDA ( CUDA0 )", log)
        self.assertIn("whisper-server: whisper_backend_init_gpu: using CUDA0 backend", log)
        with open(self.server + ".py.argv") as f:
            argv = json.load(f)
        self.assertEqual(argv[argv.index("--host") + 1], "127.0.0.1", "never listens beyond this machine")
        self.assertEqual(argv[argv.index("-m") + 1], self.model)

    def argv(self):
        with open(self.server + ".py.argv") as f:
            return json.load(f)

    def post(self, port, path):
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=b"x", method="POST",
                                     headers={"Content-Type": "multipart/form-data; boundary=b"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status
        except urllib.error.HTTPError as err:
            err.close()
            return err.code

    def test_every_route_sits_under_a_random_path_that_is_new_on_each_start_and_never_logged(self):
        self.mode("ok")
        paths = []
        for _ in range(2):
            engine, _, log = self.engine()
            try:
                self.assertEqual(engine.backend, "CUDA")
                path = self.argv()[self.argv().index("--request-path") + 1]
                paths.append(path)
                self.assertRegex(path, r"^/[0-9a-f]{32}$", "128 random bits")
                self.assertEqual(quiet(engine, PCM)[0], "hello from the gpu", "the client goes through it")
                port = engine.server.port
                # What a web page could send: it doesn't know the path, so nothing it reaches does anything.
                self.assertEqual(self.post(port, "/load"), 404)
                self.assertEqual(self.post(port, "/inference"), 404)
                self.assertEqual(self.post(port, path + "/load"), 200, "the stand-in does route the real path")
            finally:
                engine.close()
            self.assertNotIn(path[1:], log)
            self.assertIn("--request-path /<request-path>", log)
            self.assertIn("whisper-server: the request path is /<request-path>", log)
        self.assertNotEqual(paths[0], paths[1])

    def test_a_device_line_that_trails_health_still_counts(self):
        self.mode("late")
        engine, _, _ = self.engine()
        try:
            self.assertEqual((engine.backend, engine.server.device), ("CUDA", "CUDA0"))
        finally:
            engine.close()

    def test_a_gpu_that_fails_to_initialize_leaves_the_cpu(self):
        self.mode("failinit")
        engine, _, _ = self.engine()
        self.assertEqual(engine.backend, "CPU")
        self.assertIn("found no GPU", engine.why)

    def test_a_server_that_wont_start_leaves_the_cpu(self):
        self.mode("exit")
        engine, _, log = self.engine()
        self.assertEqual(engine.backend, "CPU")
        self.assertIn("didn't start", engine.why)
        self.assertEqual(engine(PCM), "on the cpu")
        self.assertIn("backend: the GPU isn't used: the CUDA build didn't start: whisper-server exited (1)", log)

    def test_a_server_that_finds_no_gpu_is_stopped_and_the_cpu_is_used(self):
        self.mode("nogpu")
        engine, _, log = self.engine()
        self.assertEqual(engine.backend, "CPU")
        self.assertIn("found no GPU", engine.why)
        self.assertIn("backend: the GPU isn't used", log)

    def test_a_server_that_dies_mid_session_falls_back_to_the_cpu_and_says_so(self):
        self.mode("die")
        engine, _, _ = self.engine()
        try:
            self.assertEqual(engine.backend, "CUDA")
            self.assertEqual(quiet(engine, PCM)[0], "hello from the gpu")
            engine.server.proc.wait(10)
            with mock.patch.object(helper, "Whisper", lambda path: (lambda pcm: "on the cpu")):
                text, evs, log = quiet(engine, PCM)
        finally:
            engine.close()
        self.assertEqual(text, "on the cpu")
        self.assertEqual(engine.backend, "CPU")
        self.assertEqual([e for e in evs if e["event"] == "engine"][0]["backend"], "CPU")
        self.assertIn("whisper-server stopped", log)


class EngineChoiceTest(unittest.TestCase):
    """Which Whisper each kind of machine gets."""

    def choose(self, kind, installed=True, starts=True, system="win32", arch="AMD64"):
        home = tempfile.mkdtemp()

        class FakeGpu:
            backend, why = "CUDA", ""

            def __init__(self, server, model):
                if not starts:
                    raise RuntimeError("whisper-server exited (1) before it was ready")
                self.server = mock.Mock(device="CUDA0")

            def __call__(self, pcm):
                return "gpu"
        server = ("/x/whisper-server.exe", {"version": "v9.9.9"}) if installed else ("", None)
        with mock.patch.object(helper, "Whisper", lambda path: (lambda pcm: "cpu")), \
                mock.patch.object(helper, "GpuEngine", FakeGpu), \
                mock.patch.object(helper, "gpu_server", lambda home, *a, **k: server), \
                mock.patch.object(helper.sys, "platform", system), \
                mock.patch.object(helper.platform, "machine", lambda: arch):
            engine, _, log = quiet(helper.transcriber, "m.bin", home=home, kind=kind)
        return engine, log

    def test_each_machine_gets_its_backend(self):
        cases = {("apple", True, True): ("Metal", ""), ("cpu", True, True): ("CPU", ""),
                 ("gpu", True, True): ("CUDA", "")}
        for (kind, installed, starts), want in cases.items():
            engine, _ = self.choose(kind, installed, starts)
            self.assertEqual((engine.backend, engine.why), want, kind)

    def test_a_gpu_machine_without_the_build_is_on_the_cpu_and_says_to_install_again(self):
        engine, log = self.choose("gpu", installed=False)
        self.assertEqual(engine.backend, "CPU")
        self.assertEqual(engine(PCM), "cpu")
        self.assertIn("install the voice helper again", engine.why)
        self.assertIn("backend: the GPU isn't used", log)

    def test_a_gpu_machine_whose_build_wont_start_is_on_the_cpu(self):
        engine, _ = self.choose("gpu", starts=False)
        self.assertEqual(engine.backend, "CPU")
        self.assertIn("didn't start", engine.why)

    def test_a_linux_gpu_machine_has_no_build_and_stays_on_the_cpu(self):
        engine, _ = self.choose("gpu", installed=False, system="linux", arch="x86_64")
        self.assertEqual(engine.backend, "CPU")
        self.assertIn("no CUDA build for this system", engine.why)

    def test_the_model_hint_follows_the_build(self):
        home = tempfile.mkdtemp()

        def hint(kind, system, arch, here):
            with mock.patch.object(helper, "gpu_server", lambda h, *a, **k: ("/x/s.exe", {}) if here else ("", None)):
                return {c["name"]: c["hint"] for c in helper.model_choices(home, kind, system, arch)}["large-v3-turbo"]
        self.assertEqual(hint("gpu", "win32", "AMD64", True), "", "fast with the build here")
        self.assertIn("install the helper again", hint("gpu", "win32", "AMD64", False))
        self.assertIn("no CUDA build", hint("gpu", "linux", "x86_64", False))
        for kind in ("gpu", "cpu", "apple"):
            self.assertNotIn("whisper-cli", hint(kind, "win32", "AMD64", False))


class FileCommandTest(unittest.TestCase):
    def test_a_recording_is_transcribed_on_the_backend_listen_would_use_and_the_server_goes_after(self):
        import wave
        tmp = tempfile.mkdtemp()
        wav = os.path.join(tmp, "a.wav")
        with wave.open(wav, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(helper.RATE)
            w.writeframes(b"\0\0" * helper.RATE + b"\x00\x40" * helper.RATE + b"\0\0" * helper.RATE * 2)
        closed, asked = [], []

        class Gpu:
            backend, why = "CUDA", ""

            def __call__(self, pcm):
                return "hello"

            def close(self):
                closed.append(True)
        with mock.patch.object(helper, "transcriber", lambda model, cli=None, home=None: asked.append(home) or Gpu()):
            _, evs, log = quiet(helper.main, ["file", wav, "--home", tmp, "--energy"])
        self.assertEqual(asked, [tmp], "the helper's home, where the CUDA build is")
        self.assertEqual(evs[0], {"event": "engine", "whisper_cli": "", "backend": "CUDA", "why": ""})
        self.assertIn({"event": "text", "id": 1, "text": "hello"}, evs)
        self.assertEqual(closed, [True])
        self.assertIn("backend: CUDA", log)


class DaemonStatusTest(unittest.TestCase):
    """The daemon logs and shows what Whisper runs on."""

    def setUp(self):
        self.addCleanup(voice.state.update, dict(voice.state))

    def test_the_backend_is_logged_and_in_the_status(self):
        logged = []
        with mock.patch.object(d, "log", lambda *a: logged.append(" ".join(str(x) for x in a))):
            voice.on_event({"event": "engine", "whisper_cli": "", "backend": "CPU",
                            "why": "the CUDA build didn't start: whisper-server exited (1)"})
        snap = voice.snapshot()
        self.assertEqual(snap["backend"], "CPU")
        self.assertIn("didn't start", snap["backend_why"])
        self.assertTrue(any("transcribing on CPU (the CUDA build didn't start" in ln for ln in logged), logged)
        with open(os.path.join(d.HOME, "voice.json")) as f:
            self.assertEqual(json.load(f)["backend"], "CPU")
        voice.on_event({"event": "engine", "backend": "CUDA"})
        self.assertEqual((voice.snapshot()["backend"], voice.snapshot()["backend_why"]), ("CUDA", ""))

    def test_a_gpu_machine_is_told_when_the_build_is_missing(self):
        h = voice._helper()
        with mock.patch.object(voice, "machine", lambda: "gpu"), \
                mock.patch.object(h, "cuda_builds", lambda *a: [{"dir": "x"}]):
            with mock.patch.object(h, "gpu_server", lambda *a, **k: ("", None)):
                self.assertEqual(voice.gpu_build(), "missing")
            with mock.patch.object(h, "gpu_server", lambda *a, **k: ("/x/s.exe", {})):
                self.assertEqual(voice.gpu_build(), "here")
        with mock.patch.object(voice, "machine", lambda: "cpu"):
            self.assertEqual(voice.gpu_build(), "")


if __name__ == "__main__":
    unittest.main()
