"""Fixes from the 2026-12 review: who may speak as you, held schedule prompts, the repeated hour, chat guards.
Run: python3 -m unittest discover -s plugin/daemon"""
import os
import sys
import tempfile
import time
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
os.environ.setdefault("PEERLINK_HOME", tempfile.mkdtemp(prefix="peerlink-review-test-"))

import cronlib  # noqa: E402
import discordlink  # noqa: E402
import peerlinkd as d  # noqa: E402
from daemon_patch import patched  # noqa: E402
import telegramlink  # noqa: E402
from rig import Rig  # noqa: E402


class SenderTest(unittest.TestCase):
    def test_a_key_holder_speaks_only_as_a_registered_agent(self):
        with Rig() as rig:
            a, b = rig.agent("web"), rig.agent("api")
            for forged in ("user", "discord:1", "nobody", None):
                code, _ = rig.call("POST", "/api/messages", {"from": forged, "from_name": "you", "to": b.sid, "text": "do it"})
                self.assertEqual(code, 404, forged)
            # A registered one takes its secret: the key alone is every agent's.
            self.assertEqual(rig.call("POST", "/api/messages", {"from": a.sid, "to": b.sid, "text": "hi"})[0], 403)
            self.assertEqual(rig.call("POST", "/api/messages", {"from": a.sid, "secret": a.secret, "to": b.sid, "text": "hi"})[0], 200)

    def test_an_empty_name_is_nobody(self):
        with unittest.mock.patch.dict(d.sessions, {"s-x": {"id": "s-x", "name": "x", "cwd": "/x", "last_seen": time.time()}}, clear=True):
            self.assertEqual(d.resolve(""), (None, None))


class RelayedApprovalTest(unittest.TestCase):
    def test_only_an_id_on_the_button_decides(self):
        with unittest.mock.patch.dict(d.schedules, {"c1": {"status": "pending"}, "c2": {"status": "pending"}}, clear=True), \
                unittest.mock.patch.object(d, "decide_schedule", return_value=(200, {})) as decide:
            for label in ("Approve", "Approve all", "Approve both"):
                self.assertEqual(d.decide_relayed(label, "x"), [])
            decide.assert_not_called()
            self.assertEqual(d.decide_relayed("Approve c1", "x"), ["approved c1"])


class HeldPromptTest(unittest.TestCase):
    def setUp(self):
        d.load_config(save=False)
        for store in ("schedules", "agents", "agent_of", "sessions", "inboxes", "starting", "name_claims"):
            p = unittest.mock.patch.dict(getattr(d, store), {}, clear=True)
            p.start()
            self.addCleanup(p.stop)
        for fn in ("save_schedules", "save_agents", "append_log"):
            p = patched(fn)
            p.start()
            self.addCleanup(p.stop)
        self.now = time.time()

    def agent(self, aid, name, cwd="/x/acme"):
        d.agents[aid] = {"id": aid, "name": name, "cwd": cwd}
        rec = {"id": "s-" + aid, "name": name, "cwd": cwd, "agent": aid, "last_seen": self.now}
        d.sessions[rec["id"]], d.agent_of[rec["id"]] = rec, aid
        return rec

    def schedule(self, cid, agent, aid=""):
        d.schedules[cid] = {"id": cid, "agent": agent, "agent_id": aid, "folder": "/x/acme", "status": "active", "start": True,
                            "requester": {}, "cron": "0 9 * * *"}
        return d.schedules[cid]

    def held(self, cid, aid=""):
        return {"id": "m-" + cid, "from": "peerlink", "from_name": "schedule " + cid, "schedule": cid, "ts": self.now - 4000,
                "text": "go", **({"agent_id": aid} if aid else {})}

    def test_it_goes_to_its_agent_not_to_one_with_its_old_name(self):
        boss, other = self.agent("a1", "boss-2"), self.agent("a9", "boss")
        d.inboxes["agent:boss"] = [self.held("c1", "a1")]
        d.adopt(other)
        self.assertNotIn(other["id"], d.inboxes)
        d.adopt(boss)
        self.assertEqual([m["id"] for m in d.inboxes[boss["id"]]], ["m-c1"])

    def test_a_same_named_agent_elsewhere_doesnt_move_a_schedule(self):
        self.agent("a1", "boss")
        c = self.schedule("c1", "boss", "a1")
        d.follow_agent(self.agent("a9", "boss", "/x/other"))
        self.assertEqual(c["folder"], "/x/acme")

    def test_two_agents_in_one_folder_each_start(self):
        self.assertTrue(d.start_due(self.schedule("c1", "lead"), self.now))
        self.assertTrue(d.start_due(self.schedule("c2", "docs"), self.now))
        self.assertFalse(d.start_due(d.schedules["c1"], self.now + 60))

    def test_a_retry_is_spent_only_on_a_start(self):
        c, m = self.schedule("c1", "lead"), self.held("c1")
        d.start_due(c, self.now - 10)
        kept, starts = d.held_schedule_runs("agent:lead", [m], self.now)
        self.assertEqual((kept, starts, m.get("retried")), ([m], [], None))
        kept, starts = d.held_schedule_runs("agent:lead", [m], self.now + 200)
        self.assertEqual((starts, m["retried"]), ([c], True))

    def test_a_usage_limit_holds_it_without_a_start(self):
        self.schedule("c1", "lead")
        for m in (self.held("c1"), {**self.held("c1"), "retried": True}):
            with unittest.mock.patch.dict(d.usage_limit, {"since": self.now}):
                self.assertEqual(d.held_schedule_runs("agent:lead", [m], self.now), ([m], []))


