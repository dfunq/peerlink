"""Layout upgrades: Install herdr mods applies the steps in layouts/upgrades.json to a layout you already have, once
each, after a backup; it leaves a block you moved where it is, skips a step whose anchor is gone, and never runs code
from the mods folder."""
import json
import os
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
os.environ["PEERLINK_HOME"] = tempfile.mkdtemp(prefix="peerlink-herdr-layouts-test-")

import herdr_layouts as hl  # noqa: E402
import peerlinkd as d  # noqa: E402

GIT_SIDE = {"id": "side-git", "type": "block", "content": {"mod": "git"}, "size": {"px": 440}, "hidden": True}
STEPS = [
    {"name": "git-side: drop changes", "op": "remove", "id": "changes"},
    {"name": "git-side: add", "op": "insert", "parent": "root", "before": "work-panel", "block": GIT_SIDE},
    {"name": "sysmon-top: option", "op": "option", "key": "system_monitor", "value": {"kind": "switch", "default": True}},
    {"name": "sysmon-top: add", "op": "insert", "parent": "sidebar", "after": "brand",
     "block": {"id": "sysmon-top", "type": "block", "content": {"mod": "sysmon"}}},
]


def old_layout():
    return {"id": "root", "type": "row", "options": {}, "children": [
        {"id": "sidebar", "type": "column", "children": [{"id": "brand"}, {"id": "spaces"}]},
        {"id": "work", "type": "column", "children": [
            {"id": "panel-body", "type": "stack", "active": "changes", "children": [{"id": "changes"}, {"id": "files"}]}]},
        {"id": "work-panel", "type": "block"}]}


