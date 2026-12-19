"""An agent withdraws a start it asked for, over the daemon's own route: with its own secret, never another agent's start,
and never the key alone. You cancel any of them from the browser."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
os.environ.setdefault("PEERLINK_HOME", tempfile.mkdtemp(prefix="peerlink-spawn-cancel-test-"))

from rig import Rig  # noqa: E402


class SpawnCancel(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(env={"PEERLINK_TEST": "1"}).__enter__()
        self.addCleanup(self.rig.__exit__, None, None, None)
        self.boss, self.x = self.rig.agent("boss"), self.rig.agent("x")

    def ask(self, agent, purpose):
        code, out = agent.call("POST", "/api/spawns", {"dir": agent.cwd, "purpose": purpose, "first_prompt": "go", "force": True})
        self.assertEqual((code, out.get("status")), (200, "pending"), out)
        return out["id"]

    def status(self, sid):
        return next(s["status"] for s in self.rig.user("GET", "/api/spawns")["spawns"] if s["id"] == sid)

    def test_an_agent_cancels_its_own_start_and_no_other(self):
        mine = self.ask(self.boss, "boss start: fix the login")
        code, out = self.x.call("POST", f"/api/spawns/{mine}/cancel")
        self.assertEqual(code, 403, out)
        # The key alone, naming boss as by without its secret, doesn't pass for boss.
        code, out = self.rig.call("POST", f"/api/spawns/{mine}/cancel", {"by": self.boss.sid})
        self.assertEqual(code, 403, out)
        self.assertEqual(self.status(mine), "pending")
        code, out = self.boss.call("POST", f"/api/spawns/{mine}/cancel")
        self.assertEqual((code, out["spawn"]["status"]), (200, "cancelled"), out)
        self.assertEqual(self.status(mine), "cancelled")
        self.assertNotIn(mine, [i["id"] for i in self.rig.user("GET", "/api/decide")["items"]])
        self.assertEqual(self.boss.call("POST", f"/api/spawns/{mine}/cancel")[0], 409)

    def test_you_cancel_any_start_from_the_browser(self):
        theirs = self.ask(self.x, "x start: tidy the docs")
        self.assertEqual(self.rig.user("POST", f"/api/spawns/{theirs}/cancel")["spawn"]["status"], "cancelled")


if __name__ == "__main__":
    unittest.main()
