"""What waits on you, route by route, is yours, in the browser: GET /api/decide, /api/spawns, /api/schedules,
/api/rules, /api/tasks(/<id>) and /api/issues serve the whole of it only to your browser's session. A caller with the
key gets only its own session's share (what it asked for, or owns), by ?session=<id> or by=<id>, with that
session's secret when it has one; reserved and unknown ids get the same refusal."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
os.environ.setdefault("PEERLINK_HOME", tempfile.mkdtemp(prefix="peerlink-owner-reads-test-"))

from rig import Rig  # noqa: E402

ROUTES = ("/api/decide", "/api/spawns", "/api/schedules", "/api/rules", "/api/tasks", "/api/issues")


class OwnerReads(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(env={"PEERLINK_TEST": "1"}).__enter__()
        self.addCleanup(self.rig.__exit__, None, None, None)
        self.boss, self.x, self.y = self.rig.agent("boss"), self.rig.agent("x"), self.rig.agent("y")
        self.assertTrue(self.boss.secret and self.x.secret and self.y.secret)
        self.ask(self.boss, "/api/rules", {"text": "boss rule: always rebase"})
        self.ask(self.boss, "/api/spawns", {"dir": self.boss.cwd, "purpose": "boss start: fix the login", "first_prompt": "go"})
        self.ask(self.boss, "/api/schedules", {"prompt": "boss schedule: ship main", "at": "in 2h", "folder": self.boss.cwd})
        self.ask(self.x, "/api/rules", {"text": "x rule: never force push"})
        self.ask(self.x, "/api/spawns", {"dir": self.x.cwd, "purpose": "x start: tidy the docs", "first_prompt": "go"})
        self.ask(self.x, "/api/schedules", {"prompt": "x schedule: nightly tests", "at": "in 3h", "folder": self.x.cwd})
        code, out = self.rig.call("POST", "/api/issues", {"from": self.x.sid, "secret": self.x.secret, "text": "x bug: the port is taken"})
        self.assertEqual(code, 200, out)
        out = self.boss.send(to=self.x.name, kind="task", text="boss task: review the PR")
        self.task = out.get("task") or next(t["id"] for t in self.rig.user("GET", "/api/tasks")["tasks"] if "boss task" in t["text"])

    def ask(self, agent, path, body):
        code, out = agent.call("POST", path, body)
        self.assertEqual(code, 200, out)

    PLANTED = ("boss rule", "boss start", "boss schedule", "boss task", "x rule", "x start", "x schedule", "x bug")

    def shown(self, out):
        text = json.dumps(out)
        return {w for w in self.PLANTED if w in text}

    def get(self, path, sid=None, secret=None, how="header", param="session", cookie=False):
        headers = {"Cookie": self.rig.signed_in()} if cookie else {}
        if sid is not None:
            path += ("&" if "?" in path else "?") + f"{param}={sid}"
        if secret is not None and how == "header":
            headers["X-Peerlink-Secret"] = str(secret)
        elif secret is not None:
            path += ("&" if "?" in path else "?") + f"secret={secret}"
        return self.rig.call("GET", path, headers=headers)

    def test_the_whole_of_each_is_read_only_in_the_browser(self):
        for path in ROUTES:
            for extra in ("", "?limit=1000", "?session=", "?by="):
                for cookie in (False, True):  # the key with a signed-in cookie beside it gets no more than the key
                    with self.subTest(path=path, extra=extra, cookie=cookie):
                        code, out = self.get(path + extra, cookie=cookie)
                        self.assertEqual(code, 403, out)
                        self.assertEqual(self.shown(out), set())
        # Control: your browser gets all of it.
        want = {"/api/decide": {"boss rule", "boss start", "boss schedule", "x rule", "x start", "x schedule"},
                "/api/spawns": {"boss start", "x start"}, "/api/schedules": {"boss schedule", "x schedule"},
                "/api/rules": {"boss rule", "x rule"}, "/api/tasks": {"boss task"}, "/api/issues": {"x bug"}}
        for path in ROUTES:
            with self.subTest(path=path, browser=True):
                self.assertEqual(self.shown(self.rig.user("GET", path)), want[path])

    def test_a_key_caller_gets_its_own_share_with_its_secret(self):
        boss = {"/api/decide": {"boss rule", "boss start", "boss schedule"}, "/api/spawns": {"boss start"},
                "/api/schedules": {"boss schedule"}, "/api/rules": {"boss rule"}, "/api/tasks": {"boss task"}, "/api/issues": set()}
        x = {"/api/decide": {"x rule", "x start", "x schedule"}, "/api/spawns": {"x start"}, "/api/schedules": {"x schedule"},
             "/api/rules": {"x rule"}, "/api/tasks": {"boss task"}, "/api/issues": {"x bug"}}  # x owns boss's task
        y = {p: set() for p in ROUTES}
        for path in ROUTES:
            for agent, want in ((self.boss, boss), (self.x, x), (self.y, y)):
                for how in ("header", "query"):
                    for param in ("session", "by"):
                        with self.subTest(path=path, agent=agent.name, how=how, param=param):
                            code, out = self.get(path, agent.sid, agent.secret, how, param)
                            self.assertEqual(code, 200, out)
                            self.assertEqual(self.shown(out), want[path])

    def test_a_missing_or_wrong_secret_is_refused(self):
        for path in ROUTES:
            refused = self.get(path, self.boss.sid)
            self.assertEqual(refused[0], 403, (path, refused))
            for how in ("header", "query"):
                for forged in ("", "guess", 7, self.x.secret):
                    with self.subTest(path=path, how=how, forged=forged):
                        code, out = self.get(path, self.boss.sid, forged, how)
                        self.assertEqual((code, out), refused)
            # Control: with its own secret it is served.
            self.assertEqual(self.get(path, self.boss.sid, self.boss.secret)[0], 200, path)

    def test_no_party_that_is_not_a_session_here_is_read_by_key(self):
        for path in ROUTES:
            unknown = self.get(path, "nobody-here")
            self.assertEqual(unknown[0], 403, path)
            for sid in ("user", "you", "peerlink", "space:acme", "space", "lead:acme", "discord:1", "agent:boss", "a@host"):
                for secret in (None, "guess", self.boss.secret):
                    with self.subTest(path=path, sid=sid, secret=secret):
                        self.assertEqual(self.get(path, sid, secret), unknown)
            self.assertEqual(self.get(path, self.boss.sid, self.boss.secret)[0], 200, path)  # control

    def test_a_session_without_a_secret_is_read_by_no_key_caller(self):
        # An older plugin's session: no secret to show, so the key alone (every agent's) reads none of its share.
        code, out = self.rig.call("POST", "/api/sessions", {"id": "v-1", "name": "older", "cwd": self.rig.folder("older"), "plugin": "rig"})
        self.assertEqual(code, 200, out)
        self.assertNotIn("secret", out)
        # It can't ask for a rule by key either: with no secret to show, it proves nothing.
        code, out = self.rig.call("POST", "/api/rules", {"by": "v-1", "text": "v-1 rule: tests first"})
        self.assertEqual(code, 403, out)
        for path in ("/api/decide", "/api/rules"):
            code, out = self.get(path, "v-1")
            self.assertEqual(code, 403, out)
            self.assertNotIn("v-1 rule", json.dumps(out))
        # Control: one that has a secret isn't read by id alone either.
        self.assertEqual(self.get("/api/decide", self.boss.sid)[0], 403)

    def test_a_task_record_needs_the_askers_secret(self):
        path = f"/api/tasks/{self.task}"
        for agent in (self.boss, self.x):  # who asked for it, and who owns it
            with self.subTest(agent=agent.name):
                code, out = self.get(path, agent.sid, agent.secret, param="by")
                self.assertEqual(code, 200, out)
                self.assertIn("boss task", json.dumps(out))
                for secret in (None, "guess", self.y.secret):
                    code, out = self.get(path, agent.sid, secret, param="by")
                    self.assertEqual(code, 403, out)
                    self.assertNotIn("boss task", json.dumps(out))
        # One not on the task's tree, with its own secret, still isn't shown it; nor is anyone without saying who.
        self.assertEqual(self.get(path, self.y.sid, self.y.secret, param="by")[0], 403)
        self.assertEqual(self.get(path)[0], 403)
        self.assertEqual(self.get(path, "user", param="by")[0], 403)
        self.assertIn("boss task", json.dumps(self.rig.user("GET", path)))  # control: your browser


if __name__ == "__main__":
    unittest.main()
