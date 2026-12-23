"""A stuck agent started again beside itself: the fresh session, started under the same name, is <name>-2 while the old one
runs, and takes over its name, schedules and unread mail once that one has ended. Real daemon, fake agents.
Run: python3 -m unittest discover -s plugin/daemon -k name_takeover"""
import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
if "peerlinkd" not in sys.modules:
    os.environ["PEERLINK_HOME"] = tempfile.mkdtemp(prefix="peerlink-name-takeover-test-")

import peerlinkd as d  # noqa: E402
from daemon_patch import patched  # noqa: E402
from rig import Agent, Rig  # noqa: E402
from test_herdr_sync import HerdrSyncTest, doc, hspace, pane, setUpModule, tab  # noqa: E402,F401

SWEEP = 20  # far longer than the 1 s these daemons sweep at


class NameTakeover(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(env={"PEERLINK_REAP_S": "1"}, config={"peer_ttl_s": 3})
        self.rig.__enter__()
        self.addCleanup(self.rig.__exit__, None, None, None)
        self.lead = self.rig.agent("lead", space="shop", process=True)
        self.rig.call("POST", "/api/config", {"auto_approve_folders": [self.lead.cwd], "night_guard": "", "max_live_spawns": 0}, user=True)
        self.folder = self.rig.folder("web", space="shop")
        self.old = self.rig.agent("web", folder=self.folder, process=True)
        self.all = [self.lead, self.old]

    def fresh(self, name="web", **more):
        """A session started under `name` beside the one that has it: approved, launched, then registering like any."""
        code, out = self.lead.call("POST", "/api/spawns", {"dir": self.folder, "purpose": "web is stuck", "first_prompt": "Go on.",
                                                           "name": name, "force": True, **more})
        self.assertEqual(code, 200, out)
        if out["status"] == "pending":  # another space than the lead's waits for you
            code, out = self.rig.call("POST", "/api/inbox", {"kind": "approval", "id": out["id"], "action": "approve"}, user=True)
        self.assertEqual(code, 200, out)
        return self.opened()

    def opened(self, folder=None):
        """One you open by hand in the folder, which says nothing but the folder's name."""
        a = Agent(self.rig, "web", folder or self.folder)
        a.process = True
        a.register()
        self.all.append(a)
        return a

    def beat(self, secs, *quiet):
        end = time.time() + secs
        while time.time() < end:
            for a in self.all:
                if a not in quiet:
                    a.poll()
            time.sleep(0.4)

    def end(self, a):
        self.all.remove(a)
        a.quit()

    def until(self, check, what, timeout=SWEEP):
        def go():
            for a in self.all:
                a.poll()
            return check()
        return self.rig.wait(go, what, timeout)

    def schedule(self, name="web", start=True):
        return self.rig.user("POST", "/api/schedules", {"agent": name, "prompt": "TICK", "cron": "* * * * *", "start": start})["schedule"]["id"]

    def scheduled(self, cid):
        return next(c for c in self.rig.user("GET", "/api/schedules")["schedules"] if c["id"] == cid)

    def launches(self):
        try:
            with open(os.path.join(self.rig.home, "launched.jsonl")) as f:
                return [json.loads(line) for line in f]
        except OSError:
            return []

    def got(self, a, part):
        return sum(part in m["text"] for m in a.seen)

    def test_it_takes_over_only_once_the_old_one_has_ended_and_each_message_comes_once_across_restarts(self):
        cid = self.schedule(start=False)
        new = self.fresh()
        self.assertEqual(new.name, "web-2")
        self.lead.send(to="web", text="UNREAD")
        self.beat(5, self.old)  # it stops reporting, its process still running: a sweep passes
        self.assertEqual((new.name, self.got(new, "UNREAD")), ("web-2", 0))
        self.assertEqual(self.scheduled(cid)["agent"], "web")
        self.rig.crash()  # who asked for what is on disk
        self.beat(5, self.old)
        self.assertEqual((new.name, self.got(new, "UNREAD")), ("web-2", 0))
        self.old.proc.kill()  # no goodbye
        self.old.proc.wait()
        self.all.remove(self.old)
        self.until(lambda: new.name == "web" and self.got(new, "UNREAD"), "the takeover")
        self.assertNotEqual(self.scheduled(cid)["agent_id"], "")
        self.assertEqual(self.scheduled(cid)["goes_to"], "web")
        self.rig.crash()
        self.beat(3)
        self.assertEqual((new.name, self.got(new, "UNREAD")), ("web", 1))
        self.lead.send(to="web", text="AFTER")
        new.expect("AFTER")

    def test_unread_mail_moves_once_when_the_daemon_restarts_before_the_new_one_reads_it(self):
        new = self.fresh()
        self.lead.send(to="web", text="UNREAD")
        self.end(self.old)
        self.all.remove(new)  # it's alive, in a held poll that never acks
        def moved():
            new.poll(ack=False)
            return self.got(new, "UNREAD")
        self.rig.wait(moved, "the mail to reach it", SWEEP)
        new.seen = []
        self.rig.crash()
        self.all.append(new)
        self.until(lambda: self.got(new, "UNREAD"), "it to be handed out again, unacked")
        self.beat(3)
        self.assertEqual(self.got(new, "UNREAD"), 1)

    def test_of_two_that_asked_nobody_gets_it_until_one_is_left(self):
        one, two = self.fresh(), self.fresh()
        self.lead.send(to="web", text="UNREAD")
        self.end(self.old)
        self.beat(4)
        self.assertEqual({one.name, two.name}, {"web-2", "web-3"})
        self.assertEqual(self.got(one, "UNREAD") + self.got(two, "UNREAD"), 0)
        self.end(one)
        self.until(lambda: two.name == "web" and self.got(two, "UNREAD") == 1, "the one left to take over")

    def test_one_that_never_asked_or_is_a_worker_or_sits_elsewhere_takes_nothing(self):
        plain = self.opened()  # side by side in the folder, as its helper may be
        worker = self.fresh(worker=True)
        away = self.opened(self.rig.folder("elsewhere/web", space="shop"))
        self.lead.send(to="web", text="UNREAD")
        self.end(self.old)
        self.beat(4)
        self.assertNotIn("web", {plain.name, worker.name, away.name})
        self.assertEqual([self.got(a, "UNREAD") for a in (plain, worker, away)], [0, 0, 0])

    def test_one_in_another_space_takes_nothing(self):
        new = self.fresh(space="lab")
        self.lead.send(to="web", text="UNREAD")
        self.beat(1)
        self.end(self.old)
        self.beat(4)
        self.assertEqual((new.name, self.got(new, "UNREAD")), ("web-2", 0))

    def test_a_schedule_starts_no_copy_while_the_stuck_one_is_open_and_goes_to_the_fresh_one_after(self):
        cid = self.schedule()
        new = self.fresh()
        before = len(self.launches())
        self.all.remove(self.old)  # quiet from here on, its process still running
        self.until(lambda: self.scheduled(cid)["runs"] and "to replace it" in self.scheduled(cid)["note"], "a run that starts nothing", 130)
        self.assertEqual(len(self.launches()), before)
        self.old.quit()
        self.until(lambda: new.name == "web", "the takeover")
        self.until(lambda: self.got(new, "TICK"), "the run it missed to reach it")
        self.assertEqual(len(self.launches()), before)
        self.assertEqual(self.rig.real_claude_runs(), [])


class HerdrTakeover(HerdrSyncTest):
    """The same with herdr_first on: the name a new agent's tab has when it comes up is the one it asked for."""

    def setUp(self):
        super().setUp()
        for name in ("agents", "agent_of", "inboxes", "schedules", "starting", "name_claims", "handed"):
            p = patched(name, {})
            p.start()
            self.addCleanup(p.stop)
        for name in ("save_schedules", "append_log"):
            p = patched(name)
            p.start()
            self.addCleanup(p.stop)
        self.alive = {101, 102, 103}
        p = patched("pid_alive", side_effect=lambda pid: not pid or pid in self.alive)
        p.start()
        self.addCleanup(p.stop)

    def agent(self, aid, term, pid, name, made=0):
        rec = self.session("s-" + aid, term, name=name, agent=aid)
        shell = self.shells.pop(rec["pid"])
        rec["pid"] = pid
        self.shells[pid] = shell
        d.agents[aid] = {"id": aid, "name": name, "cwd": "/work", "sid": rec["id"], "pid": pid, "seen": time.time(), "created": made or time.time()}
        d.agent_of[rec["id"]] = aid
        return rec

    def beat(self, *recs):
        for r in recs:
            r["last_seen"] = time.time()
            d.agent_seen(r)

    def sweep(self):
        with d.lock:
            d.take_over_names()

    def schedule(self):
        d.schedules["c1"] = {"id": "c1", "folder": "/work", "agent": "ada", "agent_id": "a1", "prompt": "p", "cron": "0 9 * * 1",
                             "start": True, "status": "active", "next_run": time.time(), "runs": 0, "note": "",
                             "requester": {"name": "you", "cwd": ""}, "created": 0, "updated": 0}
        return d.schedules["c1"]

    def two_tabs(self):
        old = self.agent("a1", "t1", 101, "work", made=1)
        first = doc(hspace("sp1", "Alpha", tab("tb1", "ada", pane("t1"))))
        self.sync(first)
        self.beat(old)
        new = self.agent("a2", "t2", 102, "work-2")
        both = doc(hspace("sp1", "Alpha", tab("tb1", "ada", pane("t1")), tab("tb2", "ada", pane("t2"))))
        self.sync(both)
        self.beat(old, new)
        return old, new, both

    def test_takeover_of_a_name_from_a_tab(self):
        old, new, both = self.two_tabs()
        self.assertEqual((d.display_name(old), d.display_name(new)), ("ada", "work-2"))
        c = self.schedule()
        d.inboxes[old["id"]] = [{"id": "m1", "to": old["id"], "text": "UNREAD", "ts": time.time()}]
        old["last_seen"] = 0  # quiet, its process still running
        self.sync(both)
        self.sweep()
        self.assertEqual(d.display_name(new), "work-2")
        with d.lock:
            self.assertIsNone(d.fire_schedule(c, time.time()))  # no copy is started
        self.assertIn("work-2 was started to replace it", c["note"])
        self.alive.discard(101)
        self.sync(both)  # herdr's own naming may come first
        self.sweep()
        self.assertEqual((d.display_name(new), c["agent_id"]), ("ada", "a2"))
        self.assertEqual([m["id"] for m in d.inboxes[new["id"]]], ["m1", d.inboxes[new["id"]][1]["id"]])
        self.assertEqual(list(d.inboxes), [new["id"]])

    def test_it_takes_on_the_limits_of_the_one_it_takes_over_from(self):
        lim = {"peer": "a9", "summary": False}
        old = self.agent("a1", "t1", 101, "work", made=1)
        d.agents["a1"]["limits"] = dict(lim)
        self.sync(doc(hspace("sp1", "Alpha", tab("tb1", "ada", pane("t1")))))
        self.beat(old)
        new = self.agent("a2", "t2", 102, "work-2")
        new["summary"] = d.agents["a2"]["summary"] = "busy with ada's work"
        self.sync(doc(hspace("sp1", "Alpha", tab("tb1", "ada", pane("t1")), tab("tb2", "ada", pane("t2")))))
        self.assertEqual(d.agents["a2"]["limits"], lim)
        self.assertNotIn("summary", new)
        self.assertNotIn("summary", d.agents["a2"])

    def test_closing_the_old_tab_a_moment_before_it_ends_doesnt_keep_the_name_from_the_new_one(self):
        old, new, _ = self.two_tabs()
        after = doc(hspace("sp1", "Alpha", tab("tb2", "ada", pane("t2"))))
        self.sync(after)
        self.assertEqual(d.config["name_holds"]["ada"]["agent"], "a1")
        self.alive.discard(101)
        d.session_gone(old["id"])
        self.sweep()
        self.sync(after)
        self.assertEqual(d.display_name(new), "ada")
        self.assertNotIn("ada", d.config["name_holds"])

    def test_two_tabs_that_asked_get_nothing(self):
        old, new, _ = self.two_tabs()
        third = self.agent("a3", "t3", 103, "work-3")
        every = doc(hspace("sp1", "Alpha", tab("tb1", "ada", pane("t1")), tab("tb2", "ada", pane("t2")), tab("tb3", "ada", pane("t3"))))
        self.sync(every)
        self.alive.discard(101)
        d.session_gone(old["id"])
        self.sync(every)
        self.sweep()
        self.assertEqual([d.display_name(r) for r in (new, third)], ["work-2", "work-3"])

    def test_one_in_another_space_doesnt_keep_the_schedule_from_starting_an_agent_that_ended(self):
        old, new, _ = self.two_tabs()
        c = self.schedule()
        d.agents["a1"]["space"] = "elsewhere"
        self.alive.discard(101)
        d.session_gone(old["id"])
        self.sweep()
        self.assertEqual(d.display_name(new), "work-2")
        with d.lock:
            self.assertIs(d.fire_schedule(c, time.time()), c)

    def test_a_tab_renamed_later_asks_for_nothing(self):
        old = self.agent("a1", "t1", 101, "work", made=1)
        new = self.agent("a2", "t2", 102, "work-2")
        self.sync(doc(hspace("sp1", "Alpha", tab("tb1", "ada", pane("t1")), tab("tb2", "bob", pane("t2")))))
        self.sync(doc(hspace("sp1", "Alpha", tab("tb1", "ada", pane("t1")), tab("tb2", "ada", pane("t2")))))
        self.assertNotIn("asked", d.agents["a2"])
        # Nor one placed again after a daemon restart, its tab renamed long after it started.
        d.agents["a2"]["created"] = 1
        new.pop("herdr")
        self.sync(doc(hspace("sp1", "Alpha", tab("tb1", "ada", pane("t1")), tab("tb2", "ada", pane("t2")))))
        self.assertNotIn("asked", d.agents["a2"])
        self.assertEqual(d.display_name(old), "ada")


# Only the cases above: HerdrSyncTest's own run in its module.
for _name in [n for n in dir(HerdrSyncTest) if n.startswith("test_") and n not in HerdrTakeover.__dict__]:
    setattr(HerdrTakeover, _name, None)
del HerdrSyncTest

if __name__ == "__main__":
    unittest.main()
