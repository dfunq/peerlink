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
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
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
            herdr_wiring._nest_refused.clear()
            d.config.pop("name_holds", None)

        self.addCleanup(restore)
        d.sessions.clear()
        for k in ("space_refs", "herdr_made", "archived_spaces", "herdr_slots", "herdr_owners", "agent_spaces", "agent_space_by", "folder_spaces",
                  "space_leads", "space_parents", "name_holds"):
            d.config[k] = {}
        d.config["herdr_first"] = True
        self.terms = {}  # address -> what hc get says
        self.shells = {}  # a session's pid -> its terminal's shell pid (see session)
        for p in (patched("hc_terminal", side_effect=lambda a: self.terms.get(a, {})),
                  patched("descends_from", side_effect=lambda pid, top: pid == top or self.shells.get(pid) == top),
                  patched("save_agents"),
                  patched("save_config"), patched("save_rules"), patched("save_spawns")):
            p.start()
            self.addCleanup(p.stop)
        notice = os.path.join(d.HOME, "herdr-notice.json")
        if os.path.exists(notice):
            os.remove(notice)

    def session(self, sid, term="", pid=0, name="guest", **more):
        """A live session in hc terminal `term`: its process (a made-up pid when none is given) runs under the
        terminal's shell, as hc reports it unless the test says otherwise, so its terminal key is confirmed."""
        if term and not pid:
            pid = 90000 + len(self.shells)
        rec = {"id": sid, "name": name, "cwd": "/work", "pid": pid, "terminal": f"hc:{term}@1" if term else "",
               "last_seen": time.time(), "started": time.time(), **more}
        d.sessions[sid] = rec
        if term:
            shell = self.terms.setdefault(term, {"state": "live"}).setdefault("pid", 80000 + len(self.terms))
            self.shells[pid] = shell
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
        d.config["space_parents"]["web"] = "eng"  # a space peerlink knows, with no lead
        self.sync(doc(hspace("sp1", "web")))
        self.assertEqual(d.config["space_refs"]["web"], [self.ref("sp1")])
        self.assertNotIn("web", d.config["herdr_made"])
        self.sync(doc())  # closing it only unlinks a space herdr didn't make
        self.assertNotIn("web", d.config["archived_spaces"])
        self.assertNotIn("web", d.config.get("space_refs") or {})

    def test_a_space_with_a_lead_is_never_taken_over_or_archived_from_herdr(self):
        """Anyone can make and close herdr spaces: one named like a lead's space gets its own name, never the lead's."""
        d.config["space_leads"]["tools"] = {"cwd": "/work", "how": "set", "ts": 1}
        self.sync(doc(hspace("sp1", "tools")))
        self.assertNotIn("tools", d.config.get("space_refs") or {})
        self.assertEqual(d.config["space_refs"]["tools-2"], [self.ref("sp1")])
        self.sync(doc())  # closing it archives its own space, never the lead's
        self.assertNotIn("tools", d.config["archived_spaces"])
        # A lead's space that was linked before keeps going when its herdr space closes: only the link goes.
        self.sync(doc(hspace("sp2", "alpha")))
        d.config["space_leads"]["alpha"] = {"cwd": "/work", "how": "set", "ts": 1}
        self.sync(doc())
        self.assertNotIn("alpha", d.config["archived_spaces"])
        self.assertNotIn("alpha", d.config.get("space_refs") or {})

    @staticmethod
    def logged(log):
        return "\n".join(" ".join(map(str, c.args)) for c in log.call_args_list)

    def lead(self, space, sid, term, agent):
        """A live lead of `space`, set in the web UI, running in hc terminal `term`."""
        d.config["space_leads"][space] = {"cwd": "/work", "how": "set", "agent": agent, "ts": 1}
        d.config["agent_spaces"][agent] = space
        return self.session(sid, term, name=space, agent=agent)

    def test_a_herdr_space_holding_a_leads_terminal_follows_its_space(self):
        """The lead running there and the name (any case) together: the herdr space follows the lead's space, which
        keeps its peerlink name, and an agent opened beside the lead joins it."""
        self.lead("tools", "l", "t1", "agL")
        self.session("w", "t2")
        self.sync(doc(hspace("sp1", "Tools", tab("tb1", "boss", pane("t1")), tab("tb2", "work", pane("t2")))))
        self.assertEqual(d.config["space_refs"]["tools"], [self.ref("sp1")])
        self.assertNotIn("tools-2", d.config.get("space_refs") or {})
        self.assertNotIn("tools", d.config["herdr_made"])
        self.assertEqual(d.space_of(d.sessions["w"])[0], "tools")
        self.assertEqual(d.space_of(d.sessions["l"])[0], "tools")
        self.sync(doc(hspace("sp1", "renamed", tab("tb1", "boss", pane("t1")), tab("tb2", "work", pane("t2")))))
        self.assertEqual(d.config["space_refs"]["tools"], [self.ref("sp1")])  # no rename from herdr
        # A second herdr space the lead's tab is moved into adds no second link.
        self.sync(doc(hspace("sp1", "renamed", tab("tb2", "work", pane("t2"))), hspace("sp2", "tools", tab("tb1", "boss", pane("t1")))))
        self.assertEqual(d.config["space_refs"]["tools"], [self.ref("sp1")])
        self.assertEqual(d.config["space_refs"]["tools-2"], [self.ref("sp2")])

    def test_a_lead_alone_links_no_herdr_space_of_another_name(self):
        """The live layout: herdr apps holds the hq lead and herdr hq holds the lab lead. Neither follows the lead it
        holds: apps gets its own space, hq gets hq-2 (hq has a lead), and neither lead space is linked or renamed."""
        self.lead("hq", "l1", "t1", "agH")
        self.lead("lab", "l2", "t2", "agB")
        self.session("w", "t3")
        self.sync(doc(hspace("sp1", "apps", tab("tb1", "ceo", pane("t1"))),
                      hspace("sp2", "hq", tab("tb2", "q", pane("t2")), tab("tb3", "w", pane("t3")))))
        self.assertEqual(d.config["space_refs"]["apps"], [self.ref("sp1")])
        self.assertEqual(d.config["space_refs"]["hq-2"], [self.ref("sp2")])
        self.assertNotIn("hq", d.config["space_refs"])
        self.assertNotIn("lab", d.config["space_refs"])
        self.assertEqual(d.space_of(d.sessions["w"])[0], "hq-2")
        self.assertEqual(d.space_of(d.sessions["l1"])[0], "hq")
        self.assertNotIn("hq", d.config.get("herdr_lead_linked") or {})
        # A named herdr space renamed to the lead's name, with the lead still in it, follows it then.
        self.sync(doc(hspace("sp1", "HQ", tab("tb1", "ceo", pane("t1"))),
                      hspace("sp2", "hq", tab("tb2", "q", pane("t2")), tab("tb3", "w", pane("t3")))))
        self.assertEqual(d.config["space_refs"]["hq"], [self.ref("sp1")])
        self.assertNotIn("lab", d.config["space_refs"])

    def test_a_name_alone_still_gets_its_own_space(self):
        self.lead("tools", "l", "t1", "agL")
        self.sync(doc(hspace("sp1", "tools", tab("tb2", "work", pane("t2"))), hspace("sp9", "lead-here", tab("tb1", "x", pane("t1")))))
        self.assertEqual(d.config["space_refs"]["tools-2"], [self.ref("sp1")])
        self.assertEqual(d.config["space_refs"]["lead-here"], [self.ref("sp9")])  # the lead alone isn't enough either
        self.assertNotIn("tools", d.config["space_refs"])
        d.sessions.clear()  # a lead that isn't live proves nothing
        d.config["space_refs"], d.config["herdr_made"] = {}, {}
        self.sync(doc(hspace("sp1", "tools", tab("tb1", "x", pane("t1")))))
        self.assertEqual(d.config["space_refs"]["tools-2"], [self.ref("sp1")])

    def test_a_duplicate_made_before_moves_to_the_lead_space(self):
        """tools-2, herdr-made and leadless, made before the lead registered: once its herdr space holds the lead it
        gives the link to tools, is archived, and its agents go to tools."""
        d.config["space_leads"]["tools"] = {"cwd": "/work", "how": "set", "agent": "agL", "ts": 1}
        self.session("w", "t2")
        layout = doc(hspace("sp1", "tools", tab("tb1", "boss", pane("t1")), tab("tb2", "work", pane("t2"))))
        self.sync(layout)
        self.assertEqual(d.config["space_refs"]["tools-2"], [self.ref("sp1")])
        self.assertEqual(d.space_of(d.sessions["w"])[0], "tools-2")
        d.config["agent_spaces"]["agL"] = "tools"
        self.session("l", "t1", name="tools", agent="agL")  # the lead registers after the sync (sync_soon)
        with mock.patch.object(d, "log") as log:
            self.sync(layout)
        self.assertEqual(d.config["space_refs"]["tools"], [self.ref("sp1")])
        self.assertNotIn("tools-2", d.config.get("space_refs") or {})
        self.assertIn("tools-2", d.config["archived_spaces"])
        self.assertNotIn("tools", d.config["archived_spaces"])
        self.assertEqual(d.space_of(d.sessions["w"])[0], "tools")
        self.assertIn("tools-2 archived: its herdr space sp1 holds the lead of tools", self.logged(log))

    def test_a_forged_terminal_key_links_and_folds_nothing(self):
        """A lead's terminal key is its own say-so. A lead whose space has never linked sends the key of a terminal in
        a leadless herdr space of its name (tools-2, with two agents in it, so neither is its only lead): hc says that
        terminal runs another process, so the herdr space doesn't follow the lead's space, tools-2 isn't archived, and
        its agents stay."""
        d.config["space_leads"]["tools"] = {"cwd": "/work", "how": "set", "agent": "agL", "ts": 1}
        d.config["agent_spaces"]["agL"] = "tools"
        self.session("w", "t2")
        self.session("v", "t3")
        layout = doc(hspace("sp1", "tools", tab("tb2", "work", pane("t2")), tab("tb3", "more", pane("t3"))))
        self.sync(layout)
        self.assertEqual(d.config["space_refs"]["tools-2"], [self.ref("sp1")])
        self.assertFalse(herdr_wiring.guarded("tools-2"))
        lead = self.session("l", name="tools", agent="agL", pid=4)  # runs outside herdr
        lead["terminal"] = "hc:t2@1"  # ...and claims w's terminal
        with mock.patch.object(d, "log") as log:
            for _ in range(2):
                self.sync(layout)
        self.assertNotIn("tools", d.config.get("space_refs") or {})
        self.assertEqual(d.config["space_refs"]["tools-2"], [self.ref("sp1")])
        self.assertNotIn("tools-2", d.config["archived_spaces"])
        self.assertNotIn("tools", d.config.get("herdr_lead_linked") or {})
        self.assertNotIn("herdr", d.sessions["l"])
        self.assertEqual([d.space_of(d.sessions[s])[0] for s in "wv"], ["tools-2", "tools-2"])
        self.assertEqual(d.space_of(d.sessions["l"])[0], "tools")
        self.assertNotIn("holds the lead of", self.logged(log))

    def test_a_leads_confirmed_terminal_links_on_the_sync_that_finds_it(self):
        """The lead's terminal is confirmed by asking hc, outside the lock, after the spaces sync: the same sync links
        its herdr space and places the agents beside it, without waiting for the next herdr event."""
        self.lead("tools", "l", "t1", "agL")
        self.session("w", "t2")
        self.sync(doc(hspace("sp1", "tools", tab("tb1", "boss", pane("t1")), tab("tb2", "work", pane("t2")))))
        self.assertEqual(d.config["space_refs"]["tools"], [self.ref("sp1")])
        self.assertEqual(d.sessions["l"]["herdr"]["terminal"], "t1")
        self.assertEqual(d.space_of(d.sessions["w"])[0], "tools")
        self.assertNotIn("tools-2", d.config.get("space_refs") or {})

    def test_closing_the_lead_herdr_space_folds_no_other_space_into_it(self):
        """Quality's repro: the lead's tab moves into another herdr space, the first one is closed, and the next sync
        must not fold that space and its agent into the lead's space. A relink moves no agents."""
        self.lead("tools", "l", "t1", "agL")
        self.session("x", "t2")
        self.sync(doc(hspace("sp1", "tools", tab("tb1", "boss", pane("t1"))), hspace("sp2", "tools", tab("tb2", "x", pane("t2")))))
        self.assertEqual(d.config["space_refs"]["tools"], [self.ref("sp1")])
        self.assertEqual(d.space_of(d.sessions["x"])[0], "tools-2")
        self.sync(doc(hspace("sp1", "tools"), hspace("sp2", "tools", tab("tb1", "boss", pane("t1")), tab("tb2", "x", pane("t2")))))
        with mock.patch.object(d, "log") as log:
            self.sync(doc(hspace("sp2", "tools", tab("tb1", "boss", pane("t1")), tab("tb2", "x", pane("t2")))))
            self.sync(doc(hspace("sp2", "tools", tab("tb1", "boss", pane("t1")), tab("tb2", "x", pane("t2")))))
        self.assertNotIn("tools", d.config.get("space_refs") or {})
        self.assertEqual(d.config["space_refs"]["tools-2"], [self.ref("sp2")])
        self.assertNotIn("tools-2", d.config["archived_spaces"])
        self.assertEqual(d.space_of(d.sessions["x"])[0], "tools-2")
        self.assertIn("sp2 holds the lead of tools - not linked: a relink", self.logged(log))
        self.assertNotIn("agent x space tools", self.logged(log))
        self.assertIn("tools", d.config.get("herdr_lead_linked") or {})

    def test_a_relink_takes_only_a_herdr_space_holding_just_the_lead(self):
        """After its first herdr space closed, a lead space follows a new herdr space only when that one has no
        peerlink space yet and holds nothing but the lead: then no agent moves. The mark survives a restart."""
        self.lead("tools", "l", "t1", "agL")
        self.sync(doc(hspace("sp1", "tools", tab("tb1", "boss", pane("t1")))))
        self.assertEqual(d.config["space_refs"]["tools"], [self.ref("sp1")])
        self.sync(doc())  # sp1 closed: tools is unlinked, kept, and remembers it was linked
        self.assertNotIn("tools", d.config.get("space_refs") or {})
        # A new herdr space with another terminal beside the lead gets a space of its own.
        self.sync(doc(hspace("sp3", "tools", tab("tb1", "boss", pane("t1")), tab("tb2", "w", pane("t2")))))
        self.assertNotIn("tools", d.config.get("space_refs") or {})
        self.assertEqual(d.config["space_refs"]["tools-2"], [self.ref("sp3")])
        # One holding only the lead's terminal, of another name, isn't followed; of the lead's name, it is.
        self.sync(doc(hspace("sp3", "tools", tab("tb2", "w", pane("t2"))), hspace("sp4", "solo", tab("tb1", "boss", pane("t1")))))
        self.assertNotIn("tools", d.config.get("space_refs") or {})
        self.assertEqual(d.config["space_refs"]["solo"], [self.ref("sp4")])
        self.sync(doc(hspace("sp3", "tools", tab("tb2", "w", pane("t2"))), hspace("sp5", "Tools", tab("tb1", "boss", pane("t1")))))
        self.assertEqual(d.config["space_refs"]["tools"], [self.ref("sp5")])
        self.assertIn(d.HOSTNAME, (d.config.get("herdr_lead_linked") or {}).get("tools") or {})

    def test_leads_of_two_spaces_link_neither(self):
        self.lead("tools", "l1", "t1", "agL")
        self.lead("ops", "l2", "t2", "agO")
        with mock.patch.object(d, "log") as log:
            self.sync(doc(hspace("sp1", "tools", tab("tb1", "a", pane("t1")), tab("tb2", "b", pane("t2")))))
        self.assertNotIn("tools", d.config.get("space_refs") or {})
        self.assertNotIn("ops", d.config.get("space_refs") or {})
        self.assertEqual(d.config["space_refs"]["tools-2"], [self.ref("sp1")])
        self.assertIn("sp1 holds the leads of ops, tools - linked to neither", self.logged(log))

    def test_a_lead_space_is_never_renamed_or_archived_from_herdr(self):
        """Any lead, set or only (the first agent alone in a space), or a past lead link keeps a space's name: a lead's
        herdr space reads as leadless for a pass while its lead re-registers (the live 0.12.20 rename to apps-2)."""
        d.config["space_leads"]["sky"] = {"cwd": "/sky", "how": "only", "agent": "agS", "ts": 1}
        d.config["space_refs"]["sky"] = [self.ref("sp1")]
        d.config["herdr_lead_linked"] = {"sky": {d.HOSTNAME: 1}, "was": {d.HOSTNAME: 1}}
        d.config["space_refs"]["was"] = [self.ref("sp2")]
        d.config["herdr_made"]["was"] = 1
        self.sync(doc(hspace("sp1", "apps"), hspace("sp2", "other")))
        self.assertEqual(d.config["space_refs"]["sky"], [self.ref("sp1")])
        self.assertEqual(d.config["space_refs"]["was"], [self.ref("sp2")])
        self.assertNotIn("apps", d.config["space_refs"])
        self.assertIn("sky", d.config["space_leads"])
        self.sync(doc())  # closing their herdr spaces archives neither
        self.assertNotIn("sky", d.config["archived_spaces"])
        self.assertNotIn("was", d.config["archived_spaces"])

    def test_a_lead_placed_by_its_own_link_still_counts(self):
        """Once a lead's herdr space follows its space, the lead's placement reads herdr. It is still that space's
        lead: a herdr space holding it and another space's lead links to neither."""
        d.config["space_leads"]["sky"] = {"cwd": "/sky", "how": "only", "agent": "agS", "ts": 1}
        d.config["folder_spaces"]["/sky"] = "sky"
        sky = self.session("s", "t1", name="sky", agent="agS", cwd="/sky")
        sky["herdr"] = {"terminal": "t1", "tab": "tb1", "tab_space": "sp1", "home": "sp1", "space": "sky"}
        self.assertEqual(d.space_of(sky)[1], "herdr")
        self.lead("lab", "q", "t2", "agQ")
        with mock.patch.object(d, "log") as log:
            self.sync(doc(hspace("sp1", "hq", tab("tb1", "boss", pane("t1")), tab("tb2", "q", pane("t2")))))
        self.assertNotIn("lab", d.config.get("space_refs") or {})
        self.assertIn("sp1 holds the leads of lab, sky - linked to neither", self.logged(log))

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
        self.sync(doc(hspace("sp1", "alpha"), hspace("sp2", "beta")))  # herdr makes alpha
        d.rules["r1"] = {"id": "r1", "text": "be brief", "space": "alpha", "status": "active", "created": 1}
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
        self.terms["t2"].update({"name": "reviewer", "labels": {}})
        self.terms["t3"].update({"name": "shop-s12", "labels": {"peerlink.spawn": "s12"}})  # peerlink's handle, not a name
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

    def test_a_refused_tab_name_refuses_its_numbered_names_too(self):
        self.session("x", "t9", name="ada")  # a live agent outside herdr goes by ada
        self.session("a", "t1", name="g1")
        self.session("b", "t2", name="g2")
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "fix", pane("t1"), pane("t2")))))
        self.assertEqual([d.display_name(d.sessions[s]) for s in "ab"], ["fix", "fix-2"])
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "ada", pane("t1"), pane("t2")))))
        self.assertEqual([d.display_name(d.sessions[s]) for s in "ab"], ["fix", "fix-2"])  # no ada-2 beside the live ada
        self.assertEqual(d.display_name(d.sessions["x"]), "ada")

    def test_named_agent_keeps_its_name_and_space(self):
        self.session("a", "t1", name="boss", declared="boss")
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "ceo", pane("t1")))))
        self.assertEqual(d.display_name(d.sessions["a"]), "boss")
        self.assertEqual(d.space_of(d.sessions["a"])[0], d.DEFAULT_SPACE)

    # -- what herdr can't be trusted with: it can't say who renamed or moved a tab --

    def test_renamed_tab_frees_a_name_nobody_else_takes(self):
        self.session("a", "t1", agent="agA")
        self.session("b", "t2", agent="agB")
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "ay", pane("t1")), tab("tb2", "bee", pane("t2")))))
        self.assertEqual([d.display_name(d.sessions[s]) for s in "ab"], ["ay", "bee"])
        # Someone renames b's tab, then a's tab to the name b just gave up: a keeps its name.
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "ay", pane("t1")), tab("tb2", "x", pane("t2")))))
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "bee", pane("t1")), tab("tb2", "x", pane("t2")))))
        self.assertEqual([d.display_name(d.sessions[s]) for s in "ab"], ["ay", "x"])
        self.assertEqual(d.config["name_holds"]["bee"]["agent"], "agB")
        # b can take it back.
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "ay2", pane("t1")), tab("tb2", "bee", pane("t2")))))
        self.assertEqual([d.display_name(d.sessions[s]) for s in "ab"], ["ay2", "bee"])

    def test_held_name_is_refused_to_a_rename_self_too(self):
        self.session("b", "t2", agent="agB")
        self.sync(doc(hspace("sp1", "alpha", tab("tb2", "bee", pane("t2")))))
        self.sync(doc(hspace("sp1", "alpha", tab("tb2", "x", pane("t2")))))
        self.session("a", agent="agA")
        code, _ = d.rename_self("a", "bee")
        self.assertEqual(code, 409)

    def test_moved_tab_keeps_its_agents_space(self):
        self.session("b", "t2")
        self.sync(doc(hspace("sp1", "alpha", tab("tb2", "bee", pane("t2"))), hspace("sp2", "beta")))
        self.assertEqual(d.space_of(d.sessions["b"])[0], "alpha")
        self.sync(doc(hspace("sp1", "alpha"), hspace("sp2", "beta", tab("tb2", "bee", pane("t2")))))
        d.sessions["b"].pop("_space", None)
        self.assertEqual(d.space_of(d.sessions["b"])[0], "alpha")
        with open(os.path.join(d.HOME, "herdr-notice.json")) as f:
            self.assertIn("doesn't move its agent", json.load(f)["body"])
        # Its tab's name still names it, and a rename of its own herdr space still follows.
        self.sync(doc(hspace("sp1", "gamma"), hspace("sp2", "beta", tab("tb2", "bee", pane("t2")))))
        d.sessions["b"].pop("_space", None)
        self.assertEqual(d.space_of(d.sessions["b"])[0], "gamma")

    def test_lead_tab_rename_changes_nothing(self):
        lead = self.session("l", "t1", name="tools", agent="agL")
        d.config["space_leads"]["tools"] = {"cwd": "/work", "how": "set", "agent": "agL", "ts": 1}
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "boss", pane("t1")))))
        lead.pop("_space", None)
        self.assertEqual(d.display_name(lead), "tools")
        self.assertNotEqual(d.space_of(lead)[0], "alpha")
        self.assertIn("leads a space", lead["herdr"]["locked"])

    def test_space_set_in_peerlink_keeps_its_name(self):
        rec = self.session("a", "t1", name="shop")
        d.config["folder_spaces"]["/work"] = "shop"
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "ada", pane("t1")))))
        rec.pop("_space", None)
        self.assertEqual(d.display_name(rec), "shop")
        self.assertEqual(d.space_of(rec)[0], "shop")

    def test_only_the_first_session_in_a_terminal_follows_it(self):
        self.session("b", "t2", agent="agB")
        self.sync(doc(hspace("sp1", "alpha", tab("tb2", "bee", pane("t2")))))
        d.agents["agB"] = {"id": "agB", "name": "bee", "cwd": "/work", "pid": 0, "seen": time.time()}
        self.addCleanup(d.agents.pop, "agB", None)
        del d.sessions["b"]  # b's session ends; another claims its terminal key
        self.session("a", "t2", name="ay", agent="agA")
        self.sync(doc(hspace("sp1", "alpha", tab("tb2", "bee", pane("t2")))))
        self.assertEqual(d.display_name(d.sessions["a"]), "ay")
        self.assertEqual(d.space_of(d.sessions["a"])[0], d.DEFAULT_SPACE)
        # b, back in its own terminal (a resumed session is the same agent), follows it again.
        del d.sessions["a"]
        self.session("b2", "t2", agent="agB")
        self.sync(doc(hspace("sp1", "alpha", tab("tb2", "bee", pane("t2")))))
        self.assertEqual(d.display_name(d.sessions["b2"]), "bee")

    def test_space_with_a_lead_isnt_renamed_from_herdr(self):
        self.sync(doc(hspace("sp1", "alpha")))
        d.config["space_leads"]["alpha"] = {"cwd": "/work", "how": "set", "ts": 1}
        self.sync(doc(hspace("sp1", "tools")))
        self.assertIn("alpha", d.config["space_refs"])
        self.assertNotIn("tools", d.config["space_refs"])

    def test_changes_are_logged_with_their_herdr_event(self):
        self.session("a", "t1")
        with patched("log") as log:
            herdr_wiring.sync_doc(doc(hspace("sp1", "alpha", tab("tb1", "ada", pane("t1")))), '{"type": "doc"}')
        lines = [" ".join(map(str, c.args)) for c in log.call_args_list]
        self.assertTrue(any("named ada" in ln and '{"type": "doc"}' in ln for ln in lines), lines)
        self.assertTrue(any("space alpha" in ln and '{"type": "doc"}' in ln for ln in lines), lines)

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

    def test_its_herdr_tab_outranks_a_move_the_agent_made_itself(self):
        """Precedence with herdr_first on: your web-UI placement, then the herdr tab's space, then the agent's own move.
        An entry with no mark (from before marks existed) counts as yours."""
        rec = self.session("a", "t1", agent="ag1")
        d.config["agent_spaces"]["ag1"] = "elsewhere"
        d.config["agent_space_by"]["ag1"] = "self"
        self.sync(doc(hspace("sp1", "alpha", tab("tb1", "ada", pane("t1")))))
        rec.pop("_space", None)
        self.assertEqual(d.space_of(rec)[0], "alpha")
        self.assertEqual(d.agent_placed_by("ag1"), "self")
        with patched("task_message") as told, patched("note_lone_leads"):
            code, out = d.set_agent_space("a", "other", by="self")
            self.assertEqual(code, 409, out)
            self.assertIn("herdr tab puts you in the alpha space", out["error"])
            told.assert_not_called()
            self.assertEqual(d.config["agent_spaces"]["ag1"], "elsewhere")
            code, out = d.set_agent_space("a", "other")  # you, in the web UI
            self.assertEqual((code, out["space"]), (200, "other"))
            self.assertIn("Your user moved you to the other space", told.call_args.args[2])
        self.assertEqual(d.agent_placed_by("ag1"), "user")
        self.assertNotIn("ag1", d.config["agent_space_by"])

    def test_a_hires_tab_is_named_with_herdr_first(self):
        done = mock.Mock(returncode=0)
        with mock.patch("subprocess.run", return_value=done) as run, mock.patch("shutil.which", return_value="/bin/herdr-app"), \
                mock.patch("time.sleep"):
            herdr_wiring.name_herdr_tab("tb1", "ada")
        run.assert_called_once()
        self.assertEqual(run.call_args[0][0], ["/bin/herdr-app", "do", "tab.rename", "--id", "tb1", "--name", "ada"])

    def test_a_tab_named_for_its_locked_agent_sends_no_notice(self):
        """The hire's tab, renamed to the hire's name, comes back in the doc: neither a named agent nor one whose space
        peerlink set is told it kept its name."""
        self.session("a", "t1", name="ada", declared="ada")
        self.session("b", "t2", name="bee", agent="agB")
        d.config["agent_spaces"]["agB"] = "elsewhere"
        with mock.patch.object(herdr_wiring, "herdr_notify") as notify:
            self.sync(doc(hspace("sp1", "alpha", tab("tb1", "ada", pane("t1")), tab("tb2", "bee", pane("t2")))))
        notify.assert_not_called()
        self.assertEqual([d.display_name(d.sessions[s]) for s in "ab"], ["ada", "bee"])
        self.assertTrue(all(d.sessions[s]["herdr"].get("locked") for s in "ab"))
        with mock.patch.object(herdr_wiring, "herdr_notify") as notify:  # another name still gets its notice
            self.sync(doc(hspace("sp1", "alpha", tab("tb1", "other", pane("t1")), tab("tb2", "bee", pane("t2")))))
        notify.assert_called_once()


