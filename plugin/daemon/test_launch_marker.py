"""herdr_first marks the terminals peerlink starts, so the herdr adapter sees them. Run: python3 -m unittest discover -s plugin/daemon"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
import peerlinkd as d  # noqa: E402
from daemon_patch import patched  # noqa: E402


class LaunchMarkerTest(unittest.TestCase):
    def launch(self, herdr_first):
        folder = tempfile.mkdtemp()
        self.addCleanup(os.rmdir, folder)
        sp = {"id": "s1", "dir": folder, "name": "ada", "space": ""}
        done = mock.Mock(returncode=0, stdout='{"address": "t9"}', stderr="")
        with mock.patch.dict(d.config, {"herdr_first": herdr_first}), \
                patched("hc_app_space", return_value=""), \
                patched("lead_terminal", return_value=""), \
                mock.patch.object(d.subprocess, "run", return_value=done) as run:
            how, why = d.launch_hc("/hc", "claude", sp)
        self.assertEqual(why, "")
        self.assertEqual(sp["hc"], "t9")
        return run.call_args[0][0]

    def labels(self, argv):
        return [argv[i + 1] for i, a in enumerate(argv) if a == "--label"]

    def test_marker_labels_when_herdr_first_is_on(self):
        labels = self.labels(self.launch(True))
        self.assertIn("peerlink=1", labels)
        self.assertIn("peerlink.agent=ada", labels)
        self.assertIn("peerlink.spawn=s1", labels)

    def test_no_marker_when_herdr_first_is_off(self):
        argv = self.launch(False)
        self.assertNotIn("peerlink=1", self.labels(argv))
        self.assertFalse(any(a.startswith("peerlink.agent=") for a in self.labels(argv)))

    def test_never_a_claude_background_agent(self):
        argv = self.launch(True)
        claude_at = argv.index("claude") if "claude" in argv else -1
        self.assertGreaterEqual(claude_at, 0)
        self.assertNotIn("--bg", argv[claude_at:])


if __name__ == "__main__":
    unittest.main()
