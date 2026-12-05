"""The daemon runs from its home, not from the folder it was started in (which it would hold on to), however it was
started. Run: python3 -m unittest discover -s plugin/daemon -k test_cwd"""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)

from rig import DAEMON, Rig  # noqa: E402

# Loaded by every Python the test starts: a daemon keeps writing its working directory down, so it can be read on
# Windows too.
PROBE = """
import os, sys, threading, time
def probe():
    while True:
        if "serve" in getattr(sys, "argv", []):
            out = os.path.join(os.environ["CWD_PROBE"], str(os.getpid()))
            with open(out + ".tmp", "w", encoding="utf-8") as f:
                f.write(os.getcwd())
            try:
                os.replace(out + ".tmp", out)
            except OSError:
                pass  # being read, on Windows
        time.sleep(0.05)
threading.Thread(target=probe, daemon=True).start()
"""


class DaemonCwd(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="peerlink-cwd-test-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.start_dir, self.out, lib = (os.path.join(self.root, n) for n in ("start", "out", "lib"))
        for d in (self.start_dir, self.out, lib):
            os.mkdir(d)
        with open(os.path.join(lib, "sitecustomize.py"), "w") as f:
            f.write(PROBE)
        self.home = os.path.join(self.start_dir, "home")
        self.rig = Rig(env={"PYTHONPATH": lib, "CWD_PROBE": self.out, "PEERLINK_HOME": "home", "HERDR_APP_HOME": "herdr"})
        for d in (self.rig.home, self.rig.work):
            self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        os.mkdir(self.home)
        with open(os.path.join(self.home, "config.json"), "w") as f:
            json.dump({"local_name": ""}, f)

    def health(self):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.rig.port}/api/health", timeout=1) as r:
                return json.loads(r.read())
        except (OSError, ValueError):
            return {}

    def wait_daemon(self, not_pid=0):
        for _ in range(300):
            pid = self.health().get("pid") or 0
            if pid and pid != not_pid:
                self.addCleanup(self.end, pid)
                return pid
            time.sleep(0.1)
        self.fail("no daemon answered")

    def end(self, pid):
        if self.health().get("pid") == pid:  # still ours
            os.kill(pid, signal.SIGTERM)
        for _ in range(50):
            if not self.health():
                return
            time.sleep(0.1)

    def assert_home(self, pid):
        path, got = os.path.join(self.out, str(pid)), ""
        for _ in range(50):
            try:
                with open(path, encoding="utf-8") as f:
                    got = os.path.realpath(f.read())
            except OSError:
                pass
            if os.path.normcase(got) == os.path.normcase(self.home):
                break
            time.sleep(0.1)
        self.assertEqual(os.path.normcase(got), os.path.normcase(self.home))
        self.assertTrue(os.path.exists(os.path.join(self.home, "key")))
        self.assertFalse(os.path.exists(os.path.join(self.home, "home")), "a relative PEERLINK_HOME was read again from the home")

    def test_in_the_foreground(self):
        proc = subprocess.Popen([sys.executable, "-X", "utf8", DAEMON, "serve"], cwd=self.start_dir, env=self.rig.env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(proc.wait, 10)
        self.addCleanup(proc.terminate)
        self.assert_home(self.wait_daemon())

    def test_started_in_the_background_and_after_a_restart(self):
        # `start` is what the hooks, the command line and the login item all run.
        # A relative script path and a relative PEERLINK_PYTHON too, where one can be written (not across drives).
        script, python = DAEMON, sys.executable
        try:
            script, python = os.path.relpath(DAEMON, self.start_dir), os.path.relpath(sys.executable, self.start_dir)
        except ValueError:
            pass
        self.rig.env["PEERLINK_PYTHON"] = python
        subprocess.run([sys.executable, script, "start"], cwd=self.start_dir, env=self.rig.env, timeout=60,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        pid = self.wait_daemon()
        self.assert_home(pid)
        with open(os.path.join(self.home, "key")) as f:
            self.rig.key = f.read().strip()
        self.rig.call("POST", "/api/restart", {}, user=True)
        self.assert_home(self.wait_daemon(not_pid=pid))


if __name__ == "__main__":
    unittest.main()