class SpentHireTest(unittest.TestCase):
    """close_spent_hires: a hire's terminal that came back as a bare shell after its agent left is ended, nothing else."""

    def setUp(self):
        scratch_home()
        kept = (dict(d.sessions), dict(d.spawns))

        def restore():
            d.sessions.clear()
            d.sessions.update(kept[0])
            d.spawns.clear()
            d.spawns.update(kept[1])
            herdr_wiring._spent.clear()
            herdr_wiring._spent_last[0] = 0.0

        self.addCleanup(restore)
        d.sessions.clear()
        d.spawns.clear()
        self.now = time.time()
        self.terms = {}
        self.ran = []
        d.spawns["s7"] = {"id": "s7", "status": "started", "updated": self.now - 3600, "agent": "a7", "hc": "t1"}
        for p in (patched("hc_terminal", side_effect=lambda a: self.terms.get(a, {})), patched("find_hc", return_value="/bin/hc"),
                  patched("log")):
            p.start()
            self.addCleanup(p.stop)

    def term(self, address, fg="zsh", spawn="s7", turn=3):
        argv = fg if isinstance(fg, list) else [fg] if fg else []
        self.terms[address] = {"address": address, "state": "live", "pid": 10, "turn": turn, "status_ms": None, "name": "w-" + spawn,
                               "foreground": {"argv": argv, "pid": 11} if argv else {}, "labels": {"peerlink.spawn": spawn} if spawn else {}}

    def run_hc(self, argv, **_):
        self.ran.append(argv[1:])
        out = json.dumps({"terminals": [{"address": a, "state": "live"} for a in self.terms]}) if argv[1] == "ls" else ""
        return mock.Mock(returncode=0, stdout=out, stderr="")

    def sweep(self, at):
        herdr_wiring._spent_last[0] = 0.0
        with mock.patch("subprocess.run", side_effect=self.run_hc):
            herdr_wiring.close_spent_hires(self.now + at)
        return [a for a in self.ran if a[0] in ("kill", "rm")]

    def test_a_bare_shell_left_by_a_gone_hire_is_closed_on_the_second_look(self):
        self.term("t1", fg="-zsh")
        self.assertEqual(self.sweep(0), [])
        self.assertEqual(self.sweep(herdr_wiring.SPENT_IDLE_S), [["kill", "t1"], ["rm", "t1"]])

    def test_claude_or_another_program_in_front_is_left_alone(self):
        self.term("t1", fg="claude")
        self.term("t2", fg="vim")
        self.sweep(0)
        self.assertEqual(self.sweep(herdr_wiring.SPENT_IDLE_S), [])

    def test_a_terminal_peerlink_did_not_start_is_left_alone(self):
        self.term("t1", spawn="")
        self.sweep(0)
        self.assertEqual(self.sweep(herdr_wiring.SPENT_IDLE_S), [])

    def test_a_hire_whose_agent_is_live_or_that_just_started_is_left_alone(self):
        d.sessions["x"] = {"id": "x", "agent": "a7", "last_seen": time.time(), "terminal": ""}
        self.term("t1")
        d.spawns["s8"] = {"id": "s8", "status": "started", "updated": self.now, "hc": "t2"}
        self.term("t2", spawn="s8")
        d.spawns["s9"] = {"id": "s9", "status": "retired", "updated": self.now - 3600, "hc": "t3"}
        d.sessions["y"] = {"id": "y", "agent": "a9", "last_seen": time.time(), "terminal": "hc:t3@1"}
        self.term("t3", spawn="s9")
        # Or whose process an agent reports as its own, whatever its terminal key says.
        d.spawns["s6"] = {"id": "s6", "status": "retired", "updated": self.now - 3600, "hc": "t4"}
        d.sessions["z"] = {"id": "z", "agent": "a6", "last_seen": time.time(), "terminal": "", "pid": 11}
        self.term("t4", spawn="s6")
        self.sweep(0)
        self.assertEqual(self.sweep(herdr_wiring.SPENT_IDLE_S), [])

    def test_a_windows_shell_a_wrapper_or_an_unknown_foreground_is_spent(self):
        for n, fg in enumerate((["C:\\Program Files\\PowerShell\\7\\pwsh.exe", "-NoExit"], ["CMD.EXE"], None,
                                ["C:\\tools\\run-claude.cmd"], ["/usr/bin/env", "-u", "X", "PEERLINK_AGENT=", "/bin/zsh"])):
            spawn = f"s{20 + n}"
            d.spawns[spawn] = {"id": spawn, "status": "retired", "updated": self.now - 3600, "hc": f"t{20 + n}"}
            self.term(f"t{20 + n}", fg=fg, spawn=spawn)
        with mock.patch.dict(os.environ, {"PEERLINK_CLAUDE": "C:\\tools\\run-claude.cmd"}):
            self.sweep(0)
            closed = self.sweep(herdr_wiring.SPENT_IDLE_S)
        self.assertEqual(sorted(a[1] for a in closed if a[0] == "kill"), ["t20", "t21", "t22", "t23", "t24"])

    def test_claude_itself_as_peerlink_claude_is_never_a_wrapper(self):
        self.term("t1", fg=["C:\\x\\claude.exe"])
        with mock.patch.dict(os.environ, {"PEERLINK_CLAUDE": "C:\\x\\claude.exe"}):
            self.sweep(0)
            self.assertEqual(self.sweep(herdr_wiring.SPENT_IDLE_S), [])

    def test_another_machine_s_terminal_or_one_not_started_at_that_address_is_left_alone(self):
        self.term("t1", spawn="s99")  # a spawn id this daemon never had: another machine's daemon started it
        self.term("t2")  # s7's label, but s7 was started in t1
        self.sweep(0)
        self.assertEqual(self.sweep(herdr_wiring.SPENT_IDLE_S), [])

    def test_a_shell_used_in_between_is_left_alone(self):
        self.term("t1", turn=3)
        self.sweep(0)
        self.term("t1", turn=4)
        self.assertEqual(self.sweep(herdr_wiring.SPENT_IDLE_S), [])
        self.assertEqual(self.sweep(2 * herdr_wiring.SPENT_IDLE_S), [["kill", "t1"], ["rm", "t1"]])


