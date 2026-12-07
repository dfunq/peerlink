"""Whose view GET /api/peers answers with is the daemon's to work out, from who the caller proves to be: an agent's
own (its id, and its secret beside the key), everything in your browser or on a paired device, and this machine's
agents for another machine's daemon. An id in the query is only a claim: one the caller can't back with that
session's secret is refused, and the key with no session at all gets nothing, since every agent holds the key.

check_approval's `by` is the same kind of claim, and is checked the same way."""
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
os.environ.setdefault("PEERLINK_HOME", tempfile.mkdtemp(prefix="peerlink-peers-view-test-"))

from rig import Rig  # noqa: E402

TOKEN = "t0k-peers-view"


class PeersView(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(config={"token": TOKEN}, env={"PEERLINK_TEST": "1"}).__enter__()
        self.addCleanup(self.rig.__exit__, None, None, None)
        self.app = self.rig.agent("app", space="acme")
        self.helper = self.rig.agent("helper", space="acme")
        self.ops = self.rig.agent("ops", space="infra")  # out of acme's view, and acme out of its
        for a in (self.app, self.helper, self.ops):
            self.assertTrue(a.secret)

    def names(self, out):
        return sorted(p["name"] for p in out.get("peers", []))

    def as_key(self, query, **headers):
        return self.rig.call("GET", "/api/peers" + query, headers=headers or None)

    def test_an_agent_gets_its_own_view_with_its_secret(self):
        code, out = self.as_key(f"?exclude={self.app.sid}", **{"X-Peerlink-Secret": self.app.secret})
        self.assertEqual(code, 200, out)
        self.assertEqual(self.names(out), ["helper"])
        self.assertEqual(out["space"], "acme")
        code, out = self.as_key(f"?local=1&exclude={self.ops.sid}", **{"X-Peerlink-Secret": self.ops.secret})
        self.assertEqual((code, self.names(out)), (200, []))

    def test_a_spoofed_id_gets_no_one_elses_view(self):
        # Without a secret, and with the caller's own secret beside another agent's id.
        for headers in ({}, {"X-Peerlink-Secret": self.app.secret}, {"X-Peerlink-Secret": "0" * 64}):
            for param in ("exclude", "session"):
                with self.subTest(headers=headers, param=param):
                    code, out = self.as_key(f"?{param}={self.ops.sid}", **headers)
                    self.assertEqual(code, 403, out)
                    self.assertEqual(self.names(out), [])
                    self.assertNotIn(self.ops.sid, str(out))
        # In the query instead of a header, the same.
        code, out = self.as_key(f"?exclude={self.ops.sid}&secret={self.app.secret}")
        self.assertEqual(code, 403, out)

    def test_the_key_with_no_session_gets_nothing(self):
        for query in ("", "?local=1", "?exclude=", "?session=", f"?exclude=nobody-{self.app.sid}"):
            for cookie in (False, True):  # a cookie beside the key gets no more than the key
                with self.subTest(query=query, cookie=cookie):
                    code, out = self.as_key(query, **({"Cookie": self.rig.signed_in()} if cookie else {}))
                    self.assertEqual(code, 403, out)
                    self.assertEqual(self.names(out), [])
                    self.assertNotIn("leads", out)
                    for a in (self.app, self.helper, self.ops):
                        self.assertNotIn(a.sid, str(out))

    def test_an_ended_session_reads_no_view(self):
        code, _ = self.rig.call("DELETE", f"/api/sessions/{self.app.sid}", {"secret": self.app.secret})
        self.assertEqual(code, 200)
        code, out = self.as_key(f"?exclude={self.app.sid}", **{"X-Peerlink-Secret": self.app.secret})
        self.assertIn(code, (403, 404), out)
        self.assertEqual(self.names(out), [])

    def test_session_asks_as_an_agent_and_keeps_it_in_the_list(self):
        """?session= is the agent's own view with itself in it (its plugin's org chart and name lookups)."""
        code, out = self.as_key(f"?session={self.app.sid}", **{"X-Peerlink-Secret": self.app.secret})
        self.assertEqual((code, self.names(out)), (200, ["app", "helper"]))

    def test_your_browser_sees_every_agent(self):
        self.assertEqual(self.names(self.rig.user("GET", "/api/peers")), ["app", "helper", "ops"])
        self.assertEqual(self.names(self.rig.user("GET", "/api/peers?local=1")), ["app", "helper", "ops"])
        # An id beside it only leaves that agent out: your view isn't narrowed to its.
        self.assertEqual(self.names(self.rig.user("GET", f"/api/peers?exclude={self.app.sid}")), ["helper", "ops"])

    def test_another_machines_daemon_gets_this_machines_agents(self):
        code, out = self.rig.call("GET", "/api/peers?local=1", token=TOKEN)
        self.assertEqual((code, self.names(out)), (200, ["app", "helper", "ops"]))
        code, _ = self.rig.call("GET", "/api/peers?local=1", token="wrong")
        self.assertNotEqual(code, 200)

    def test_known_counts_only_for_the_proved_session(self):
        """`moved` keys off who asks: a caller that can't prove the session learns nothing of where anyone went."""
        code, out = self.as_key(f"?exclude={self.app.sid}&known=helper", **{"X-Peerlink-Secret": self.app.secret})
        self.assertEqual(code, 200, out)
        self.rig.user("POST", "/api/folders/space", {"id": self.helper.sid, "space": "infra"})
        code, out = self.as_key(f"?exclude={self.app.sid}&known=helper")
        self.assertEqual(code, 403, out)
        self.assertNotIn("moved", out)
        code, out = self.as_key(f"?exclude={self.app.sid}&known=helper", **{"X-Peerlink-Secret": self.app.secret})
        self.assertEqual(out.get("moved"), {"helper": {"space": "infra", "lead": "ops"}})

    def cli(self, *args):
        return subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "peerlinkd.py"), *args],
                              env=self.rig.env, capture_output=True, text=True, timeout=30)

    def test_the_cli_points_to_the_web_ui_and_lists_no_one(self):
        """`peerlink peers` holds only the key, as any agent does: it lists no one and says where the list is."""
        for args in (("peers",), ("mute", "ops")):
            with self.subTest(args=args):
                out = self.cli(*args)
                self.assertNotEqual(out.returncode, 0, out.stdout)
                self.assertIn("web UI", out.stderr)
                for name in ("app", "helper", "ops"):
                    self.assertNotIn(name, out.stdout)
        self.assertFalse(next(p for p in self.rig.user("GET", "/api/peers")["peers"] if p["name"] == "ops")["muted"])

    def test_check_approval_takes_the_askers_secret(self):
        """`by` says which agent is about to act on an approval: only that session's secret backs it, or another
        agent could pass for the one an approval was given to."""
        path = f"/api/approvals/da1?message=m1&by={self.ops.sid}"
        for headers in (None, {"X-Peerlink-Secret": self.app.secret}):
            code, out = self.rig.call("GET", path, headers=headers)
            self.assertEqual(code, 403, out)
        code, out = self.rig.call("GET", path, headers={"X-Peerlink-Secret": self.ops.secret})
        self.assertEqual(code, 404, out)  # its own: no such approval
        code, out = self.rig.call("GET", "/api/approvals/da1?message=m1&by=nobody")
        self.assertEqual(code, 403, out)


if __name__ == "__main__":
    unittest.main()
