"""A stuck agent started again beside itself: the fresh session, started under the same name, is <name>-2 while the old one
runs, and takes over its name, schedules and unread mail once that one has ended. Real daemon, fake agents.
Run: python3 -m unittest discover -s plugin/daemon -k name_takeover"""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
if "peerlinkd" not in sys.modules:
    os.environ["PEERLINK_HOME"] = tempfile.mkdtemp(prefix="peerlink-name-takeover-test-")

import herdr_wiring  # noqa: E402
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

    def same_tab(self, name="ada"):
        """ada's terminal, where a second session came up as a new agent."""
        old = self.agent("a1", "t1", 101, "work", made=1)
        first = doc(hspace("sp1", "Alpha", tab("tb1", name, pane("t1"))))
        self.sync(first)
        self.beat(old)
        new = self.agent("a2", "t1", 102, "work-2")
        return old, new, first

    def gone(self, old):
        """It ended, longer ago than a restart takes."""
        self.alive.discard(old["pid"])
        d.session_gone(old["id"])
        d.agents[old["agent"]]["seen"] = time.time() - herdr_wiring.OWNER_WAIT_S - 1

    def held(self, mid="m7", **more):
        m = {"id": mid, "to": "agent:ada", "to_name": "ada", "to_cwd": "/work", "text": "HELD", "ts": time.time(), **more}
        d.inboxes.setdefault("agent:ada", []).append(m)
        return m

    def test_one_started_again_in_the_same_terminal_takes_the_name_its_mail_and_schedules(self):
        old, new, same = self.same_tab()
        c = self.schedule()
        self.held()
        d.inboxes[old["id"]] = [{"id": "m1", "to": old["id"], "text": "UNREAD", "ts": time.time()}]
        d.agents["a1"]["limits"] = {"peer": "a9", "summary": False}
        self.gone(old)
        self.sync(same)
        self.sweep()
        self.assertEqual((d.display_name(new), c["agent_id"], d.space_of(new)[0]), ("ada", "a2", "alpha"))
        self.assertEqual(d.config["herdr_owners"], {"t1": "a2"})
        self.assertLessEqual({"m1", "m7"}, {m["id"] for m in d.inboxes[new["id"]]})
        self.assertEqual(list(d.inboxes), [new["id"]])
        self.assertEqual(d.agents["a2"]["limits"], {"peer": "a9", "summary": False})  # its limits come with its name

    def test_the_first_in_a_terminal_keeps_it_while_it_may_still_be_there(self):
        old, new, same = self.same_tab()
        self.held()

        def refused(why):
            with d.lock:
                self.assertFalse(herdr_wiring.owner_gone("a1"), why)
            self.sync(same)
            self.sweep()
            self.assertEqual((d.display_name(new), d.config["herdr_owners"], list(d.inboxes)), ("work-2", {"t1": "a1"}, ["agent:ada"]), why)

        refused("live")
        old["last_seen"], d.agents["a1"]["seen"] = 0, 0
        refused("quiet, its process still running")
        d.session_gone(old["id"])
        refused("its session forgotten, its process still running")
        d.agents["a1"]["pid"] = 0
        refused("no process known")
        d.agents["a1"]["pid"] = 101
        self.alive.discard(101)
        d.agents["a1"]["seen"] = time.time() - herdr_wiring.OWNER_WAIT_S / 2
        refused("only just ended")
        d.agents["a1"]["seen"] = 0
        self.addCleanup(d.resume_ask.clear)
        d.resume_ask.update({"status": "pending", "agents": [{"agent": "a1"}]})
        refused("waiting to be resumed after a reboot")
        d.resume_ask.update({"status": "approved", "updated": time.time()})
        refused("being resumed")
        d.resume_ask.update({"status": "denied"})
        self.sync(same)
        self.assertEqual(d.display_name(new), "ada")

    def test_a_killed_one_looks_live_for_a_while_and_the_next_gets_its_place_when_that_ends(self):
        old, new, same = self.same_tab()
        self.alive.discard(101)  # no goodbye: its session still counts as live
        self.sync(same)
        self.assertEqual(d.display_name(new), "work-2")
        with patched("sync_soon") as soon, mock.patch.object(herdr_wiring, "sync_soon", soon):
            herdr_wiring.retry_owners()
            soon.assert_not_called()
            old["last_seen"], d.agents["a1"]["seen"] = 1, 1
            herdr_wiring.retry_owners()
            soon.assert_called_once()
        d.agents["a2"]["created"] = 1  # however late
        c = self.schedule()
        self.sync(same)
        self.sweep()
        self.assertEqual((d.display_name(new), d.space_of(new)[0], c["agent_id"]), ("ada", "alpha", "a2"))
        with patched("sync_soon") as soon, mock.patch.object(herdr_wiring, "sync_soon", soon):
            herdr_wiring.retry_owners()
            soon.assert_not_called()

    def test_an_owner_with_no_record_left_holds_no_terminal(self):
        new = self.agent("a2", "t1", 102, "work")
        d.config["herdr_owners"] = {"t1": "a-long-gone"}
        self.sync(doc(hspace("sp1", "Alpha", tab("tb1", "ada", pane("t1")))))
        self.assertEqual((d.display_name(new), d.config["herdr_owners"]), ("ada", {"t1": "a2"}))

    def test_a_live_agents_name_isnt_taken_through_a_terminal_whose_first_agent_is_gone(self):
        other = self.agent("a3", "t3", 103, "ada")
        new = self.agent("a2", "t1", 102, "work")
        d.config["herdr_owners"] = {"t1": "a-long-gone"}
        self.sync(doc(hspace("sp1", "Alpha", tab("tb1", "ada", pane("t1")))))
        self.assertEqual((d.display_name(new), d.display_name(other)), ("work", "ada"))

    def test_mail_held_under_a_name_goes_to_who_gets_it_in_that_folder_only(self):
        new = self.agent("a2", "t1", 102, "work")
        self.held("m7")
        self.held("m8", to_cwd="/elsewhere")
        d.agents["a1"] = {"id": "a1", "name": "ada", "cwd": "/work", "pid": 0, "seen": 1}
        self.held("m9", agent_id="a1")  # for that agent in particular
        self.assertEqual(d.rename_self(new["id"], "ada")[0], 200)
        self.assertEqual([m["id"] for m in d.inboxes[new["id"]]], ["m7"])
        self.assertEqual([m["id"] for m in d.inboxes["agent:ada"]], ["m8", "m9"])


# Only the cases above: HerdrSyncTest's own run in its module.
for _name in [n for n in dir(HerdrSyncTest) if n.startswith("test_") and n not in HerdrTakeover.__dict__]:
    setattr(HerdrTakeover, _name, None)
del HerdrSyncTest

if __name__ == "__main__":
    unittest.main()