class RetiredHireTest(unittest.TestCase):
    """close_retired_hire: once a retired worker's session is gone, its own terminal is ended and removed whatever runs
    in it (a pwsh -NoExit wrapper keeps a shell open after claude), and no other terminal ever is."""

    def setUp(self):
        scratch_home()
        kept = (dict(d.sessions), dict(d.spawns))

        def restore():
            d.sessions.clear()
            d.sessions.update(kept[0])
            d.spawns.clear()
            d.spawns.update(kept[1])

        self.addCleanup(restore)
        d.sessions.clear()
        d.spawns.clear()
        self.terms, self.ran = {}, []
        d.spawns["s7"] = {"id": "s7", "status": "retired", "worker": True, "updated": time.time(), "agent": "a7",
                          "agent_id": "w7", "hc": "t1"}
        self.term("t1")
        for p in (patched("hc_terminal", side_effect=lambda a: self.terms.get(a, {})), patched("find_hc", return_value="/bin/hc"),
                  patched("log"), patched("save_spawns")):
            p.start()
            self.addCleanup(p.stop)

    def term(self, address, spawn="s7"):
        self.terms[address] = {"address": address, "state": "live", "pid": 10, "name": "w-" + spawn,
                               "argv": ["C:\\Program Files\\PowerShell\\7\\pwsh.exe", "-NoExit", "-File", "C:\\tools\\run-claude.ps1"],
                               "foreground": {"argv": ["pwsh.exe", "-NoExit"], "pid": 11}, "labels": {"peerlink.spawn": spawn}}

    def run_hc(self, argv, **_):
        self.ran.append(argv[1:])
        return mock.Mock(returncode=0, stdout="", stderr="")

    def gone(self, sid="w7", agent="a7"):
        """The worker's session ends (its plugin said so); returns what hc was told to do."""
        d.sessions[sid] = {"id": sid, "agent": agent, "last_seen": time.time(), "terminal": "hc:t1@10"}
        started = []
        with mock.patch.object(d.threading, "Thread", side_effect=lambda target, args, daemon: mock.Mock(start=lambda: started.append(args))):
            d.session_gone(sid)
        with mock.patch("subprocess.run", side_effect=self.run_hc):
            for args in started:
                herdr_wiring.close_retired_hire(*args, wait=lambda s: None)
        return self.ran

    def test_a_retired_worker_s_terminal_is_closed_with_its_shell_once_its_session_is_gone(self):
        self.assertEqual(self.gone(), [["kill", "t1"], ["rm", "t1"]])
        self.assertTrue(d.spawns["s7"].get("hc_closed"))
        self.ran.clear()
        self.assertEqual(self.gone(), [])  # once only

    def test_a_worker_after_clear_closes_it_too(self):
        self.assertEqual(self.gone(sid="w7b"), [["kill", "t1"], ["rm", "t1"]])

    def test_a_standing_agent_or_a_worker_not_retired_keeps_its_terminal(self):
        d.spawns["s7"]["worker"] = False
        self.assertEqual(self.gone(), [])
        d.spawns["s7"].update(worker=True, status="started")
        self.assertEqual(self.gone(), [])

    def test_a_terminal_with_an_agent_live_in_it_or_from_the_spawn_is_never_closed(self):
        d.sessions["x"] = {"id": "x", "agent": "a8", "last_seen": time.time(), "terminal": "hc:t1@10"}
        self.assertEqual(self.gone(), [])
        d.sessions["x"].update(terminal="", pid=11)
        self.assertEqual(self.gone(), [])
        d.sessions["x"].update(pid=0, agent="a7")
        self.assertEqual(self.gone(), [])

    def test_an_address_hc_has_given_another_terminal_or_one_already_gone_is_left_alone(self):
        self.term("t1", spawn="s8")
        self.assertEqual(self.gone(), [])
        self.terms.clear()
        self.assertEqual(self.gone(), [])