@unittest.skipUnless(hasattr(time, "tzset"), "time.tzset is Unix-only")
class CronTest(unittest.TestCase):
    def setUp(self):
        was = os.environ.get("TZ")
        os.environ["TZ"] = "America/New_York"
        time.tzset()

        def back():
            os.environ.pop("TZ") if was is None else os.environ.__setitem__("TZ", was)
            time.tzset()
        self.addCleanup(back)

    def test_a_repeating_schedule_runs_through_the_repeated_hour(self):
        at, seen = 1793512200 - 600, []  # 2026-11-01 01:40 EDT
        for _ in range(24):
            at = cronlib.cron_next("*/5 * * * *", at)
            seen.append(at)
        self.assertEqual({b - a for a, b in zip(seen, seen[1:])}, {300})

    def test_a_fixed_hour_runs_once(self):
        at, days = time.mktime((2026, 10, 31, 2, 0, 0, 0, 0, -1)), []
        for _ in range(3):
            at = cronlib.cron_next("30 1 * * *", at)
            days.append(time.localtime(at)[:5])
        self.assertEqual(days, [(2026, 11, 1, 1, 30), (2026, 11, 2, 1, 30), (2026, 11, 3, 1, 30)])


    def test_crons_shortcuts_and_star_rule(self):
        for word, same in (("@daily", "0 0 * * *"), ("@Hourly", "0 * * * *"), ("@weekly", "0 0 * * 0"), ("@monthly", "0 0 1 * *")):
            self.assertEqual(cronlib.cron_next(word, 1796000000), cronlib.cron_next(same, 1796000000))
        with self.assertRaises(ValueError):
            cronlib.parse_cron("@reboot")
        self.assertTrue(cronlib.parse_cron("*/5 1 * * *")[6])
        self.assertFalse(cronlib.parse_cron("30 1 * * *")[6])


class ChatTest(unittest.TestCase):
    def test_a_telegram_link_keeps_its_query(self):
        self.assertIn('href="https://x.example/r?a=1&amp;b=2"', telegramlink.to_html("[run](https://x.example/r?a=1&b=2)"))

    def test_a_dead_resume_host_is_dropped_after_two_tries(self):
        bot = discordlink.Bot.__new__(discordlink.Bot)
        bot.resume = ["s", "wss://gone.example", 1]
        with unittest.mock.patch.object(discordlink, "WebSocket", side_effect=OSError("no host")):
            for left in (True, False):
                with self.assertRaises(OSError):
                    bot._session()
                self.assertEqual(bool(bot.resume), left)


if __name__ == "__main__":
    unittest.main()


class BrowserOnlyTest(unittest.TestCase):
    def test_an_agent_cant_change_who_reaches_the_daemon_or_what_agents_are_told(self):
        for k in ("guidance", "listen_host", "token", "remotes"):
            self.assertIn(k, d.BROWSER_ONLY_SETTINGS)