def ids(node):
    return [c.get("id") for c in node.get("children", [])]


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(data if isinstance(data, str) else json.dumps(data, indent=2))


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class Steps(unittest.TestCase):
    def test_each_step_and_running_them_again_changes_nothing(self):
        layout = old_layout()
        self.assertEqual([hl.apply_step(layout, s) for s in STEPS], ["applied"] * 4)
        self.assertEqual(ids(layout), ["sidebar", "work", "side-git", "work-panel"])
        self.assertEqual(ids(layout["children"][0]), ["brand", "sysmon-top", "spaces"])
        body = hl.find(layout, "panel-body")[0]
        self.assertEqual((ids(body), body["active"]), (["files"], "files"))
        self.assertIn("system_monitor", layout["options"])
        before = json.dumps(layout)
        self.assertEqual([hl.apply_step(layout, s) for s in STEPS], ["already"] * 4)
        self.assertEqual(json.dumps(layout), before)

    def test_a_block_you_moved_stays_where_you_put_it(self):
        layout = old_layout()
        layout["children"][0]["children"].append(dict(GIT_SIDE))  # side-git already, in the sidebar
        self.assertEqual(hl.apply_step(layout, STEPS[1]), "already")
        self.assertEqual(ids(layout), ["sidebar", "work", "work-panel"])

    def test_an_option_you_have_is_not_replaced(self):
        layout = old_layout()
        layout["options"]["system_monitor"] = {"mine": 1}
        self.assertEqual(hl.apply_step(layout, STEPS[2]), "already")
        self.assertEqual(layout["options"]["system_monitor"], {"mine": 1})

    def test_move_puts_a_block_under_another_parent(self):
        layout = old_layout()
        layout["children"][1]["children"].insert(0, {"id": "header"})
        steps = [
            {"name": "row", "op": "insert", "parent": "work", "after": "header",
             "block": {"id": "work-main", "type": "row", "children": []}},
            {"name": "body", "op": "move", "id": "panel-body", "from": "work", "parent": "work-main"},
            {"name": "bar", "op": "move", "id": "work-panel", "from": "root", "parent": "work-main", "after": "panel-body"}]
        self.assertEqual([hl.apply_step(layout, s) for s in steps], ["applied"] * 3)
        self.assertEqual(ids(layout), ["sidebar", "work"])
        self.assertEqual(ids(hl.find(layout, "work")[0]), ["header", "work-main"])
        self.assertEqual(ids(hl.find(layout, "work-main")[0]), ["panel-body", "work-panel"])
        before = json.dumps(layout)
        self.assertEqual([hl.apply_step(layout, s) for s in steps], ["already"] * 3)
        self.assertEqual(json.dumps(layout), before)

    def test_move_leaves_a_block_you_put_elsewhere(self):
        layout = old_layout()
        bar = layout["children"].pop()
        layout["children"][0]["children"].append(bar)  # work-panel in the sidebar
        step = {"name": "bar", "op": "move", "id": "work-panel", "from": "root", "parent": "work"}
        self.assertEqual(hl.apply_step(layout, step), "already")
        self.assertEqual(ids(layout["children"][0]), ["brand", "spaces", "work-panel"])

    def test_move_out_of_a_stack_shows_its_next_block(self):
        layout = old_layout()
        step = {"name": "c", "op": "move", "id": "changes", "from": "panel-body", "parent": "root", "before": "work-panel"}
        self.assertEqual(hl.apply_step(layout, step), "applied")
        body = hl.find(layout, "panel-body")[0]
        self.assertEqual((ids(body), body["active"]), (["files"], "files"))
        self.assertEqual(ids(layout), ["sidebar", "work", "changes", "work-panel"])

    def test_move_skips_a_missing_parent_or_sibling_or_a_parent_inside_it(self):
        for step in ({"name": "a", "op": "move", "id": "work-panel", "from": "root", "parent": "nowhere"},
                     {"name": "b", "op": "move", "id": "work-panel", "from": "root", "parent": "work", "before": "nope"},
                     {"name": "c", "op": "move", "id": "work", "from": "root", "parent": "panel-body"}):
            layout = old_layout()
            before = json.dumps(layout)
            self.assertEqual(hl.apply_step(layout, step)[0], "skipped", step["name"])
            self.assertEqual(json.dumps(layout), before, step["name"])
        layout = old_layout()
        self.assertEqual(hl.apply_step(layout, {"name": "d", "op": "move", "id": "gone", "from": "root", "parent": "work"}),
                         "already")

    def test_a_missing_anchor_skips_with_a_note(self):
        layout = old_layout()
        layout["children"].pop()  # no work-panel
        result = hl.apply_step(layout, STEPS[1])
        self.assertEqual(result[0], "skipped")
        self.assertIn("work-panel", result[1])
        self.assertEqual(hl.apply_step(layout, dict(STEPS[3], parent="nope"))[0], "skipped")
        self.assertEqual(hl.apply_step(layout, {"name": "x", "op": "exec"})[0], "skipped")
        self.assertEqual(hl.apply_step(layout, {"name": "x", "op": "remove", "id": "root"})[0], "skipped")


