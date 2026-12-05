"""The herdr adapter: spaces and agent presence from one hc event stream, with no live herdr.
Run: python3 -m unittest discover -s plugin/daemon -k herdr_adapter"""
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
if "peerlinkd" not in sys.modules:
    os.environ.setdefault("PEERLINK_HOME", tempfile.mkdtemp(prefix="peerlink-herdr-test-"))

import herdr_adapter  # noqa: E402
import peerlinkd as d  # noqa: E402
from daemon_patch import patched  # noqa: E402


def space(sid, name, folder="/work", machine=""):
    return {"id": sid, "name": name, "folder": folder, "machine": machine}


def doc(spaces, version=1):
    """A doc.get result, with the document wrapped the way a versioned get comes back."""
    return {"name": "herdr-app", "version": version, "doc": {"spaces": list(spaces)}}


def view(sid, name, folder="/work", machine=""):
    return {"id": sid, "name": name, "folder": folder, "machine": machine}


class FakeHc:
    """call() answers doc.get from a list; events() is the stream after subscribe."""

    def __init__(self, docs, events=None, terminals=None):
        self.docs = list(docs)
        self._events = list(events or [])
        self.terminals = list(terminals or [])
        self.calls = []

    def call(self, method, params=None):
        self.calls.append((method, params))
        if method == "events.subscribe":
            return {"terminals": self.terminals}
        if method == "doc.get":
            if not self.docs:
                raise AssertionError("doc.get called with no document left")
            return self.docs.pop(0)
        raise AssertionError(method)

    def events(self):
        yield from self._events


def drive(hc):
    spaces, agents = [], []
    herdr_adapter.HerdrAdapter(
        hc, on_space=lambda c, s: spaces.append((c, s)), on_agent=lambda c, a: agents.append((c, a))).run()
    return spaces, agents


SUBSCRIBE = {"labels": {"peerlink": "1"}, "docs": ["herdr-app"]}
DOC_GET = ("doc.get", {"name": "herdr-app"})


