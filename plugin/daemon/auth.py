"""Auth: who a caller is and what it may act as. The web session cookie and the Host check, the daemon key, a session's
secret and the proof of it, the Handler's checks (key_ok, web_session, is_you, acts_as, not_actor, same_origin), and
what a paired device may ask (the owner checks).

Moved out of peerlinkd.py unchanged. Daemon state and helpers are reached as pl.<name> (pl is the peerlinkd module),
so a test that patches peerlinkd still reaches this code; peerlinkd imports every name defined here back, and Handler
takes its checks from here as methods.
"""

import hashlib
import hmac
import secrets
import time

import peerlinkd as pl


def cookie_id(cookie):
    """What's kept of a browser's session cookie: its hash, so the file of sessions signs nobody in."""
    return hashlib.sha256(cookie.encode()).hexdigest()


def web_hosts():
    hosts = {"127.0.0.1", "localhost", "[::1]"}
    if pl.local_name():
        hosts |= {pl.local_name(), pl.local_name().rsplit(".", 1)[0] + ".localhost"}
    return {f"{h}:{pl.PORT}" for h in hosts}


def secret_hash(secret):
    return hashlib.sha256(str(secret).encode("utf-8", "replace")).hexdigest() if secret else ""


def secret_held(sid):
    """Whether a session's secret still counts: while its process runs, or, with no pid, while a session with that
    secret is registered. One that ended lets go, so a resume without it works. Called with the lock held."""
    s = pl.session_secrets.get(sid)
    if not s or not s.get("hash") or s.get("new"):
        return False
    if s.get("pid"):
        return pl.pid_alive(s["pid"])
    return any((pl.session_secrets.get(r) or {}).get("hash") == s["hash"] for r in pl.sessions)


def unsecured(sid):
    """Whether a session was seen running without a secret and that process may still run (no pid: can't be told). A pid
    it registers with later doesn't count: anyone can say one, and would keep it without a secret. Called with the
    lock held."""
    s = pl.session_secrets.get(sid)
    return bool(s) and not s.get("hash") and pl.pid_alive(s.get("pid"))


def secret_ok(sid, secret):
    """Whether a caller may act as session `sid` or continue it. One with no secret (an older plugin's) asks for none."""
    return not secret_held(sid) or hmac.compare_digest(pl.session_secrets[sid]["hash"], secret_hash(secret))


def secret_proved(sid, secret):
    """Whether `secret` is session `sid`'s own, for acting as it on its routes. Stricter than secret_ok: a session
    running with no secret (an older plugin's, or an MCP client's before it asked for one), or one whose secret was let
    go, proves nothing, so no key holder can move, rename or read the settings of it. Called with the lock held."""
    s = pl.session_secrets.get(sid) or {}
    return bool(s.get("hash") and secret) and hmac.compare_digest(s["hash"], secret_hash(secret))


def mail_readable(sid, secret):
    """Whether a key caller may read session `sid`'s mail. Only a session this daemon knows has mail of its own: the
    user, a space, a chat channel or a named agent's queue ("user", "space:*", "discord:*", "agent:*") is none, and
    is read only in the browser. A session's mail is read only with its secret, also before it was shown back and
    after its process ended, since reading takes nothing away from anyone. One running with no secret (an older
    plugin's) is read by no key caller: the key is every agent's. Called with the lock held."""
    if pl.reserved_id(sid) or (sid not in pl.sessions and sid not in pl.session_secrets):
        return False  # one kept from before ids were checked is no session either
    return secret_proved(sid, secret)


def secret_shown(sid, secret):
    """A session showed the secret it was given: from now on it counts. Called with the lock held."""
    s = pl.session_secrets.get(sid)
    if s and s.get("new") and hmac.compare_digest(s["hash"], secret_hash(secret)):
        s.pop("new")
        pl.save_agents()


def secret_for(sid, b, old):
    """The secret a session registering now uses: the one it already has, or that of the session it continues, else a
    new one. '' for one that gets none. Called once secret_ok, with the lock held."""
    given, s = str(b.get("secret") or ""), pl.session_secrets.get(sid) or {}
    matches = lambda kept: bool(given and kept and hmac.compare_digest(kept.get("hash") or "", secret_hash(given)))
    if unsecured(sid):
        return ""
    pid = pl.known_pid(b) or s.get("pid")
    if not matches(s) and s.get("new") and pl.pid_alive(s.get("pid")):  # another process neither gets it nor replaces it
        return s["new"] if "secret" in b and str(b.get("pid")) == str(s.get("pid")) else ""
    if matches(s) or matches(pl.session_secrets.get(old or "")):
        pl.session_secrets[sid] = {"hash": secret_hash(given), "pid": pid}
        return given
    # With no pid nothing says when it ends, so an id from before gets no mark and no secret that way: either would keep
    # the real session, resumed later, from getting its own.
    if not pl.known_pid(b) and sid in pl.agent_of:
        return ""
    if "secret" not in b:
        pl.session_secrets[sid] = {"pid": pl.known_pid(b)}
        return ""
    new = secrets.token_hex(32)  # never made from anything: one given out earlier under this id is no use later
    pl.session_secrets[sid] = {"hash": secret_hash(new), "pid": pl.known_pid(b), "new": new}
    return new


def is_local(self):
    return self.client_address[0] in ("127.0.0.1", "::1", "::ffff:127.0.0.1")


def host_ok(self):
    # A page on another site that rebinds its DNS to 127.0.0.1 still sends its own Host.
    return self.headers.get("Host", "").lower() in web_hosts()


def web_session(self):
    for part in self.headers.get("Cookie", "").split(";"):
        name, _, value = part.strip().partition("=")
        if name == pl.COOKIE:
            sid = cookie_id(value)
            with pl.lock:
                exp = pl.web_sessions.get(sid)
                if exp and exp > time.time():
                    return sid
    return None


