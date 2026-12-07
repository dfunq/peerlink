"""How other programs run peerlink: ~/.peerlink/bin/peerlink (a sh script), peerlink.cmd beside it on Windows, which
can't run a sh script, and launch.json for programs that run Python themselves (a herdr mod). Each is rewritten only
when it changes. On Windows CI the real launcher runs `peerlink voice pause` against a daemon."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
os.environ["PEERLINK_HOME"] = tempfile.mkdtemp(prefix="peerlink-launch-test-")

import peerlinkd as d  # noqa: E402
import voice  # noqa: E402
from rig import Rig  # noqa: E402


def raw(path):
    with open(path, "rb") as f:
        return f.read()


class LaunchJson(unittest.TestCase):
    def tearDown(self):
        for path in (d.LAUNCH_JSON, d.LAUNCHER_PATH, d.LAUNCHER_CMD):
            if os.path.exists(path):
                os.remove(path)

    def test_names_the_python_and_this_daemon(self):
        d.write_launcher()
        conf = json.loads(raw(d.LAUNCH_JSON))
        self.assertEqual(conf, {"python": voice.helper_python(sys.executable), "daemon": os.path.abspath(d.__file__)})
        before = os.stat(d.LAUNCH_JSON).st_mtime_ns
        d.write_launcher()
        self.assertEqual(os.stat(d.LAUNCH_JSON).st_mtime_ns, before)

    def test_on_windows_a_cmd_beside_the_sh_script(self):
        d.write_launcher(windows=True)
        py, daemon = voice.helper_python(sys.executable, True), os.path.abspath(d.__file__)
        self.assertEqual(raw(d.LAUNCHER_CMD), f'@"{py}" "{daemon}" %*\r\n'.encode())
        # The sh script keeps LF line ends, so Git Bash can still run it: "#!/bin/sh\r" is no interpreter.
        self.assertEqual(raw(d.LAUNCHER_PATH), f'#!/bin/sh\nexec "{py}" "{daemon}" "$@"\n'.encode())
        before = {p: os.stat(p).st_mtime_ns for p in (d.LAUNCHER_CMD, d.LAUNCHER_PATH)}
        d.write_launcher(windows=True)
        self.assertEqual({p: os.stat(p).st_mtime_ns for p in before}, before)

    def test_elsewhere_no_cmd(self):
        d.write_launcher(windows=False)
        self.assertFalse(os.path.exists(d.LAUNCHER_CMD))
        self.assertTrue(os.access(d.LAUNCHER_PATH, os.X_OK) or os.name == "nt")

    def test_health_names_the_launcher_this_os_runs(self):
        self.assertEqual(d.launcher(), d.LAUNCHER_CMD if os.name == "nt" else d.LAUNCHER_PATH)

    def test_on_windows_a_python_exe_not_pythonw(self):
        folder = tempfile.mkdtemp()
        for name in ("python.exe", "pythonw.exe"):
            open(os.path.join(folder, name), "w").close()
        with unittest.mock.patch.object(d.sys, "executable", os.path.join(folder, "pythonw.exe")):
            d.write_launcher(windows=True)
        self.assertEqual(json.loads(raw(d.LAUNCH_JSON))["python"], os.path.join(folder, "python.exe"))
        self.assertIn(os.path.join(folder, "python.exe").encode(), raw(d.LAUNCHER_CMD))


class LauncherRuns(unittest.TestCase):
    """The launcher the daemon writes, run as a program would run it (peerlink.cmd on Windows), pauses the mic."""

    def test_voice_pause_and_resume_through_the_launcher(self):
        with Rig() as rig:
            launcher = os.path.join(rig.home, "bin", "peerlink.cmd" if os.name == "nt" else "peerlink")
            rig.wait(lambda: os.path.exists(launcher), "the launcher", timeout=10)
            self.assertEqual(rig.call("GET", "/api/status")[1].get("launcher"), launcher)
            for what, paused in (("pause", True), ("resume", False)):
                out = subprocess.run([launcher, "voice", what], env=rig.env, capture_output=True, text=True, timeout=60)
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertIs(json.loads(out.stdout)["paused"], paused)
                self.assertIs(rig.call("GET", "/api/voice")[1]["paused"], paused)


if __name__ == "__main__":
    unittest.main()
