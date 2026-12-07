#!/usr/bin/env python3
"""Install the voice helper through a real daemon, the way the web UI's "Install the voice helper" does, and fail
unless it finishes. CI runs it on Linux, macOS and Windows.

The daemon is started the way a login starts it: `peerlinkd.py start`, which starts `serve` detached, and on Windows
through pythonw.exe (reboot.start_command), so it has no console, as on a real machine. It runs on a scratch home and
port, signs in as the browser, posts /api/voice/install and prints each step until the install is done, fails, or
stops moving.

    python plugin/daemon/voice_install_check.py --home DIR [--timeout 900]
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import reboot  # noqa: E402  (start_command: what a login runs)


def free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Daemon:
    def __init__(self, home, port):
        self.home, self.port, self.cookie = home, port, ""
        self.base = f"http://127.0.0.1:{port}"
        # As a login starts it: no PYTHONUNBUFFERED, no console. PEERLINK_TEST hands the sign-in link back (scratch
        # home only); PEERLINK_NO_LAUNCH keeps it from starting any agent; PEERLINK_TEST_ANSWER answers its own "Stop
        # the daemon?" at the end, so nothing is asked on your screen.
        drop = ("PYTHONUNBUFFERED", "PEERLINK_HOME", "PEERLINK_PORT")
        self.env = {**{k: v for k, v in os.environ.items() if k not in drop}, "PEERLINK_HOME": home,
                    "PEERLINK_PORT": str(port), "PEERLINK_TEST": "1", "PEERLINK_NO_LAUNCH": "1", "PEERLINK_TEST_ANSWER": "yes",
                    "PEERLINK_PYTHON": sys.executable}

    def start(self):
        refuse_home(self.home)
        os.makedirs(self.home, exist_ok=True)
        with open(os.path.join(self.home, "config.json"), "w") as f:
            json.dump({"use_herdr": False}, f)
        argv = reboot.start_command(sys.executable, os.path.join(HERE, "peerlinkd.py"))
        if os.name == "nt":
            # The login's pythonw starts serve with best_python(): PEERLINK_PYTHON makes that pythonw too, as it is
            # when no newer Python is on PATH.
            self.env["PEERLINK_PYTHON"] = argv[0]
        print("starting the daemon:", argv, flush=True)
        subprocess.run(argv, env=self.env, timeout=60, stdin=subprocess.DEVNULL)
        for _ in range(100):
            try:
                self.call("GET", "/api/health", auth=False)
                return
            except OSError:
                time.sleep(0.2)
        raise SystemExit("the daemon didn't answer:\n" + self.log())

    def stop(self):
        try:
            subprocess.run([sys.executable, os.path.join(HERE, "peerlinkd.py"), "stop"], env=self.env, timeout=30,
                           stdin=subprocess.DEVNULL, capture_output=True)
        except (OSError, subprocess.SubprocessError) as err:
            print("couldn't stop the daemon:", err)

    def log(self, name="daemon.log", tail=8000):
        try:
            with open(os.path.join(self.home, name), errors="replace") as f:
                return f.read()[-tail:]
        except OSError as err:
            return f"({name}: {err})"

    def call(self, method, path, body=None, auth=True, user=False):
        headers = {"Content-Type": "application/json", "Host": f"127.0.0.1:{self.port}"}
        if user:
            headers["Cookie"] = self.signed_in()
            headers["Origin"] = self.base
        elif auth:
            with open(os.path.join(self.home, "key")) as f:
                headers["X-Peerlink-Key"] = f.read().strip()
        req = urllib.request.Request(self.base + path, method=method, headers=headers,
                                     data=None if body is None else json.dumps(body).encode())
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read() or b"{}")

    def signed_in(self):
        if not self.cookie:
            link = self.call("POST", "/api/web/link", {})

            class Stay(urllib.request.HTTPRedirectHandler):
                def redirect_request(self, *a, **k):
                    return None
            try:
                r = urllib.request.build_opener(Stay).open(link["url"], timeout=15)
            except urllib.error.HTTPError as err:
                r = err
            self.cookie = (r.headers.get("Set-Cookie") or "").split(";")[0]
        return self.cookie


def refuse_home(home):
    """Stop before touching a home that isn't a fresh scratch one: never ~/.peerlink, and never one that already has a
    daemon's config.json or key, which start() would overwrite."""
    real = os.path.realpath(home)
    if real == os.path.realpath(os.path.expanduser("~/.peerlink")):
        sys.exit("refused: --home is your real peerlink home (~/.peerlink); give an empty scratch folder")
    for name in ("config.json", "key"):
        if os.path.exists(os.path.join(real, name)):
            sys.exit(f"refused: {real} already has {name}; give an empty scratch folder")


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--home", required=True, help="the daemon's scratch home (its dictate/ is the helper's)")
    p.add_argument("--timeout", type=float, default=900, help="seconds the whole install may take")
    args = p.parse_args(argv)
    d = Daemon(os.path.abspath(args.home), free_port())
    d.start()
    ok = False
    try:
        health = d.call("GET", "/api/health", auth=False)
        print("daemon", health.get("version"), "pid", health.get("pid"), flush=True)
        print("install:", d.call("POST", "/api/voice/install", {}, user=True), flush=True)
        seen, end = None, time.time() + args.timeout
        while time.time() < end:
            v = d.call("GET", "/api/voice", user=True)
            now = (v.get("helper"), v.get("install"), v.get("error"))
            if now != seen:
                print(f"{time.strftime('%H:%M:%S')} helper={now[0]!r} install={now[1]!r} error={now[2]!r}", flush=True)
                seen = now
            if v.get("helper") != "installing":
                ok = v.get("install") == "done" and not v.get("error")
                break
            time.sleep(1)
        else:
            print("the install didn't finish in", args.timeout, "s", flush=True)
    finally:
        print("---- daemon.log ----\n" + d.log(), flush=True)
        d.stop()
    print("installed" if ok else "NOT installed", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