def key_ok(self):
    given = self.headers.get("X-Peerlink-Key", "")
    return bool(given) and hmac.compare_digest(given, pl.key[0])


def own_share(self, q):
    """The session whose own share a caller reads: ?session=<id> (or by=<id>), shown with that session's secret
    (X-Peerlink-Secret, or secret= in the query), or by you. None when it may read none."""
    sid = (q.get("session") or q.get("by") or [""])[0]
    given = self.headers.get("X-Peerlink-Secret") or q.get("secret", [""])[0]
    with pl.lock:
        if self.is_you() and not pl.reserved_id(sid) and (sid in pl.sessions or sid in pl.session_secrets):
            return sid
        return sid if mail_readable(sid, given) else None


def is_you(self):
    """Your browser, or a device you paired, without the key beside it."""
    return self.is_local() and not self.key_ok() and bool(self.web_session() or getattr(self, "owner", None))


def remote_ok(self):
    token = pl.config.get("token", "")
    return bool(token) and hmac.compare_digest(self.headers.get("X-Peerlink-Token", ""), token)


def same_origin(self):
    """A browser's write says where it comes from; one that doesn't isn't taken as yours."""
    origin = self.headers.get("Origin")
    return bool(origin) and origin == f"http://{self.headers.get('Host', '')}"


def acts_as(self, sid):
    """Whether this caller may act as session `sid`: you (your browser, or a device you paired), or a key caller
    showing that session's secret (X-Peerlink-Secret, or secret in the body). The daemon key alone is any agent's."""
    if self.is_you():
        return True
    given = self.headers.get("X-Peerlink-Secret") or self.body().get("secret") or ""
    with pl.lock:
        return secret_proved(sid, str(given))


def not_actor(self, b):
    """Why this caller may not act as the session a route names in its body (`by`), or None if it may. It takes
    that session's secret, as sending as it does: the key alone would let any agent update another's tasks, post
    notes in its name, or ask for starts, schedules and rules that run or count as that agent."""
    sid = str(b.get("by") or "")
    with pl.lock:
        known = sid in pl.sessions
    if not known:
        return 403, {"error": "unknown agent; register again"}
    return None if self.acts_as(sid) else (403, pl.NOT_THAT_SESSION)


def owner_via(owner):
    return f"via {owner['device']} (pairing {owner['id']})"


def owner_risky(rest, method, body):
    """What a paired device asks that loosens a guard, said for the prompt; '' when nothing does."""
    if rest == ["config"] and method in ("PUT", "POST"):
        changed = [k for k in body if k in pl.BROWSER_ONLY_SETTINGS and body[k] != pl.config.get(k)]
        if changed:
            return "change " + ", ".join(changed)
    if rest in (["inbox"], ["decide"]) and method == "POST" and str(body.get("id") or "") in pl.rules:
        if body.get("action") == "approve" or (rest == ["decide"] and body.get("approve")):
            return f"approve rule {body.get('id')}"
    if len(rest) == 2 and rest[0] == "rules" and method == "POST":
        return f"change or remove rule {rest[1]}"
    return ""


def owner_refused(rest, method, body, owner):
    """(code, body) when a paired device may not make this call now, else None."""
    rest = rest or []
    if any(rest[:len(r)] == r for r in pl.OWNER_NEVER) or (method != "GET" and rest[:1] and rest[0] in pl.OWNER_NEVER_WRITE):
        return 403, {"error": "a paired device can't do this: it's done in the web UI, in your browser"}
    what = owner_risky(rest, method, body)
    if what and not pl.owner_pairs.fresh(owner, what):
        pl.owner_pairs.want(owner, what)
        return 428, {"error": f"{what} needs a fresh confirmation: POST /api/owner/step-up first", "step_up": what}
    return None


def owner_api(rest, method, h):
    """/api/owner/*: start and poll a pairing (anyone local; only the starter gets the token), the token's own
    checks, step-up, and paired devices (your browser, or a device about itself)."""
    body = h.body() if method != "GET" else {}
    web = h.web_session() and not h.key_ok()
    if web and method != "GET" and not h.same_origin():
        return 403, {"error": "cross-origin request refused"}
    me = pl.owner_pairs.check(h.headers)
    if rest == ["pair"] and method == "POST":
        return pl.owner_pairs.start(body.get("device"))
    if len(rest) == 2 and rest[0] == "pair" and method == "GET":
        return pl.owner_pairs.poll(rest[1], h.headers.get("X-Pair-Poll", ""))
    if rest == ["devices"] and method == "GET":
        if not (web or me):
            return 403, {"error": "paired devices are listed in the web UI"}
        return 200, {"devices": pl.owner_pairs.devices(), "you": me and me["id"]}
    if len(rest) == 2 and rest[0] == "devices" and method == "DELETE":
        # Your browser drops any; a device drops itself. An agent can't unpair you.
        if not (web or (me and me["id"] == rest[1])):
            return 403, {"error": "a paired device is removed in the web UI, or by itself"}
        return pl.owner_pairs.revoke(rest[1], "the web UI" if web else owner_via(me))
    if not me:
        return 401, {"error": "pair first: POST /api/owner/pair"}
    if rest == ["me"] and method == "GET":
        return 200, {"pair": me["id"], "device": me["device"]}
    if rest == ["step-up"] and method == "POST":
        return pl.owner_pairs.step_up(me)  # the action it was refused, as the daemon named it; a "what" sent is ignored
    if len(rest) == 2 and rest[0] == "step-up" and method == "GET":
        return pl.owner_pairs.step_status(me, rest[1])
    return 404, {"error": "not found"}
