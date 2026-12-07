"""Named agents: who an agent is comes from the file it says it is (PEERLINK_AGENT), never from its folder."""
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends; no real claude starts)
import agentfiles  # noqa: E402
from rig import Agent, Rig  # noqa: E402


class FileTest(unittest.TestCase):
    def test_names_cant_leave_the_folder_or_take_a_reserved_word(self):
        for bad in ("", "..", "../x", "a/b", "A", "user", "replies", "lead", "discord", "x" * 41, "a.b", None):
            self.assertFalse(agentfiles.valid(bad), bad)
        self.assertTrue(agentfiles.valid("web-2"))

    def test_a_file_is_read_again_when_it_changes_and_never_overwritten(self):
        with tempfile.TemporaryDirectory() as home:
            self.assertTrue(agentfiles.write(home, "web", {"cwd": "~/x", "space": "acme"}, "Owns the site."))
            self.assertFalse(agentfiles.write(home, "web", {}))
            a = agentfiles.read(home, "web")
            self.assertEqual((a["cwd"], a["space"], a["role"]), (os.path.normpath(os.path.expanduser("~/x")), "acme", "Owns the site."))
            with open(agentfiles.path(home, "web"), "a") as f:
                f.write("And the docs.\n")
            self.assertIn("docs", agentfiles.read(home, "web")["role"])
            self.assertEqual(agentfiles.names(home), ["web"])
            os.unlink(agentfiles.path(home, "web"))
            self.assertIsNone(agentfiles.read(home, "web"))


class NamedTest(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(env={"PEERLINK_TEST": "1"}).__enter__()
        self.addCleanup(self.rig.__exit__, None, None, None)

    def reg(self, sid, cwd="/tmp", pid=None, agent=None, **more):
        code, out = self.rig.call("POST", "/api/sessions", {"id": sid, "name": "tmp", "cwd": cwd, "plugin": "rig", "pid": pid, "agent": agent, **more})
        self.assertEqual(code, 200, out)
        return out

    def test_it_is_itself_in_any_folder_and_a_plain_session_in_its_folder_is_a_guest(self):
        web = self.rig.agent("web", "acme", named=True)
        first = web.sid
        record = next(p for p in self.rig.call("GET", "/api/peers?local=1")[1]["peers"] if p["id"] == first)["agent"]
        web.quit()
        plain = Agent(self.rig, "web", web.cwd)
        plain.register()
        self.assertEqual(plain.name, "web-2")
        web.cwd = self.rig.folder("elsewhere")
        web.restart()
        seen = {p["name"]: p for p in self.rig.call("GET", "/api/peers?local=1")[1]["peers"]}
        self.assertEqual((seen["web"]["agent"], seen["web"]["space"], seen["web"]["declared"]), (record, "acme", "web"))
        self.assertNotEqual(seen["web-2"]["agent"], record)

    def test_one_session_runs_as_it_and_what_it_starts_stays_a_guest(self):
        self.rig.agent("web", named=True).quit()
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(lambda: (other.kill(), other.wait()))
        first = self.reg("s-1", pid=other.pid, agent="web", secret="")
        self.assertEqual(first["name"], "web")
        child = self.reg("s-2", pid=os.getpid(), agent="web")
        self.assertIn("already running", child["guest"])
        self.assertNotEqual(child["name"], "web")
        self.rig.call("DELETE", "/api/sessions/s-1", {"secret": first["secret"]})
        self.assertIn("stays a guest", self.reg("s-2", pid=os.getpid(), agent="web")["guest"])
        self.assertEqual(self.reg("s-3", pid=other.pid, agent="web")["declared"], "web")
        self.assertEqual(self.reg("s-4", pid=other.pid, agent="web", succeeds="s-3")["declared"], "web")  # a /clear

    def test_a_killed_one_is_taken_over_at_once(self):
        self.rig.agent("web", named=True).quit()
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        self.reg("s-1", pid=gone.pid, agent="web")
        self.assertEqual(self.reg("s-2", pid=os.getpid(), agent="web")["declared"], "web")
        self.assertEqual(self.reg("s-1", agent="nobody")["declared"], "")

    def peers(self):
        return {p["name"]: p for p in self.rig.call("GET", "/api/peers?local=1")[1]["peers"]}

    def claim(self, a, space):
        """What any agent holding the key can do: write `leads:` into a named agent's file."""
        with open(agentfiles.path(self.rig.home, a.declares), "w") as f:
            f.write(f"---\ncwd: {a.cwd}\nspace: acme\nleads: {space}\n---\n")

    def test_its_file_neither_makes_it_a_lead_nor_unleads_the_one_you_set(self):
        boss, web = self.rig.agent("boss", "acme", named=True), self.rig.agent("web", "acme", named=True)
        self.claim(web, "acme")
        self.assertEqual(self.peers()["web"]["leads"], "")
        self.rig.user("POST", "/api/spaces/acme/lead", {"cwd": boss.cwd, "id": boss.sid})
        self.claim(boss, "acme")
        seen = self.peers()
        self.assertEqual((seen["boss"]["leads"], seen["web"]["leads"]), ("set", ""))  # two claims don't un-lead it
        self.claim(self.rig.agent("ops", "acme", named=True), "acme")
        self.assertEqual(self.peers()["boss"]["leads"], "set")

    def test_the_space_you_set_beats_the_one_its_file_names(self):
        web = self.rig.agent("web", "acme", named=True)
        self.rig.user("POST", "/api/folders/space", {"cwd": web.cwd, "id": web.sid, "space": "infra"})
        self.assertEqual(self.peers()["web"]["space"], "infra")

    def test_mail_waits_for_it_across_a_daemon_restart(self):
        web, lead = self.rig.agent("web", "acme", named=True), self.rig.agent("boss", "acme", named=True)
        web.quit()
        out = lead.send(to="web", text="Ship it")
        self.assertIn("until it starts", out["note"])
        self.rig.restart()
        guest = Agent(self.rig, "web", web.cwd)
        guest.register()
        self.assertNotIn("Ship it", guest.texts())
        web.restart()
        web.expect("Ship it")

    def test_mail_to_one_in_a_space_out_of_reach_is_refused(self):
        self.rig.agent("web", "secret", named=True).quit()
        lead = self.rig.agent("boss", "acme", named=True)
        self.assertEqual(lead.send(ok=False, to="web", text="hi")[0], 409)

    def test_it_keeps_its_name_and_no_other_takes_it(self):
        web, other = self.rig.agent("web", named=True), self.rig.agent("other")
        self.assertEqual(web.call("POST", f"/api/sessions/{web.sid}/rename", {"name": "x"})[0], 409)
        web.quit()
        self.assertEqual(other.call("POST", f"/api/sessions/{other.sid}/rename", {"name": "web"})[0], 409)
        self.assertEqual(self.rig.call("POST", f"/api/sessions/{other.sid}/config", {"nickname": "web"}, user=True)[0], 409)


if __name__ == "__main__":
    unittest.main()
