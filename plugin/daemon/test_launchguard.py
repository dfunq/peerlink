"""The launch guard: under tests no real claude, hc, tmux or Terminal starts, only a test's own stubs, and every test
module is guarded. Run: python3 -m unittest discover -s plugin/daemon"""
import glob
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testdirs  # noqa: E402
import launchguard  # noqa: E402


class LaunchGuardTest(unittest.TestCase):
    def setUp(self):
        # Refusals made on purpose here go to a log of this test's own, not the run's (which would fail the run).
        self.log_dir = tempfile.mkdtemp(prefix="guard-")
        patcher = unittest.mock.patch.object(launchguard, "_root", self.log_dir)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_wrappers_are_looked_through(self):
        """env, nohup, setsid and xargs run another command: a real claude behind them is still refused,
        and declared_argv's own shape (env VAR=x claude ...) is caught."""
        root = testdirs.ROOT
        for argv in (["/usr/bin/env", "PEERLINK_AGENT=x", "claude", "--agent", "x"], ["nohup", "claude"],
                     ["setsid", "-f", "tmux", "new-session"], ["xargs", "-0", "claude"], ["env", "-i", "A=1", "nohup", "hc", "run"],
                     ["timeout", "10", "claude"]):
            self.assertTrue(launchguard.refused(argv, root=root), argv)
        stub = os.path.join(root, "bin", "claude")
        for argv in (["env", "A=1", stub], ["nohup", "true"], ["env", "LC_ALL=C", "git", "status"]):
            self.assertFalse(launchguard.refused(argv, root=root), argv)

    def test_declared_argv_is_refused(self):
        # declared_argv's shape on macOS and Linux (spawns.declared_argv).
        argv = ["/usr/bin/env", "PEERLINK_AGENT=ada", "claude", "--model", "opus"]
        self.assertTrue(launchguard.refused(argv, root=testdirs.ROOT), argv)

    def test_real_programs_are_refused_and_stubs_under_the_root_are_not(self):
        root = testdirs.ROOT
        stub = os.path.join(root, "bin", "claude")
        for argv in (["claude", "--model", "opus"], ["/opt/homebrew/bin/claude"], [os.path.expanduser("~/.local/bin/claude.exe")],
                     ["tmux", "new-session", "-d", "-s", "peerlink-hire-x"], ["/usr/local/bin/hc", "run", "--bg"],
                     ["osascript", "-e", "tell app \"Terminal\""], ["/bin/zsh", "-lic", "claude --model opus"],
                     ["pwsh", "-NoLogo", "-Command", "claude --resume x"]):
            self.assertTrue(launchguard.refused(argv, root=root), argv)
        self.assertTrue(launchguard.refused("cd /x && claude", shell=True, root=root))
        # A command that defines claude as a function running a stub under the root is a stub; one run in a temp folder
        # (where the leaked sessions ran) or defined elsewhere is not.
        show = os.path.join(root, "ps5", "show.py")
        defined = f"function claude {{ & 'python.exe' '{show}' @args }}; claude '--model' 'opus'"
        self.assertEqual(launchguard.refused(["powershell.EXE", "-NoLogo", "-Command", defined], root=root), "")
        for cmd in (f"cd '{os.path.join(root, 'hire-x')}' && claude --model opus", "function claude { & '/opt/claude' @args }; claude"):
            self.assertTrue(launchguard.refused(["pwsh", "-Command", cmd], root=root), cmd)
        for argv in ([stub, "--model", "opus"], [sys.executable, "-c", "pass"], ["git", "status"], ["/bin/sh", "-c", "echo hi"],
                     ["ps", "-p", "1"], ["/bin/zsh", "-lic", "whence -w claudette"]):
            self.assertEqual(launchguard.refused(argv, root=root), "", argv)

    def test_a_real_launch_raises_past_except_oserror_and_is_logged(self):
        def launcher():
            try:
                subprocess.run(["tmux", "new-session", "-d", "-s", "guard-test"], capture_output=True, timeout=5)
            except (OSError, subprocess.SubprocessError):
                return "swallowed"
        with self.assertRaises(launchguard.RealLaunchBlocked):
            launcher()
        with self.assertRaises(launchguard.RealLaunchBlocked):
            os.execvp("claude", ["claude", "--version"])
        self.assertEqual([b["argv"][0] for b in launchguard.blocked(self.log_dir)], ["tmux", "claude"])
        self.assertEqual(launchguard.blocked(testdirs.ROOT), [])  # nothing reached the run's own log

    def test_a_stub_runs(self):
        stub = os.path.join(self.log_dir, "claude")  # under the guard root, as a test stub is
        with open(stub, "w") as f:
            f.write("#!/bin/sh\necho stub \"$@\"\n")
        os.chmod(stub, 0o755)
        if os.name != "nt":
            self.assertEqual(subprocess.run([stub, "x"], capture_output=True, text=True).stdout, "stub x\n")

    def test_every_test_module_is_guarded(self):
        """Each test_*.py imports testdirs (which installs the guard) itself, so no module run alone is unguarded."""
        missing = [os.path.basename(p) for p in sorted(glob.glob(os.path.join(HERE, "test_*.py")))
                   if "\nimport testdirs" not in open(p, encoding="utf-8").read()]
        self.assertEqual(missing, [])

    def test_a_rig_daemon_is_guarded_too(self):
        from rig import Rig
        rig = Rig()
        self.addCleanup(rig._cleanup)
        self.assertEqual(rig.env["PEERLINK_LAUNCH_GUARD"], testdirs.ROOT)
        env = {**rig.env, "PEERLINK_LAUNCH_GUARD": self.log_dir}
        code = "import peerlinkd, subprocess\ntry:\n    subprocess.run(['claude', '--version'])\nexcept AssertionError:\n    print('refused')\n"
        r = subprocess.run([sys.executable, "-c", code], cwd=HERE, env=env, capture_output=True, text=True, timeout=60)
        self.assertIn("refused", r.stdout, r.stderr)
        self.assertEqual([b["argv"][0] for b in launchguard.blocked(self.log_dir)], ["claude"])


if __name__ == "__main__":
    unittest.main()