class HerdrTreeTest(unittest.TestCase):
    """~/.peerlink/herdr-tree.json: each live agent's model, effort and name, by its hc terminal."""

    def setUp(self):
        scratch_home()
        kept = dict(d.sessions)
        self.addCleanup(lambda: (d.sessions.clear(), d.sessions.update(kept)))
        d.sessions.clear()

    def test_model_tag(self):
        self.assertEqual(herdr_wiring.model_tag("claude-opus-5-5", "medium"), ["Opus 5.5", "med"])
        self.assertEqual(herdr_wiring.model_tag("sonnet", "xhigh"), ["Sonnet", "xhigh"])
        self.assertEqual(herdr_wiring.model_tag("claude-haiku-5-5", "weird"), ["Haiku 5.5", ""])
        self.assertIsNone(herdr_wiring.model_tag("gpt-9"))

    def test_tree_has_live_agents_in_hc_terminals_only(self):
        now = time.time()
        d.sessions["a"] = {"id": "a", "name": "ada", "terminal": "hc:t7@12", "model": "claude-opus-5-5", "effort": "high", "last_seen": now}
        d.sessions["b"] = {"id": "b", "name": "bo", "terminal": "tty:/dev/ttys001", "model": "claude-opus-5-5", "last_seen": now}
        d.sessions["c"] = {"id": "c", "name": "cy", "terminal": "hc:t9@3", "last_seen": now}
        d.sessions["g"] = {"id": "g", "name": "gone", "terminal": "hc:t2@1", "model": "sonnet", "last_seen": now - 10 ** 6}
        tree = herdr_wiring.herdr_tree()
        self.assertEqual(tree["models"], {"t7": ["Opus 5.5", "high"]})
        self.assertEqual(sorted(tree["names"]), ["t7", "t9"])


