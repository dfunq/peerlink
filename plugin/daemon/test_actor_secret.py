"""A route that acts as the session named in its body (`by`) takes that session's secret, or your browser: updating a
task, a note on one, asking for a start, a schedule or a rule, cancelling a schedule, and the rules lead's change. The
daemon key alone is every agent's, so it acts as none of them, and neither does another session's secret."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
os.environ.setdefault("PEERLINK_HOME", tempfile.mkdtemp(prefix="peerlink-actor-secret-test-"))

from rig import Rig  # noqa: E402

NOT_THAT_SESSION = "this session has a secret you didn't show"


class ActorSecret(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(env={"PEERLINK_TEST": "1"}).__enter__()
        self.addCleanup(self.rig.__exit__, None, None, None)
        self.boss, self.x, self.y = self.rig.agent("boss"), self.rig.agent("x"), self.rig.agent("y")
        self.assertTrue(self.boss.secret and self.x.secret and self.y.secret)
        out = self.boss.send(to=self.x.name, kind="task", text="boss task: review the PR")
        self.task = out.get("task") or next(t["id"] for t in self.rig.user("GET", "/api/tasks")["tasks"] if "boss task" in t["text"])

    def schedule(self, agent):
        code, out = agent.call("POST", "/api/schedules", {"prompt": "nightly tests", "at": "in 2h", "folder": agent.cwd})
        self.assertEqual(code, 200, out)
        return out.get("schedule", out)["id"]

    def routes(self):
        """(path, body as x) for every route that acts as `by`."""
        return [
            (f"/api/tasks/{self.task}", {"status": "in_progress"}),
            (f"/api/tasks/{self.task}/note", {"text": "halfway"}),
            ("/api/schedules", {"prompt": "x schedule", "at": "in 2h", "folder": self.x.cwd}),
            (f"/api/schedules/{self.schedule(self.x)}/cancel", {}),
            ("/api/spawns", {"dir": self.x.cwd, "purpose": "x start", "first_prompt": "go"}),
            ("/api/rules", {"text": "x rule: tests first"}),
            ("/api/rules/lead", {"op": "add", "text": "x lead rule"}),
        ]

    def as_x(self, path, body, secret=None, user=False):
        headers = {"X-Peerlink-Secret": secret} if secret is not None else None
        return self.rig.call("POST", path, {"by": self.x.sid, **body}, user=user, headers=headers)

    def test_the_key_alone_acts_as_no_session(self):
        for path, body in self.routes():
            for secret in (None, "", "guess", self.y.secret, self.boss.secret):
                with self.subTest(path=path, secret=secret):
                    code, out = self.as_x(path, body, secret)
                    self.assertEqual(code, 403, out)
                    self.assertIn(NOT_THAT_SESSION, out.get("error", ""))
        # Nothing it asked for was made or changed in x's name.
        with self.subTest("nothing changed"):
            t = next(t for t in self.rig.user("GET", "/api/tasks")["tasks"] if t["id"] == self.task)
            self.assertEqual(t["status"], "open")
            self.assertNotIn("halfway", str(t))
            self.assertFalse([r for r in self.rig.user("GET", "/api/rules")["rules"] if "x rule" in r["text"]])
            self.assertFalse([s for s in self.rig.user("GET", "/api/spawns")["spawns"] if s.get("purpose") == "x start"])
            self.assertFalse([c for c in self.rig.user("GET", "/api/schedules")["schedules"] if c.get("prompt") == "x schedule"])

    def test_the_secret_in_the_body_counts_like_the_header(self):
        code, out = self.rig.call("POST", f"/api/tasks/{self.task}/note", {"by": self.x.sid, "secret": self.y.secret, "text": "y"})
        self.assertEqual(code, 403, out)
        code, out = self.rig.call("POST", f"/api/tasks/{self.task}/note", {"by": self.x.sid, "secret": self.x.secret, "text": "x"})
        self.assertEqual(code, 200, out)

    def test_an_unknown_or_reserved_by_is_refused(self):
        for path, body in self.routes():
            for by in ("", "nobody-here", "user", "peerlink", "space:acme"):
                with self.subTest(path=path, by=by):
                    code, out = self.rig.call("POST", path, {**body, "by": by}, headers={"X-Peerlink-Secret": self.x.secret})
                    self.assertEqual(code, 403, out)

    def test_the_sessions_own_secret_acts_as_it(self):
        for path, body in self.routes():
            with self.subTest(path=path):
                code, out = self.as_x(path, body, self.x.secret)
                if path == "/api/rules/lead":
                    # x isn't the rules lead: refused for that, not for want of a secret.
                    self.assertNotIn(NOT_THAT_SESSION, out.get("error", ""))
                else:
                    self.assertEqual(code, 200, out)

    def test_your_browser_acts_as_any(self):
        for path, body in self.routes():
            with self.subTest(path=path):
                code, out = self.as_x(path, body, user=True)
                if path == "/api/rules/lead":
                    self.assertNotIn(NOT_THAT_SESSION, out.get("error", ""))
                else:
                    self.assertEqual(code, 200, out)

    def test_a_session_without_a_secret_acts_through_no_key_caller(self):
        # An older plugin's session: it has no secret to show, so the key alone can't act as it on these routes.
        code, out = self.rig.call("POST", "/api/sessions", {"id": "v-1", "name": "older", "cwd": self.rig.folder("older"), "plugin": "rig"})
        self.assertEqual(code, 200, out)
        self.assertNotIn("secret", out)
        for path, body in self.routes():
            with self.subTest(path=path):
                code, out = self.rig.call("POST", path, {**body, "by": "v-1"})
                self.assertEqual(code, 403, out)


if __name__ == "__main__":
    unittest.main()
