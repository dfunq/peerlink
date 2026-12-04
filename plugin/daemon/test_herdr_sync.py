"""herdr_first: a herdr space becomes a peerlink space, a Claude in a herdr tab joins it, and the tab names it. No live
herdr: the herdr-app document is built here and hc is patched.
Run: python3 -m unittest discover -s plugin/daemon -k herdr_sync"""
import copy
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
if "peerlinkd" not in sys.modules:
    os.environ["PEERLINK_HOME"] = tempfile.mkdtemp(prefix="peerlink-herdr-sync-test-")

import peerlinkd as d  # noqa: E402
import herdr_wiring  # noqa: E402
from daemon_patch import patched  # noqa: E402


def scratch_home():
    tmp = os.path.realpath(tempfile.gettempdir())
    home = os.path.realpath(d.HOME)
    if home == os.path.realpath(os.path.expanduser("~/.peerlink")) or not home.startswith(tmp + os.sep):
        raise RuntimeError(f"refusing to run state tests against {home}: not a scratch home")


def pane(term, name=""):
    return {"type": "block", "id": "p" + term, **({"name": name} if name else {}), "content": {"terminal": term}}


def tab(tid, name, *panes):
    return {"id": tid, "name": name, "root": {"id": tid, "type": "row", "children": list(panes)}}


def hspace(sid, name, *tabs, folder="/work"):
    return {"id": sid, "name": name, "folder": folder, "tabs": list(tabs)}


def doc(*spaces):
    return {"spaces": list(spaces)}


def setUpModule():
    scratch_home()
    if "peer_ttl_s" not in d.config:
        d.load_config(save=False)


