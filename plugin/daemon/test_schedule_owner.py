"""An agent keeps its schedules across sessions: after a restart or a /clear it still lists and cancels the ones it
asked for, and the ones that run as it. Another agent, in another folder, still neither sees nor cancels them."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
os.environ.setdefault("PEERLINK_HOME", tempfile.mkdtemp(prefix="peerlink-schedule-owner-test-"))

from rig import Rig  # noqa: E402


class ScheduleOwner(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(env={"PEERLINK_TEST": "1"}).__enter__()
        self.addCleanup(self.rig.__exit__, None, None, None)
        self.boss = self.rig.agent("boss", named=True)
        self.other = self.rig.agent("other")
        code, out = self.boss.call("POST", "/api/schedules", {"prompt": "boss schedule: weekly numbers", "cron": "0 9 * * 1",
                                                              "agent": "boss", "start": False})
        self.assertEqual(code, 200, out)
        self.cid = out["schedule"]["id"]
        self.assertEqual(self.listed(self.boss), {self.cid})  # control: the session that asked sees it

    def listed(self, agent):
        code, out = agent.mine("/api/schedules")
        self.assertEqual(code, 200, out)
        return {c["id"] for c in out["schedules"]}

    def cancel(self, agent):
        return agent.call("POST", f"/api/schedules/{self.cid}/cancel")

    def refused_to_other(self):
        self.assertEqual(self.listed(self.other), set())
        code, out = self.cancel(self.other)
        self.assertEqual(code, 403, out)
        self.assertNotIn("weekly numbers", json.dumps(out))

    def test_a_restarted_agent_lists_and_cancels_what_it_scheduled_before(self):
        old = self.boss.sid
        self.boss.restart()
        self.assertNotEqual(self.boss.sid, old)
        self.assertEqual(self.listed(self.boss), {self.cid})
        self.refused_to_other()
        code, out = self.cancel(self.boss)
        self.assertEqual(code, 200, out)
        self.assertEqual(out["schedule"]["status"], "cancelled")

    def test_after_a_clear_a_guest_still_lists_and_cancels_what_it_scheduled(self):
        guest = self.rig.agent("guest")
        code, out = guest.call("POST", "/api/schedules", {"prompt": "guest schedule: tidy up", "at": "in 2h", "start": False})
        self.assertEqual(code, 200, out)
        cid = out["schedule"]["id"]
        guest.clear()
        self.assertEqual(self.listed(guest), {cid})
        self.assertEqual(self.listed(self.other), set())
        self.assertEqual(self.other.call("POST", f"/api/schedules/{cid}/cancel")[0], 403)
        self.assertEqual(guest.call("POST", f"/api/schedules/{cid}/cancel")[0], 200)

    def test_a_second_session_that_isnt_the_agent_gets_nothing(self):
        # A session that starts as boss while boss still runs is a guest, not boss: it gets none of boss's schedules.
        self.boss.clear()
        self.assertEqual(self.listed(self.boss), set())  # (it may still cancel it: it runs in boss's folder)

    def test_one_that_runs_as_it_is_its_to_see_and_cancel(self):
        code, out = self.other.call("POST", "/api/schedules", {"prompt": "other asks: boss checks in", "cron": "30 * * * *",
                                                               "agent": "boss", "start": False})
        self.assertEqual(code, 200, out)
        cid = out["schedule"]["id"]
        self.boss.restart()
        self.assertEqual(self.listed(self.boss), {self.cid, cid})
        code, out = self.boss.call("POST", f"/api/schedules/{cid}/cancel")
        self.assertEqual(code, 200, out)

    def test_another_agent_never_sees_or_cancels_it(self):
        self.refused_to_other()
        self.other.restart()
        self.refused_to_other()
        self.other.clear()
        self.refused_to_other()
        self.assertEqual(self.rig.user("GET", "/api/schedules")["schedules"][0]["status"], "active")


class LegacyRequester(unittest.TestCase):
    """A schedule saved before requesters kept their agent names only the session that asked: that session's agent,
    as the daemon remembers it, counts. In-process, against schedule_mine itself."""

    def setUp(self):
        import unittest.mock
        import peerlinkd as d
        self.d = d
        for value in ("agents", "agent_of", "sessions"):
            p = unittest.mock.patch.object(d, value, {})
            p.start()
            self.addCleanup(p.stop)
        d.agents.update({"a1": {"id": "a1", "name": "boss", "declared": "boss"}, "a2": {"id": "a2", "name": "other"}})
        d.agent_of.update({"s-old": "a1", "s-new": "a1", "s-other": "a2"})
        self.boss = {"id": "s-new", "agent": "a1", "cwd": "/x/boss", "declared": "boss"}
        self.other = {"id": "s-other", "agent": "a2", "cwd": "/x/other"}
        self.c = {"id": "c9", "folder": "/x/boss", "agent": "boss", "requester": {"id": "s-old", "name": "boss", "cwd": "/x/boss"}}

    def test_the_old_sessions_agent_counts(self):
        self.assertTrue(self.d.schedule_mine(self.boss, self.c))
        self.assertFalse(self.d.schedule_mine(self.other, self.c))

    def test_a_forgotten_session_falls_back_to_who_it_runs_as(self):
        del self.d.agent_of["s-old"]
        self.assertTrue(self.d.schedule_mine(self.boss, self.c))  # boss is the named agent it runs as
        self.assertFalse(self.d.schedule_mine(self.other, self.c))
        self.assertFalse(self.d.schedule_mine(self.boss, {**self.c, "agent": "someone"}))
        self.assertFalse(self.d.schedule_mine({"id": "s-x", "agent": "a-gone"}, self.c))
        self.assertFalse(self.d.schedule_mine(None, self.c))

    def test_a_session_that_lost_the_name_gets_none_of_its_schedules(self):
        del self.d.agent_of["s-old"]
        stale = {"id": "s-stale", "agent": "a1", "cwd": "/x/boss"}  # the agent's, but no longer declared as boss
        self.assertFalse(self.d.schedule_mine(stale, self.c))
        self.assertFalse(self.d.schedule_mine({**stale, "declared": "someone"}, self.c))
        self.assertTrue(self.d.schedule_mine({**stale, "declared": "Boss"}, self.c))


if __name__ == "__main__":
    unittest.main()
