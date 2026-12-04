"""Owner pairing: a client (the herdr mod, or any other) becomes able to act as you, once you prove you're there.

Agents run as the same user, so nothing on disk, and nothing a script can produce, proves the owner. A pairing:

1. A client asks (POST /api/owner/pair). It gets a pairing id, a 6-digit code to show, and a poll secret.
2. You're asked where no agent answers: Touch ID on a Mac, else a chat button that only your allowed users can press.
   The prompt carries the code, and you approve only when the client shows the same code.
3. The client polls with its poll secret and gets the token, once.

The token lives only in memory: the daemon keeps sha256(token), the client keeps the token. A daemon restart drops
every pairing. A token expires after 12 h unused. Revoking, or pairing the same device again, drops it.

Stdlib only. The clock, the presence check and the logger are injected, so tests drive it without a screen.
"""
import hashlib
import hmac
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time

PAIR_TTL_S = 120  # how long a pairing waits for your yes
IDLE_TTL_S = 12 * 3600  # a token unused this long stops working
STEP_UP_TTL_S = 60  # a fresh yes covers one risky action within this window
COOLDOWN_S = 30  # after a no, the next pairing waits: no one buries you in prompts
TOUCH_ID_TIMEOUT_S = 120

# Exit codes of the Touch ID helper.
YES, NO, TIMED_OUT, UNAVAILABLE = 0, 1, 2, 3


def digest(secret):
    return hashlib.sha256(str(secret).encode()).hexdigest()


def clean_device(name):
    """A client names itself; the name lands in your prompt, so keep it short and plain."""
    name = re.sub(r"[^A-Za-z0-9 ._-]", "", str(name or "")).strip()[:24]
    return name or "a client"


def bearer(headers):
    """The token from `Authorization: Owner <token>`, or ''."""
    raw = str((headers or {}).get("Authorization") or "")
    scheme, _, token = raw.partition(" ")
    return token.strip() if scheme == "Owner" else ""