class HerdrSyncTest(unittest.TestCase):
    def setUp(self):
        scratch_home()
        kept = (copy.deepcopy(d.config), dict(d.sessions), copy.deepcopy(d.rules), copy.deepcopy(d.spawns), d.herdr_doc[0])

        def restore():
            d.config.clear()
            d.config.update(kept[0])
            d.sessions.clear()
            d.sessions.update(kept[1])
            d.rules.clear()
            d.rules.update(kept[2])
            d.spawns.clear()
            d.spawns.update(kept[3])
            d.herdr_doc[0] = kept[4]
            herdr_wiring._terms.clear()
            herdr_wiring._told.clear()

        self.addCleanup(restore)
        d.sessions.clear()
        for k in ("space_refs", "herdr_made", "archived_spaces", "herdr_slots", "agent_spaces", "folder_spaces",
                  "space_leads", "space_parents"):
            d.config[k] = {}
        d.config["herdr_first"] = True
        self.terms = {}  # address -> what hc get says
        for p in (patched("hc_terminal", side_effect=lambda a: self.terms.get(a, {})), patched("save_agents"),
                  patched("save_config"), patched("save_rules"), patched("save_spawns")):
            p.start()
            self.addCleanup(p.stop)
        notice = os.path.join(d.HOME, "herdr-notice.json")
        if os.path.exists(notice):
            os.remove(notice)

    def session(self, sid, term="", pid=0, name="guest", **more):
        rec = {"id": sid, "name": name, "cwd": "/work", "pid": pid, "terminal": f"hc:{term}@1" if term else "",
               "last_seen": time.time(), "started": time.time(), **more}
        d.sessions[sid] = rec
        return rec

    def sync(self, document):
        herdr_wiring.sync_doc(document)

    def ref(self, sid):
        return {"source": "herdr", "machine": d.HOSTNAME, "id": sid}

    # -- spaces --

    def test_space_made_linked_and_without_lead(self):
        self.session("a", "t1")
        self.sync(doc(hspace("sp1", "Alpha", tab("tb1", "ada", pane("t1")))))
        self.assertEqual(d.config["space_refs"]["alpha"], [self.ref("sp1")])
        self.assertIn("alpha", d.config["herdr_made"])
        self.assertEqual(d.space_of(d.sessions["a"])[0], "alpha")
        self.assertNotIn("alpha", d.config.get("space_leads") or {})  # alone in it, and still no lead

    def test_unlinked_space_of_that_name_is_taken_over(self):
        d.config["space_leads"]["tools"] = {"cwd": "/work", "how": "set", "ts": 1}
        self.sync(doc(hspace("sp1", "tools")))
        self.assertEqual(d.config["space_refs"]["tools"], [self.ref("sp1")])
        self.assertNotIn("tools", d.config["herdr_made"])

    def test_two_herdr_spaces_one_name(self):
        self.sync(doc(hspace("sp1", "web"), hspace("sp2", "web")))
        self.assertEqual(d.config["space_refs"]["web"], [self.ref("sp1")])
        self.assertEqual(d.config["space_refs"]["web-2"], [self.ref("sp2")])

    def test_unnamed_space_goes_by_its_folder(self):
        self.sync(doc(hspace("sp1", "", folder="/Users/x/Repos/shop/")))
        self.assertIn("shop", d.config["space_refs"])

    def test_rename_follows(self):
        self.sync(doc(hspace("sp1", "alpha")))
        d.rules["r1"] = {"id": "r1", "text": "be brief", "space": "alpha", "status": "active", "created": 1}
        d.config["agent_spaces"]["ag1"] = "alpha"
        self.sync(doc(hspace("sp1", "beta")))
        self.assertNotIn("alpha", d.config["space_refs"])
        self.assertEqual(d.config["space_refs"]["beta"], [self.ref("sp1")])
        self.assertEqual(d.config["agent_spaces"]["ag1"], "beta")
        self.assertEqual(d.rules["r1"]["space"], "beta")
        self.assertIn("beta", d.config["herdr_made"])

    def test_closed_space_is_archived(self):
        d.rules["r1"] = {"id": "r1", "text": "be brief", "space": "alpha", "status": "active", "created": 1}
        self.sync(doc(hspace("sp1", "alpha"), hspace("sp2", "beta")))
        self.sync(doc(hspace("sp2", "beta")))
        self.assertNotIn("alpha", d.config["space_refs"])
        self.assertIn("alpha", d.config["archived_spaces"])
        self.assertEqual(d.rules["r1"]["space"], "alpha")  # kept

    def test_off_changes_nothing(self):
        d.config["herdr_first"] = False
        self.session("a", "t1")
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "ada", pane("t1")))))
        self.assertEqual(d.config["space_refs"], {})
        self.assertEqual(d.display_name(d.sessions["a"]), "guest")

    # -- agents and names --

    def test_tab_names_the_agent_and_rename_follows(self):
        self.session("a", "t1")
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "ada", pane("t1")))))
        self.assertEqual(d.display_name(d.sessions["a"]), "ada")
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "grace", pane("t1")))))
        self.assertEqual(d.display_name(d.sessions["a"]), "grace")

    def test_found_by_process_without_a_terminal_key(self):
        self.session("a", pid=500)
        self.terms["t1"] = {"pid": 400, "state": "live"}
        with patched("descends_from", side_effect=lambda pid, top: (pid, top) == (500, 400)):
            self.sync(doc(hspace("sp1", "alpha", tab("tb1", "ada", pane("t9"), pane("t1")))))
        self.assertEqual(d.sessions["a"]["herdr"]["terminal"], "t1")
        self.assertEqual(d.display_name(d.sessions["a"]), "ada")

    def test_never_by_folder(self):
        self.session("a", pid=500)  # same folder as the terminal, but not under it
        self.terms["t1"] = {"pid": 400, "state": "live", "cwd": "/work"}
        with patched("descends_from", return_value=False):
            self.sync(doc(hspace("sp1", "alpha", tab("tb1", "ada", pane("t1")))))
        self.assertNotIn("herdr", d.sessions["a"])
        self.assertEqual(d.display_name(d.sessions["a"]), "guest")

    def test_several_terminals_in_one_tab(self):
        self.session("a", "t1", name="g1")
        self.session("b", "t2", name="g2")
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "fix", pane("t1"), pane("t2")))))
        self.assertEqual([d.display_name(d.sessions[s]) for s in "ab"], ["fix", "fix-2"])
        # Closing the first renumbers nobody; the next new one takes the free first place.
        del d.sessions["a"]
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "fix", pane("t2")))))
        self.assertEqual(d.display_name(d.sessions["b"]), "fix-2")
        self.session("c", "t3", name="g3")
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "fix", pane("t2"), pane("t3")))))
        self.assertEqual(d.display_name(d.sessions["c"]), "fix")
        self.assertEqual(d.display_name(d.sessions["b"]), "fix-2")

    def test_own_names_come_first(self):
        self.session("a", "t1", name="g1")
        self.session("b", "t2", name="g2")
        self.session("c", "t3", name="g3")
        self.terms["t2"] = {"name": "reviewer", "labels": {}}
        self.terms["t3"] = {"name": "shop-s12", "labels": {"peerlink.spawn": "s12"}}  # peerlink's handle, not a name
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "fix", pane("t1", name="planner"), pane("t2"), pane("t3")))))
        self.assertEqual([d.display_name(d.sessions[s]) for s in "abc"], ["planner", "reviewer", "fix"])

    def test_unnamed_tab_leaves_the_name(self):
        self.session("a", "t1", name="shop")
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "", pane("t1")))))
        self.assertEqual(d.display_name(d.sessions["a"]), "shop")
        self.assertEqual(d.space_of(d.sessions["a"])[0], "alpha")

    def test_refused_name_keeps_the_old_one_and_tells_herdr(self):
        self.session("a", "t1", name="first")
        self.session("b", "t2", name="ada")  # a live agent outside herdr already goes by ada
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "peerlink", pane("t1")))))
        self.assertEqual(d.display_name(d.sessions["a"]), "first")
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "ada", pane("t1")))))
        self.assertEqual(d.display_name(d.sessions["a"]), "first")
        with open(os.path.join(d.HOME, "herdr-notice.json")) as f:
            note = json.load(f)
        self.assertEqual(note["seq"], 2)
        self.assertIn("ada", note["body"])

    def test_named_agent_keeps_its_name(self):
        self.session("a", "t1", name="boss", declared="boss")
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "ceo", pane("t1")))))
        self.assertEqual(d.display_name(d.sessions["a"]), "boss")
        self.assertEqual(d.space_of(d.sessions["a"])[0], "alpha")

    def test_left_the_tab(self):
        self.session("a", "t1", name="shop")
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "ada", pane("t1")))))
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "ada"))))
        self.assertNotIn("herdr", d.sessions["a"])
        self.assertEqual(d.display_name(d.sessions["a"]), "shop")

    def test_web_ui_move_still_wins(self):
        rec = self.session("a", "t1", agent="ag1")
        d.config["agent_spaces"]["ag1"] = "elsewhere"
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "ada", pane("t1")))))
        rec.pop("_space", None)
        self.assertEqual(d.space_of(rec)[0], "elsewhere")

    def test_no_tab_renames_with_herdr_first(self):
        with mock.patch("subprocess.run") as run, mock.patch("shutil.which", return_value="/bin/herdr-app"):
            herdr_wiring.name_herdr_tab("tb1", "ada")
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()


