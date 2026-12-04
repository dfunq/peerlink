"""Every /api/sessions/<id>/* route acts as that one session, so it takes that session's secret, not just the daemon's
key: any agent holds the key, and with it alone could move another's folder to a new space, rename, retire or steer
it, or read back its settings (its delivery mark among them). You, in the browser, may act on any agent."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from rig import Rig  # noqa: E402


class SessionRoutes(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(env={"PEERLINK_TEST": "1"}).__enter__()
        self.addCleanup(self.rig.__exit__, None, None, None)
        self.a, self.b = self.rig.agent("alpha"), self.rig.agent("beta")
        self.a.poll(), self.b.poll()
        self.assertTrue(self.a.secret and self.b.secret)

    def space_of(self, agent):
        return next(p for p in self.rig.call("GET", "/api/peers?local=1")[1]["peers"] if p["id"] == agent.sid).get("space")

    def test_another_agent_cant_move_a_session_or_read_its_config(self):
        before = self.space_of(self.b)
        for route, body in (("space", {"space": "stolen"}), ("space-file", {"space": "stolen"}), ("space", {"parent": "x"})):
            with self.subTest(route=route, body=body):
                code, out = self.a.call("POST", f"/api/sessions/{self.b.sid}/{route}", body)
                self.assertEqual(code, 403, out)
                self.assertNotIn("config", out)
        # The key alone, with no secret or a wrong one, is no better.
        for forged in ({}, {"secret": ""}, {"secret": "guess"}, {"secret": self.a.secret}):
            with self.subTest(forged=forged):
                code, out = self.rig.call("POST", f"/api/sessions/{self.b.sid}/space", {"space": "stolen", **forged})
                self.assertEqual(code, 403, out)
        self.assertEqual(self.space_of(self.b), before)
        # Its settings: not read back, not changed.
        self.assertNotIn("config", self.a.call("POST", f"/api/sessions/{self.b.sid}/config", {})[1])
        for patch in ({"nickname": "renamed"}, {"auto_wake": False}, {"role": "x"}):
            with self.subTest(patch=patch):
                code, out = self.a.call("POST", f"/api/sessions/{self.b.sid}/config", patch)
                self.assertEqual(code, 403, out)
                self.assertNotIn("config", out)
        self.b.poll()
        self.assertEqual(self.b.name, "beta")

    def test_the_session_itself_moves_its_own_folder(self):
        code, out = self.b.call("POST", f"/api/sessions/{self.b.sid}/space", {"space": "mine"})
        self.assertEqual(code, 200, out)
        self.assertIn("delivery_mark", out["config"])
        self.assertEqual(self.space_of(self.b), "mine")
        # The secret in the body works as well as in the header.
        code, out = self.rig.call("POST", f"/api/sessions/{self.b.sid}/space", {"space": "again", "secret": self.b.secret})
        self.assertEqual(code, 200, out)
        self.assertEqual(self.space_of(self.b), "again")

    def test_the_browser_moves_any_agent(self):
        code, out = self.rig.call("POST", f"/api/sessions/{self.b.sid}/space", {"space": "yours"}, user=True)
        self.assertEqual(code, 200, out)
        self.assertEqual(self.space_of(self.b), "yours")
        code, out = self.rig.call("POST", f"/api/sessions/{self.b.sid}/config", {"nickname": "bee"}, user=True)
        self.assertEqual(code, 200, out)

    def test_muting_another_agent_still_works_but_reads_nothing_back(self):
        """/peerlink mute <agent> and peerlink mute <agent> mute another agent: that alone is allowed by key."""
        code, out = self.a.call("POST", f"/api/sessions/{self.b.sid}/config", {"muted": True})
        self.assertEqual(code, 200, out)
        self.assertEqual(out, {"ok": True})
        self.assertTrue(self.b.poll() == [] and self.b.config.get("muted"))
        self.assertEqual(self.rig.call("POST", f"/api/sessions/{self.b.sid}/config", {"muted": False})[0], 200)

    def test_no_route_acts_as_another_session(self):
        for method, route, body in (("POST", "rename", {"name": "taken"}), ("POST", "role", {"agent": "beta", "role": "r"}),
                                    ("POST", "retire", {}), ("POST", "goal", {"goal": "do x"}),
                                    ("POST", "link", {"mine": "beta", "theirs": "alpha"}), ("POST", "threads/close", {"ids": ["m1"]}),
                                    ("GET", "threads", None), ("POST", "limit", {"lifted": True}), ("POST", "exiting", {}),
                                    ("POST", "heartbeat", {"busy": False}), ("POST", "ack", {"ids": []}), ("DELETE", "", {})):
            with self.subTest(route=route):
                path = f"/api/sessions/{self.b.sid}" + (f"/{route}" if route else "")
                code, out = self.a.call(method, path, body)
                self.assertEqual(code, 403, out)
        self.assertEqual(self.b.name, "beta")
        self.b.poll()  # still here
        # Control: its own rename goes through.
        self.assertEqual(self.b.call("POST", f"/api/sessions/{self.b.sid}/rename", {"name": "beta2"})[0], 200)


if __name__ == "__main__":
    unittest.main()
