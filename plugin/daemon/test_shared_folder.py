"""A folder, a terminal and a name make nobody an agent: a new process is a new guest, whatever ran there before."""
import os
import sys
import tempfile
import unittest
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
from rig import Rig  # noqa: E402


class SharedFolder(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(env={"PEERLINK_TEST": "1"}).__enter__()
        self.addCleanup(self.rig.__exit__, None, None, None)
        self.folder = tempfile.mkdtemp(prefix="shared-folder-")
        self.secrets = {}

    def start(self, terminal=None, folder=None, pid=None):
        """A new Claude Code process in the folder: a fresh session id, no /clear behind it."""
        sid = str(uuid.uuid4())
        body = {"id": sid, "name": os.path.basename(folder or self.folder), "cwd": folder or self.folder, "plugin": "rig",
                "secret": ""}
        if terminal:
            body["terminal"] = terminal
        if pid:
            body["pid"] = pid
        code, out = self.rig.call("POST", "/api/sessions", body)
        self.assertEqual(code, 200, out)
        self.secrets[sid] = out.get("secret", "")
        return sid

    def stop(self, sid):
        self.rig.call("DELETE", f"/api/sessions/{sid}", {"secret": self.secrets.get(sid, "")})

    def name(self, sid):
        self.rig.call("POST", f"/api/sessions/{sid}/heartbeat", {"busy": False, "ack": [], "holding": [], "secret": self.secrets.get(sid, "")})
        peers = self.rig.call("GET", "/api/peers?local=1")[1]["peers"]
        return next(p for p in peers if p["id"] == sid)

    def rename(self, sid, nick):
        code, out = self.rig.call("POST", f"/api/sessions/{sid}/rename", {"name": nick, "secret": self.secrets.get(sid, "")})
        self.assertEqual(code, 200, out)

    def test_without_a_terminal_a_new_process_beside_a_running_agent_is_a_new_agent(self):
        a, b = self.start(), self.start()
        self.rename(b, "helper")
        agent_b = self.name(b)["agent"]
        self.stop(b)
        # The helper's agent is free, but a fresh session beside the running one can't tell it's the helper.
        c = self.start()
        self.assertNotEqual(self.name(c)["agent"], agent_b)
        self.assertNotEqual(self.name(c)["agent"], self.name(a)["agent"])

    def test_a_numbered_stand_in_name_claims_nothing(self):
        a = self.start()
        b = self.start()  # takes "<folder>-2"
        agent_b = self.name(b)["agent"]
        self.stop(a)
        self.stop(b)
        c = self.start()  # alone now, and named "<folder>": the folder's first agent, not the -2 one
        self.assertNotEqual(self.name(c)["agent"], agent_b)

    def test_a_default_lead_is_pinned_to_its_agent(self):
        with open(os.path.join(self.folder, ".peerlink"), "w") as f:
            f.write("space: crew\n")
        a = self.start("hc:t1")
        self.name(a)  # a heartbeat, after which the lead knows its agent
        lead = self.rig.user("GET", "/api/config")["space_leads"]["crew"]
        self.assertEqual((lead["how"], lead.get("agent")), ("only", self.name(a)["agent"]))

    def test_a_new_tab_reusing_a_closed_tabs_tty_is_not_the_agent_that_ran_there(self):
        a, b = self.start("tty:ttys003@100"), self.start("tty:ttys004@200")
        self.rename(b, "helper")
        agent_b = self.name(b)["agent"]
        self.stop(b)
        # The tab closed, and a new one got its tty: the shell under it is another.
        c = self.start("tty:ttys004@300")
        self.assertNotEqual(self.name(c)["agent"], agent_b)
        self.assertNotEqual(self.name(c)["agent"], self.name(a)["agent"])

    def test_a_process_still_running_in_the_same_pane_keeps_its_agent(self):
        # A claude -p inside a running session's pane shares its terminal key: the running one keeps its agent.
        a = self.start("hc:t1@100", pid=os.getpid())
        agent_a = self.name(a)["agent"]
        nested = self.start("hc:t1@100", pid=os.getpid())
        self.assertNotEqual(self.name(nested)["agent"], agent_a)
        self.assertEqual(self.name(a)["agent"], agent_a)


if __name__ == "__main__":
    unittest.main()
