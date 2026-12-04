"""A repeating schedule runs at most once per slot: a backlog of missed slots is one run, a restart doesn't run a slot
again, and a run whose state can't be saved isn't sent. Each run says which slot it is, so an agent reading runs half
an hour apart with nothing between them doesn't take them for a burst."""
import os
import sys
import tempfile
import time
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["PEERLINK_HOME"] = tempfile.mkdtemp(prefix="peerlink-schedule-runs-test-")

import peerlinkd as d  # noqa: E402
import schedules  # noqa: E402


class patched:
    """Patch a daemon name where schedule code reads it: what schedules.py defines is imported back into peerlinkd,
    so it is patched in both."""

    def __init__(self, name, new):
        self.ps = [unittest.mock.patch.object(m, name, new) for m in (d, schedules) if hasattr(m, name)]

    def start(self):
        for p in self.ps:
            p.start()

    def stop(self):
        for p in reversed(self.ps):
            p.stop()

    def __enter__(self):
        self.start()

    def __exit__(self, *exc):
        self.stop()


class ScheduleRuns(unittest.TestCase):
    def setUp(self):
        d.load_config()
        for value in ("agents", "agent_of", "sessions", "schedules", "inboxes", "starting", "name_claims"):
            p = patched(value, {})
            p.start()
            self.addCleanup(p.stop)
        self.saved = []
        p = patched("save_schedules", lambda: self.saved.append({k: dict(v) for k, v in d.schedules.items()}))
        p.start()
        self.addCleanup(p.stop)
        for fn in ("save_config", "save_agents"):
            p = patched(fn, lambda: None)
            p.start()
            self.addCleanup(p.stop)
        p = patched("launch", lambda sp: ("in tmux (tmux attach -t x)", ""))
        p.start()
        self.addCleanup(p.stop)
        self.folder = tempfile.mkdtemp(prefix="hq-")
        # A live agent the schedule is for, so each run lands in its inbox.
        d.agents["a1"] = {"id": "a1", "name": "boss", "reg": "boss", "cwd": self.folder, "sid": "s1", "seen": time.time(), "terminal": ""}
        d.sessions["s1"] = {"id": "s1", "name": "boss", "agent": "a1", "cwd": self.folder, "terminal": "",
                            "last_seen": time.time(), "started": time.time()}
        d.agent_of["s1"] = "a1"

    def schedule(self, next_run, cron="*/30 * * * *"):
        c = {"id": "c1", "folder": self.folder, "agent": "boss", "agent_id": "a1", "prompt": "check the workers",
             "prompt_file": "", "cron": cron, "at": None, "start": True, "next_run": next_run, "last_run": None,
             "runs": 0, "note": "", "requester": {"name": "you", "cwd": ""}, "status": "active", "created": 0, "updated": 0}
        d.schedules[c["id"]] = c
        return c

    def tick(self, now):
        """The scheduler's pass, as the daemon's loop makes it each few seconds."""
        with d.lock:
            due = [c for c in d.schedules.values() if c["status"] == "active" and c.get("next_run") and c["next_run"] <= now]
            for c in due:
                d.fire_schedule(c, now)

    def runs(self):
        return [m for m in d.inboxes.get("s1", []) if m.get("schedule") == "c1"]

    def test_a_backlog_of_missed_slots_runs_once(self):
        # Asleep since 09:00: six half-hour slots missed by 12:01, and the passes after waking add none.
        nine = time.mktime((2026, 12, 2, 9, 0, 0, 0, 0, -1))
        c = self.schedule(nine)
        woke = nine + 3 * 3600 + 60
        for i in range(10):
            self.tick(woke + i * 5)
        self.assertEqual(len(self.runs()), 1)
        self.assertEqual(c["next_run"], nine + 3.5 * 3600)
        self.assertIn("the 09:00 run", self.runs()[0]["text"])

    def test_each_slot_runs_once_however_many_passes_see_it(self):
        start = time.mktime((2026, 12, 2, 15, 0, 0, 0, 0, -1))
        self.schedule(start)
        for t in range(int(start), int(start + 2 * 3600), 5):
            self.tick(t)
        self.assertEqual(len(self.runs()), 4)  # 15:00, 15:30, 16:00, 16:30
        self.assertEqual([m["text"].split(", the ")[1][:5] for m in self.runs()], ["15:00", "15:30", "16:00", "16:30"])

    def test_the_run_is_saved_spent_before_it_is_sent(self):
        start = time.mktime((2026, 12, 2, 15, 0, 0, 0, 0, -1))
        c = self.schedule(start)
        sent_at_save = []
        p = patched("save_schedules", lambda: sent_at_save.append((len(self.runs()), dict(c))))
        p.start()
        self.addCleanup(p.stop)
        self.tick(start + 2)
        queued, state = sent_at_save[0]
        self.assertEqual(queued, 0)  # nothing sent yet at the first save
        self.assertEqual(state["next_run"], start + 1800)
        self.assertEqual(state["runs"], 1)

    def test_a_restart_after_a_run_does_not_run_its_slot_again(self):
        start = time.mktime((2026, 12, 2, 15, 0, 0, 0, 0, -1))
        self.schedule(start)
        self.tick(start + 2)
        # The daemon restarts from what was saved: the slot is spent there.
        d.schedules.clear()
        d.schedules.update(self.saved[-1])
        self.tick(start + 30)
        self.assertEqual(len(self.runs()), 1)

    def test_a_run_whose_state_cannot_be_saved_is_not_sent(self):
        start = time.mktime((2026, 12, 2, 15, 0, 0, 0, 0, -1))
        c = self.schedule(start)
        p = patched("save_schedules", unittest.mock.Mock(side_effect=OSError("disk full")))
        p.start()
        self.addCleanup(p.stop)
        with self.assertRaises(OSError):
            self.tick(start + 2)
        self.assertEqual(self.runs(), [])
        # And the next pass doesn't try the same slot again.
        p.stop()
        self.tick(start + 7)
        self.assertEqual(self.runs(), [])
        self.assertEqual(c["next_run"], start + 1800)

    def test_a_backlog_from_another_day_names_the_date(self):
        yesterday = time.mktime((2026, 12, 1, 23, 30, 0, 0, 0, -1))
        self.schedule(yesterday)
        self.tick(yesterday + 9 * 3600)
        self.assertIn("the 2026-12-01 23:30 run", self.runs()[0]["text"])


if __name__ == "__main__":
    unittest.main()