class Pairings:
    """Pairings, tokens and step-up checks. Every method is thread-safe.

    ask(reason, code, done): ask you, in the background, and call done(yes: bool, via: str) once.
    """

    def __init__(self, ask, log=lambda *a: None, clock=time.time):
        self.ask, self.log, self.clock = ask, log, clock
        self.lock = threading.Lock()
        self.pairs = {}  # id -> record
        self.steps = {}  # step-up id -> {pair, status, via, at}
        self.next_id = 1
        self.cooldown_until = 0.0

    # Starting and finishing a pairing.

    def start(self, device):
        """(code, body). Anyone local may start one: the code in your prompt is what stops an agent pairing itself."""
        now = self.clock()
        device = clean_device(device)
        with self.lock:
            self._expire(now)
            if now < self.cooldown_until:
                return 429, {"error": "a pairing was turned down a moment ago: try again in half a minute"}
            if any(p["status"] == "pending" for p in self.pairs.values()):
                return 409, {"error": "a pairing already waits for the owner's answer"}
            pid = f"p{self.next_id}"
            self.next_id += 1
            code = f"{secrets.randbelow(10 ** 6):06d}"
            poll = secrets.token_urlsafe(24)
            self.pairs[pid] = {"id": pid, "device": device, "code": code, "poll": digest(poll), "status": "pending",
                               "created": now, "token": None, "token_hash": "", "last_used": 0.0, "via": "",
                               "fresh_until": 0.0, "fresh_what": "", "wants": ""}
        shown = f"{code[:3]} {code[3:]}"
        self.log("owner", "pairing", pid, "asked by", device)
        self.ask(f"{device} asks to manage peerlink as you. Approve only if {device} shows the code {shown}.",
                 shown, lambda yes, via: self._decided(pid, yes, via))
        return 200, {"pair": pid, "code": shown, "poll": poll, "expires_in_s": PAIR_TTL_S}

    def _decided(self, pid, yes, via):
        now = self.clock()
        with self.lock:
            p = self.pairs.get(pid)
            if not p or p["status"] != "pending":
                return
            if now - p["created"] > PAIR_TTL_S:
                p["status"] = "expired"
            elif yes:
                token = secrets.token_urlsafe(32)
                # Pairing a device again replaces its old token.
                for old in self.pairs.values():
                    if old is not p and old["device"] == p["device"] and old["status"] == "paired":
                        old.update(status="replaced", token_hash="")
                p.update(status="approved", token=token, token_hash=digest(token), last_used=now, via=via)
            else:
                p["status"] = "denied"
                self.cooldown_until = now + COOLDOWN_S
        self.log("owner", "pairing", pid, "->", p["status"], f"({via})" if via else "")

    def poll(self, pid, poll):
        """The starter's view of its pairing. The token comes back once, and only with the poll secret."""
        now = self.clock()
        with self.lock:
            self._expire(now)
            p = self.pairs.get(pid)
            if not p or not hmac.compare_digest(p["poll"], digest(poll or "")):
                return 404, {"error": "no such pairing"}
            if p["status"] == "approved":
                token = p["token"]
                p.update(status="paired", token=None)
                return 200, {"status": "paired", "token": token, "device": p["device"], "idle_ttl_s": IDLE_TTL_S}
            return 200, {"status": p["status"]}

    def _expire(self, now):
        for p in self.pairs.values():
            # An approved token waits a little longer for its poll: a yes in the last second still arrives.
            if now - p["created"] > PAIR_TTL_S + (30 if p["status"] == "approved" else 0) and p["status"] in ("pending", "approved"):
                p.update(status="expired", token=None, token_hash="")
            elif p["status"] == "paired" and now - p["last_used"] > IDLE_TTL_S:
                p.update(status="expired", token_hash="")
        for sid in [s for s, st in self.steps.items() if now - st["at"] > PAIR_TTL_S + STEP_UP_TTL_S]:
            del self.steps[sid]

    # Using a token.

    def check(self, headers):
        """The pairing a request's owner token belongs to (a copy), or None. Using it keeps it alive."""
        token = bearer(headers)
        if not token:
            return None
        h = digest(token)
        now = self.clock()
        with self.lock:
            self._expire(now)
            for p in self.pairs.values():
                if p["status"] == "paired" and p["token_hash"] and hmac.compare_digest(p["token_hash"], h):
                    p["last_used"] = now
                    return {"id": p["id"], "device": p["device"]}
        return None

    def revoke(self, pid, via):
        with self.lock:
            p = self.pairs.get(pid)
            if not p or p["status"] not in ("paired", "approved", "pending"):
                return 404, {"error": f"no paired device {pid}"}
            p.update(status="revoked", token=None, token_hash="")
        self.log("owner", "pairing", pid, "revoked", f"({via})")
        return 200, {"ok": True}

    def revoke_all(self, via):
        with self.lock:
            n = 0
            for p in self.pairs.values():
                if p["status"] in ("paired", "approved", "pending"):
                    p.update(status="revoked", token=None, token_hash="")
                    n += 1
        self.log("owner", "every pairing revoked", f"({via})")
        return n

    def devices(self):
        now = self.clock()
        with self.lock:
            self._expire(now)
            return [{"id": p["id"], "device": p["device"], "status": p["status"], "since": p["created"],
                     "last_used": p["last_used"], "approved_via": p["via"]}
                    for p in self.pairs.values() if p["status"] in ("pending", "paired")]

    # Step-up: the riskiest actions ask again, even with a token.

    def want(self, pairing, what):
        """Note the risky action this device was just refused (428), as the daemon names it. A step-up asks about
        that action and no other: the device's own words never reach the prompt."""
        with self.lock:
            p = self.pairs.get(pairing["id"])
            if p:
                p["wants"] = str(what or "")

    def step_up(self, pairing):
        """Ask you again for the one risky action this device was last refused. (code, body) with the id to poll."""
        now = self.clock()
        with self.lock:
            p = self.pairs.get(pairing["id"])
            what = (p or {}).get("wants") or ""
            if not what:
                return 400, {"error": "nothing to confirm: make the call first, and step up when it answers 428"}
            what = re.sub(r"[^\w ,.:'()/-]", "", what)[:120]
            if any(s["status"] == "pending" and s["pair"] == pairing["id"] for s in self.steps.values()):
                return 409, {"error": "a confirmation already waits for the owner's answer"}
            sid = f"u{self.next_id}"
            self.next_id += 1
            self.steps[sid] = {"pair": pairing["id"], "status": "pending", "via": "", "at": now, "what": p["wants"]}
        self.ask(f"{pairing['device']} asks to {what}. Confirm only if you just asked for it there.", "",
                 lambda yes, via: self._stepped(sid, yes, via))
        return 202, {"step_up": sid, "what": what}

    def _stepped(self, sid, yes, via):
        now = self.clock()
        with self.lock:
            st = self.steps.get(sid)
            if not st or st["status"] != "pending":
                return
            st.update(status="yes" if yes else "no", via=via, at=now)
            p = self.pairs.get(st["pair"])
            if yes and p and p["status"] == "paired":
                p["fresh_until"] = now + STEP_UP_TTL_S
                p["fresh_what"] = st["what"]
        self.log("owner", "step-up", sid, "->", st["status"], f"({via})" if via else "")

    def step_status(self, pairing, sid):
        with self.lock:
            st = self.steps.get(sid)
            if not st or st["pair"] != pairing["id"]:
                return 404, {"error": "no such confirmation"}
            return 200, {"status": st["status"]}

    def fresh(self, pairing, what):
        """Whether you said yes, moments ago, to this very action. A yes covers that one action: using it spends it,
        and it never covers another."""
        now = self.clock()
        with self.lock:
            p = self.pairs.get(pairing["id"])
            if p and p["status"] == "paired" and p["fresh_until"] > now and what and p.get("fresh_what") == what:
                p["fresh_until"], p["fresh_what"] = 0.0, ""
                return True
        return False