class HerdrNestTest(unittest.TestCase):
    """Nesting both ways: the tree file carries peerlink's nesting to herdr, and herdr's requests (shared key
    peerlink.nest in herdr-app's shared.json) come back to space_parents, within the guards."""

    session, sync = HerdrSyncTest.session, HerdrSyncTest.sync

    def setUp(self):
        HerdrSyncTest.setUp(self)
        self.app = tempfile.mkdtemp(prefix="peerlink-herdr-app-")
        p = mock.patch.dict(os.environ, {"HERDR_APP_HOME": self.app})
        p.start()
        self.addCleanup(p.stop)
        herdr_wiring._nest_seen[0] = None
        d.config.pop("herdr_nest_at", None)
        self.at = time.time() * 1000
        self.sync(doc(hspace("sp1", "alpha"), hspace("sp2", "beta"), hspace("sp3", "gamma")))
        self.logged = []
        p = mock.patch.object(d, "log", side_effect=lambda *a: self.logged.append(" ".join(map(str, a))))
        p.start()
        self.addCleanup(p.stop)
        # Never a real dialog: the screen's answer is canned (no unless a test says yes), and the ask runs inline.
        self.asked, self.answer = [], (False, "Cancel pressed")
        p = mock.patch.object(d, "confirm_on_screen", side_effect=lambda q, ok: (self.asked.append(q), self.answer)[1])
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(herdr_wiring, "start_thread", side_effect=lambda fn, *a: fn(*a))
        p.start()
        self.addCleanup(p.stop)
        herdr_wiring._nest_asking.clear()

    def ask(self, **moves):
        """Set peerlink.nest as the spaces list would, each move newer than the last, and let the daemon read it."""
        req = {}
        for hid, parent in moves.items():
            self.at += 1
            req[hid] = {"parent": parent, "at": self.at}
        with open(os.path.join(self.app, "shared.json"), "w") as f:
            json.dump({"space.colors": {}, "peerlink.nest": req}, f)
        herdr_wiring._nest_seen[0] = None  # a test writes within one mtime tick
        herdr_wiring.read_nest_requests()

    def parents(self):
        return d.config.get("space_parents") or {}

    def test_tree_carries_peerlink_nesting_by_herdr_id(self):
        d.config["space_parents"] = {"beta": "alpha", "gamma": "nowhere"}
        self.assertEqual(herdr_wiring.herdr_tree()["parents"], {"sp2": "sp1"})

    def test_tree_never_nests_across_machines(self):
        d.config["space_refs"]["beta"] = [{"source": "herdr", "machine": "other-box", "id": "sp2"}]
        d.config["space_parents"] = {"beta": "alpha"}
        self.assertEqual(herdr_wiring.herdr_tree()["parents"], {})

    def test_nest_and_move_to_top_from_herdr(self):
        self.ask(sp2="sp1")
        self.assertEqual(self.parents()["beta"], "alpha")
        self.assertIn("herdr parent beta -> alpha - asked in herdr", self.logged)
        self.assertEqual(herdr_wiring.herdr_tree()["parents"], {"sp2": "sp1"})
        self.ask(sp2=None)
        self.assertEqual(self.parents()["beta"], "")
        self.assertEqual(herdr_wiring.herdr_tree()["parents"], {})

    def test_a_request_is_applied_once(self):
        self.ask(sp2="sp1")
        d.config["space_parents"]["beta"] = "gamma"  # then moved in the web UI
        herdr_wiring._nest_seen[0] = None
        herdr_wiring.read_nest_requests()  # the same request read again changes nothing
        self.assertEqual(self.parents()["beta"], "gamma")

    def test_an_old_request_is_never_replayed(self):
        self.at -= (herdr_wiring.NEST_MAX_AGE_S + 60) * 1000
        self.ask(sp2="sp1")
        self.assertNotIn("beta", self.parents())

    def test_a_future_stamp_is_dropped_and_blocks_nothing(self):
        self.at += (herdr_wiring.NEST_SKEW_S + 3600) * 1000
        self.ask(sp2="sp1")
        self.assertNotIn("beta", self.parents())
        self.at -= (herdr_wiring.NEST_SKEW_S + 3600) * 1000
        self.ask(sp2="sp1")  # a later honest request still applies
        self.assertEqual(self.parents()["beta"], "alpha")

    def test_no_cycles_or_self(self):
        self.ask(sp2="sp1")
        self.ask(sp1="sp2")  # alpha is herdr-made too, but beta sits inside it
        self.assertNotIn("alpha", self.parents())
        self.ask(sp3="sp3")
        self.assertNotIn("gamma", self.parents())
        self.assertTrue(any(line.startswith("herdr nest refused: alpha -> beta") for line in self.logged))

    def test_any_empty_space_on_this_machine_moves_without_asking(self):
        # herdr-first: a drop in herdr nests a space herdr didn't make, or one placed in the web UI, as the web UI would.
        d.config["herdr_made"].pop("beta")
        d.config["folder_spaces"]["/work/g"] = "gamma"
        self.ask(sp2="sp1", sp3="sp1")
        self.assertEqual(self.parents()["beta"], "alpha")
        self.assertEqual(self.parents()["gamma"], "alpha")
        self.assertEqual(self.asked, [])
        self.assertNotIn("refused", herdr_wiring.herdr_tree())

    def test_a_led_space_moves_only_on_a_yes_on_screen(self):
        # space_parents decides whose hires skip your approval, and any process of yours can write shared.json.
        d.config["space_leads"]["beta"] = {"agent": "x", "cwd": "/work/b", "how": "set"}
        d.config["space_leads"]["alpha"] = {"agent": "y", "cwd": "/work/boss", "how": "set"}
        self.ask(sp2="sp1")  # a request written straight into shared.json, no yes
        self.assertNotIn("beta", self.parents())
        self.assertEqual(len(self.asked), 1)
        self.assertIn("nest the beta space inside alpha", self.asked[0])
        self.assertIn("boss, the lead of alpha, can then start agents in beta without asking you", self.asked[0])
        self.assertIn("not confirmed on screen", herdr_wiring.herdr_tree()["refused"]["sp2"]["why"])
        self.answer = (True, "")
        self.ask(sp2="sp1")
        self.assertEqual(self.parents()["beta"], "alpha")
        self.assertNotIn("refused", herdr_wiring.herdr_tree())
        self.assertIn("herdr parent beta -> alpha - asked in herdr, confirmed on screen", self.logged)

    def test_a_space_with_a_live_agent_at_it_or_below_is_asked(self):
        self.session("a", "t1", declared="ada", herdr={"space": "gamma"})
        d.config["space_parents"] = {"gamma": "beta"}
        self.ask(sp2="sp1")  # beta is empty, but gamma inside it isn't
        self.assertNotIn("beta", self.parents())
        self.assertEqual(len(self.asked), 1)
        self.assertIn("No lead above alpha gains a say", self.asked[0])
        self.ask(sp3=None)  # out to the top level is asked too
        self.assertEqual(self.parents()["gamma"], "beta")
        self.assertIn("move the gamma space to the top level, out of beta", self.asked[1])

    def test_a_yes_is_checked_again_before_it_applies(self):
        d.config["space_leads"]["beta"] = {"agent": "x", "cwd": "/work/b", "how": "set"}
        self.answer = (True, "")
        real = herdr_wiring.answer_nest

        def wall_meanwhile(*a):
            d.config["lead_only_spaces"] = "alpha"  # walled while the dialog was up
            real(*a)
        with mock.patch.object(herdr_wiring, "start_thread", side_effect=lambda fn, *a: wall_meanwhile(*a)):
            self.ask(sp2="sp1")
        self.assertNotIn("beta", self.parents())
        self.assertIn("lead-only", herdr_wiring.herdr_tree()["refused"]["sp2"]["why"])

    def test_lead_only_spaces_move_only_in_the_web_ui(self):
        d.config["lead_only_spaces"] = "beta"
        self.ask(sp2="sp1")  # out from the top level into another
        self.assertNotIn("beta", self.parents())
        self.ask(sp3="sp2")  # into it
        self.assertNotIn("gamma", self.parents())
        d.config["space_parents"] = {"gamma": "beta"}
        self.ask(sp3=None)  # out of it
        self.assertEqual(self.parents()["gamma"], "beta")
        self.assertTrue(any("gamma sits inside beta, a lead-only space" in line for line in self.logged))

    def test_a_refusal_shows_in_herdr_each_time(self):
        d.config["lead_only_spaces"] = "beta"
        notices = []
        with mock.patch.object(herdr_wiring, "herdr_notify", side_effect=lambda t, b: notices.append(b)):
            self.ask(sp2="sp1")
            self.ask(sp2="sp1")  # the same drop again is told again, not dropped as already said
        self.assertEqual(len(notices), 2)
        self.assertIn("beta is a lead-only space", notices[0])
        refused = herdr_wiring.herdr_tree()["refused"]
        self.assertEqual(refused["sp2"]["parent"], "sp1")
        self.assertEqual(refused["sp2"]["at"], self.at)  # the request's own stamp, for the list to match its drop
        self.assertIn("lead-only", refused["sp2"]["why"])
        d.config["lead_only_spaces"] = ""
        self.ask(sp2="sp1")  # a later drop that applies clears it
        self.assertNotIn("refused", herdr_wiring.herdr_tree())

    def test_not_across_machines(self):
        d.config["space_refs"]["alpha"] = [{"source": "herdr", "machine": "other-box", "id": "sp1"}]
        self.ask(sp2="sp1")
        self.assertNotIn("beta", self.parents())
        self.ask(sp1="sp2")  # nor a remote space from here
        self.assertNotIn("alpha", self.parents())

    def test_off_changes_nothing(self):
        d.config["herdr_first"] = False
        self.ask(sp2="sp1")
        self.assertNotIn("beta", self.parents())


