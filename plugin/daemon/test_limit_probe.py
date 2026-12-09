"""The usage limit: one held agent tries it every hour, leads hear what is held, a named agent hears it hit.
Run: python3 -m unittest discover -s plugin/daemon -k limit_probe"""
import os
import sys
import tempfile
import time
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
os.environ.setdefault("PEERLINK_HOME", tempfile.mkdtemp(prefix="peerlink-limit-probe-test-"))

import peerlinkd as d  # noqa: E402
from daemon_patch import patched  # noqa: E402


class LimitProbeTest(unittest.TestCase):
    def setUp(self):
        d.load_config(save=False)
        for store in ("schedules", "spawns", "sessions", "inboxes", "handed"):
            p = unittest.mock.patch.dict(getattr(d, store), {}, clear=True)
            p.start()
            self.addCleanup(p.stop)
        for store in (d.usage_limit, d.lifting, d.limit_lifted):
            self.addCleanup(store.update, dict(store))
            self.addCleanup(store.clear)
        d.usage_limit.clear()
        d.lifting.clear()
        for fn in ("save_schedules", "append_log", "close_buttons"):
            p = patched(fn)
            p.start()
            self.addCleanup(p.stop)
        self.now = time.time()
        self.sent = []
        p = unittest.mock.patch.object(d, "task_message", lambda t, cwd, text, sender=None, **kw: self.sent.append((cwd, text)))
        p.start()
        self.addCleanup(p.stop)
        d.config["limit_report_to"] = "chief"
        self.addCleanup(d.config.pop, "limit_report_to", None)
        self.agent("a-boss", "chief", "/x/boss")
        self.agent("a-w", "worker", "/x/work")
        d.schedules["c1"] = {"id": "c1", "status": "active", "next_run": self.now - 5, "agent": "apps", "folder": "/x/apps",
                             "requester": {"cwd": "/x/lead", "name": "lead"}}
        d.spawns["s9"] = {"id": "s9", "status": "started", "name": "qa", "requester": {"cwd": "/x/lead2", "name": "lead2"}}
        d.inboxes["spawn:s9"] = [{"id": "m1", "ts": self.now, "text": "go"}]

    def agent(self, sid, name, cwd):
        d.sessions[sid] = {"id": sid, "name": name, "cwd": cwd, "last_seen": time.time(), "agent": sid}

    def sweep(self):
        with d.lock:
            d.probe_limit(time.time())

    def hit(self, resets_in=20 * 3600):
        d.hit_limit(d.sessions["a-w"], {"resets_at": self.now + resets_in, "kind": "usage"})

    def test_when_it_hits_each_lead_is_told_what_is_held_and_the_named_agent_gets_one_line(self):
        self.hit()
        by_cwd = {cwd: text for cwd, text in self.sent}
        self.assertIn("schedule c1 for apps", by_cwd["/x/lead"])
        self.assertIn("first prompt of qa (s9)", by_cwd["/x/lead2"])
        self.assertEqual(len([1 for cwd, _ in self.sent if cwd == "/x/boss"]), 1)
        self.sent.clear()
        self.hit()  # another agent's turn dying on it says nothing more
        self.assertEqual(self.sent, [])

    def test_an_hour_in_one_agent_with_held_work_is_let_through_and_a_turn_that_goes_through_lifts_it(self):
        self.hit()
        d.handed["a-w"] = {"m1": ({"id": "m1", "ts": self.now}, self.now)}
        self.sweep()
        self.assertIsNotNone(d.limit_for("a-w"))  # not yet: it is under an hour
        d.usage_limit["since"] = time.time() - d.LIMIT_PROBE_S - 1
        self.sweep()
        self.assertIsNone(d.limit_for("a-w"))  # the one agent holding work may try
        self.assertIsNotNone(d.limit_for("a-boss"))  # the others stay held
        self.assertTrue(d.limit_view())  # the limit still holds for the account
        self.sent.clear()
        d.lift_limit("a-w's turn went through")
        self.assertFalse(d.usage_limit)
        self.assertIn("schedule c1 for apps", dict(self.sent)["/x/lead"])
        self.assertIn("lifted", dict(self.sent)["/x/lead"])

    def test_the_far_off_reset_time_no_longer_holds_for_hours_and_the_try_is_hourly(self):
        self.hit()
        d.handed["a-w"] = {"m1": ({"id": "m1", "ts": self.now}, self.now)}
        d.usage_limit["since"] = time.time() - d.LIMIT_PROBE_S - 1
        self.sweep()
        first = d.usage_limit["probed"]
        d.usage_limit["probe"]["until"] = 0  # its window passed without a turn going through
        self.assertIsNotNone(d.limit_for("a-w"))
        self.sweep()
        self.assertEqual(d.usage_limit["probed"], first)  # not again within the hour
        d.usage_limit["probed"] = time.time() - d.LIMIT_PROBE_S - 1
        self.sweep()
        self.assertIsNone(d.limit_for("a-w"))

    def test_with_nothing_held_nobody_is_tried(self):
        self.hit()
        d.usage_limit["since"] = time.time() - d.LIMIT_PROBE_S - 1
        self.sweep()
        self.assertNotIn("probe", d.usage_limit)

    def test_the_probe_stays_out_of_what_the_web_ui_shows(self):
        self.hit()
        d.usage_limit["probe"] = {"sid": "a-w", "until": 1}
        self.assertNotIn("probe", d.limit_view())


if __name__ == "__main__":
    unittest.main()
