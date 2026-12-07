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


class NonAsciiFolder(unittest.TestCase):
    """cmd.exe reads peerlink.cmd in a code page that depends on its console, so paths under a user folder such as Zoë
    are written relative to %~dp0, and a path still outside ASCII gets the UTF-8 switch (see launcher_cmd). Each name
    below differs between OEM 437/850 and ANSI 1252."""
    FOLDER = "Zo\u00eb M\u00fcller-Pe\u00f1a"
    USER = "C:\\Users\\" + FOLDER

    def test_an_ascii_path_keeps_one_line(self):
        self.assertEqual(d.launcher_cmd("C:\\py\\python.exe", "C:\\x\\p.py", "C:\\Users\\x\\.peerlink\\bin"),
                         b'@"C:\\py\\python.exe" "C:\\x\\p.py" %*\r\n')

    def test_paths_under_the_launchers_user_folder_are_relative_to_it(self):
        body = d.launcher_cmd(self.USER + "\\py\\python.exe", self.USER + "\\.claude\\100%\\p.py",
                              self.USER + "\\.peerlink\\bin")
        self.assertEqual(body, b'@"%~dp0..\\..\\py\\python.exe" "%~dp0..\\..\\.claude\\100%%\\p.py" %*\r\n')

    def test_an_ascii_python_elsewhere_stays_absolute(self):
        body = d.launcher_cmd("C:\\Python312\\python.exe", self.USER + "\\p.py", self.USER + "\\.peerlink\\bin")
        self.assertEqual(body, b'@"C:\\Python312\\python.exe" "%~dp0..\\..\\p.py" %*\r\n')

    def test_a_path_still_outside_ascii_switches_the_console_to_utf8(self):
        py = "D:\\" + self.FOLDER + "\\python.exe"  # another drive: nothing relative to %~dp0
        body = d.launcher_cmd(py, self.USER + "\\p.py", self.USER + "\\.peerlink\\bin")
        line = f'"{py}" "%~dp0..\\..\\p.py" %*'.encode("utf-8")
        self.assertIn(b"\r\n" + line + b"\r\n", body)
        self.assertLess(body.index(b"chcp 65001"), body.index(line))
        self.assertLess(body.index(line), body.index(b"chcp %peerlink_cp%"))
        self.assertTrue(body.endswith(b"exit /b %peerlink_rc%\r\n"))
        self.assertNotIn(b"\n", body.replace(b"\r\n", b""))  # CRLF throughout

    def layout(self, root, launcher_inside=True):
        """A venv's python.exe and a stub daemon (writes its arguments to ran.json, exits 7) under root/FOLDER, and peerlink.cmd
        written for them, in that folder's .peerlink\\bin or in an ASCII folder."""
        folder = os.path.join(root, self.FOLDER)
        os.makedirs(os.path.join(folder, "plugin"))
        stub = os.path.join(folder, "plugin", "peerlinkd.py")
        with open(stub, "w", encoding="utf-8") as f:
            f.write("import json, os, sys\n"  # a file, not stdout: a detached venv python's child has no pipe to it
                    "with open(os.path.join(os.path.dirname(__file__), 'ran.json'), 'w') as f:\n"
                    "    json.dump({'argv': sys.argv[1:], 'exe': sys.executable}, f)\n"
                    "sys.exit(7)\n")
        venv_py = os.path.join(folder, "venv", "Scripts" if os.name == "nt" else "bin", "python.exe")
        home = os.path.join(folder if launcher_inside else os.path.join(root, "ascii"), ".peerlink")
        paths = {"LAUNCHER_PATH": os.path.join(home, "bin", "peerlink"), "LAUNCHER_CMD": os.path.join(home, "bin", "peerlink.cmd"),
                 "LAUNCH_JSON": os.path.join(home, "launch.json")}
        with unittest.mock.patch.multiple(d, __file__=stub, **paths), \
                unittest.mock.patch.object(d.sys, "executable", venv_py), \
                unittest.mock.patch.object(d.voice, "helper_python", lambda exe, windows=None: exe):
            d.write_launcher(windows=True)
        return folder, stub, venv_py, paths

    def test_written_byte_for_byte_and_the_sh_script_in_utf8(self):
        folder, stub, py, paths = self.layout(tempfile.mkdtemp())
        self.assertEqual(raw(paths["LAUNCHER_CMD"]),
                         d.launcher_cmd(py, stub, os.path.dirname(paths["LAUNCHER_CMD"])))
        self.assertTrue(raw(paths["LAUNCHER_CMD"]).isascii())
        self.assertEqual(raw(paths["LAUNCHER_PATH"]), f'#!/bin/sh\nexec "{py}" "{stub}" "$@"\n'.encode("utf-8"))
        self.assertEqual(json.loads(raw(paths["LAUNCH_JSON"]).decode("utf-8"))["daemon"], stub)

    @unittest.skipUnless(os.name == "nt", "cmd.exe is Windows only")
    def test_runs_from_a_non_ascii_user_folder_with_and_without_a_console(self):
        """Through peerlink.cmd, in a console of its own (how a GUI such as herdr starts it), detached with no console,
        and in the console this run has: the arguments and the exit code come through."""
        root = tempfile.mkdtemp()
        folder, stub, venv_py, paths = self.layout(root)
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", os.path.join(folder, "venv")], check=True)
        cases = {"own console": subprocess.CREATE_NO_WINDOW, "no console": subprocess.DETACHED_PROCESS, "inherited": 0}
        for name, flags in cases.items():
            with self.subTest(name):
                self.assert_runs(paths["LAUNCHER_CMD"], stub, venv_py, flags)

    @unittest.skipUnless(os.name == "nt", "cmd.exe is Windows only")
    def test_a_launcher_outside_the_folder_runs_in_a_console_and_restores_its_code_page(self):
        root = tempfile.mkdtemp()
        folder, stub, venv_py, paths = self.layout(root, launcher_inside=False)
        self.assertIn(b"chcp 65001", raw(paths["LAUNCHER_CMD"]))
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", os.path.join(folder, "venv")], check=True)
        for name, flags in {"own console": subprocess.CREATE_NO_WINDOW, "inherited": 0}.items():
            with self.subTest(name):
                self.assert_runs(paths["LAUNCHER_CMD"], stub, venv_py, flags)
        script = os.path.join(root, "ascii", "cp.cmd")  # the code page after peerlink.cmd is the one before it
        with open(script, "w") as f:
            f.write(f'@chcp\r\n@call "{paths["LAUNCHER_CMD"]}" voice >nul\r\n@chcp\r\n')
        out = subprocess.run(["cmd", "/c", script], capture_output=True, timeout=60,
                             creationflags=subprocess.CREATE_NO_WINDOW).stdout.decode("ascii", "replace")
        pages = [ln.split(":")[-1].strip(" .") for ln in out.splitlines() if ":" in ln]
        self.assertEqual(len(pages), 2, out)
        self.assertEqual(pages[0], pages[1], out)

    def assert_runs(self, launcher, stub, venv_py, flags):
        ran = os.path.join(os.path.dirname(stub), "ran.json")
        if os.path.exists(ran):
            os.remove(ran)
        out = subprocess.run([launcher, "voice", "pause"], capture_output=True, timeout=60, creationflags=flags)
        self.assertEqual(out.returncode, 7, out.stderr.decode("mbcs", "replace"))
        with open(ran, encoding="utf-8") as f:
            got = json.load(f)
        self.assertEqual(got["argv"], ["voice", "pause"])
        self.assertEqual(os.path.normcase(got["exe"]), os.path.normcase(venv_py))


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
