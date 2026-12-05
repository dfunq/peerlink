"""Triaging feedback is yours, in the browser: POST /api/issues/<id> accepts (a task for the maintainer), dismisses,
closes or notes a report. A caller with the key is refused, even with a signed-in cookie beside it."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
os.environ.setdefault("PEERLINK_HOME", tempfile.mkdtemp(prefix="peerlink-feedback-triage-test-"))

from rig import Rig  # noqa: E402


class FeedbackTriage(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(env={"PEERLINK_TEST": "1"}).__enter__()
        self.addCleanup(self.rig.__exit__, None, None, None)
        self.maintainer = self.rig.agent("peerlink")  # issue_agent's default: where an accepted report goes
        self.x = self.rig.agent("x")
        code, out = self.rig.call("POST", "/api/issues", {"from": self.x.sid, "secret": self.x.secret, "text": "x bug: the port is taken"})
        self.assertEqual(code, 200, out)
        self.iid = next(i["id"] for i in self.rig.user("GET", "/api/issues")["issues"] if "x bug" in i["text"])

    def item(self):
        return next(i for i in self.rig.user("GET", "/api/issues")["issues"] if i["id"] == self.iid)

    def tasks(self):
        return [t for t in self.rig.user("GET", "/api/tasks").get("tasks", []) if t.get("feedback") == self.iid]

    BODIES = ({"status": "accepted"}, {"status": "dismissed"}, {"status": "done"}, {"note": "won't fix"},
              {"status": "accepted", "note": "do it"})

    def test_a_key_caller_cant_triage_feedback(self):
        ways = {"key": {}, "key and a cookie": {"Cookie": self.rig.signed_in()},
                "key and its secret": {"X-Peerlink-Secret": self.x.secret or ""},
                "key, cookie and origin": {"Cookie": self.rig.signed_in(), "Origin": f"http://127.0.0.1:{self.rig.port}"}}
        for way, headers in ways.items():
            for body in self.BODIES:
                with self.subTest(way=way, body=body):
                    code, out = self.rig.call("POST", f"/api/issues/{self.iid}", body, headers=headers)
                    self.assertEqual(code, 403, out)
                    self.assertNotIn("feedback", out)
                    item = self.item()
                    self.assertEqual((item["status"], item.get("note", ""), item.get("task")), ("new", "", None))
                    self.assertEqual(self.tasks(), [])
        # An id that doesn't exist gets the same refusal, so the key can't probe for one either.
        code, out = self.rig.call("POST", "/api/issues/i999", {"status": "done"})
        self.assertEqual(code, 403, out)

    def test_your_browser_triages_feedback(self):
        # Control: the same calls from the web UI go through.
        self.assertEqual(self.rig.user("POST", f"/api/issues/{self.iid}", {"note": "looking"})["feedback"]["note"], "looking")
        out = self.rig.user("POST", f"/api/issues/{self.iid}", {"status": "accepted"})["feedback"]
        self.assertEqual(out["status"], "accepted")
        self.assertTrue(out.get("task"))
        self.assertEqual(len(self.tasks()), 1)
        self.assertEqual(self.rig.user("POST", f"/api/issues/{self.iid}", {"status": "done"})["feedback"]["status"], "done")

    def test_reporting_feedback_still_takes_the_key(self):
        # Control: agents report problems with the key, as report_issue does; only triage is the browser's.
        code, out = self.rig.call("POST", "/api/issues", {"from": self.x.sid, "secret": self.x.secret, "text": "x idea: a dark theme", "type": "idea"})
        self.assertEqual(code, 200, out)


if __name__ == "__main__":
    unittest.main()
