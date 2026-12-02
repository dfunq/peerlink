"""An agent runs in one session. A second live session in another terminal (a resumed conversation, an old
pane left running) is another agent, said once, and the two never take turns as one."""
import os
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["PEERLINK_HOME"] = tempfile.mkdtemp(prefix="peerlink-one-session-test-")

import peerlinkd as d  # noqa: E402


class OneSessionPerAgent(unittest.TestCase):
    def setUp(self):
        d.load_config()
        for value in ("agents", "spawns", "agent_of", "sessions"):
            p = unittest.mock.patch.object(d, value, {})
            p.start()
            self.addCleanup(p.stop)
        for name, value in (("agent_seq", [0]), ("save_config", lambda: None), ("split_warned", set()),
                            ("record", self.recorded), ("inboxes", {}), ("discord", {"routes": []}), ("pid_alive", lambda pid: True),
                            ("lead_rec", lambda space: None)):
            p = unittest.mock.patch.object(d, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.said, self.sent = [], []  # what you're told, and what is queued for agents
        self.folder = os.path.join(tempfile.mkdtemp(prefix="one-"), "shopfront")
        os.makedirs(self.folder)

    def recorded(self, m):
        (self.said if m["to"] == "user" else self.sent).append(m)

    def session(self, sid, terminal, agent=None, pid=100):
        rec = {"id": sid, "name": "shopfront", "cwd": self.folder, "last_seen": time.time(), "terminal": terminal, "pid": pid}
        if agent:
            rec["agent"] = d.agent_of[sid] = agent
            d.agents.setdefault(agent, {"id": agent, "name": "shopfront", "reg": "shopfront", "cwd": self.folder, "sid": sid,
                                        "seen": time.time(), "terminal": terminal})
        d.sessions[sid] = rec
        return rec

    def test_a_session_continuing_one_still_running_elsewhere_is_another_agent(self):
        self.session("old", "tmux:%0@1", agent="a4", pid=11)
        rec = self.session("new", "hc:t7@2", pid=22)
        agent, _ = d.agent_for(rec, "old")
        self.assertNotEqual(agent["id"], "a4")
        self.assertEqual(d.sessions["old"]["agent"], "a4")
        self.assertEqual(d.agents["a4"]["sid"], "old")
        self.assertEqual(len(self.said), 1)
        self.assertIn("tmux:%0@1", self.said[0]["text"])
        self.assertIn("hc:t7@2", self.said[0]["text"])
        self.assertEqual(self.said[0]["to"], "user")

    def test_registering_again_never_takes_turns_and_warns_once(self):
        self.session("old", "tmux:%0@1", agent="a4", pid=11)
        rec = self.session("new", "hc:t7@2", agent="a4", pid=22)  # bound before this fix: both on a4
        first, _ = d.agent_for(rec)
        self.assertNotEqual(first["id"], "a4")
        for _ in range(3):
            self.assertEqual(d.agent_for(d.sessions["old"])[0]["id"], "a4")
            self.assertEqual(d.agent_for(rec)[0]["id"], first["id"])
        self.assertEqual(len(self.said), 1)
        self.assertEqual([m["to"] for m in self.sent], ["new"])

    def test_a_restart_in_the_same_pane_is_the_same_agent(self):
        self.session("old", "hc:t7@2", agent="a4", pid=11)
        rec = self.session("new", "hc:t7@2", pid=22)
        with unittest.mock.patch.object(d, "pid_alive", lambda pid: int(pid) != 11):
            self.assertEqual(d.agent_for(rec, "old")[0]["id"], "a4")
        self.assertEqual(self.said, [])

    def test_a_clear_in_the_same_process_is_the_same_agent(self):
        self.session("old", "hc:t7@2", agent="a4", pid=11)
        rec = self.session("new", "hc:t7@2", pid=11)
        self.assertEqual(d.agent_for(rec, "old")[0]["id"], "a4")
        self.assertEqual(self.said, [])

    def test_a_dead_session_elsewhere_hands_over(self):
        self.session("old", "tmux:%0@1", agent="a4", pid=11)
        rec = self.session("new", "hc:t7@2", pid=22)
        with unittest.mock.patch.object(d, "pid_alive", lambda pid: int(pid) != 11):
            self.assertEqual(d.agent_for(rec, "old")[0]["id"], "a4")

    def test_running_elsewhere_without_terminals_goes_by_process(self):
        a = {"id": "a", "last_seen": time.time(), "pid": 1}
        self.assertTrue(d.running_elsewhere(a, {"id": "b", "pid": 2}))
        self.assertFalse(d.running_elsewhere(a, {"id": "b", "pid": 1}))
        self.assertFalse(d.running_elsewhere(a, {"id": "b"}))

    def test_the_lead_is_told_too(self):
        told = []
        self.session("old", "tmux:%0@1", agent="a4", pid=11)
        lead = {"id": "L", "cwd": "/lead"}
        rec = self.session("new", "hc:t7@2", pid=22)
        with unittest.mock.patch.object(d, "lead_rec", lambda space: lead), \
             unittest.mock.patch.object(d, "task_message", lambda t, cwd, text, prefer=None: told.append((cwd, text))):
            d.agent_for(rec, "old")
        self.assertEqual(len(told), 1)
        self.assertEqual(told[0][0], "/lead")

    def chat(self, post, ready=lambda channel="": True):
        """A chat channel the folder is mapped to, posting through `post`."""
        routes = {"routes": [{"channel_id": "42", "agents": [{"cwd": self.folder, "name": "", "receives": True, "sends": True}]}]}
        for name, value in (("discord", routes), ("entry_is", lambda a, cwd, name="": a["cwd"] == cwd), ("chat_token", lambda platform: "t"),
                            ("chat_ready", ready), ("chat_post", post), ("discord_channel_label", lambda c: "#shop")):
            p = unittest.mock.patch.object(d, name, value)
            p.start()
            self.addCleanup(p.stop)

    def split(self):
        """Two sessions come up as one agent, as at registration, with the lock held."""
        self.session("old", "tmux:%0@1", agent="a4", pid=11)
        rec = self.session("new", "hc:t7@2", pid=22)
        with d.lock:
            d.agent_for(rec, "old")
        self.wait()
        return rec

    def wait(self):
        for t in threading.enumerate():
            if t.name == "split-warning":
                t.join(10)
                self.assertFalse(t.is_alive())

    def posts(self):
        out = []
        def post(channel, text, *more):
            # An RLock, so only another thread can tell whether this one is holding it.
            got = []
            def take():
                got.append(d.lock.acquire(timeout=2))
                if got[0]:
                    d.lock.release()
            t = threading.Thread(target=take)
            t.start()
            t.join()
            out.append((channel, text, got[0]))
        return out, post

    def test_with_no_lead_the_warning_is_posted_to_your_chat_once_off_the_lock(self):
        out, post = self.posts()
        self.chat(post)
        rec = self.split()
        with d.lock:
            d.split_warning("a4", d.sessions["old"], rec)
        self.wait()
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0][0], "42")
        self.assertIn("Two Claude sessions", out[0][1])
        self.assertTrue(out[0][2], "posted with the lock held")
        self.assertEqual((len(self.said), self.sent), (1, []))

    def test_it_is_posted_when_the_lead_is_one_of_the_two(self):
        for which in ("old", "new"):
            with self.subTest(lead=which), unittest.mock.patch.object(d, "lead_rec", lambda space: d.sessions[which]), \
                 unittest.mock.patch.object(d, "split_warned", set()):
                d.sessions.clear()
                d.agent_of.clear()
                d.agents.clear()
                out, post = self.posts()
                self.chat(post)
                self.split()
                self.assertEqual((len(out), self.sent), (1, []))

    def test_posted_and_the_lead_told_without_being_asked_to_pass_it_on(self):
        out, post = self.posts()
        self.chat(post)
        lead = {"id": "L", "name": "lead", "cwd": "/lead"}
        with unittest.mock.patch.object(d, "lead_rec", lambda space: lead):
            self.split()
        self.assertEqual((len(out), [m["to"] for m in self.sent]), (1, ["L"]))
        self.assertNotIn("tell them", self.sent[0]["text"])

    def test_with_no_channel_and_no_lead_the_session_that_came_up_tells_you(self):
        self.split()
        self.assertEqual([m["to"] for m in self.sent], ["new"])
        self.assertIn("tell them in your reply here", self.sent[0]["text"])

    def test_with_no_channel_a_lead_that_is_one_of_the_two_doesnt_silence_it(self):
        with unittest.mock.patch.object(d, "lead_rec", lambda space: d.sessions["old"]):
            self.split()
        self.assertEqual([m["to"] for m in self.sent], ["new"])

    def test_with_no_channel_the_lead_tells_you(self):
        with unittest.mock.patch.object(d, "lead_rec", lambda space: {"id": "L", "name": "lead", "cwd": "/lead"}):
            self.split()
        self.assertEqual([m["to"] for m in self.sent], ["L"])
        self.assertIn("tell them in your reply here", self.sent[0]["text"])

    def test_a_post_the_chat_refuses_falls_back_to_the_terminal(self):
        def post(*a):
            raise d.ChatError("no")
        self.chat(post)
        self.split()
        self.assertEqual([m["to"] for m in self.sent], ["new"])

    def test_a_chat_that_never_connects_falls_back_to_the_terminal(self):
        out, post = self.posts()
        self.chat(post, ready=lambda channel="": False)
        with unittest.mock.patch.object(d.time, "sleep", lambda s: None):
            self.split()
        self.assertEqual((out, [m["to"] for m in self.sent]), ([], ["new"]))

    def test_the_space_leads_channel_is_used_when_the_agent_has_none(self):
        out, post = self.posts()
        self.chat(post)
        d.discord["routes"][0]["agents"][0]["cwd"] = "/lead"
        with unittest.mock.patch.object(d, "space_lead", lambda space: ("/lead", "set")):
            self.split()
        self.assertEqual([o[0] for o in out], ["42"])


if __name__ == "__main__":
    unittest.main()
