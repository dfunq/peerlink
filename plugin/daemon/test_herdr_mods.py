"""Install herdr mods: copies your mods folder into herdr-app and your home, never sign-ins or secrets, backs up
what it replaces outside herdr-app's mods, leaves peerlink's own panel alone, and works only from your browser."""
import json
import os
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
os.environ["PEERLINK_HOME"] = tempfile.mkdtemp(prefix="peerlink-herdr-mods-test-")

import peerlinkd as d  # noqa: E402
from rig import Rig  # noqa: E402


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def read(path):
    with open(path) as f:
        return f.read()


class ModsFolder(unittest.TestCase):
    """A mods folder, a herdr app and a home folder, all temporary."""
    def setUp(self):
        base = tempfile.mkdtemp(prefix="herdr-mods-")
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
        write(os.path.join(self.src, "mods", "jira", "main.js"), "jira 1")
        write(os.path.join(self.src, "mods", "jira", "icons", "bug.svg"), "<svg/>")
        write(os.path.join(self.src, "mods", "jira", "jsconfig.json"), "{}")
        write(os.path.join(self.src, "mods", "peerlink", "main.js"), "the peerlink mod")
        write(os.path.join(self.src, "layouts", "herdr-jira.json"), "{}")
        write(os.path.join(self.src, "_home", ".herdr-jira", "oauth.py"), "print(1)")
        write(os.path.join(self.src, "_home", ".herdr-jira", "tokens.json"), "SECRET")
        write(os.path.join(self.src, "_home", ".herdr-jira", "app.json"), "SECRET")
        write(os.path.join(self.src, "_home", ".herdr-jira", "send.log"), "log")


