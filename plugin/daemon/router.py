"""Router: Handler.route, the HTTP route dispatch. Every path the daemon serves (the web UI, /api/*, the chat
platforms' APIs) is told apart here, behind the checks it needs (auth.py has them), and answered with Handler.reply.

Moved out of peerlinkd.py unchanged. Daemon state and helpers are reached as pl.<name> (pl is the peerlinkd module),
so a test that patches peerlinkd still reaches this code; Handler takes route from here as a method.
"""

from urllib.parse import parse_qs
from urllib.parse import urlparse
import json
import os
import threading
import time

import peerlinkd as pl


def route(self, method):
    self._body = None  # a kept-alive connection reuses this handler: never the last request's body
    url = urlparse(self.path)
    parts = [p for p in url.path.split("/") if p]
    q = parse_qs(url.query)
    rest = parts[1:] if parts[:1] == ["api"] else None

    # Another machine's daemon (or one reached through a tunnel, so from here): only peer discovery and message delivery.
    remote_route = rest == ["peers"] and method == "GET" or rest == ["messages"] and method == "POST"
    self.via_remote = not self.is_local() or (remote_route and not self.key_ok() and not self.web_session() and self.remote_ok())
    if self.via_remote:
        if not (self.remote_ok() and remote_route):
            return self.reply(403, {"error": "forbidden"})
    elif not self.host_ok():
        return self.reply(403, {"error": "bad host"})

    if rest == ["health"]:
        return self.reply(200, {"ok": True, "version": pl.VERSION, "code": pl.CODE, "pid": os.getpid(), "host": pl.HOSTNAME})
    # The icons an installed web UI (Dock, home screen, Chrome's Install) shows: fetched without the sign-in cookie.
    if method == "GET" and url.path == "/manifest.webmanifest":
        return self.reply(200, pl.MANIFEST, "application/manifest+json")
    if method == "GET" and url.path in ("/apple-touch-icon.png", "/icon-512.png"):
        with open(os.path.join(pl._here, "icons", url.path.lstrip("/")), "rb") as f:
            return self.reply(200, f.read(), "image/png", {"Cache-Control": "max-age=86400"})

    if method == "GET" and url.path == "/login":
        cookie = pl.redeem(q.get("t", [""])[0])
        if not cookie:
            return self.page(403, "Link expired", "That link has expired or was already used. Run <code>/peerlink web</code> in Claude Code, or <code>peerlink web</code> in a shell, for a new one.")
        attrs = f"{pl.COOKIE}={cookie}; HttpOnly; SameSite=Strict; Path=/; Max-Age={pl.WEB_SESSION_TTL_S}"
        return self.reply(302, "", "text/plain", {"Set-Cookie": attrs, "Location": "/"})

    # An agent whose launcher limited it (limits.py) gets the few routes it may use, and those only.
    limited = ""
    if self.is_local() and not self.via_remote:
        refused, limited = pl.limits.gate(self, rest, method, q)
        if refused:
            return self.reply(*refused)

    self.owner = None
    if rest and rest[0] == "owner" and self.is_local() and not self.via_remote:
        return self.reply(*pl.owner_api(rest[1:], method, self))
    # A paired device (owner_pairing.py) stands in for your browser on owner-only routes, short of a few.
    if self.is_local() and not self.via_remote and not self.key_ok() and not self.web_session():
        self.owner = pl.owner_pairs.check(self.headers)
        if self.owner:
            refused = pl.owner_refused(rest, method, self.body() if method != "GET" else {}, self.owner)
            if refused:
                return self.reply(*refused)
            if method != "GET":
                pl.log("owner", method, url.path, pl.owner_via(self.owner))
    browser = self.is_local() and (self.web_session() or (self.owner and f"owner:{self.owner['id']}"))
    if self.is_local() and not self.via_remote and not (self.key_ok() or browser):
        if method == "GET" and url.path in ("/", "/index.html"):
            return self.page(401, "Sign in", "Open the web UI with <code>/peerlink web</code> in Claude Code, or <code>peerlink web</code> in a shell. Each link works once.")
        return self.reply(401, {"error": "missing or wrong key"})
    if browser and method != "GET" and not self.owner and not self.same_origin():  # a header token isn't sent by other sites
        return self.reply(403, {"error": "cross-origin request refused"})

    if method == "GET" and url.path in ("/", "/index.html"):
        return self.reply(200, pl.UI_HTML, "text/html; charset=utf-8", {"Content-Security-Policy": pl.UI_CSP})
    if rest is None:
        return self.reply(404, {"error": "not found"})

    if rest == ["web", "link"] and method == "POST" and self.key_ok():
        # A key holder (an agent, /peerlink web, peerlink web) never gets the link: it opens in your browser on this
        # machine, with no question on screen. The rig's own daemon hands it back, for its tests.
        if pl.TEST_MODE:
            return self.reply(200, {"url": pl.mint_link(host=pl.link_host()), "expires_in_s": pl.LINK_TTL_S})
        pl.open_url(pl.mint_link(host=pl.link_host()))
        return self.reply(200, {"opened": True, "note": "Opened the web UI in your browser on this machine."})

    if rest == ["web", "logout"] and method == "POST":
        everywhere = self.body().get("all")  # read before the lock: a slow sender must not hold every agent up
        with pl.lock:
            if everywhere:
                pl.web_sessions.clear()
            elif browser:
                pl.web_sessions.pop(browser, None)
            pl.save_web_sessions()
        return self.reply(200, {"ok": True})

    if rest == ["key", "rotate"] and method == "POST":
        if not (browser and not self.key_ok()):
            return self.reply(*pl.ask_then("Rotate peerlink's key? Every browser is signed out.", "Rotate", lambda: (pl.rotate_key(), pl.log("key rotated"))))
        pl.rotate_key()
        pl.log("key rotated")
        return self.reply(200, {"ok": True})

    if rest == ["herdr", "mods"] and method == "GET":
        return self.reply(*pl.herdr_mods_versions())
    if rest == ["herdr", "install-mods"] and method == "POST":
        # Only you, in the browser: it copies code that herdr-app runs.
        if not browser or self.key_ok():
            return self.reply(403, {"error": "Install herdr mods works only from the web UI in your browser"})
        body = self.body()
        return self.reply(*pl.install_herdr_mods(body.get("source"), pull_anyway=body.get("pull_anyway") is True))
    if rest == ["clean"] and method == "POST":
        # Only you, in the browser: no agent wipes the record of what other agents did.
        if not browser or self.key_ok():
            return self.reply(403, {"error": "Start clean works only from the web UI in your browser"})
        return self.reply(*pl.start_clean(self.body().get("parts")))

    # The whole message log, any two parties' conversation and the page that shows them are yours, in the browser:
    # a caller with the key reads only one session's own mail, with that session's secret (GET /api/messages?session=).
    reads_log = method == "GET" and (rest in (["snapshot"], ["stream"], ["conversation"])
                                     or rest == ["messages"] and "session" not in q)
    if reads_log and (not browser or self.key_ok()):
        return self.reply(403, {"error": "the message log is read only in the web UI, in your browser; a session reads its own mail with GET /api/messages?session=<its id> and its secret"})
    # So is what waits on you: your tasks, the questions agents wait on, approvals and feedback.
    if method == "GET" and rest == ["inbox"] and "session" not in q and (not browser or self.key_ok()):
        return self.reply(403, pl.NOT_YOUR_INBOX)
    if rest == ["snapshot"] and method == "GET":
        return self.reply(200, pl.snapshot())
    if rest == ["stream"] and method == "GET":
        return self.stream(browser)

    if rest == ["status"] and method == "GET":
        with pl.lock:
            live = [r for r in pl.sessions.values() if pl.is_live(r)]
            queued = sum(len(b) for b in pl.inboxes.values())
            browsers = sum(1 for e in pl.web_sessions.values() if e > time.time())
        return self.reply(200, {
            "version": pl.VERSION, "pid": os.getpid(), "host": pl.HOSTNAME, "port": pl.PORT,
            "sessions": len(live), "queued": queued, "messages": len(pl.messages),
            "browsers": browsers, "home": pl.HOME, "launcher": pl.launcher(),
        })

    if rest == ["config"]:
        if method == "GET":
            with pl.lock:  # serialised under the lock: its nested settings change as agents register
                out = json.dumps({**pl.config, "default_guidance": pl.default_guidance()})
            return self.reply(200, out)
        if method in ("PUT", "POST"):
            checked = {k: pl.config_value(k, v) for k, v in self.body().items() if k in pl.DEFAULT_CONFIG}
            # Only you, in the browser: no agent lets itself start agents without asking.
            mine = [k for k in checked if k in pl.BROWSER_ONLY_SETTINGS and checked[k][0] != pl.config.get(k)]
            if (not browser or self.key_ok()) and mine:
                return self.reply(403, {"error": f"{', '.join(mine)} is set only from the web UI, by your user (like auto-approve, the worker cap and the night guard)"})
            bad = [why for _, why in checked.values() if why]
            if bad:
                return self.reply(400, {"error": "; ".join(bad)})
            lead = checked.get("rules_lead", (None,))[0]
            if lead is not None:
                lead = lead.strip()
                checked["rules_lead"] = (lead, None)
                aid = pl.rules_lead_agent(lead) if lead else ""
                if lead and not aid and lead.lower() != str(pl.config.get("rules_lead") or "").lower():  # a save that leaves it as it was never fails on it
                    return self.reply(400, {"error": f"no agent is called {lead}: give the rules lead's name as the Agents page shows it"})
            with pl.lock:
                if lead is not None and (lead.lower() != str(pl.config.get("rules_lead") or "").lower() or not pl.config.get("rules_lead_agent")):
                    pl.config["rules_lead_agent"] = aid
                pl.config.update({k: v for k, (v, _) in checked.items()})
                pl.save_config()
            pl.forget_spaces()
            if pl.config.get("herdr_first"):
                pl.migrate_named()
                pl.start_herdr()
            why = pl.sync_autostart() if "start_at_login" in checked else ""
            return self.reply(200, {**pl.config, **({"start_at_login_error": why} if why else {})})

    if rest == ["peers"] and method == "GET":
        # Whose view this is, the daemon works out from who the caller proves to be, never from an id it sends: your
        # browser or a paired device sees every agent, another machine's daemon this machine's, and a key caller only
        # its own session's view, shown with that session's secret. The key alone is every agent's, so it gets none.
        # ?exclude=<id> asks as that session and leaves it out of the list; ?session=<id> asks as it and keeps it in.
        exclude = q.get("exclude", [""])[0]
        asker = exclude or q.get("session", [""])[0]
        if not self.via_remote and not self.is_you():
            if not asker:
                return self.reply(403, pl.NOT_YOUR_PEERS)
            with pl.lock:
                known = asker in pl.sessions and not pl.reserved_id(asker)
            if not known:
                return self.reply(403, {"error": "unknown agent; register again"})
            if not self.acts_as(asker):
                return self.reply(403, pl.NOT_THAT_SESSION)
        else:
            asker = ""  # you, or another machine: every agent here, short of the one left out
        peers = pl.local_peers()
        if "local" not in q:
            peers += pl.remote_peers()
        with pl.lock:
            me = pl.sessions.get(asker) if asker else None
            space = pl.space_of(me)[0] if me else None
            mine = pl.reach(me) if me else None
            linked = pl.links_of(me)
        # A peer you linked it with is seen too, whatever its space; agent ids are this machine's own.
        seen = [p for p in peers if p["id"] != exclude and (mine is None or pl.peer_reach(p) & mine
                                                           or (p.get("host") == pl.HOSTNAME and p.get("agent") in linked))]
        # A space inside the asker's shows only its lead; the lead lists who works under it, so an agent there that
        # the asker can't reach doesn't pass for one that isn't running.
        if mine is not None:
            for p in seen:
                if p.get("leads") and p.get("space") not in mine:
                    p["inside"] = [o["name"] for o in peers if o["id"] != p["id"] and o.get("space") == p["space"]]
        leads = pl.leads_view()
        # Peers the asker saw last time (known=name,name@host) that run on but are out of its view now: where they went,
        # so a move to another space isn't taken for an ended session (and a duplicate started). `known` comes from the
        # client, so only names this daemon itself last returned to that session count: any other name would let an
        # agent probe who runs outside its view, and where.
        moved = {}
        known = {n for n in q.get("known", [""])[0].split(",") if n}
        if mine is not None:
            shown = {peer_key(p) for p in seen}
            with pl.lock:
                known &= _shown_to.get(asker, set())
            for p in peers:
                k = peer_key(p)
                if k in known and k not in shown and p["id"] != exclude:
                    lead = leads.get(p.get("space") or "") or {}
                    moved[k] = {"space": p.get("space") or "", "lead": lead.get("name", "") if lead.get("live") else ""}
            with pl.lock:
                _shown_to[asker] = shown | set(moved)
                for sid in [s for s in _shown_to if s not in pl.sessions]:
                    del _shown_to[sid]
        if limited:
            seen = [pl.limits.view(p) for p in seen]
        return self.reply(200, {"host": pl.HOSTNAME, "space": space, "peers": seen, "leads": leads,
                                **({"moved": moved} if moved else {})})

    if rest == ["sessions"] and method == "POST":
        b = self.body()
        sid = b.get("id")
        if not sid:
            return self.reply(400, {"error": "id required"})
        if not isinstance(sid, str) or pl.reserved_id(sid):
            # "user", a space, a chat or another machine's id@host is never a session: registered as one, a key
            # holder could read its mail or speak as it.
            pl.log("agent", str(sid)[:80], "refused: a reserved id")
            return self.reply(400, {"error": f"'{str(sid)[:80]}' is reserved: a session id has no ':', '@' or '#' and isn't "
                                             "user, peerlink, space, lead, a chat's name or an agent's id (a12)"})
        with pl.lock:
            # A session's id and pid are known to every key holder; only its secret makes the caller that session.
            if not pl.secret_ok(sid, b.get("secret")):
                pl.log("agent", sid, "refused: it's running, and the caller doesn't have its secret")
                return self.reply(403, {"error": "this session is running and has a secret you didn't show: restart Claude Code to register again"})
            try:
                limits = pl.limits.begin(sid, b)
            except ValueError as err:
                pl.log("agent", sid, "refused:", err)
                return self.reply(400, {"error": f"not registered: {err}"})
            if b.get("succeeds") and not pl.secret_ok(b["succeeds"], b.get("secret")):
                pl.log("agent", sid, "doesn't continue", b["succeeds"], "whose secret it doesn't have: it's a new session")
                b["succeeds"] = None
            secret = pl.secret_for(sid, b, b.get("succeeds"))
            fresh = sid not in pl.sessions and not b.get("succeeds")
            rec = pl.sessions.get(sid, {"id": sid, "started": time.time()})
            declared, refused = pl.declare(rec, b)
            # One a spawn started, in a folder that may already have its agent: it takes the name and role it
            # was asked for, never the folder's, which belong to the agent already there.
            spawn = pl.spawn_of({"cwd": b.get("cwd") or "", "pid": b.get("pid")}, fresh) if sid not in pl.sessions else None
            if spawn and spawn.get("restarts") and not pl.started_by_pane(spawn, b.get("pid")):
                # Only the process in the pane the spawn opened is the lead it brings back (i94).
                pl.log("spawn", spawn["id"], "agent", sid, "isn't in the pane it opened: a new agent, not", spawn["restarts"])
                spawn.pop("restarts")
            if spawn and spawn.get("restarts"):
                # The lead it brings back: its own role, space and settings come with its agent (agent_for).
                spawn["agent_id"] = sid
                pl.save_spawns()
            elif spawn:
                spawn["agent_id"] = sid
                pl.save_spawns()
                if spawn.get("role") and not pl.config["sessions"].get(sid, {}).get("role"):
                    pl.config["sessions"].setdefault(sid, {})["role"] = spawn["role"]
                # It joins the space it was asked for, even in a folder that's in another one.
                if spawn.get("space"):
                    pl.config["sessions"].setdefault(sid, {})["started_in"] = spawn["space"]
                pl.save_config()
            if spawn and spawn.get("name") and not rec.get("name"):
                rec["name"] = pl.unique_name(spawn["name"], sid)
                rec["_asked"] = spawn["name"]
                # A standing agent started again by name; a worker is new each time. A start under a pinned lead's name
                # that isn't its lead above's restart is a new agent too: a claim would hand it the gone lead's id, and
                # its space with it, whenever the old session no longer holds its secret (i94).
                if not spawn.get("worker") and not spawn.get("restarts") and not pl.pinned_lead(spawn["name"], spawn.get("dir") or "")[1]:
                    rec["_claim"] = spawn["name"]
            if b.get("name") and not rec.get("name"):
                # A guest goes by its folder's last part, as a label only: nothing is kept for the next one there.
                # One registering again keeps the name it had; one whose plugin reloaded as it restarted the daemon
                # has forgotten it, and the agent this session belongs to still has it.
                given = b.get("had_name") or (pl.agents.get(pl.agent_of.get(sid) or "") or {}).get("name")
                # One the daemon started for a schedule says which agent it is for.
                said = str(b.get("agent") or "").lower()
                if said in pl.name_claims and not b.get("succeeds"):
                    given = rec["_claim"] = rec["_asked"] = pl.name_claims.pop(said)
                rec["name"] = pl.unique_name(given or b["name"], sid)
            if b.get("summary") is not None and b["summary"] != rec.get("summary"):
                # The same summary its folder had before (a daemon restart, a resume) keeps its age.
                known = pl.dir_summaries.get(b.get("cwd") or rec.get("cwd") or "") or {}
                rec["summary_ts"] = known["ts"] if known.get("summary") == b["summary"] and known.get("ts") else time.time()
            if b.get("plugin") and rec.get("plugin") and b["plugin"] != rec["plugin"]:
                pl.tool_changes_notice(rec, rec["plugin"], b["plugin"])
            if not isinstance(b.get("terminal"), str):
                b.pop("terminal", None)
            elif len(b["terminal"]) > 200:
                b["terminal"] = b["terminal"][:200]
            for k in ("cwd", "repo", "branch", "summary", "model", "plugin", "pid", "terminal"):
                if b.get(k) is not None:
                    rec[k] = b[k]
            pl.note_messaging_socket(rec, b)
            pl.note_mark_held(rec, b, registering=True)
            # A plugin just reloaded comes back with no summary: the one this agent last had in its folder stays.
            known = pl.dir_summaries.get(rec.get("cwd") or "") or {}
            if not rec.get("summary") and known.get("summary") and known.get("name") == pl.display_name(rec) and not pl.agent_of.get(b.get("succeeds") or sid):
                rec.update(summary=known["summary"], headline=known.get("headline", ""), summary_ts=known.get("ts") or time.time())
            # A folder in no space yet (none set, no .peerlink) takes the one its first started agent was asked for.
            # A space set for one agent, as older versions allowed, becomes its folder's.
            old_override = pl.clean_space(pl.config["sessions"].get(sid, {}).pop("space", ""))
            want = ("" if (spawn or {}).get("restarts") else (spawn or {}).get("space")) or old_override
            if want and rec.get("cwd") and pl.space_of({"cwd": rec["cwd"]})[1] == "default":
                pl.config.setdefault("folder_spaces", {})[rec["cwd"]] = want
                rec.pop("_space", None)
            if want or old_override:
                pl.save_config()
            pl.set_busy(rec, b.get("busy", False))
            rec["last_seen"] = time.time()
            pl.sessions[sid] = rec
            old = b.get("succeeds")
            # A session resumed while the one it continues still runs in another terminal doesn't take its place.
            if old and pl.sessions.get(old) and pl.running_elsewhere(pl.sessions[old], rec):
                pl.split_warning(pl.sessions[old].get("agent") or pl.agent_of.get(old) or "", pl.sessions[old], rec)
                old = None
            if old and old != sid:
                # The same conversation after a /clear or resume: keep its name, settings and messages.
                prev = pl.sessions.pop(old, None)
                pl.succeeded_by[old] = sid
                for gone in list(pl.succeeded_by)[:-500]:
                    pl.succeeded_by.pop(gone)
                if old in pl.config["sessions"] and sid not in pl.config["sessions"]:
                    pl.config["sessions"][sid] = dict(pl.config["sessions"][old])
                    pl.save_config()
                if prev and prev.get("name"):
                    rec["name"] = prev["name"]
            # Which agent this is, whatever session it's in: what you set for it (a role, a nickname, muting) and
            # its summary come with it into a session that says nothing of the last one.
            # A Cursor tab's address is on the spawn: the MCP client has no Claude terminal key of its own.
            if spawn and spawn.get("harness") == "cursor" and spawn.get("hc") and not rec.get("terminal"):
                rec["terminal"] = "hc:" + str(spawn["hc"])
            started_as = pl.limits.of_names(b.get("agent"), rec.get("_claim"), (spawn or {}).get("restarts"))
            agent, before = pl.agent_for(rec, old)
            agent["space"] = pl.space_of(rec)[0]
            pl.note_ask(rec, rec.pop("_asked", ""))
            if refused and not declared:
                agent["refused"] = str(b.get("agent")).strip().lower()
                pl.log("agent", sid, "is a guest:", refused)
            if before and before in pl.config["sessions"] and sid not in pl.config["sessions"]:
                pl.config["sessions"][sid] = dict(pl.config["sessions"][before])
                pl.save_config()
            if not rec.get("summary") and agent.get("summary"):
                rec.update(summary=agent["summary"], headline=agent.get("headline", ""), summary_ts=agent.get("summary_ts") or time.time())
            held, held_before = pl.limits.settle(limits, rec, agent, started_as)
            pl.save_agents()
            # Only now that it has its agent: a worker back from /clear is known by its agent, and must not pass
            # for a standing agent that could take the lead (i79).
            pl.note_lone_leads()
            # A nickname you gave this agent is its name: another live one that took it first (registering
            # sooner after a daemon restart) moves aside.
            nick = pl.session_cfg(sid)["nickname"]
            for other in [r for r in pl.sessions.values() if nick and r["id"] != sid and pl.is_live(r)
                          and not r.get("declared") and not pl.session_cfg(r["id"])["nickname"] and pl.display_name(r).lower() == nick.lower()]:
                other["name"] = pl.unique_name(other["name"], other["id"])
                pl.log("agent", other["id"], "renamed", other["name"], "for", sid)
            pl.adopt(rec, old, spawn)
            pl.follow_agent(rec)
            previous = pl.dir_summaries.get(rec.get("cwd", ""))
            if held or previous and previous["ts"] < time.time() - pl.DIR_MEMORY_S:
                previous = None
        pl.log("agent", sid, rec.get("name"))
        pl.sync_soon()  # herdr_first: its herdr tab's space and name
        pl.save_running()
        with pl.lock:  # client_config walks the sessions, which every other agent registering now is changing
            out = {"id": sid, "name": pl.display_name(rec), "config": pl.client_config(sid), "previous": previous, "declared": declared, "guest": refused,
                   "limits": pl.limits.shown(held), "limits_kept": held_before}
            if secret:
                out["secret"] = secret
        return self.reply(200, out)

    # Every route that acts as one session, or hands back its settings (its delivery mark among them), takes that
    # session's secret: the key alone would let any agent move, rename or retire another, or read its config.
    # config checks for itself (muting another agent is allowed); clear and terminate are the browser's alone.
    if (len(rest) >= 3 and rest[0] == "sessions" and rest[2] not in ("config", "clear", "terminate")
            or len(rest) == 2 and rest[0] == "sessions" and method == "DELETE"):
        with pl.lock:
            known = rest[1] in pl.sessions or rest[1] in pl.session_secrets
        if known and not self.acts_as(rest[1]):
            return self.reply(403, pl.NOT_THAT_SESSION)

    if len(rest) == 3 and rest[0] == "sessions" and rest[2] == "exiting" and method == "POST":
        b = self.body()
        with pl.lock:
            rec = pl.sessions.get(rest[1])
            if rec is None:
                return self.reply(404, {"error": "unknown agent; register again"})
            if not pl.secret_ok(rest[1], b.get("secret")):
                return self.reply(403, pl.NOT_THAT_SESSION)
            ok = pl.exiting(rec)
        pl.log("terminate", rest[1], "exiting" if ok else "exit refused: the ask was called off")
        return self.reply(200, {"exit": ok})

    if len(rest) == 3 and rest[0] == "sessions" and rest[2] == "heartbeat" and method == "POST":
        sid = rest[1]
        b = self.body()
        with pl.lock:
            rec = pl.sessions.get(sid)
            if rec is None:
                return self.reply(404, {"error": "unknown agent; register again"})
            # A heartbeat takes the session's mail and sets what others see of it: only the session itself beats.
            if not pl.secret_ok(sid, b.get("secret")):
                return self.reply(403, pl.NOT_THAT_SESSION)
            pl.secret_shown(sid, b.get("secret"))
            back = not pl.is_live(rec)
            rec["last_seen"] = time.time()
            if back:  # it was silent past its ttl without being dropped: what was held for it meanwhile is its own
                pl.adopt(rec)
            if "busy" in b:
                if rec.get("busy") and not b["busy"]:
                    pl.discord_turn_done(rec)
                pl.set_busy(rec, b["busy"])
            if b.get("activity"):
                pl.discord_activity(rec, b["activity"])
            if isinstance(b.get("context"), (int, float)):
                rec["context"] = max(0, min(100, int(b["context"])))
            if isinstance(b.get("branch"), str):
                rec["branch"] = b["branch"][:200]
            # The model and effort its last turn ran on, for its row in the herdr app's agents list.
            for k in ("model", "effort"):
                if isinstance(b.get(k), str) and b[k]:
                    rec[k] = b[k][:80]
            pl.note_messaging_socket(rec, b)
            pl.note_mark_held(rec, b)
            # When it queued /reload-plugins for a newer peerlink that hasn't run yet; 0 once none is waiting.
            if isinstance(b.get("reload_queued"), (int, float)):
                rec["reload_queued"] = b["reload_queued"] / 1000 if b["reload_queued"] else None
            if "stuck" in b:
                pl.note_stuck(rec, b["stuck"])
            pl.note_lone_leads()
            if b.get("summary") is not None:
                if b["summary"][:500] != rec.get("summary"):
                    rec["summary_ts"] = time.time()
                rec["summary"] = b["summary"][:500]
                # A few words for lists, from the summary model; a summary set by hand has none and the web UI cuts one.
                rec["headline"] = str(b.get("headline") or "")[:80]
                if b.get("summary_kind") in ("model", "manual"):
                    pl.remember_dir(rec)
            pl.agent_seen(rec)
            cfg = pl.client_config(sid)
        pl.ack(sid, b.get("ack"), b.get("holding"))
        # Only a heartbeat that reads messages takes them: one that just sets the summary (no ack, or inbox: false)
        # would drop them, as it did a new worker's first prompt.
        reads = b.get("inbox") is not False and ("ack" in b or "summary" not in b)
        inbox = [] if cfg["muted"] or not reads else pl.take_inbox(sid, track="ack" in b)
        wait = b.get("wait")
        if reads and not inbox and not cfg["muted"] and isinstance(wait, (int, float)) and not isinstance(wait, bool) and wait > 0:
            inbox = pl.hold_for_inbox(sid, wait, "ack" in b)
        others = pl.peer_count(sid) + len(pl.config.get("remotes", []))
        with pl.lock:
            held = pl.limit_for(sid)
            tried = bool(pl.usage_limit) and pl.probing(sid, time.time())
        out = {"name": pl.display_name(rec), "config": cfg, "inbox": inbox, "peer_count": others, "limit": held}
        if tried:
            out["probe"] = True  # its limit is off for one try: a turn that goes through lifts it for everyone
        if rec.get("terminate"):
            out["terminate"] = rec["terminate"]
        if rec.get("clear"):
            out["clear"] = rec.pop("clear")
        if rec.get("run"):
            out["run"] = rec.pop("run")
        return self.reply(200, out)

    if len(rest) == 3 and rest[0] == "sessions" and rest[2] == "config" and method == "POST":
        # One agent's settings, merged here: a page or plugin holding an old copy of every agent's
        # settings must not overwrite changes made since.
        sid = rest[1]
        b = self.body()
        # Only a session this daemon knows has settings: a mute set on the user, a space, a chat or a folder
        # ("folder:*" is where a reply waits for a folder's next agent) would hold back what goes there.
        if pl.reserved_id(sid):
            return self.reply(400, {"error": "that is no agent's id: settings are kept only for agents"})
        with pl.lock:
            known = sid in pl.sessions or (browser and not self.key_ok() and sid in pl.config["sessions"])
        if not known:
            return self.reply(404, {"error": "unknown agent"})
        own = self.acts_as(sid)
        # Another agent (/peerlink mute, peerlink mute) may mute or unmute one, and gets none of its settings back.
        if not own and set(b) - {"muted", "secret", "by"}:
            return self.reply(403, pl.NOT_THAT_SESSION)
        with pl.lock:
            cur = pl.config["sessions"].setdefault(sid, {})
            was = pl.sessions.get(sid) or {}
            if b.get("nickname") and (was.get("declared") or pl.named_agent(b["nickname"])):
                return self.reply(409, {"error": "a named agent keeps its name, and no other agent takes it"})
            # A nickname is the name every agent sees this one by: never one that reads as your user or peerlink.
            # One it already has may be saved again unchanged.
            why = b.get("nickname") and b["nickname"] != cur.get("nickname") and (
                pl.name_refused(b["nickname"]) if isinstance(b["nickname"], str) else "a nickname is text")
            if why:
                return self.reply(400, {"error": why})
            # Nor one another agent has (a live one, the rules lead, one given up less than a day ago), as a rename
            # refuses it: the nickname reclaim at registration would push the live one that has it aside.
            taken = b.get("nickname") and b["nickname"] != cur.get("nickname") and pl.name_holder(
                b["nickname"], was or {"id": sid, "agent": pl.agent_of.get(sid, "")})
            if taken:
                pl.log("agent", sid, "nickname refused:", taken)
                return self.reply(409, {"error": taken})
            for k in ("nickname", "muted", "auto_wake"):
                if k in b:
                    cur[k] = b[k]
            rec = pl.sessions.get(sid)
            if "auto_approve" in b and rec and rec.get("cwd"):
                if not browser or self.key_ok():
                    return self.reply(403, {"error": "auto-approve is set only from the web UI"})
                folders = [f for f in pl.config.get("auto_approve_folders") or [] if f != rec["cwd"]]
                pl.config["auto_approve_folders"] = folders + [rec["cwd"]] if b["auto_approve"] else folders
            # A role set here is this agent's alone, kept across /clear and resume; empty falls back to the folder's.
            if "role" in b:
                cur["role"] = str(b["role"] or "").strip()[:pl.ROLE_MAX]
            rec = pl.sessions.get(sid)
            if rec and "nickname" in b:
                pl.name_folder(rec, b["nickname"])
            pl.save_config()
        pl.forget_spaces()
        if not own:
            return self.reply(200, {"ok": True})
        with pl.lock:
            return self.reply(200, {"config": pl.client_config(sid), "sessions": pl.config["sessions"]})

    if len(rest) == 3 and rest[0] == "sessions" and rest[2] in ("space", "space-file") and method == "POST":
        with pl.lock:
            rec = pl.sessions.get(rest[1])
        if rec is None:
            return self.reply(404, {"error": "unknown agent"})
        # From /peerlink-spaces in that agent: its own space (other agents in its folder stay put), or the parent of the
        # space it's in. From the agent itself, it's a self-move, which a place you set and its herdr tab outrank.
        # Only that session (its secret) or you move it: the key alone is every agent's, and its move would read as the
        # agent's own. Checked here too, not only by the sessions gate above, since a self-move is recorded as one.
        owner = bool(browser) and not self.key_ok()
        if not owner and not self.acts_as(rest[1]):
            return self.reply(403, pl.NOT_THAT_SESSION)
        b = self.body()
        by = "user" if owner else "self"
        code, out = pl.set_parent(pl.space_of(rec)[0], b.get("parent")) if "parent" in b else pl.set_agent_space(rec["id"], b.get("space"), by=by)
        with pl.lock:
            return self.reply(code, {**out, "config": pl.client_config(rec["id"])})

    if len(rest) == 2 and rest[0] == "sessions" and method == "DELETE":
        b = self.body()
        with pl.lock:
            if not pl.secret_ok(rest[1], b.get("secret")):
                return self.reply(403, {"error": "only the session itself says it ended"})
            if not pl.unsecured(rest[1]):  # its process still runs, so it may be someone else saying it ended
                if pl.session_secrets.pop(rest[1], None):
                    pl.save_agents()  # or a daemon restart brings it back, and the resume is refused
            pl.session_left(rest[1], (q.get("reason") or [""])[0])
            pl.session_gone(rest[1])
        pl.save_running()
        return self.reply(200, {"ok": True})

    if len(rest) == 3 and rest[0] == "sessions" and rest[2] == "role" and method == "POST":
        b = self.body()
        return self.reply(*pl.set_member_role(rest[1], b.get("agent"), b.get("role")))

    if len(rest) == 3 and rest[0] == "sessions" and rest[2] == "retire" and method == "POST":
        return self.reply(*pl.retire(rest[1], self.body()))

    if len(rest) == 3 and rest[0] == "sessions" and rest[2] == "goal" and method == "POST":
        return self.reply(*pl.set_goal(rest[1], self.body()))

    if len(rest) == 3 and rest[0] == "sessions" and rest[2] == "link" and method == "POST":
        return self.reply(*pl.broker_link(rest[1], self.body()))

    if len(rest) == 2 and rest[0] == "names" and method == "GET":
        # For `peerlink agent new` and `peerlink start`: whether a name is someone else's, and where it runs now.
        with pl.lock:
            live = pl.running_as(rest[1])
            return self.reply(200, {"name": rest[1], "held": pl.name_holder(rest[1]), "running": pl.runs_where(live) if live else ""})

    if len(rest) == 3 and rest[0] == "sessions" and rest[2] == "rename" and method == "POST":
        return self.reply(*pl.rename_self(rest[1], self.body().get("name")))

    if len(rest) == 4 and rest[0] == "sessions" and rest[2] == "threads" and rest[3] == "close" and method == "POST":
        return self.reply(*pl.close_threads(rest[1], self.body().get("ids") or []))

    if len(rest) == 3 and rest[0] == "sessions" and rest[2] == "threads" and method == "GET":
        with pl.lock:
            rec = pl.sessions.get(rest[1])
            if rec is None:
                return self.reply(404, {"error": "unknown agent"})
            return self.reply(200, pl.open_threads(rec))

    if rest == ["spawns"] and method == "POST":
        refused = self.not_actor(self.body())
        if refused:
            return self.reply(*refused)
        code, out = pl.request_spawn(self.body())
        return self.reply(code, out)
    if rest == ["schedules"] and method == "GET":
        # Every schedule is yours to see, in the browser; a key caller sees the ones its agent asked for, in this
        # session or an earlier one, and the ones that run as it.
        sid = None if browser and not self.key_ok() else self.own_share(q)
        if sid is None and not (browser and not self.key_ok()):
            return self.reply(403, pl.NOT_YOUR_SHARE)
        with pl.lock:
            rec = pl.sessions.get(sid) if sid else None
            return self.reply(200, {"schedules": [pl.sched_view(c) for c in sorted(pl.schedules.values(), key=lambda c: -c["created"])
                                                  if sid is None or pl.asked_by(sid, c) or pl.schedule_mine(rec, c)]})
    if rest == ["schedules"] and method == "POST":
        b = self.body()
        if browser and not self.key_ok():
            code, out = pl.create_schedule(b)
        else:
            refused = self.not_actor(b)
            if refused:
                return self.reply(*refused)
            with pl.lock:
                by = pl.sessions.get(str(b.get("by") or ""))
            if by is None:
                return self.reply(403, {"error": "unknown agent; register again"})
            code, out = pl.create_schedule(b, by)
        return self.reply(code, out)
    # Only you edit a schedule, from the web UI: an agent cancels its own and asks for a new one.
    if len(rest) == 2 and rest[0] == "schedules" and method == "POST":
        if not browser:
            return self.reply(403, {"error": "only your user edits a schedule, from the web UI; cancel it and ask for a new one"})
        return self.reply(*pl.edit_schedule(rest[1], self.body()))
    # Only you turn a schedule back on: an agent asks for a new one.
    if len(rest) == 3 and rest[0] == "schedules" and rest[2] == "enable" and method == "POST":
        if not browser:
            return self.reply(403, {"error": "only your user turns a schedule back on, from the web UI; ask for a new one with schedule"})
        return self.reply(*pl.enable_schedule(rest[1]))
    if len(rest) == 3 and rest[0] == "schedules" and rest[2] == "cancel" and method == "POST":
        if browser and not self.key_ok():
            code, out = pl.cancel_schedule(rest[1])
        else:
            asker = str(self.body().get("by") or "")
            refused = self.not_actor(self.body())
            if refused:
                return self.reply(*refused)
            with pl.lock:
                by = pl.sessions.get(asker)
            if by is None:
                return self.reply(403, {"error": "unknown agent; register again"})
            code, out = pl.cancel_schedule(rest[1], by)
        return self.reply(code, out)
    if len(rest) == 3 and rest[0] == "spawns" and rest[2] == "cancel" and method == "POST":
        # An agent withdraws a start it asked for (or one in a space it leads) while it's pending or queued; you deny it.
        if browser and not self.key_ok():
            return self.reply(*pl.cancel_spawn(rest[1]))
        refused = self.not_actor(self.body())
        if refused:
            return self.reply(*refused)
        with pl.lock:
            by = pl.sessions.get(str(self.body().get("by") or ""))
        if by is None:
            return self.reply(403, {"error": "unknown agent; register again"})
        return self.reply(*pl.cancel_spawn(rest[1], by))
    if rest == ["spawns"] and method == "GET":
        # Every start is yours to see, in the browser; a key caller sees the ones its own session asked for.
        sid = None if browser and not self.key_ok() else self.own_share(q)
        if sid is None and not (browser and not self.key_ok()):
            return self.reply(403, pl.NOT_YOUR_SHARE)
        with pl.lock:
            return self.reply(200, {"spawns": [x for x in sorted(pl.spawns.values(), key=lambda x: -x["created"]) if sid is None or pl.asked_by(sid, x)]})
    if len(rest) == 3 and rest[0] == "sessions" and rest[2] == "ack" and method == "POST":
        b = self.body()
        # Acking takes mail away from the session: only it (its secret) or you. The key alone is every agent's.
        if not self.acts_as(rest[1]):
            return self.reply(403, pl.NOT_THAT_SESSION)
        pl.ack(rest[1], b.get("ids"))
        return self.reply(200, {"ok": True})
    if len(rest) == 3 and rest[0] == "sessions" and rest[2] == "limit" and method == "POST":
        # The agent's plugin: its turn died on the usage limit, or (lifted) one went through again.
        with pl.lock:
            rec = pl.sessions.get(rest[1])
        if rec is None:
            return self.reply(404, {"error": "unknown agent; register again"})
        b = self.body()
        code, out = pl.lift_limit(f"{pl.display_name(rec)}'s turn went through") if b.get("lifted") else pl.hit_limit(rec, b)
        return self.reply(code, out)
    if rest == ["limit", "resume"] and method == "POST":
        # Only you, in the browser; an agent lifts it by getting a turn through.
        if not browser or self.key_ok():
            return self.reply(403, {"error": "the usage limit is resumed from the web UI or Discord"})
        code, out = pl.lift_limit(f"resumed {pl.owner_via(self.owner) if self.owner else 'in the web UI'}")
        return self.reply(code, out)
    if len(rest) == 3 and rest[0] == "sessions" and rest[2] == "clear" and method == "POST":
        # Only you, in the browser: no agent wipes another's context.
        if not browser or self.key_ok():
            return self.reply(403, {"error": "an agent's context is cleared from the web UI"})
        code, out = pl.clear_context(rest[1], pl.owner_via(self.owner) if self.owner else "the web UI")
        return self.reply(code, out)
    if len(rest) == 3 and rest[0] == "sessions" and rest[2] == "terminate" and method == "POST":
        # Only you, in the browser: no agent ends another.
        if not browser or self.key_ok():
            return self.reply(403, {"error": "agents are ended from the web UI or Discord"})
        code, out = pl.terminate(rest[1], pl.owner_via(self.owner) if self.owner else "the web UI")
        return self.reply(code, out)
    if len(rest) == 3 and rest[0] == "spaces" and rest[2] == "lead" and method == "POST":
        # Only you, in the browser: no agent or bot makes itself, or another, a lead.
        if not browser or self.key_ok():
            return self.reply(403, {"error": "a space's lead is set in the web UI"})
        b = self.body()
        code, out = pl.set_lead(rest[1], str(b.get("cwd") or ""), str(b.get("id") or ""))
        return self.reply(code, out)
    if len(rest) == 3 and rest[0] == "spaces" and rest[2] == "repin" and method == "POST":
        # Only you, in the browser (or a press on your chat): no agent makes itself, or another, a lead.
        if not browser or self.key_ok():
            return self.reply(403, {"error": "a space's lead is set in the web UI"})
        b = self.body()
        return self.reply(*pl.repin_lead(rest[1], str(b.get("id") or ""), pl.owner_via(self.owner) if self.owner else "the web UI"))
    if rest == ["folders", "space"] and method == "POST":
        if not browser or self.key_ok():
            return self.reply(403, {"error": "a folder's space is set in the web UI"})
        b = self.body()
        # With an agent's id, that agent alone; without, the folder (agents opened there later, and any not placed).
        code, out = pl.set_agent_space(str(b["id"]), b.get("space")) if b.get("id") else pl.set_folder_space(str(b.get("cwd") or ""), b.get("space"))
        return self.reply(code, out)
    if len(rest) == 3 and rest[0] == "spaces" and rest[2] == "delete" and method == "POST":
        if not browser or self.key_ok():
            return self.reply(403, {"error": "a space is deleted in the web UI"})
        return self.reply(*pl.delete_space(rest[1]))
    if len(rest) == 3 and rest[0] == "agents" and rest[2] == "limits" and method == "POST":
        # Only you, in the browser on this machine: neither an agent nor a paired device loosens what a launcher set.
        if not browser or self.key_ok() or self.owner:
            return self.reply(403, {"error": "an agent's limits are changed only in the web UI, in your browser"})
        return self.reply(*pl.limits.set_by_user(rest[1], self.body()))

    if len(rest) == 3 and rest[0] == "agents" and rest[2] == "delete" and method == "POST":
        # Only you, in the browser: no agent erases another.
        if not browser or self.key_ok():
            return self.reply(403, {"error": "an agent is deleted in the web UI"})
        return self.reply(*pl.delete_agent(rest[1]))
    if len(rest) == 3 and rest[0] == "spaces" and rest[2] == "parent" and method == "POST":
        if not browser or self.key_ok():
            return self.reply(403, {"error": "where a space sits is set in the web UI"})
        code, out = pl.set_parent(rest[1], self.body().get("parent"))
        return self.reply(code, out)
    if rest == ["links"] and method == "POST":
        # Only you, in the browser: no agent links itself with another.
        if not browser or self.key_ok():
            return self.reply(403, {"error": "links between agents are set in the web UI"})
        body = self.body()
        names = body.get("names")
        code, out = pl.set_links(str(body.get("id") or ""), names if isinstance(names, list) else [])
        return self.reply(code, out)
    if rest == ["members"] and method == "POST":
        # Only you, in the browser: no agent or bot adds itself, or another, to a space.
        if not browser or self.key_ok():
            return self.reply(403, {"error": "an agent's spaces are set in the web UI"})
        body = self.body()
        spaces = body.get("spaces")
        code, out = pl.set_members(str(body.get("cwd") or ""), spaces if isinstance(spaces, list) else [], str(body.get("id") or ""))
        return self.reply(code, out)
    if rest == ["web", "send"] and method == "POST":
        # Only you, in the browser: it goes out in your name.
        if not browser or self.key_ok():
            return self.reply(403, {"error": "messages from you are sent from the web UI"})
        code, out = pl.web_send(self.body())
        return self.reply(code, out)
    if rest == ["inbox"] and method == "GET":
        # What waits on you is yours, in the browser (checked above): a caller with the key gets only what its own
        # session asked of you, with that session's secret, and the same answer for every refused read.
        if "session" not in q:
            return self.reply(200, {"items": pl.inbox_items(), "user": pl.USER_NAME})
        sid = self.own_share(q)
        if sid is None:
            return self.reply(403, pl.NOT_YOUR_INBOX)
        return self.reply(200, {"items": pl.inbox_items(sid), "user": pl.USER_NAME})
    if rest == ["inbox"] and method == "POST":
        # Only you, in the browser: an agent holding the key must not close your tasks or answer for you.
        if not browser:
            return self.reply(403, {"error": "approvals are answered from the web UI, a chat (Discord, Telegram, Slack or Teams) or /peerlink approve or deny in a terminal"})
        code, out = pl.inbox_act(self.body(), via=pl.owner_via(self.owner) if self.owner else None)
        return self.reply(code, out)
    if rest == ["decide"] and method == "GET":
        # What waits for your yes (starts, schedules, rules, resuming after a reboot): all of it in your browser. A key
        # caller (/peerlink approvals in an agent's terminal) gets what its own session asked for; resuming is no one's.
        items = [i for i in pl.inbox_items() if i["kind"] == "approval"]
        if not (browser and not self.key_ok()):
            sid = self.own_share(q)
            if sid is None:
                return self.reply(403, pl.NOT_YOUR_SHARE)
            with pl.lock:
                mine = {x["id"] for kind in (pl.spawns, pl.schedules, pl.rules) for x in kind.values() if pl.asked_by(sid, x)}
            items = [i for i in items if i["id"] in mine]
        return self.reply(200, {"items": items})
    if rest == ["decide"] and method == "POST":
        # /peerlink approve|deny <id> in your terminal: a key holder never decides by itself. You're asked on screen,
        # in a dialog no agent answers, and it's decided only on your yes there.
        b = self.body()
        iid, approve = str(b.get("id") or "").strip(), bool(b.get("approve"))
        item = next((i for i in pl.inbox_items() if i["kind"] == "approval" and i["id"] == iid), None)
        if not item:
            return self.reply(404, {"error": f"nothing waits for your approval as {iid}" if iid else "id is required, like s12"})
        if browser and not self.key_ok():
            return self.reply(*pl.inbox_act({"kind": "approval", "id": iid, "action": "approve" if approve else "deny"}))
        verb = "Approve" if approve else "Deny"
        question = pl.approval_question(verb, item)
        return self.reply(*pl.ask_then(question, verb, lambda: pl.log(
            "decided on screen", iid, *pl.inbox_act({"kind": "approval", "id": iid, "action": "approve" if approve else "deny"}, via="your terminal (confirmed on screen)")[1:])))
    if len(rest) == 2 and rest[0] == "approvals" and method == "GET":
        # An agent says which message it came on and who it is; only your browser may look one up bare.
        web = browser and not self.key_ok()
        if not web and not (q.get("message", [""])[0] and q.get("by", [""])[0]):
            return self.reply(400, {"error": "check_approval needs the message the approval came on, and who's asking"})
        # `by` is the agent about to act on it: only that session's secret backs it, or another agent could pass for
        # the one the approval was given to.
        if not web and not self.acts_as(q.get("by", [""])[0]):
            return self.reply(403, pl.NOT_THAT_SESSION)
        return self.reply(*pl.approval_status(rest[1], q.get("message", [""])[0] or None, None if web else q.get("by", [""])[0]))
    if len(rest) == 3 and rest[0] == "approvals" and rest[2] == "revoke" and method == "POST":
        # Withdrawing one only takes authority away, so anyone may: you in the browser, or an agent that was handed it.
        return self.reply(*pl.revoke_approval(rest[1], "web" if browser and not self.key_ok() else "key"))
    if rest == ["rules"] and method == "GET":
        # Every rule, in your browser; a key caller gets the rules that reach its own session and the ones it asked
        # for (the rules lead, every rule), shown with its secret.
        web = browser and not self.key_ok()
        sid = None if web else self.own_share(q)
        if sid is None and not web:
            return self.reply(403, pl.NOT_YOUR_SHARE)
        with pl.lock:
            if sid is not None and sid not in pl.sessions:  # one whose process ended: what it asked for
                return self.reply(200, {"rules": [pl.rule_view(r) for r in sorted(pl.rules.values(), key=lambda r: r["created"]) if pl.asked_by(sid, r)], "lead": False})
            by = pl.sessions.get(sid if sid is not None else q.get("by", [""])[0])
            lead = pl.is_rules_lead(by)
            shown = pl.rules_for(by) + [r for r in pl.rules.values() if r["status"] == "pending" and r["requester"].get("id") == by["id"]] if by and not lead else sorted(pl.rules.values(), key=lambda r: r["created"])
            return self.reply(200, {"rules": [pl.rule_view(r) for r in shown], "lead": lead})
    if rest == ["rules"] and method == "POST":
        b = self.body()
        if browser and not self.key_ok():
            return self.reply(*pl.add_rule(b))
        refused = self.not_actor(b)
        if refused:
            return self.reply(*refused)
        with pl.lock:
            by = pl.sessions.get(str(b.get("by") or ""))
        if by is None:
            return self.reply(403, {"error": "unknown agent; register again"})
        return self.reply(*pl.add_rule(b, by))
    # The rules lead asks for a change, then sends your answer from its terminal.
    if rest[:2] == ["rules", "lead"] and len(rest) in (2, 3) and method == "POST" and rest[2:] in ([], ["confirm"]):
        b = self.body()
        with pl.lock:
            by = pl.sessions.get(str(b.get("by") or ""))
        if by is None:
            return self.reply(403, {"error": "unknown agent; register again"})
        refused = self.not_actor(b)
        if refused:
            return self.reply(*refused)
        return self.reply(*(pl.confirm_lead_change(by, b) if rest[2:] else pl.propose_lead_change(by, b)))
    # Only you change or drop a rule (or the rules lead, above, on your Yes in its terminal): an agent proposes one.
    if len(rest) == 2 and rest[0] == "rules" and method == "POST":
        if not browser:
            return self.reply(403, {"error": "only your user changes or removes a rule, from the web UI: ask them"})
        return self.reply(*pl.edit_rule(rest[1], self.body()))
    if len(rest) == 2 and rest[0] == "tasks" and method == "GET":
        # Any task, in your browser; a key caller one on its own session's tree, shown with that session's secret.
        if browser and not self.key_ok():
            return self.reply(*pl.task_view(rest[1]))
        sid = self.own_share(q)
        with pl.lock:
            by = pl.sessions.get(sid) if sid is not None else None
        if by is None:
            return self.reply(403, pl.NOT_YOUR_SHARE)
        return self.reply(*pl.task_view(rest[1], by))
    if len(rest) == 3 and rest[0] == "tasks" and rest[2] == "note" and method == "POST":
        # A note reaches every owner under the task, in the name it gives: only that session (its secret) or you.
        refused = self.not_actor(self.body())
        if refused:
            return self.reply(*refused)
        return self.reply(*pl.task_note(rest[1], self.body()))
    if rest == ["tasks"] and method == "GET":
        # Every task, yours among them, in your browser; a key caller the ones its own session asked for or owns.
        if browser and not self.key_ok():
            with pl.lock:
                return self.reply(200, {"tasks": sorted(pl.tasks.values(), key=lambda t: -t["created"])[:500]})
        sid = self.own_share(q)
        if sid is None:
            return self.reply(403, pl.NOT_YOUR_SHARE)
        with pl.lock:
            return self.reply(200, {"tasks": pl.session_tasks(sid)[:500]})
    if len(rest) == 2 and rest[0] == "tasks" and method == "POST":
        web = bool(browser) and not self.key_ok()
        refused = None if web else self.not_actor(self.body())
        if refused:
            return self.reply(*refused)
        code, out = pl.update_task(rest[1], self.body(), web=web)
        return self.reply(code, out)

    if rest == ["conversation"] and method == "GET":
        return self.reply(200, {"messages": pl.conversation(q.get("a", [""])[0], q.get("b", [""])[0])})
    if rest == ["messages"]:
        if method == "GET":
            limit = max(1, int(q.get("limit", ["100"])[0]))
            with pl.lock:
                if "session" not in q:  # the browser's, checked above
                    return self.reply(200, {"messages": pl.messages[-limit:]})
                sid = q["session"][0]
            if self.own_share({"session": [sid], "secret": q.get("secret", [""])}) is None:
                return self.reply(403, pl.NOT_YOUR_MAIL)
            with pl.lock:
                return self.reply(200, {"messages": pl.session_mail(sid, limit)})
        if method == "POST":
            b = self.body()
            if self.via_remote and "@" not in str(b.get("from", "")):
                # Another machine's daemon forwards its agents as id@host; it can't speak as you or as a local agent.
                return self.reply(403, {"error": "a remote message comes from id@host"})
            # The key is every agent's: it speaks only as an agent registered here, never as you or a chat.
            if not self.via_remote and (b.get("from") not in pl.sessions or pl.reserved_id(b.get("from"))):
                return self.reply(404, {"error": "unknown agent; register again"})
            if not self.via_remote:
                # Speaking as a session takes its secret (or you): the key alone is every agent's, so a session
                # running with none (an older plugin's) is spoken for by no key caller.
                if not self.acts_as(b["from"]):
                    return self.reply(403, pl.NOT_THAT_SESSION)
                # Who it comes from is the daemon's to say: send() names a local sender from its own record.
                for k in ("from_name", "from_host", "origin_id", "space", "spaces"):
                    b.pop(k, None)
            b.pop("secret", None)  # never stored with the message or handed to another machine
            code, res = pl.send(b)
            return self.reply(code, res)

    if rest and rest[0] == "discord":
        # Who may talk to your agents is yours to say, as for Telegram and Slack: changes come from your browser.
        if method != "GET" and (not browser or self.key_ok()):
            return self.reply(403, {"error": "Discord is set up from the web UI"})
        return self.discord_api(rest[1:], method, q)
    if rest and rest[0] == "telegram":
        # Who may talk to your agents is yours to say: changes come from your browser, never an agent holding the key.
        if method != "GET" and (not browser or self.key_ok()):
            return self.reply(403, {"error": "Telegram is set up from the web UI"})
        return self.telegram_api(rest[1:], method)
    if rest and rest[0] == "agentchannel":
        # Clients (who) may be added and revoked by a caller with the key, the way your services agent keeps their
        # tokens, and the channel switched off or on; its port and where new clients land (default_to) are yours,
        # from the browser.
        b = self.body() if method in ("POST", "PUT") else {}
        # Approving a registration is yours alone; turning one down (dismiss) is anyone's with the key.
        if method == "PUT" and rest == ["agentchannel"] and (not browser or self.key_ok()) and set(b) - {"enabled", "dismiss"}:
            return self.reply(403, {"error": "approving registrations, the port and where clients land are set from the web UI"})
        # Who may approve for you is yours alone: never an agent's, with the key or not.
        if rest[1:2] == ["delegation"] and method != "GET" and (not browser or self.key_ok()):
            return self.reply(403, {"error": "delegated approvals are set from the web UI"})
        return self.reply(*pl.agents_api(rest[1:], method, b, via="web" if browser and not self.key_ok() else "key"))
    if rest and rest[0] == "slack":
        if method != "GET" and (not browser or self.key_ok()):
            return self.reply(403, {"error": "Slack is set up from the web UI"})
        return self.slack_api(rest[1:], method)
    if rest and rest[0] == "teams":
        # Signing in as you is yours alone: from your browser, never an agent holding the key.
        if method != "GET" and (not browser or self.key_ok()):
            return self.reply(403, {"error": "Teams is set up from the web UI"})
        return self.teams_api(rest[1:], method)

    if len(rest) == 2 and rest[0] == "issues" and method == "POST":
        # Triage is yours, in the browser: accepting makes a task for the maintainer, so an agent holding the key
        # must not accept, dismiss, close or note a report, not even with your cookie beside the key.
        if not browser or self.key_ok():
            return self.reply(403, {"error": "feedback is triaged from the web UI, in your browser"})
        code, out = pl.update_feedback(rest[1], self.body())
        return self.reply(code, out)
    if rest == ["issues"]:
        if method == "GET":
            # All feedback, in your browser; a key caller what its own session reported.
            sid = None if browser and not self.key_ok() else self.own_share(q)
            if sid is None and not (browser and not self.key_ok()):
                return self.reply(403, pl.NOT_YOUR_SHARE)
            with pl.lock:
                items = sorted((f for f in pl.feedback.values() if sid is None or f.get("from") == sid), key=lambda i: i["ts"])
                items = items[-max(1, int(q.get("limit", ["500"])[0])):]
            return self.reply(200, {"issues": items, "path": pl.ISSUES_PATH})
        if method == "POST":
            b = self.body()
            # A report's writer is never the user, peerlink, a space, a chat or another machine: those ids are
            # refused here as at registration, so no report reads as theirs.
            if b.get("from") and pl.reserved_id(b["from"]):
                forged = repr(str(b["from"])[:80])
                pl.log("issue", forged, "refused: a reserved id")
                return self.reply(400, {"error": f"{forged} is reserved: a report's writer is a session "
                                                 "id, with no ':', '@' or '#', and isn't user, peerlink, space, lead or a chat's name"})
            # A report names its writer: one naming a session here shows that session's secret, as a send does.
            # Also while the session is between registrations (a daemon restart): its secret still counts.
            with pl.lock:
                named = str(b.get("from") or "")
                named = named in pl.sessions or named in pl.session_secrets
            if named and not self.acts_as(str(b["from"])):
                return self.reply(403, pl.NOT_THAT_SESSION)
            b.pop("secret", None)
            code, res = pl.report_issue(b)
            return self.reply(code, res)

    if rest == ["restart"] and method == "POST":
        if not (browser and not self.key_ok()):
            return self.reply(*pl.ask_then("Restart the peerlink daemon?", "Restart", lambda: pl.restart_self(self.server)))
        self.reply(200, {"ok": True})
        threading.Thread(target=pl.restart_self, args=(self.server,), daemon=True).start()
        return

    if rest == ["shutdown"] and method == "POST":
        # A plugin replacing this daemon with the build it ships (newer, or the same version with other code) goes
        # straight through, as an update must; any other key holder's stop is asked on screen.
        b = self.body()
        theirs = str(b.get("version") or "")
        replacing = bool(theirs) and (pl.version_tuple(theirs) > pl.version_tuple(pl.VERSION)
                                      or (theirs == pl.VERSION and bool(b.get("code")) and b.get("code") != pl.CODE))
        if not (browser and not self.key_ok()) and not replacing:
            return self.reply(*pl.ask_then("Stop the peerlink daemon? Agents start it again when they next need it.", "Stop",
                                        self.server.shutdown))
        self.reply(200, {"ok": True})
        threading.Thread(target=self.server.shutdown, daemon=True).start()
        return

    return self.reply(404, {"error": "not found"})


# The peer keys (see peer_key) each agent's last peer list gave it, by session id: what its next `known` may name.
# In memory: after a daemon restart a moved peer reads as gone once, as before this was kept.
_shown_to = {}


def peer_key(p):
    """How an agent's peer list names a peer: name, or name@host for one on another machine."""
    return f"{p['name']}@{p.get('host')}" if p.get("remote") else p["name"]

