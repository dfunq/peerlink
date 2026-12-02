"""A session's id and pid are known to every key holder: only the secret the daemon gave it lets a caller register as
it, continue it (a /clear), take its agent or end it. A session on an older plugin has none and works as before."""
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from rig import Rig  # noqa: E402


class SessionSecret(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(env={"PEERLINK_TEST": "1"}).__enter__()
        self.addCleanup(self.rig.__exit__, None, None, None)
        self.folder = self.rig.folder("shop")
        self.proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        self.addCleanup(lambda: (self.proc.kill(), self.proc.wait()))

    def reg(self, sid, code=200, **b):
        got, out = self.rig.call("POST", "/api/sessions", {"id": sid, "name": "shop", "cwd": self.folder, "plugin": "rig",
                                                           "pid": self.proc.pid, **b})
        self.assertEqual(got, code, out)
        return out

    def beat(self, sid, **b):
        return self.rig.call("POST", f"/api/sessions/{sid}/heartbeat", {"busy": False, "ack": [], **b})

    def start(self, sid, **b):
        secret = self.reg(sid, secret="", **b)["secret"]
        self.assertEqual(self.beat(sid, secret=secret)[0], 200)
        return secret

    def agent_of(self, sid):
        peers = self.rig.call("GET", "/api/peers?local=1")[1]["peers"]
        return next((p["agent"] for p in peers if p["id"] == sid), None)

    def test_a_clear_needs_the_secret(self):
        secret = self.start("s-1")
        mine = self.agent_of("s-1")
        for i, forged in enumerate(({}, {"secret": ""}, {"secret": "guess"}, {"secret": 7})):
            self.reg(f"x-{i}", succeeds="s-1", **forged)
            self.assertNotEqual(self.agent_of(f"x-{i}"), mine)
        self.assertEqual(self.agent_of("s-1"), mine)
        self.assertEqual(self.reg("s-2", succeeds="s-1", secret=secret)["secret"], secret)
        self.assertEqual(self.agent_of("s-2"), mine)
        self.assertIsNone(self.agent_of("s-1"))
        # The id it had before the /clear opens nothing either.
        self.reg("x-9", succeeds="s-1", secret="")
        self.assertNotEqual(self.agent_of("x-9"), mine)
        self.reg("s-1", code=403, secret="")

    def test_registering_as_it_or_ending_it_needs_the_secret(self):
        secret = self.start("s-1")
        for forged in ({}, {"secret": ""}, {"secret": "guess"}):
            self.assertNotIn("secret", self.reg("s-1", code=403, **forged))
            self.assertEqual(self.rig.call("DELETE", "/api/sessions/s-1", forged)[0], 403)
        self.assertEqual(self.reg("s-1", secret=secret)["secret"], secret)
        self.assertEqual(self.rig.call("DELETE", "/api/sessions/s-1", {"secret": secret})[0], 200)
        self.reg("s-1")

    def test_a_named_agent_isnt_taken_even_before_it_is_back_from_a_daemon_restart(self):
        self.rig.agent("web", named=True).quit()
        secret = self.start("s-1", agent="web")
        self.assertIn("already running", self.reg("x-1", agent="web", succeeds="s-1", secret="")["guest"])
        self.rig.crash()
        self.assertIn("already running", self.reg("x-2", agent="web", succeeds="s-1", secret="")["guest"])
        self.assertIn("already running", self.reg("x-3", agent="web")["guest"])
        self.reg("s-1", code=403, agent="web")
        self.assertEqual(self.reg("s-1", agent="web", secret=secret)["declared"], "web")
        self.assertEqual(self.reg("s-2", agent="web", succeeds="s-1", secret=secret)["declared"], "web")

    def test_an_earlier_process_of_the_agent_is_no_way_in(self):
        self.reg("s-0", pid=None)  # an older plugin's session of the same agent
        mine = self.agent_of("s-0")
        self.reg("s-1", succeeds="s-0", secret="", pid=None)
        secret = self.reg("s-1", secret="")["secret"]
        self.beat("s-1", secret=secret)
        self.assertEqual(self.agent_of("s-1"), mine)
        self.reg("x-1", succeeds="s-0", secret="")
        self.assertNotEqual(self.agent_of("x-1"), mine)
        self.reg("s-0", secret="")
        self.assertNotEqual(self.agent_of("s-0"), mine)

    def test_an_older_plugins_session_works_as_before_and_gets_one_when_it_reloads(self):
        self.assertNotIn("secret", self.reg("s-1"))
        self.beat("s-1")
        mine = self.agent_of("s-1")
        self.assertNotIn("secret", self.reg("s-1"))
        self.reg("s-2", succeeds="s-1")
        self.assertEqual(self.agent_of("s-2"), mine)
        secret = self.start("s-2")  # /reload-plugins
        self.reg("s-2", code=403)
        self.reg("s-3", succeeds="s-2", secret=secret)
        self.assertEqual(self.agent_of("s-3"), mine)

    def test_a_lost_reply_locks_nobody_out(self):
        first = self.reg("s-1", secret="")["secret"]
        self.assertEqual(self.reg("s-1", secret="")["secret"], first)  # asked again: it never saw the first reply
        self.beat("s-1", secret="guess")
        self.assertEqual(self.reg("s-1", secret="")["secret"], first)
        self.beat("s-1", secret=first)
        self.reg("s-1", code=403, secret="")

    def test_a_process_that_ended_lets_go(self):
        self.start("s-1")
        mine = self.agent_of("s-1")
        self.proc.kill()
        self.proc.wait()
        self.reg("s-1", secret="", pid=os.getpid())
        self.assertEqual(self.agent_of("s-1"), mine)

    def test_with_no_pid_it_counts_while_the_session_is_registered(self):
        secret = self.start("s-1", pid=None)
        mine = self.agent_of("s-1")
        self.reg("s-1", code=403, pid=None)
        self.reg("s-2", pid=None, succeeds="s-1", secret=secret)
        self.reg("x-1", pid=None, succeeds="s-1", secret="")
        self.assertEqual(self.agent_of("s-2"), mine)
        self.assertNotEqual(self.agent_of("x-1"), mine)

    def test_it_is_nowhere_to_be_read(self):
        secret = self.start("s-1")
        self.reg("s-2", succeeds="s-1", secret=secret)
        self.assertNotIn(secret, self.rig.output())
        self.assertNotIn(secret, str(self.rig.call("GET", "/api/peers?local=1")[1]))
        for name in os.listdir(self.rig.home):
            path = os.path.join(self.rig.home, name)
            if os.path.isfile(path):
                with open(path, encoding="utf-8", errors="replace") as f:
                    self.assertNotIn(secret, f.read(), name)


if __name__ == "__main__":
    unittest.main()