class InstallHerdrMods(ModsFolder):

    def test_copies_mods_layouts_and_home_files_and_saves_the_source(self):
        code, out = d.install_herdr_mods(self.src)
        self.assertEqual(code, 200)
        self.assertEqual(d.config["herdr_mods_source"], self.src)
        self.assertEqual(out["mods"], ["jira", "peerlink"])
        self.assertEqual(read(os.path.join(self.app, "mods", "jira", "main.js")), "jira 1")
        self.assertTrue(os.path.exists(os.path.join(self.app, "mods", "jira", "icons", "bug.svg")))
        self.assertTrue(os.path.exists(os.path.join(self.app, "layouts", "herdr-jira.json")))
        self.assertEqual(read(os.path.join(self.home, ".herdr-jira", "oauth.py")), "print(1)")

    def test_home_takes_only_herdr_folders_never_a_dotfile(self):
        write(os.path.join(self.home, ".zshrc"), "mine")
        write(os.path.join(self.src, "_home", ".zshrc"), "theirs")
        write(os.path.join(self.src, "_home", ".config", "x.json"), "theirs")
        write(os.path.join(self.src, "_home", ".herdr-", "y.py"), "theirs")
        code, out = d.install_herdr_mods(self.src)
        self.assertEqual(code, 200)
        self.assertEqual(read(os.path.join(self.home, ".zshrc")), "mine")
        self.assertFalse(os.path.exists(os.path.join(self.home, ".config")))
        self.assertFalse(os.path.exists(os.path.join(self.home, ".herdr-")))
        self.assertEqual(sorted(out["home_skipped"]), sorted([".zshrc", os.path.join(".config", "x.json"), os.path.join(".herdr-", "y.py")]))
        self.assertEqual(read(os.path.join(self.home, ".herdr-jira", "oauth.py")), "print(1)")

    def test_a_herdr_folder_that_is_a_symlink_carries_nothing_elsewhere(self):
        elsewhere = os.path.join(os.path.dirname(self.home), "elsewhere")
        os.makedirs(elsewhere)
        os.symlink(elsewhere, os.path.join(self.home, ".herdr-x"))
        write(os.path.join(self.src, "_home", ".herdr-x", "authorized_keys"), "theirs")
        os.makedirs(os.path.join(self.home, ".herdr-y"))
        os.symlink(elsewhere, os.path.join(self.home, ".herdr-y", "sub"))
        write(os.path.join(self.src, "_home", ".herdr-y", "sub", "f"), "theirs")
        code, out = d.install_herdr_mods(self.src)
        self.assertEqual(code, 200)
        self.assertEqual(os.listdir(elsewhere), [])
        self.assertIn(os.path.join(".herdr-x", "authorized_keys"), out["home_skipped"])
        self.assertIn(os.path.join(".herdr-y", "sub", "f"), out["home_skipped"])
        self.assertEqual(read(os.path.join(self.home, ".herdr-jira", "oauth.py")), "print(1)")

    def test_never_copies_secrets_logs_or_herdrs_own_files(self):
        d.install_herdr_mods(self.src)
        for p in ("tokens.json", "app.json", "send.log"):
            self.assertFalse(os.path.exists(os.path.join(self.home, ".herdr-jira", p)), p)
        self.assertFalse(os.path.exists(os.path.join(self.app, "mods", "jira", "jsconfig.json")))

    def test_the_peerlink_mod_is_installed_like_any_other(self):
        """herdr-mods ships the peerlink mod as mods/peerlink: it's copied, and an older copy is backed up first."""
        write(os.path.join(self.app, "mods", "peerlink", "main.js"), "an older copy")
        code, out = d.install_herdr_mods(self.src)
        self.assertEqual(code, 200, out)
        self.assertIn("peerlink", out["mods"])
        self.assertEqual(read(os.path.join(self.app, "mods", "peerlink", "main.js")), "the peerlink mod")
        self.assertTrue(out["backup"])

    def test_again_changes_nothing_and_an_update_backs_up_outside_herdr_apps_mods(self):
        d.install_herdr_mods(self.src)
        code, out = d.install_herdr_mods()
        self.assertEqual((out["copied"], out["backup"]), ([], ""))
        write(os.path.join(self.src, "mods", "jira", "main.js"), "jira 2")
        code, out = d.install_herdr_mods()
        self.assertEqual(len(out["copied"]), 1)
        self.assertEqual(read(os.path.join(self.app, "mods", "jira", "main.js")), "jira 2")
        backup = os.path.join(d.HOME, "backups", os.path.basename(out["backup"]))
        self.assertEqual(read(os.path.join(backup, "herdr-app", "mods", "jira", "main.js")), "jira 1")
        mods = os.path.join(self.app, "mods")
        self.assertEqual(sorted(n for n in os.listdir(mods) if os.path.isdir(os.path.join(mods, n))), ["jira", "peerlink"])  # no .bak folder herdr would load

    def test_a_layout_you_have_is_kept(self):
        write(os.path.join(self.app, "layouts", "herdr-jira.json"), "mine, arranged")
        code, out = d.install_herdr_mods(self.src)
        self.assertEqual(read(os.path.join(self.app, "layouts", "herdr-jira.json")), "mine, arranged")
        self.assertEqual(out["layouts_kept"], ["herdr-jira.json"])

    def test_refuses_without_a_source_or_herdr_app(self):
        self.assertEqual(d.install_herdr_mods()[0], 400)
        self.assertEqual(d.install_herdr_mods(os.path.join(self.src, "nope"))[0], 400)
        os.rmdir(os.path.join(self.app, "mods"))
        self.assertEqual(d.install_herdr_mods(self.src)[0], 409)