class UpgradeLayouts(unittest.TestCase):
    def setUp(self):
        base = tempfile.mkdtemp(prefix="herdr-layouts-")
        self.src, self.layouts = os.path.join(base, "src"), os.path.join(base, "app", "layouts")
        self.record = os.path.join(base, "state", "upgrades.json")
        self.backups = []
        write(os.path.join(self.src, "layouts", "upgrades.json"), {"layouts": {"herdr-work.json": STEPS}})
        write(os.path.join(self.layouts, "herdr-work.json"), old_layout())

    def run_it(self):
        return hl.upgrade_layouts(self.src, self.layouts, self.record, self.backups.append)

    def test_applies_once_records_and_backs_up_first(self):
        out = self.run_it()
        self.assertEqual(len(out["ran"]), 4, out)
        self.assertEqual(self.backups, [os.path.join(self.layouts, "herdr-work.json")])
        self.assertEqual(load(self.record), {"herdr-work.json": [s["name"] for s in STEPS]})
        # You remove the git block afterwards: it stays removed.
        layout = load(os.path.join(self.layouts, "herdr-work.json"))
        layout["children"] = [c for c in layout["children"] if c["id"] != "side-git"]
        write(os.path.join(self.layouts, "herdr-work.json"), layout)
        self.backups.clear()
        self.assertEqual(self.run_it(), {"ran": [], "notes": []})
        self.assertEqual(self.backups, [])
        self.assertNotIn("side-git", ids(load(os.path.join(self.layouts, "herdr-work.json"))))

    def test_a_skipped_step_is_tried_again_next_time(self):
        layout = old_layout()
        layout["children"].pop()
        write(os.path.join(self.layouts, "herdr-work.json"), layout)
        out = self.run_it()
        self.assertEqual(len(out["ran"]), 3)
        self.assertTrue(any("work-panel" in n for n in out["notes"]))
        self.assertNotIn("git-side: add", load(self.record)["herdr-work.json"])
        layout = load(os.path.join(self.layouts, "herdr-work.json"))
        layout["children"].append({"id": "work-panel"})
        write(os.path.join(self.layouts, "herdr-work.json"), layout)
        self.assertEqual(self.run_it()["ran"], ["herdr-work.json: git-side: add"])

    def test_steps_already_there_are_recorded_without_a_write(self):
        layout = old_layout()
        for s in STEPS:
            hl.apply_step(layout, s)
        write(os.path.join(self.layouts, "herdr-work.json"), layout)
        self.assertEqual(self.run_it()["ran"], [])
        self.assertEqual(self.backups, [])
        self.assertEqual(len(load(self.record)["herdr-work.json"]), 4)

    def test_never_leaves_the_layouts_folder_and_leaves_a_broken_layout_alone(self):
        write(os.path.join(self.src, "layouts", "upgrades.json"),
              {"layouts": {"../evil.json": STEPS, "sub/x.json": STEPS, "herdr-work.json": STEPS}})
        write(os.path.join(self.layouts, "herdr-work.json"), "{not json")
        out = self.run_it()
        self.assertEqual(out["ran"], [])
        self.assertTrue(any("can't be read" in n for n in out["notes"]))
        with open(os.path.join(self.layouts, "herdr-work.json")) as f:
            self.assertEqual(f.read(), "{not json")
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.layouts), "evil.json")))

    def test_a_bad_upgrades_file_is_a_note(self):
        write(os.path.join(self.src, "layouts", "upgrades.json"), "nope")
        out = self.run_it()
        self.assertEqual(out["ran"], [])
        self.assertIn("upgrades.json", out["notes"][0])

    def test_windows_paths(self):
        """On Windows, paths join with backslashes and the layout keeps \\n line endings."""
        import ntpath
        with unittest.mock.patch.object(hl.os, "path", ntpath):
            self.assertEqual(hl.os.path.join("C:\\Users\\x\\herdr-mods", *hl.UPGRADES.split("/")),
                             "C:\\Users\\x\\herdr-mods\\layouts\\upgrades.json")
        self.run_it()
        with open(os.path.join(self.layouts, "herdr-work.json"), "rb") as f:
            self.assertNotIn(b"\r\n", f.read())


