"""A test rig: the real daemon, in its own process on a temp home and a free port, and fake agents that talk to it
over HTTP the way the plugin does (register, heartbeat, ack, send). Scenarios in test_scenarios.py run on it, so a
change to identity, delivery or the daemon's layout is tried against several agents, a /clear and a restart, not
only against one function at a time.

    with Rig() as rig:
        lead, worker = rig.agent("lead", space="acme"), rig.agent("worker", space="acme")
        lead.send(to="worker", text="hello")
        assert worker.poll()[0]["text"] == "hello"
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
import weakref

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testdirs  # noqa: E402,F401  (temp folders under the run's root, and the launch guard)
DAEMON = os.path.join(HERE, "peerlinkd.py")


def end(proc):
    if proc.poll() is None:
        proc.kill()
    proc.wait()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Rig:
    """One daemon and the folders its agents live in. `env` overrides its environment; `config` is written to its
    config.json before it starts."""

    def __init__(self, config=None, env=None):
        self.home = tempfile.mkdtemp(prefix="peerlink-rig-")
        self.work = os.path.realpath(tempfile.mkdtemp(prefix="peerlink-rig-work-"))
        self.port = free_port()
        # The only claude this daemon can find: a stub that notes it ran and fails, so a test sees any real start.
        self.claude_runs = os.path.join(self.home, "claude-runs.log")
        self.claude = os.path.join(self.home, "claude")
        with open(self.claude, "w") as f:
            f.write(f'#!/bin/sh\necho "$@" >> "{self.claude_runs}"\nexit 1\n')
        os.chmod(self.claude, 0o755)
        # The terminal the tests run in (herdr, tmux) isn't the daemon's: hc and tmux would act on it.
        inherited = {k: v for k, v in os.environ.items() if k not in ("HC_TERMINAL_ID", "HC_SCOPE", "TMUX", "TMUX_PANE")}
        # What a spawn would start goes to a file, never to a real terminal. PEERLINK_NO_LAUNCH comes last, so no test's
        # env turns it off: with it the daemon starts no real claude, and finds hc only where PEERLINK_HC points.
        self.env = {**inherited, "PEERLINK_HOME": self.home, "PEERLINK_PORT": str(self.port), "PEERLINK_REDELIVER_S": "1",
                    "PYTHONUNBUFFERED": "1", "PEERLINK_TEST": "1", "PEERLINK_CLAUDE": self.claude,
                    "PEERLINK_TEST_LAUNCH": os.path.join(self.home, "launched.jsonl"), **(env or {}), "PEERLINK_NO_LAUNCH": "1",
                    "PEERLINK_LAUNCH_GUARD": testdirs.ROOT}
        # Fast enough that a scenario doesn't wait on wall-clock defaults; nothing here is what a scenario is about.
        # No local_name: its sign-in links would need Bonjour to answer for a name every rig publishes and takes back.
        self.config = {"rate_limit_per_min": 1000, "wake_for": "needed", "peer_ttl_s": 30, "use_herdr": False, "local_name": "", **(config or {})}
        self.proc = self.cookie = None
        self.agents = []
        # Its folders go when the rig does, or when the test process ends, even if a test never left the `with`.
        self.sleepers = []  # the processes agents run as: each one's pid, as Claude Code's own
        self._cleanup = weakref.finalize(self, Rig._remove, self.sleepers, self.home, self.work)

    @staticmethod
    def _remove(sleepers, *folders):
        for p in sleepers:
            end(p)
        for f in folders:
            shutil.rmtree(f, ignore_errors=True)

    def sleeper(self):
        """A process for an agent to run as, so it registers with a pid that is alive until it quits, as a plugin does."""
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3600)"], stdin=subprocess.DEVNULL)
        self.sleepers.append(p)
        return p

    def __enter__(self):
        try:
            self.start()
        except BaseException:
            # A daemon that didn't answer may still be running, and __exit__ isn't called for a failed __enter__.
            self.stop()
            self._cleanup()
            raise
        return self

    def __exit__(self, *exc):
        self.stop()
        self._cleanup()

    # The daemon
    def start(self):
        path = os.path.join(self.home, "config.json")
        if not os.path.exists(path):
            with open(path, "w") as f:
                json.dump(self.config, f)
        self.log = open(os.path.join(self.home, "rig.log"), "a")
        self.proc = subprocess.Popen([sys.executable, "-X", "utf8", DAEMON, "serve"], env=self.env, stdout=self.log, stderr=self.log)
        for _ in range(100):
            if self.proc.poll() is not None:
                raise RuntimeError("the daemon exited: " + self.output())
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/health", timeout=1) as r:
                    json.loads(r.read())
                break
            except (OSError, ValueError):
                time.sleep(0.05)
        else:
            raise RuntimeError("the daemon didn't answer: " + self.output())
        with open(os.path.join(self.home, "key")) as f:
            self.key = f.read().strip()
        self.cookie = None

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None
        if getattr(self, "log", None):
            self.log.close()

    def restart(self):
        """Stop the daemon and start it again on the same home, as an update does. Agents register again themselves
        (poll does, on the daemon's 404), as the plugin does."""
        self.stop()
        self.start()

    def crash(self):
        """kill -9 the daemon, so nothing in memory is saved, and start it again on the same home."""
        self.proc.kill()
        self.proc.wait(5)
        self.proc = None
        self.log.close()
        self.start()

    def real_claude_runs(self):
        """Every time anything ran the claude this daemon was given (none, unless a launch slipped past its guard)."""
        try:
            with open(self.claude_runs) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def output(self):
        try:
            with open(os.path.join(self.home, "rig.log")) as f:
                return f.read()[-2000:]
        except OSError:
            return ""

    def call(self, method, path, body=None, user=False, token="", headers=None):
        """One request: as an agent's plugin (the key), or as the user in the browser (a signed-in session). `headers`
        go with it besides, such as a cookie beside the key."""
        headers = {"Content-Type": "application/json", "Host": f"127.0.0.1:{self.port}", **(headers or {})}
        if user:
            headers["Cookie"] = self.signed_in()
            if method != "GET":
                headers["Origin"] = f"http://127.0.0.1:{self.port}"  # as a browser sends it
        elif token:
            headers["X-Peerlink-Token"] = token  # another machine's daemon
        else:
            headers["X-Peerlink-Key"] = self.key
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method, headers=headers,
                                     data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as err:
            raw = err.read()
            try:
                return err.code, json.loads(raw or b"{}")
            except ValueError:
                return err.code, {"error": raw.decode(errors="replace")}

    def signed_in(self):
        if not self.cookie:
            _, link = self.call("POST", "/api/web/link", {})

            class Stay(urllib.request.HTTPRedirectHandler):
                def redirect_request(self, *a, **k):
                    return None
            try:
                r = urllib.request.build_opener(Stay).open(link["url"], timeout=10)
            except urllib.error.HTTPError as err:
                r = err
            self.cookie = (r.headers.get("Set-Cookie") or "").split(";")[0]
            if not self.cookie:
                raise RuntimeError("no session cookie from the sign-in link")
        return self.cookie

    def user(self, method, path, body=None):
        """What the user does in the web UI; returns the answer, raising on a refusal."""
        code, out = self.call(method, path, body, user=True)
        if code != 200:
            raise AssertionError(f"{method} {path} as the user: {code} {out}")
        return out

    # The agents
    def folder(self, name, space="", parent=""):
        """A folder for an agent, in `space` by a .peerlink file when one is named."""
        path = os.path.join(self.work, name)
        os.makedirs(path, exist_ok=True)
        if space:
            with open(os.path.join(path, ".peerlink"), "w") as f:
                f.write(f"space: {space}\n" + (f"parent: {parent}\n" if parent else ""))
        return path

    def agent(self, name, space="", parent="", folder=None, named=False, process=False):
        """process: it runs as a process of its own, as Claude Code does, and registers with that pid."""
        a = Agent(self, name, folder or self.folder(name, space, parent))
        a.process = process
        if named:  # one with a file, started as peerlink start <name> starts it
            d = os.path.join(self.home, "agents", name)
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "AGENT.md"), "w") as f:
                f.write(f"---\ncwd: {a.cwd}\nspace: {space}\n---\n")
            a.declares = name
        a.register()
        self.agents.append(a)
        return a

    def wait(self, check, what="the condition", timeout=5.0):
        """Poll until check() is truthy and return it; fail saying what never happened."""
        end = time.time() + timeout
        while time.time() < end:
            got = check()
            if got:
                return got
            time.sleep(0.05)
        raise AssertionError(f"timed out waiting for {what}\n{self.output()[-800:]}")


