#!/usr/bin/env python3
"""A stand-in for herdr's hc, for scenario tests: `hc connect` serves the herdr-app document from the file
FAKE_HC_DOC and sends a doc event each time that file changes; `hc get` answers from that file's "fake_hc_get"
(terminal address -> what hc get says, such as its pid), and `hc ls` lists none.
Stdlib only. Never use it outside tests."""
import json
import os
import sys
import threading
import time

DOC = os.environ.get("FAKE_HC_DOC", "")
out = threading.Lock()


def say(msg):
    with out:
        sys.stdout.write(json.dumps(msg) + "\n")
        sys.stdout.flush()


def read_doc():
    try:
        with open(DOC) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"spaces": []}


def watch():
    seen, version = None, 0
    while True:
        try:
            stamp = os.stat(DOC).st_mtime_ns
        except OSError:
            stamp = None
        if stamp != seen:
            if seen is not None:
                version += 1
                say({"jsonrpc": "2.0", "method": "event", "params": {"type": "doc", "data": {"name": "herdr-app", "version": version}}})
            seen = stamp
        time.sleep(0.05)


def connect():
    threading.Thread(target=watch, daemon=True).start()
    for line in sys.stdin:
        try:
            req = json.loads(line)
        except ValueError:
            continue
        method = req.get("method")
        if method == "events.subscribe":
            result = {"seq": 0, "terminals": []}
        elif method == "doc.get":
            result = {"value": read_doc(), "version": 1}
        else:
            say({"jsonrpc": "2.0", "id": req.get("id"), "error": {"code": -32601, "message": "not here"}})
            continue
        say({"jsonrpc": "2.0", "id": req.get("id"), "result": result})


if __name__ == "__main__":
    cmd = sys.argv[1:2]
    if cmd == ["connect"]:
        connect()
    elif cmd == ["get"] and len(sys.argv) > 2:
        known = (read_doc().get("fake_hc_get") or {}).get(sys.argv[2])
        if known is None:
            sys.exit(1)
        print(json.dumps(known))
    elif cmd == ["ls"]:
        print(json.dumps({"terminals": []}))
    else:
        sys.exit(1)