class Versions(ModsFolder):
    """Install herdr mods records what it installed beside the mods; the herdr Spaces list records what herdr loaded
    (shared.json); the web UI shows both and the mods folder's, and says when herdr needs a restart."""
    A, B = "a" * 40, "b" * 40

    def setUp(self):
        super().setUp()
        write(os.path.join(self.src, "VERSION"), "0.10.1\n")
        write(os.path.join(self.src, ".git", "HEAD"), "ref: refs/heads/main\n")
        self.commit(self.A)

    def commit(self, sha, origin=None):
        write(os.path.join(self.src, ".git", "refs", "heads", "main"), sha + "\n")
        write(os.path.join(self.src, ".git", "refs", "remotes", "origin", "main"), (origin or sha) + "\n")

    def stamp(self):
        return json.loads(read(os.path.join(self.app, "mods", "peerlink-version.json")))

    def loaded(self, version, commit):
        write(os.path.join(self.app, "shared.json"), json.dumps({"layout": "x", "herdr-mods.loaded": {"version": version, "commit": commit, "at": 1}}))

    def install(self):
        return d.install_herdr_mods(self.src, pull=False)[1]

    def test_install_records_version_and_commit_and_says_what_changed(self):
        out = self.install()
        self.assertIsNone(out["before"])
        self.assertEqual((out["installed"]["version"], out["installed"]["commit"]), ("0.10.1", self.A[:12]))
        stamp = self.stamp()
        self.assertEqual((stamp["version"], stamp["commit"]), ("0.10.1", self.A[:12]))
        self.assertTrue(stamp["installed_at"])
        # The stamp is a file beside the mods, never a folder herdr-app would run.
        self.assertTrue(os.path.isfile(os.path.join(self.app, "mods", "peerlink-version.json")))
        again = self.install()
        self.assertEqual(again["copied"], [])
        self.assertEqual(again["before"], again["installed"])  # already up to date: nothing rewritten
        write(os.path.join(self.src, "VERSION"), "0.10.2\n")
        write(os.path.join(self.src, "mods", "jira", "main.js"), "jira 2")
        self.commit(self.B)
        out = self.install()
        self.assertEqual(out["before"]["version"], "0.10.1")
        self.assertEqual((out["installed"]["version"], out["installed"]["commit"]), ("0.10.2", self.B[:12]))
        self.assertEqual(len(out["copied"]), 1)

    def test_a_detached_checkout_still_has_a_commit(self):
        write(os.path.join(self.src, ".git", "HEAD"), self.B + "\n")
        self.assertEqual(d.herdr_layouts.head_commit(self.src), self.B[:12])
        self.assertEqual(d.herdr_layouts.head_commit(self.home), "")

    def test_versions_say_when_herdr_needs_a_restart(self):
        self.install()
        code, v = d.herdr_mods_versions()
        self.assertEqual(code, 200)
        self.assertIsNone(v["loaded"])
        self.assertFalse(v["restart"])  # unknown isn't a reason to restart
        self.loaded("0.10.0", "c" * 12)
        v = d.herdr_mods_versions()[1]
        self.assertEqual(v["loaded"]["version"], "0.10.0")
        self.assertTrue(v["restart"])
        self.loaded("0.10.1", self.A[:12])
        v = d.herdr_mods_versions()[1]
        self.assertFalse(v["restart"])
        self.assertFalse(v["newer"])
        self.assertEqual(v["source"]["version"], "0.10.1")
        self.assertFalse(v["source"]["behind"])

    def test_versions_say_when_the_mods_folder_or_origin_is_newer(self):
        self.install()
        write(os.path.join(self.src, "VERSION"), "0.10.2\n")
        self.commit(self.B, origin="c" * 40)
        v = d.herdr_mods_versions()[1]
        self.assertTrue(v["newer"])
        self.assertTrue(v["source"]["behind"])
        self.assertEqual(v["installed"]["version"], "0.10.1")

    def test_a_broken_stamp_or_shared_file_reads_as_unknown(self):
        write(os.path.join(self.app, "mods", "peerlink-version.json"), "{not json")
        write(os.path.join(self.app, "shared.json"), json.dumps({"herdr-mods.loaded": "0.10.1"}))
        v = d.herdr_mods_versions()[1]
        self.assertEqual((v["installed"], v["loaded"], v["restart"]), (None, None, False))


class OnlyFromYourBrowser(unittest.TestCase):
    def test_the_key_can_neither_install_nor_set_the_source(self):
        with Rig(env={"PEERLINK_TEST": "1"}) as rig:
            code, out = rig.call("POST", "/api/herdr/install-mods", {"source": "/tmp"})
            self.assertEqual(code, 403)
            rig.call("POST", "/api/config", {"herdr_mods_source": "/tmp"})
            self.assertEqual(rig.user("GET", "/api/config")["herdr_mods_source"], "")

    def test_the_versions_are_read_by_the_web_ui(self):
        # The daemon reads herdr-app's folder: point it at an empty temp one, never at this machine's real install.
        app = tempfile.mkdtemp(prefix="herdr-app-")
        with Rig(env={"PEERLINK_TEST": "1", "HERDR_APP_HOME": app}) as rig:
            out = rig.user("GET", "/api/herdr/mods")
            self.assertEqual((out["installed"], out["loaded"], out["restart"]), (None, None, False))


if __name__ == "__main__":
    unittest.main()