class CloneState(unittest.TestCase):
    def setUp(self):
        self.src = tempfile.mkdtemp(prefix="herdr-clone-")
        write(os.path.join(self.src, "VERSION"), "1.2.3\n")
        write(os.path.join(self.src, ".git", "HEAD"), "ref: refs/heads/main\n")
        write(os.path.join(self.src, ".git", "refs", "heads", "main"), "a" * 40 + "\n")

    def test_version_and_where_the_clone_is(self):
        self.assertEqual(hl.source_version(self.src), "1.2.3")
        self.assertIsNone(hl.clone_state(self.src))  # never fetched: can't tell
        write(os.path.join(self.src, ".git", "packed-refs"), "# pack-refs\n" + "b" * 40 + " refs/remotes/origin/main\n")
        self.assertEqual(hl.clone_state(self.src), {"branch": "main", "head": "a" * 12, "origin": "b" * 12})

    def test_a_worktree_reads_refs_from_its_main_repository(self):
        wt = tempfile.mkdtemp(prefix="herdr-wt-")
        gd = os.path.join(self.src, ".git", "worktrees", "w")
        write(os.path.join(wt, ".git"), f"gitdir: {gd}\n")
        write(os.path.join(gd, "HEAD"), "ref: refs/heads/main\n")
        write(os.path.join(gd, "commondir"), "../..\n")
        write(os.path.join(self.src, ".git", "refs", "remotes", "origin", "main"), "a" * 40 + "\n")
        self.assertEqual(hl.clone_state(wt), {"branch": "main", "head": "a" * 12, "origin": "a" * 12})


class Install(unittest.TestCase):
    """Through Install herdr mods: the upgrade runs, is backed up with the rest, and the source version is reported."""

    def setUp(self):
        base = tempfile.mkdtemp(prefix="herdr-install-")
        self.src, self.app, self.home = (os.path.join(base, x) for x in ("src", "app", "home"))
        os.makedirs(os.path.join(self.app, "mods"))
        os.makedirs(self.home)
        for target, value in ((os.environ, {"HERDR_APP_HOME": self.app, "HOME": self.home, "USERPROFILE": self.home}),
                              (d.config, {"herdr_mods_source": ""})):
            p = unittest.mock.patch.dict(target, value)
            p.start()
            self.addCleanup(p.stop)
        p = unittest.mock.patch.object(d, "save_config", lambda: None)
        p.start()
        self.addCleanup(p.stop)
        try:
            os.remove(os.path.join(d.HOME, "herdr-layout-upgrades.json"))
        except FileNotFoundError:
            pass
        write(os.path.join(self.src, "VERSION"), "0.9.2\n")
        write(os.path.join(self.src, "mods", "git", "main.js"), "git")
        write(os.path.join(self.src, "layouts", "herdr-work.json"), old_layout())
        write(os.path.join(self.src, "layouts", "upgrades.json"), {"layouts": {"herdr-work.json": STEPS}})
        write(os.path.join(self.app, "layouts", "herdr-work.json"), old_layout())

    def test_an_existing_layout_is_upgraded_and_backed_up(self):
        code, out = d.install_herdr_mods(self.src)
        self.assertEqual(code, 200, out)
        self.assertEqual(out["layouts_kept"], ["herdr-work.json"])
        self.assertEqual(len(out["layout_upgrades"]), 4)
        self.assertEqual(out["version"], "0.9.2")
        self.assertIn("side-git", ids(load(os.path.join(self.app, "layouts", "herdr-work.json"))))
        backup = os.path.join(d.HOME, "backups", os.path.basename(out["backup"]), "herdr-app", "layouts", "herdr-work.json")
        self.assertEqual(load(backup), old_layout())
        self.assertFalse(os.path.exists(os.path.join(self.app, "layouts", "upgrades.json")))  # not a layout
        code, out = d.install_herdr_mods()
        self.assertEqual((out["layout_upgrades"], out["backup"]), ([], ""))


if __name__ == "__main__":
    unittest.main()


class OptionReplace(unittest.TestCase):
    def test_replace_swaps_an_option_the_layout_has(self):
        layout = {"options": {"m": {"label": "old"}}, "children": []}
        self.assertEqual(hl.apply_step(layout, {"name": "a", "op": "option", "key": "m", "value": {"label": "new"}}), "already")
        self.assertEqual(hl.apply_step(layout, {"name": "b", "op": "option", "key": "m", "value": {"label": "new"}, "replace": True}), "applied")
        self.assertEqual(layout["options"]["m"]["label"], "new")