class HerdrAdapterTest(unittest.TestCase):
    def test_document_is_read_over_the_second_connection(self):
        # hc stops answering requests on a connection once it has subscribed: doc.get there would time out.
        class Subscribed(FakeHc):
            def call(self, method, params=None):
                if method == "doc.get":
                    raise TimeoutError(method)
                return super().call(method, params)

        stream = Subscribed([], [{"type": "doc", "data": {"name": "herdr-app"}}])
        reader = FakeHc([doc([space("sp1", "alpha")]), doc([space("sp1", "beta")])])
        spaces = []
        herdr_adapter.HerdrAdapter(stream, on_space=lambda c, s: spaces.append((c, s["name"])), reader=reader).run()
        self.assertEqual(spaces, [("added", "alpha"), ("renamed", "beta")])
        self.assertEqual(reader.calls, [DOC_GET, DOC_GET])
        self.assertEqual([c[0] for c in stream.calls], ["events.subscribe"])

    def test_snapshot_at_subscribe(self):
        ada = {"address": "t1", "labels": {"peerlink": "1", "peerlink.agent": "ada", "herdr.space": "sp1"}}
        guest = {"address": "t2", "labels": {"herdr.space": "sp1"}}
        hc = FakeHc([doc([space("sp1", "alpha", "/work/alpha")])], [], [ada, guest])
        spaces, agents = drive(hc)
        self.assertEqual(hc.calls, [("events.subscribe", SUBSCRIBE), DOC_GET])
        self.assertEqual(spaces, [("added", view("sp1", "alpha", "/work/alpha"))])
        self.assertEqual(agents, [("joined", {"id": "t1", "name": "ada", "space": "sp1", "labels": ada["labels"]})])

    def test_space_added(self):
        hc = FakeHc(
            [doc([space("sp1", "alpha")]), doc([space("sp1", "alpha"), space("sp2", "beta", "/work/beta")])],
            [{"type": "doc", "data": {"name": "herdr-app", "version": 2}}],
        )
        spaces, _ = drive(hc)
        self.assertEqual([c for c in hc.calls if c[0] == "doc.get"], [DOC_GET, DOC_GET])
        self.assertEqual([(c, s["id"], s["name"]) for c, s in spaces], [("added", "sp1", "alpha"), ("added", "sp2", "beta")])

    def test_space_renamed(self):
        hc = FakeHc(
            [doc([space("sp1", "alpha", "/work/alpha")]), doc([space("sp1", "crew", "/work/alpha")])],
            [{"type": "doc", "data": {"name": "herdr-app", "version": 2}}],
        )
        spaces, _ = drive(hc)
        self.assertEqual(spaces[1][0], "renamed")
        self.assertEqual(spaces[1][1], view("sp1", "crew", "/work/alpha"))

    def test_space_removed(self):
        hc = FakeHc(
            [doc([space("sp1", "alpha"), space("sp2", "beta")]), doc([space("sp1", "alpha")])],
            [{"type": "doc", "data": {"name": "herdr-app", "version": 2}}],
        )
        spaces, _ = drive(hc)
        self.assertEqual([(c, s["id"], s["name"]) for c, s in spaces],
                         [("added", "sp1", "alpha"), ("added", "sp2", "beta"), ("removed", "sp2", "beta")])

    def test_agent_joins_and_leaves_through_labels(self):
        labels = {"peerlink": "1", "peerlink.agent": "ada", "herdr.space": "sp1"}
        hc = FakeHc([doc([])], [
            {"type": "labels", "terminal": "t7", "data": {"labels": labels, "record": {"address": "t7", "labels": labels}}},
            {"type": "labels", "terminal": "t7", "data": {"labels": {"herdr.space": "sp1"}}},
        ])
        _, agents = drive(hc)
        self.assertEqual([(c, a["id"], a["name"]) for c, a in agents], [("joined", "t7", "ada"), ("left", "t7", "ada")])

    def test_other_doc_names_are_ignored(self):
        hc = FakeHc(
            [doc([space("sp1", "alpha")])],
            [{"type": "doc", "data": {"name": "herdr-app-other", "version": 9}}],
        )
        spaces, _ = drive(hc)
        self.assertEqual([c for c in hc.calls if c[0] == "doc.get"], [DOC_GET])
        self.assertEqual([c for c, _ in spaces], ["added"])

    def test_herdr_first_is_off_by_default(self):
        self.assertIs(d.DEFAULT_CONFIG["herdr_first"], False)
        keys = list(d.DEFAULT_CONFIG)
        self.assertEqual(keys[keys.index("use_herdr") + 1], "herdr_first")
        done = mock.Mock(returncode=1, stdout="")
        with patched("find_hc", return_value="/hc"), \
                mock.patch.object(d.subprocess, "run", return_value=done) as run:
            with mock.patch.dict(d.config, {"herdr_first": False}):
                self.assertEqual(d.hc_terminal("t1"), {})
                self.assertEqual(d.hc_app_space("/hc", "/work"), "")
                self.assertTrue(run.called)
            run.reset_mock()
            with mock.patch.dict(d.config, {"herdr_first": True}):
                # the stream carries no pids, so lookups by hc get/ls still run with the flag on
                d.hc_terminal("t1")
                d.hc_app_space("/hc", "/work", 4)
                self.assertEqual(run.call_count, 2)

    def test_a_terminal_never_seen_doesnt_leave(self):
        hc = FakeHc([{"spaces": []}], [{"type": "labels", "data": {"address": "t9", "labels": {}}}])
        agents = []
        herdr_adapter.HerdrAdapter(hc, on_agent=lambda c, a: agents.append((c, a["id"]))).run()
        self.assertEqual(agents, [])

    def test_presence_is_recorded_only_while_the_flag_is_on(self):
        try:
            with mock.patch.dict(d.config, {"herdr_first": True}):
                d.note_herdr_space("added", view("sp1", "alpha"))
                d.note_herdr_agent("joined", {"id": "t1", "name": "ada", "space": "sp1", "labels": {}})
                self.assertEqual(d.herdr_spaces["sp1"]["name"], "alpha")
                self.assertEqual(d.herdr_agents["t1"]["name"], "ada")
                d.note_herdr_space("renamed", view("sp1", "crew"))
                self.assertEqual(d.herdr_spaces["sp1"]["name"], "crew")
                d.note_herdr_space("removed", view("sp1", "crew"))
                d.note_herdr_agent("left", {"id": "t1", "name": "ada"})
                self.assertNotIn("sp1", d.herdr_spaces)
                self.assertNotIn("t1", d.herdr_agents)
            with mock.patch.dict(d.config, {"herdr_first": False}):
                d.note_herdr_space("added", view("sp9", "nope"))
                self.assertNotIn("sp9", d.herdr_spaces)
        finally:
            d.herdr_spaces.pop("sp1", None)
            d.herdr_spaces.pop("sp9", None)
            d.herdr_agents.pop("t1", None)


if __name__ == "__main__":
    unittest.main()


class DocAndTabsTest(unittest.TestCase):
    def test_on_doc_gets_each_document(self):
        first = {"spaces": [space("sp1", "alpha")]}
        hc = FakeHc([{"name": "herdr-app", "version": 1, "doc": first}, {"name": "herdr-app", "version": 2, "doc": {"spaces": []}}],
                    [{"type": "doc", "data": {"name": "herdr-app", "version": 2}}])
        docs, causes = [], []
        herdr_adapter.HerdrAdapter(hc, on_doc=lambda doc, cause: (docs.append(doc), causes.append(cause))).run()
        self.assertEqual(docs, [first, {"spaces": []}])
        self.assertEqual(causes[0], "snapshot")
        self.assertIn('"type": "doc"', causes[1])  # the event that made it read again, for the log

    def test_tabs_in_layout_order(self):
        split = {"id": "tb1", "name": " fix ", "root": {"type": "row", "children": [
            {"type": "column", "children": [{"type": "block", "id": "p1", "name": "planner", "content": {"terminal": "t1"}},
                                            {"type": "block", "id": "p2", "content": {"terminal": "t2"}}]},
            {"type": "block", "id": "p3", "content": {"mod": "files"}},
            {"type": "block", "id": "p4", "content": {"terminal": "t4"}}]}}
        got = herdr_adapter.tabs_of({"spaces": [{"id": "sp1", "tabs": [split, {"id": "tb2", "root": {}}]}]})
        self.assertEqual(got, [
            {"space": "sp1", "tab": "tb1", "name": "fix", "panes": [
                {"pane": "p1", "name": "planner", "terminal": "t1"}, {"pane": "p2", "name": "", "terminal": "t2"},
                {"pane": "p4", "name": "", "terminal": "t4"}]},
            {"space": "sp1", "tab": "tb2", "name": "", "panes": []}])