class TouchID:
    """The macOS check: a small Swift helper calling LocalAuthentication (Touch ID, password as fallback).

    Built from the source beside this file with swiftc, the first time it's needed, into a private folder; never
    shipped as a binary. Its hash is kept in memory and checked before each run, so a file swapped in afterwards is
    rebuilt rather than trusted."""

    SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "owner_auth.swift")

    def __init__(self, log=lambda *a: None):
        self.log = log
        self.path, self.hash = "", ""
        self.lock = threading.Lock()

    @staticmethod
    def possible():
        return sys.platform == "darwin" and os.path.exists(TouchID.SOURCE)

    def _file_hash(self, path):
        try:
            with open(path, "rb") as f:
                return hashlib.sha256(f.read()).hexdigest()
        except OSError:
            return ""

    def _build(self):
        folder = tempfile.mkdtemp(prefix="peerlink-owner-auth-")  # 0700
        out = os.path.join(folder, "owner-auth")
        r = subprocess.run(["swiftc", "-O", "-o", out, self.SOURCE], capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            raise OSError(f"swiftc failed: {r.stderr.strip()[:300]}")
        self.path, self.hash = out, self._file_hash(out)

    def ask(self, reason):
        """YES, NO, TIMED_OUT or UNAVAILABLE (no helper, no swiftc, no Touch ID or password on this Mac)."""
        with self.lock:
            try:
                if not self.path or self._file_hash(self.path) != self.hash:
                    self._build()
            except (OSError, subprocess.SubprocessError) as err:
                self.log("owner", "Touch ID helper unavailable:", err)
                return UNAVAILABLE
            path = self.path
        try:
            r = subprocess.run([path, reason], capture_output=True, timeout=TOUCH_ID_TIMEOUT_S + 15)
        except (OSError, subprocess.SubprocessError) as err:
            self.log("owner", "Touch ID helper failed:", err)
            return UNAVAILABLE
        return r.returncode if r.returncode in (YES, NO, TIMED_OUT, UNAVAILABLE) else NO
