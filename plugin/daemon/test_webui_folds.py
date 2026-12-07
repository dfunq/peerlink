"""The Agents page's folded spaces and machine filter: the page's own fold-state block, run in node against a stand-in
for the browser's localStorage. Skipped where node isn't installed."""
import testdirs  # noqa: F401  (first: temp folders and the launch guard)

import json
import shutil
import subprocess
import unittest

from webui import UI_HTML

NODE = shutil.which("node")


def block():
    begin, end = UI_HTML.index("// fold-state:begin"), UI_HTML.index("// fold-state:end")
    return UI_HTML[begin:end]


def run(script, store=None):
    """Run script after the page's fold-state block, with localStorage holding store; return what it prints (JSON)."""
    prelude = ("const store=new Map(Object.entries(%s));"
               "globalThis.localStorage={getItem:k=>store.has(k)?store.get(k):null,setItem:(k,v)=>store.set(k,String(v)),"
               "removeItem:k=>store.delete(k)};\n" % json.dumps(store or {}))
    out = subprocess.run([NODE, "-e", prelude + block() + "\n" + script], capture_output=True, text=True, timeout=30)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


@unittest.skipUnless(NODE, "node is not installed")
class Folds(unittest.TestCase):
    def test_a_space_folds_and_opens_again_and_the_browser_keeps_it(self):
        got = run("const a=toggleFold('space:tools'),b=loadFolds(),saved=localStorage.getItem(FOLD_KEY),c=toggleFold('space:tools');"
                  "console.log(JSON.stringify([a,b,saved,c,loadFolds(),localStorage.getItem(FOLD_KEY)]))")
        self.assertEqual(got, [True, {"space:tools": 1}, '{"space:tools":1}', False, {}, None])

    def test_what_is_folded_survives_a_reload(self):
        """A reload reads what the last page saved, and spaces fold one by one, by name."""
        got = run("console.log(JSON.stringify([loadFolds(),toggleFold('space:qa'),loadFolds()]))",
                  {"peerlink.collapsed": '{"space:tools":1,"machine:@hostb":1}'})
        self.assertEqual(got, [{"space:tools": 1, "machine:@hostb": 1}, True, {"space:tools": 1, "machine:@hostb": 1, "space:qa": 1}])

    def test_collapse_all_and_expand_all(self):
        got = run("setFolds(['space:a','space:b'],true);const all=loadFolds();setFolds(Object.keys(loadFolds()),false);"
                  "console.log(JSON.stringify([all,loadFolds()]))", {"peerlink.collapsed": '{"machine:here":1}'})
        self.assertEqual(got, [{"machine:here": 1, "space:a": 1, "space:b": 1}, {}])

    def test_a_broken_or_missing_store_folds_nothing(self):
        for saved in ("not json", "[1,2]", "null", "7"):
            self.assertEqual(run("console.log(JSON.stringify(loadFolds()))", {"peerlink.collapsed": saved}), {}, saved)
        # A private window whose storage throws: nothing is folded, and folding doesn't break the page.
        got = run("globalThis.localStorage={getItem(){throw new Error('denied')},setItem(){throw new Error('denied')},removeItem(){}};"
                  "console.log(JSON.stringify([loadFolds(),toggleFold('space:x')]))")
        self.assertEqual(got, [{}, True])


@unittest.skipUnless(NODE, "node is not installed")
class Machines(unittest.TestCase):
    PEERS = [{"name": "a", "host": "alpha"}, {"name": "b", "host": "bravo", "remote": "http://bravo:7899"},
             {"name": "c", "host": "charlie", "remote": "http://charlie:7899"}, {"name": "d", "host": "bravo", "remote": "http://bravo:7899"}]

    def machines(self, peers):
        return run("console.log(JSON.stringify(machinesOf(%s,'alpha')))" % json.dumps(peers))

    def test_this_machine_first_then_the_others_by_name(self):
        got = self.machines(self.PEERS)
        self.assertEqual([(m["host"], m["local"], [p["name"] for p in m["peers"]]) for m in got],
                         [("alpha", True, ["a"]), ("bravo", False, ["b", "d"]), ("charlie", False, ["c"])])

    def test_this_machine_shows_with_no_agent_of_its_own(self):
        got = self.machines(self.PEERS[1:2])
        self.assertEqual([(m["host"], m["local"], len(m["peers"])) for m in got], [("alpha", True, 0), ("bravo", False, 1)])

    def test_another_machine_with_this_machines_name_is_still_another_machine(self):
        got = self.machines([{"name": "a", "host": "alpha"}, {"name": "z", "host": "alpha", "remote": "http://10.0.0.2:7899"}])
        self.assertEqual([(m["host"], m["local"]) for m in got], [("alpha", True), ("alpha", False)])

    def filtered(self, want, peers):
        return run("const ms=machinesOf(%s,'alpha'),f=machineFilter(%s,ms);console.log(JSON.stringify([f,ms.filter(m=>machineShows(m,f)).map(m=>m.host)]))"
                   % (json.dumps(peers), json.dumps(want)))

    def test_the_filter_picks_machines(self):
        self.assertEqual(self.filtered("all", self.PEERS), ["all", ["alpha", "bravo", "charlie"]])
        self.assertEqual(self.filtered("here", self.PEERS), ["here", ["alpha"]])
        self.assertEqual(self.filtered("others", self.PEERS), ["others", ["bravo", "charlie"]])
        self.assertEqual(self.filtered("host:charlie", self.PEERS), ["host:charlie", ["charlie"]])

    def test_a_filter_that_no_longer_fits_falls_back(self):
        # One machine: nothing to filter. A machine by name needs two others, and the machine must still be here.
        self.assertEqual(self.filtered("others", self.PEERS[:1]), ["all", ["alpha"]])
        self.assertEqual(self.filtered("host:bravo", self.PEERS[:2]), ["others", ["bravo"]])
        self.assertEqual(self.filtered("host:delta", self.PEERS), ["others", ["bravo", "charlie"]])
        self.assertEqual(self.filtered("junk", self.PEERS), ["all", ["alpha", "bravo", "charlie"]])
        self.assertEqual(self.filtered(None, self.PEERS), ["all", ["alpha", "bravo", "charlie"]])


class Page(unittest.TestCase):
    def test_the_agents_page_has_its_controls(self):
        for part in ('data-foldall="1"', 'data-foldall="0"', 'id="amachine"', 'aria-expanded="${open}"'):
            self.assertIn(part, UI_HTML)


if __name__ == "__main__":
    unittest.main()
