"""Install herdr mods: runs the mods folder's own installer (installer/install.py, herdr-mods 0.11+), whose tests cover
what it copies; peerlink saves the folder, passes --pull, reports what the installer says, and works only from your
browser. Versions: what's installed, what herdr loaded, and what the mods folder has."""
import json
import os
import subprocess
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


# A stand-in for herdr-mods' installer: records how it was run, then answers like the real one (--json).
FAKE_INSTALLER = r"""
import json, os, sys
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ran.json"), "w") as f:
    json.dump({"argv": sys.argv[1:], "app": os.environ.get("HERDR_APP_HOME")}, f)
mode = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "mode")).read().strip()
if mode == "ok":
    print(json.dumps({"ok": True, "mods": ["work"], "copied": ["~/x"], "unchanged": 3, "version": "0.13.5", "behind": False,
                      "layout_upgrades": [], "layout_notes": [], "pull": {"pulled": False}}))
elif mode == "refused":
    print(json.dumps({"ok": False, "error": "the herdr app isn't set up here"}))
    sys.exit(3)
else:
    print("Traceback: boom", file=sys.stderr)
    sys.exit(1)
"""


class ModsFolder(unittest.TestCase):
    """A mods folder (a herdr-mods clone with a stand-in installer) and a herdr app, both temporary."""
    def setUp(self):
        base = tempfile.mkdtemp(prefix="herdr-mods-")
        self.src, self.app = os.path.join(base, "src"), os.path.join(base, "app")
        os.makedirs(os.path.join(self.app, "mods"))
        for target, value in ((os.environ, {"HERDR_APP_HOME": self.app}), (d.config, {"herdr_mods_source": ""})):
            p = unittest.mock.patch.dict(target, value)
            p.start()
            self.addCleanup(p.stop)
        p = unittest.mock.patch.object(d, "save_config", lambda: None)
        p.start()
        self.addCleanup(p.stop)
        write(os.path.join(self.src, "installer", "install.py"), FAKE_INSTALLER)
        self.mode("ok")

    def mode(self, m):
        write(os.path.join(self.src, "installer", "mode"), m)

    def ran(self):
        return json.loads(read(os.path.join(self.src, "installer", "ran.json")))


class InstallHerdrMods(ModsFolder):

    def test_runs_the_mods_own_installer_with_pull_and_saves_the_source(self):
        code, out = d.install_herdr_mods(self.src)
        self.assertEqual(code, 200)
        self.assertEqual(d.config["herdr_mods_source"], self.src)
        ran = self.ran()
        self.assertEqual(ran["argv"], ["--source", self.src, "--json", "--pull"])
        self.assertEqual(ran["app"], self.app)
        self.assertEqual((out["version"], out["copied"], out["clone_differs"]), ("0.13.5", ["~/x"], False))
        self.assertNotIn("ok", out)

    def test_runs_the_installer_with_the_console_python(self):
        seen = []
        real = subprocess.run
        with unittest.mock.patch.object(d, "console_python", lambda: sys.executable), \
                unittest.mock.patch.object(d.subprocess, "run", lambda args, **kw: seen.append(args) or real(args, **kw)):
            self.assertEqual(d.install_herdr_mods(self.src)[0], 200)
        self.assertEqual(seen[0][0], sys.executable)
        with unittest.mock.patch.object(d, "console_python", lambda: "C:\\py\\python.exe"), \
                unittest.mock.patch.object(d.subprocess, "run", lambda args, **kw: seen.append(args) or real([sys.executable, *args[1:]], **kw)):
            d.install_herdr_mods(self.src)
        self.assertEqual(seen[1][0], "C:\\py\\python.exe", "not the daemon's own (pythonw.exe on Windows)")

    def test_pull_anyway_and_no_pull(self):
        d.install_herdr_mods(self.src, pull_anyway=True)
        self.assertEqual(self.ran()["argv"][-1], "--pull-anyway")
        d.install_herdr_mods(self.src, pull=False)
        self.assertEqual(self.ran()["argv"], ["--source", self.src, "--json"])

    def test_refuses_without_a_source_or_an_installer(self):
        self.assertEqual(d.install_herdr_mods()[0], 400)
        self.assertEqual(d.install_herdr_mods(os.path.join(self.src, "nope"))[0], 400)
        old = tempfile.mkdtemp(prefix="old-herdr-mods-")
        code, out = d.install_herdr_mods(old)
        self.assertEqual(code, 400)
        self.assertIn("0.11", out["error"])

    def test_says_what_the_installer_said_when_it_refuses_or_fails(self):
        self.mode("refused")
        code, out = d.install_herdr_mods(self.src)
        self.assertEqual((code, out["error"]), (400, "the herdr app isn't set up here"))
        self.mode("crash")
        code, out = d.install_herdr_mods(self.src)
        self.assertEqual(code, 500)
        self.assertIn("boom", out["error"])


class Versions(ModsFolder):
    """The mods' installer records what it installed beside the mods; the herdr Spaces list records what herdr loaded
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

    def install(self, version="0.10.1", commit=None):
        d.config["herdr_mods_source"] = self.src
        write(os.path.join(self.app, "mods", "peerlink-version.json"),
              json.dumps({"version": version, "commit": (commit or self.A)[:12], "source": self.src}))

    def test_a_detached_checkout_still_has_a_commit(self):
        write(os.path.join(self.src, ".git", "HEAD"), self.B + "\n")
        self.assertEqual(d.herdr_layouts.head_commit(self.src), self.B[:12])
        self.assertEqual(d.herdr_layouts.head_commit(tempfile.mkdtemp(prefix="no-git-")), "")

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