if __name__ == "__main__":
    unittest.main()


@unittest.skipIf(os.name == "nt", "the fake hc is a /bin/sh script on PATH; the unit tests above cover Windows")
class HerdrSyncRigTest(unittest.TestCase):
    """The real daemon with a fake hc (fake_hc.py): the herdr-app document is a file, and changing it is a doc event."""

    def fake_hc(self, first):
        """The fake hc for a rig's daemon, and write(document) to change what it serves."""
        bin_dir = tempfile.mkdtemp(prefix="peerlink-fake-hc-")
        doc_path = os.path.join(bin_dir, "herdr-app.json")
        hc = os.path.join(bin_dir, "hc")
        with open(hc, "w") as f:
            f.write(f'#!/bin/sh\nexec "{sys.executable}" "{os.path.join(HERE, "fake_hc.py")}" "$@"\n')
        os.chmod(hc, 0o755)

        self.hc_get = {}  # terminal address -> what hc get says of it, added to every document written (in_terminal)
        self.last = [first]

        def write(document):
            document = {**document, "fake_hc_get": {**self.hc_get, **(document.get("fake_hc_get") or {})}}
            self.last[0] = document
            with open(doc_path + ".tmp", "w") as f:
                json.dump(document, f)
            os.replace(doc_path + ".tmp", doc_path)

        write(first)
        self.write = write
        # A rig's daemon finds no hc on PATH: only the one PEERLINK_HC names.
        return {"PEERLINK_HC": hc, "FAKE_HC_DOC": doc_path}, write

    def in_terminal(self, rig, agent, term):
        """Register `agent` with the terminal key of hc terminal `term`, which hc says runs its process: a key hc
        doesn't confirm places no one."""
        agent.process = True
        if agent.proc is None:
            agent.proc = rig.sleeper()
        if self.hc_get.get(term, {}).get("pid") != agent.proc.pid:
            self.hc_get[term] = {"state": "live", "pid": agent.proc.pid}
            self.write(self.last[0])
        agent.register(terminal=f"hc:{term}@1")

    def test_spaces_tabs_and_names_follow_herdr(self):
        from rig import Rig
        env, write = self.fake_hc(doc(hspace("sp1", "Alpha", tab("tb1", "ada", pane("t1"), pane("t2")))))
        with Rig(config={"herdr_first": True}, env=env) as rig:
            self.in_terminal(rig, rig.agent("one"), "t1")
            self.in_terminal(rig, rig.agent("two"), "t2")
            rig.agent("loose")  # not in any herdr tab

            def seen():
                out = rig.user("GET", "/api/peers?local=1")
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

    def test_live_layout_two_passes_and_a_restart_rename_nothing(self):
        """The 0.12.20 regression, as it ran live: herdr "apps" holds the hq lead (an only lead, found by its
        process: no terminal key); herdr "hq" holds the lab lead, an hq agent and an unplaced one;
        tools and ops each have a herdr-made duplicate from before their leads registered. Over several passes and a
        daemon restart nothing is renamed and hq keeps its lead. Only tools and ops, whose herdr spaces bear their names,
        fold their duplicates: herdr apps and hq hold another space's lead, so they stay apart (apps-2, hq-2)."""
        from rig import Rig

        def layout(pid, n=0):
            return {"spaces": [hspace("spA", "apps", tab("tbA", "ceo", pane("tsky"))),
                               hspace("spS", "hq", tab("tbQ", "qg", pane("tqg")), tab("tbH", "helper", pane("thelp")),
                                      tab("tbB", "bench", pane("tbench"))),
                               hspace("spT", "tools", tab("tbT", "tools", pane("ttools")), tab("tbL", "lmt", pane("tlmt"))),
                               hspace("spO", "ops", tab("tbO", "ops", pane("tops")))],
                    "fake_hc_get": {"tsky": {"pid": pid}}, "pass": n}

        env, write = self.fake_hc(layout(0))
        rig = Rig(config={"herdr_first": True}, env=env)
        folders = {s: rig.folder(s, s) for s in ("hq", "tools", "ops", "lab")}
        rig.config["space_leads"] = {
            "hq": {"cwd": folders["hq"], "how": "only", "ts": 1},
            "tools": {"cwd": folders["tools"], "how": "only", "ts": 1},
            "ops": {"cwd": folders["ops"], "how": "only", "ts": 1},
            "lab": {"cwd": folders["lab"], "how": "set", "ts": 1},
            "apps": {"cwd": rig.folder("shopfront", "apps"), "how": "only", "ts": 1},  # apps is taken: herdr's is apps-2
        }
        with rig:
            def cfg():
                return rig.user("GET", "/api/config")

            rig.wait(lambda: {"apps-2", "hq-2", "tools-2", "ops-2"} <= set(cfg().get("space_refs") or {}),
                     "herdr's own spaces for the herdr spaces named like lead spaces")
            host = cfg()["space_refs"]["apps-2"][0]["machine"]  # the daemon's own machine name
            # No terminal key: found by its pid. hc knows that pid before the lead registers, as live: a process
            # probe that misses is retried only after PROBE_S.
            from rig import Agent
            sky = Agent(rig, "hq", folders["hq"])
            sky.process, sky.proc = True, rig.sleeper()
            pid = sky.proc.pid
            write(layout(pid, 1))
            sky.register()
            rig.agents.append(sky)
            agents = [rig.agent("lab-guide", folder=folders["lab"], process=True),
                      rig.agent("helper", space="hq", process=True), rig.agent("bench", process=True),
                      rig.agent("tools", folder=folders["tools"], process=True), rig.agent("lmt", process=True),
                      rig.agent("ops", folder=folders["ops"], process=True)]
            terms = ["tqg", "thelp", "tbench", "ttools", "tlmt", "tops"]
            for a, t in zip(agents, terms):
                self.in_terminal(rig, a, t)

            def peers():
                out = rig.user("GET", "/api/peers?local=1")
                return {p["name"]: p.get("space") for p in out["peers"]}

            def settled():
                refs = cfg().get("space_refs") or {}
                return (refs.get("apps-2") == [self_ref("spA")] and refs.get("tools") == [self_ref("spT")]
                        and refs.get("ops") == [self_ref("spO")] and refs.get("hq-2") == [self_ref("spS")]
                        and "hq" not in refs and "lab" not in refs)

            def self_ref(sid):
                return {"source": "herdr", "machine": host, "id": sid}

            for n in range(2, 4):  # more passes: each write is a doc event
                write(layout(pid, n))
                time.sleep(0.3)
            rig.wait(settled, "tools and ops to follow their herdr spaces, apps and hq to stay apart", timeout=20)
            rig.restart()
            sky.register()  # each registers again with the new daemon, as the plugin does; the lead first, as live
            for a, t in zip(agents, terms):
                self.in_terminal(rig, a, t)
            for n in range(4, 7):
                write(layout(pid, n))
                time.sleep(0.3)
            rig.wait(settled, "the links to hold after the restart", timeout=20)
            c = cfg()
            self.assertIn("hq", c["space_leads"])
            self.assertNotIn("hq", c.get("archived_spaces") or {})
            self.assertTrue({"tools-2", "ops-2"} <= set(c.get("archived_spaces") or {}))
            self.assertFalse({"apps-2", "hq-2", "hq", "lab"} & set(c.get("archived_spaces") or {}))
            self.assertFalse({"hq", "lab"} & set(c.get("herdr_lead_linked") or {}))
            seen = peers()
            self.assertEqual(seen.get("hq"), "hq")
            self.assertEqual(seen.get("lab-guide"), "lab")
            self.assertEqual(seen.get("helper"), "hq")  # peerlink placed it: herdr doesn't move it
            self.assertEqual(seen.get("bench"), "hq-2")
            self.assertEqual(seen.get("lmt"), "tools")
            with open(os.path.join(rig.home, "rig.log")) as f:
                log = f.read()
            self.assertNotIn(" renamed ", log)

    def test_nesting_syncs_both_ways(self):
        """A nesting asked for in herdr (shared.json's peerlink.nest) lands in space_parents and comes back in the
        tree file by herdr id; one set in the web UI shows in the tree file too."""
        from rig import Rig
        env, _ = self.fake_hc(doc(hspace("sp1", "alpha"), hspace("sp2", "beta"), hspace("sp3", "gamma")))
        app = tempfile.mkdtemp(prefix="peerlink-herdr-app-")
        with Rig(config={"herdr_first": True}, env={**env, "HERDR_APP_HOME": app}) as rig:
            tree = os.path.join(rig.home, "herdr-tree.json")

            def parents():
                try:
                    with open(tree) as f:
                        return json.load(f).get("parents")
                except (OSError, ValueError):
                    return None

            rig.wait(lambda: "gamma" in (rig.user("GET", "/api/config").get("space_refs") or {}), "the spaces to link")
            with open(os.path.join(app, "shared.json"), "w") as f:
                json.dump({"peerlink.nest": {"sp2": {"parent": "sp1", "at": time.time() * 1000}}}, f)
            rig.wait(lambda: parents() == {"sp2": "sp1"}, "the herdr nesting to reach the tree file", timeout=10)
            self.assertEqual(rig.user("GET", "/api/config")["space_parents"].get("beta"), "alpha")
            rig.user("POST", "/api/spaces/gamma/parent", {"parent": "beta"})
            rig.wait(lambda: parents() == {"sp2": "sp1", "sp3": "sp2"}, "the web UI nesting to reach the tree file", timeout=10)

    def test_tabs_others_change_move_and_rename_no_one(self):
        """herdr can't say who renamed or moved a tab: a renamed tab's name stays its agent's, a moved tab moves no one,
        and a lead's tab names nothing."""
        from rig import Rig

        def layout(a="ay", b="bee", lead="boss", b_in="sp1"):
            # The lead has a herdr space of its own: one holding a lead follows the lead's space.
            tabs = {"sp1": [tab("tb1", a, pane("t1"))], "sp2": [], "sp3": [tab("tb3", lead, pane("t3"))]}
            tabs[b_in].append(tab("tb2", b, pane("t2")))
            return doc(hspace("sp1", "alpha", *tabs["sp1"]), hspace("sp2", "beta", *tabs["sp2"]), hspace("sp3", "hq", *tabs["sp3"]))

        env, write = self.fake_hc(layout())
        with Rig(config={"herdr_first": True}, env=env) as rig:
            lead = rig.agent("tools", space="tools")  # a lead: alone in the space its .peerlink names
            self.in_terminal(rig, lead, "t3")
            a = rig.agent("one")
            self.in_terminal(rig, a, "t1")
            b = rig.agent("two")
            self.in_terminal(rig, b, "t2")
            other = rig.agent("loose")

            def seen():
                out = rig.user("GET", "/api/peers?local=1")
                return {p["name"]: p.get("space") for p in out["peers"]}

            def notice():
                with open(os.path.join(rig.home, "herdr-notice.json")) as f:
                    return f.read()

            # An ordinary agent in its own tab takes the tab's name and its space; the lead keeps its own.
            rig.wait(lambda: seen().get("ay") == "alpha" and seen().get("bee") == "alpha", "the tabs to name a and b")
            self.assertEqual(seen().get("tools"), "tools")
            # Someone renames b's tab: b follows it, a gets nothing.
            write(layout(b="x"))
            rig.wait(lambda: seen().get("x") == "alpha", "b to follow its tab")
            # Then a's tab to the name b just gave up: refused, b keeps the claim.
            write(layout(a="bee", b="x"))
            rig.wait(lambda: os.path.exists(os.path.join(rig.home, "herdr-notice.json")), "a herdr notice")
            self.assertIn("ay", seen())
            self.assertNotIn("bee", seen())
            code, _ = other.send(ok=False, to="bee", text="for bee only")
            time.sleep(0.3)
            self.assertNotIn("for bee only", a.texts())
            # Someone moves b's tab into another herdr space: b's space is unchanged.
            write(layout(a="bee", b="x", b_in="sp2"))
            rig.wait(lambda: "doesn't move its agent" in notice(), "the move notice")
            self.assertEqual(seen().get("x"), "alpha")
            # Someone renames the lead's tab: nothing changes.
            write(layout(a="bee", b="x", b_in="sp2", lead="chief"))
            rig.wait(lambda: "chief" in notice(), "the lead notice")
            self.assertEqual(seen().get("tools"), "tools")
            self.assertNotIn("chief", seen())
            with open(os.path.join(rig.home, "rig.log")) as f:  # the daemon's log lines
                log = f.read()
            self.assertIn("named x was bee - herdr event:", log)
            self.assertIn('"type": "doc"', log)