class Agent:
    """One Claude Code session's plugin, as the daemon sees it."""

    def __init__(self, rig, name, cwd):
        self.rig, self.name, self.cwd = rig, name, cwd
        self.sid = str(uuid.uuid4())
        self.seen = []      # every message that reached this agent, in order
        self.config = {}
        self.declares = None
        self.secret = ""    # what the daemon gave it to prove it's this session
        # The process it runs as (Claude Code's), for an agent made with process=True: its pid goes with every
        # registration. Without one, nothing says when its session ends, so its secret isn't kept through a daemon restart.
        self.proc = None
        self.process = False

    def register(self, succeeds=None, **extra):
        """extra: more of what a plugin sends, such as its session socket."""
        if self.process:
            if self.proc is None or self.proc.poll() is not None:
                self.proc = self.rig.sleeper()
            extra.setdefault("pid", self.proc.pid)
        code, out = self.rig.call("POST", "/api/sessions", {"id": self.sid, "name": self.name, "had_name": self.name if succeeds else None,
                                                             "cwd": self.cwd, "plugin": "rig", "succeeds": succeeds, "agent": self.declares,
                                                             "secret": self.secret, **extra})
        self.secret = out.get("secret", self.secret)
        if code != 200:
            raise AssertionError(f"{self.name} couldn't register: {code} {out}")
        self.name, self.config = out.get("name", self.name), out.get("config", {})
        return out

    def poll(self, ack=True, holding=()):
        """One heartbeat: the new messages (and any handed out again). Registers again when the daemon forgot it."""
        code, out = self.rig.call("POST", f"/api/sessions/{self.sid}/heartbeat", {"busy": False, "ack": [], "holding": list(holding), "secret": self.secret})
        if code == 404:
            self.register()
            code, out = self.rig.call("POST", f"/api/sessions/{self.sid}/heartbeat", {"busy": False, "ack": [], "holding": list(holding), "secret": self.secret})
        if code != 200:
            raise AssertionError(f"{self.name}'s heartbeat: {code} {out}")
        self.name, self.config = out.get("name", self.name), out.get("config", self.config)
        inbox = out.get("inbox", [])
        self.seen += inbox
        if ack and inbox:
            self.rig.call("POST", f"/api/sessions/{self.sid}/ack", {"ids": [m["id"] for m in inbox], "secret": self.secret})
        return inbox

    def texts(self):
        self.poll()
        return [m["text"] for m in self.seen]

    def expect(self, part, timeout=5.0):
        """Wait for a message containing `part`, and return it."""
        def found():
            self.poll()
            return next((m for m in self.seen if part in m["text"]), None)
        return self.rig.wait(found, f"{self.name} to get a message with {part!r}; it has {[m['text'][:60] for m in self.seen]}", timeout)

    def send(self, ok=True, **body):
        code, out = self.rig.call("POST", "/api/messages", {"from": self.sid, "from_name": self.name, "secret": self.secret, **body})
        if ok and code != 200:
            raise AssertionError(f"{self.name} couldn't send {body}: {code} {out}")
        return out if ok else (code, out)

    def quit(self):
        """Claude Code exits: the plugin says so on its way out."""
        self.rig.call("DELETE", f"/api/sessions/{self.sid}", {"secret": self.secret})
        if self.proc is not None:
            end(self.proc)

    def restart(self):
        """Claude Code quit and started again in the folder: a new session that says nothing of the old one but the
        name it had. Messages the old session never read wait for it."""
        self.quit()
        self.sid = str(uuid.uuid4())
        self.seen = []
        self.proc = self.rig.sleeper() if self.process else None
        code, out = self.rig.call("POST", "/api/sessions", {"id": self.sid, "name": os.path.basename(self.cwd), "had_name": self.name,
                                                             "cwd": self.cwd, "plugin": "rig", "agent": self.declares, "secret": "",
                                                             **({"pid": self.proc.pid} if self.proc else {})})
        self.secret = out.get("secret", "")
        if code != 200:
            raise AssertionError(f"{self.name} couldn't register: {code} {out}")
        self.name, self.config = out.get("name", self.name), out.get("config", {})
        return out

    def summary(self, text):
        self.rig.call("POST", f"/api/sessions/{self.sid}/heartbeat", {"busy": False, "summary": text, "summary_kind": "model", "secret": self.secret})

    def clear(self):
        """A /clear or resume: the same agent under a new session id, as the plugin announces it."""
        old, self.sid = self.sid, str(uuid.uuid4())
        self.register(succeeds=old)
        return old

    def call(self, method, path, body=None):
        """A call its plugin makes as this session: `by` in the body, and its secret in a header, as the plugin sends it."""
        return self.rig.call(method, path, None if body is None and method == "GET" else {"by": self.sid, **(body or {})},
                             headers={"X-Peerlink-Secret": self.secret} if self.secret else None)

    def mine(self, path):
        """This session's own share of what waits on the user, as its plugin reads it: GET <path>?session=<its id>."""
        return self.call("GET", path + ("&" if "?" in path else "?") + f"session={self.sid}")

    def peers(self):
        _, out = self.call("GET", f"/api/peers?local=1&exclude={self.sid}")  # its own view, shown with its secret
        return {p["name"]: p for p in out["peers"]}
