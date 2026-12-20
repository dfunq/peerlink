"""Webhooks: web addresses peerlink calls when something starts or stops waiting on you, or an agent comes or goes.

You fill in one web address per event on the Settings page (only there: no agent sets or changes them). Each is called
with POST and a small JSON body, or, written as "GET <url>", with a plain GET and no body, for devices such as smart
plugs and LED controllers that take a bare URL. Empty is off, and every one starts empty.

What leaves this machine is counts and names only: how many questions, approvals, tasks and feedback items wait on you,
and the name of an agent that came or went. Never what anyone wrote.

    webhook_waiting_on       something waits on you, where nothing did
    webhook_waiting_off      nothing waits on you any more
    webhook_waiting_changed  the counts changed (also sent when the daemon starts)
    webhook_agent_online     an agent came online
    webhook_agent_offline    an agent went offline

The watcher looks every few seconds; the current on or off is sent again every RESEND_S, so a device that restarted
catches up. Calls go out one at a time from one thread, with a short timeout and no retries.

Reaches daemon state as pl.<name> (pl is the peerlinkd module), like the other modules beside it.
"""

import json
import queue
import re
import threading
import time
import urllib.request

import peerlinkd as pl

EVENTS = {
    "webhook_waiting_on": "waiting.on",
    "webhook_waiting_off": "waiting.off",
    "webhook_waiting_changed": "waiting.changed",
    "webhook_agent_online": "agent.online",
    "webhook_agent_offline": "agent.offline",
}
SETTINGS = tuple(EVENTS)
WAITING_KINDS = ("question", "approval", "task")  # what counts toward "waiting on you"; feedback is reported, not counted
TICK_S = 3
RESEND_S = 300
TIMEOUT_S = 5
QUEUE_MAX = 50

_TARGET = re.compile(r"(?:(GET|POST)\s+)?(https?://\S+)", re.I)


def parse_target(value):
    """(method, url) for a setting's value, None when it's empty, or raises ValueError saying why it can't be."""
    value = (value or "").strip()
    if not value:
        return None
    m = _TARGET.fullmatch(value)
    if not m:
        raise ValueError("a web address starting http:// or https://, optionally after GET or POST")
    return (m.group(1) or "POST").upper(), m.group(2)


def check(name, value):
    """(value, None) or (None, why): config_value's check for a webhook setting."""
    if not isinstance(value, str):
        return None, f"{name} is a web address or empty"
    try:
        parse_target(value)
    except ValueError as err:
        return None, f"{name} is {err}"
    return value.strip(), None


def counts():
    """{"question": n, "approval": n, "task": n, "feedback": n} from what waits on you now."""
    out = {k: 0 for k in (*WAITING_KINDS, "feedback")}
    for item in pl.inbox_items():
        if item["kind"] in out:
            out[item["kind"]] += 1
    return out


def payload(event, c, agent=None):
    body = {"event": event, "waiting": sum(c.get(k, 0) for k in WAITING_KINDS), "counts": c,
            "host": pl.HOSTNAME, "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    if agent is not None:
        body["agent"] = agent
    return body


class Sender:
    """One thread that makes the calls in order. A full queue drops the oldest call, never blocks the watcher."""

    def __init__(self, opener=None):
        self.q = queue.Queue()
        self.opener = opener or urllib.request.urlopen
        self.failing = set()  # urls whose last call failed: a failure is logged once, and so is the recovery
        self.thread = None

    def put(self, method, url, body):
        while self.q.qsize() >= QUEUE_MAX:
            try:
                self.q.get_nowait()
            except queue.Empty:
                break
        self.q.put((method, url, body))
        if self.thread is None:
            self.thread = threading.Thread(target=self.run, name="webhooks", daemon=True)
            self.thread.start()

    def run(self):
        while True:
            self.send(*self.q.get())

    def send(self, method, url, body):
        data = None if method == "GET" else json.dumps(body).encode()
        req = urllib.request.Request(url, data=data, method=method,
                                     headers={"Content-Type": "application/json", "User-Agent": f"peerlink/{pl.VERSION}"})
        try:
            with self.opener(req, timeout=TIMEOUT_S) as resp:
                resp.read(1024)
            if url in self.failing:
                self.failing.discard(url)
                pl.log("webhook", body["event"], "reached", url, "again")
            return True
        except Exception as err:  # a device that's off or unplugged is normal: say so once, keep going
            if url not in self.failing:
                self.failing.add(url)
                pl.log("webhook", body["event"], "failed:", url, repr(err)[:200])
            return False


class Watcher:
    """Compares what waits on you and who's online with the last look, and calls the web addresses set for what changed."""

    def __init__(self, sender=None, clock=time.time):
        self.sender = sender or Sender()
        self.clock = clock
        self.last = None        # the counts at the last look; None before the first
        self.agents = None      # session id -> name of the agents online at the last look
        self.sent_state = 0.0   # when the current on or off was last sent

    def fire(self, setting, event, c, agent=None):
        target = parse_target(pl.config.get(setting, ""))
        if target:
            self.sender.put(*target, payload(event, c, agent))

    def tick(self):
        if not any(pl.config.get(s) for s in SETTINGS):
            self.last = self.agents = None  # nothing to call: start fresh when one is set
            return
        now = self.clock()
        c = counts()
        waiting = sum(c[k] for k in WAITING_KINDS)
        if c != self.last:
            was = None if self.last is None else sum(self.last[k] for k in WAITING_KINDS)
            self.fire("webhook_waiting_changed", "waiting.changed", c)
            if was is None or (was == 0) != (waiting == 0):
                self.fire("webhook_waiting_on" if waiting else "webhook_waiting_off", "waiting.on" if waiting else "waiting.off", c)
                self.sent_state = now
            self.last = c
        elif now - self.sent_state >= RESEND_S:
            self.fire("webhook_waiting_on" if waiting else "webhook_waiting_off", "waiting.on" if waiting else "waiting.off", c)
            self.sent_state = now
        online = {r["id"]: pl.display_name(r) for r in pl.live_agents()}
        if self.agents is not None:  # the first look only learns who's there: no flood of "online" at start
            for sid in online.keys() - self.agents.keys():
                self.fire("webhook_agent_online", "agent.online", c, online[sid])
            for sid in self.agents.keys() - online.keys():
                self.fire("webhook_agent_offline", "agent.offline", c, self.agents[sid])
        self.agents = online

    def run(self):
        while True:
            try:
                self.tick()
            except Exception as err:  # one bad look must not stop the watcher for good
                pl.log("webhooks: watch failed:", repr(err))
            time.sleep(TICK_S)


def start():
    threading.Thread(target=Watcher().run, name="webhook-watch", daemon=True).start()