@unittest.skipIf(os.name == "nt", "the fake hc is a /bin/sh script on PATH; the unit tests above cover Windows")
class HerdrSyncRigTest(unittest.TestCase):
    """The real daemon with a fake hc (fake_hc.py): the herdr-app document is a file, and changing it is a doc event."""

    def test_spaces_tabs_and_names_follow_herdr(self):
        from rig import Rig
        bin_dir = tempfile.mkdtemp(prefix="peerlink-fake-hc-")
        doc_path = os.path.join(bin_dir, "herdr-app.json")
        hc = os.path.join(bin_dir, "hc")
        with open(hc, "w") as f:
            f.write(f'#!/bin/sh\nexec "{sys.executable}" "{os.path.join(HERE, "fake_hc.py")}" "$@"\n')
        os.chmod(hc, 0o755)

        def write(document):
            with open(doc_path + ".tmp", "w") as f:
                json.dump(document, f)
            os.replace(doc_path + ".tmp", doc_path)

        write(doc(hspace("sp1", "Alpha", tab("tb1", "ada", pane("t1"), pane("t2")))))
        env = {"PATH": bin_dir + os.pathsep + os.environ.get("PATH", ""), "FAKE_HC_DOC": doc_path}
        with Rig(config={"herdr_first": True}, env=env) as rig:
            one = rig.agent("one")
            one.register(terminal="hc:t1@1")
            two = rig.agent("two")
            two.register(terminal="hc:t2@1")
            rig.agent("loose")  # not in any herdr tab

            def seen():
                _, out = rig.call("GET", "/api/peers?local=1")
                return {(p["name"], p.get("space")) for p in out["peers"]}

            def placed(want):
                return want <= seen()

            rig.wait(lambda: placed({("ada", "alpha"), ("ada-2", "alpha")}), "the tab to name both agents in alpha")
            # Renaming the tab renames its agents; renaming the space renames the peerlink space.
            write(doc(hspace("sp1", "Beta", tab("tb1", "grace", pane("t1"), pane("t2")))))
            rig.wait(lambda: placed({("grace", "beta"), ("grace-2", "beta")}), "the renames to follow")
            # A name another live agent has is refused: the agent keeps its name and herdr is told.
            write(doc(hspace("sp1", "Beta", tab("tb1", "loose", pane("t1")), tab("tb2", "", pane("t2")))))
            rig.wait(lambda: os.path.exists(os.path.join(rig.home, "herdr-notice.json")), "a herdr notice")
            self.assertIn(("grace", "beta"), seen())
            # Closing the herdr space archives the peerlink space.
            write(doc())

            def archived():
                cfg = rig.user("GET", "/api/config")
                return "beta" in (cfg.get("archived_spaces") or {}) and "beta" not in (cfg.get("space_refs") or {})

            rig.wait(archived, "the space to be archived")
