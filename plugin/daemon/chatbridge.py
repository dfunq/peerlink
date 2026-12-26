"""The daemon's side of the chat bridges: Discord, Telegram, Slack, Teams and the Agents channel.

Their bots, channel mappings, slash commands, what you post reaching your agents, and activity reactions. The
platforms' own clients are discordlink, telegramlink, slacklink, teamslink and agentslink.

Moved out of peerlinkd.py unchanged. Daemon state and helpers are reached as pl.<name> (pl is the peerlinkd module),
so a test that patches peerlinkd still reaches this code; peerlinkd imports every name defined here back.
"""

import json
import os
import re
import threading
import time

import agentslink
import chatlink
import discordlink
import slacklink
import teamslink
import telegramlink
import peerlinkd as pl


# -- Discord ---------------------------------------------------------------------------------------
# The mapping: each Discord channel has agents, each one ticked to receive (your messages reach it: every such
# agent gets them, "name: ..." reaches one alone) and to send (it may post there). Agents are kept by folder,
# so a mapping survives a restart, /clear or a new session. Direct messages go to `dm`.
discord = {"token": "", "app_id": "", "user": "", "enabled": True, "routes": [], "dm": "",
           # What agents may do beyond text, each a switch on the Channels page.
           "buttons": True, "files_out": True, "files_in": True, "max_file_mb": 10,
           # Bot user IDs whose posts reach agents as yours do (a voice assistant, say); other bots are ignored.
           "trusted_bots": [],
           # People's user IDs who may talk to agents and answer buttons as you do, beside the app's owner or team.
           "allowed_users": []}
# Telegram's bot, beside Discord's in the same file. Its chats map to agents in `routes`, as "tg:<chat id>".
TELEGRAM = {"token": "", "user": "", "enabled": True,
            # Nobody may talk to agents until listed here (Telegram user ids): anyone can find a bot by name.
            "allowed_users": [],
            "chats": {},  # "tg:<id>" -> title, every chat the bot has heard from, for the mapping's picker
            "strangers": []}  # the last few people who wrote without being allowed, offered on the Channels page
# Slack's app, likewise: `token` is the bot token (xoxb-), `app_token` the one Socket Mode connects with (xapp-).
# Its conversations map to agents in `routes`, as "slack:<channel id>".
SLACK = {"token": "", "app_token": "", "user": "", "team": "", "enabled": True,
         "allowed_users": [],  # Slack user ids; everyone in the workspace can message the app, so nobody until listed
         "trusted_bots": [],
         "chats": {},  # "slack:<id>" -> name, every conversation the app is in
         "strangers": []}
# Teams, signed in as you (teamslink): `token` is the refresh token, `client_id` an app of your own or "" for the
# default. Its chats map to agents in `routes`, as "teams:<chat id>"; only mapped chats are read.
TEAMS = {"token": "", "client_id": "", "tenant": "", "user": "", "enabled": True,
         "allowed_users": [],  # Entra user ids besides yours, for group chats
         "chats": {},  # "teams:<id>" -> title, your chats
         "strangers": []}
# Agents outside this machine, over MCP (agentslink): each client is a chat, "agents:<name>", mapped like any other.
# Only its token's sha256 is kept. Clients are added and revoked with `peerlinkd.py agents ...`; where a new one lands
# (default_to) and the channel's switch are yours, from the web UI.
AGENTS = {"enabled": True, "port": agentslink.PORT, "default_to": "",
          "registration": False,  # whether POST /register takes requests, which you approve in the web UI
          "pending": [],  # [{name, token_sha256, code, ip, ts}]: registrations waiting for you, newest first
          "clients": {},  # name -> {token_sha256, enabled, rate_per_min, added}
          "chats": {},  # "agents:<name>" -> name, for the mapping's picker
          # Delegated approvals, all set from your browser only: the one switch for them all, then each client's grant,
          # ticked on its mapping (see grant_problem), and names that may never have one.
          "delegated_approvals": False,
          "delegates": {},  # name -> {on, scopes, receivers, spaces, granted, expires}
          "never_delegate": []}
DISCORD_FILES = os.path.join(pl.HOME, "files", "discord")  # what you attach on Discord, for the agent to read
discord_bot = [None]
telegram_bot = [None]
slack_bot = [None]
teams_bot = [None]
agents_bot = [None]
teams_signin = {}  # a sign-in under way: a device code {user_code, verification_uri, …} or a browser one {browser, auth_url, close}, with expires_at, error


def load_discord():
    data = pl.read_json(pl.DISCORD_PATH, {})
    if isinstance(data, dict):
        discord.update(data)
    discord["routes"] = [clean_route(r) for r in discord.get("routes", []) if r.get("channel_id")]
    for key, defaults in (("telegram", TELEGRAM), ("slack", SLACK), ("teams", TEAMS), ("agents", AGENTS)):
        own = discord.setdefault(key, {})
        for k, v in defaults.items():
            own.setdefault(k, json.loads(json.dumps(v)))
    discord["agents"]["clients"] = agentslink.clean_clients(discord["agents"].get("clients"))


def clean_route(r):
    """A channel's mapping as {channel_id, agents: [{cwd, name, receives, sends}]}. `name` picks one agent where several
    share the folder; without it (mappings before 0.8.64) the entry is the folder's. Before 0.8.36 it was a master and
    members, both of which got messages and posted, and kinds: those become agents that do both."""
    agents = r.get("agents")
    if agents is None:
        agents = [{"cwd": c, "receives": True, "sends": True} for c in [r.get("master")] + list(r.get("members") or [])]
    out, seen = [], set()
    for a in agents:
        cwd, name = str(a.get("cwd") or ""), str(a.get("name") or "").strip()
        if cwd and (cwd, name.lower()) not in seen:
            seen.add((cwd, name.lower()))
            out.append({"cwd": cwd, "name": name, "receives": bool(a.get("receives")), "sends": bool(a.get("sends"))})
    return {"channel_id": str(r["channel_id"]), "agents": out}


def receivers(route):
    """The agents a channel's messages reach, as its entries, in order: each gets them unless one is named or replied
    to, and the first gets a task."""
    return [a for a in route.get("agents", []) if a.get("receives")]


def entry_is(a, cwd, name=""):
    """Whether a channel's entry is this agent: its folder, and its name when the entry names one. No name to check
    (a folder alone) matches any entry there."""
    if pl.named_agent(a.get("name")):
        return a["name"].lower() == name.lower()  # a named agent is its name, wherever it runs
    return a["cwd"] == cwd and (not a.get("name") or not name or a["name"].lower() == name.lower())


def entry_agent(a):
    """The live agent a channel's entry reaches: the one it names, else the folder's."""
    if not a.get("name"):
        return pl.successor(a["cwd"])
    if pl.named_agent(a["name"]):
        return pl.live_named(a["name"])
    named = [r for r in pl.sessions.values() if pl.is_live(r) and r.get("cwd") == a["cwd"] and pl.display_name(r).lower() == a["name"].lower()]
    return max(named, key=lambda r: r["last_seen"]) if named else None


def entry_label(a):
    return a.get("name") or folder_name(a["cwd"])


def save_discord():
    with pl.lock:  # no other thread changes it mid-dump
        pl.write_json(pl.DISCORD_PATH, discord, indent=2)


def start_discord():
    old = discord_bot[0]
    if old:
        old.close()
    discord_bot[0] = None
    if discord.get("token") and discord.get("enabled", True):
        discord_bot[0] = discordlink.Bot(discord["token"], on_discord, pl.log, pl.on_press)
        discord_bot[0].trusted_bots = set(discord.get("trusted_bots") or [])
        discord_bot[0].allowed_users = set(discord.get("allowed_users") or [])
        discord_bot[0].on_command, discord_bot[0].on_autocomplete = on_slash, on_slash_typing
        discord_bot[0].on_unpair = on_discord_unpair


def start_telegram():
    old = telegram_bot[0]
    if old:
        old.close()
    telegram_bot[0] = None
    tg = discord["telegram"]
    if tg.get("token") and tg.get("enabled", True):
        bot = telegram_bot[0] = telegramlink.Bot(tg["token"], on_discord, pl.log, pl.on_press)
        bot.allowed_users = set(tg.get("allowed_users") or [])
        bot.chats = dict(tg.get("chats") or {})
        bot.on_command = on_slash
        bot.on_chat, bot.on_stranger, bot.on_migrate = chat_seen("telegram"), chat_stranger("telegram"), telegram_migrate


def start_slack():
    old = slack_bot[0]
    if old:
        old.close()
    slack_bot[0] = None
    sl = discord["slack"]
    if sl.get("token") and sl.get("app_token") and sl.get("enabled", True):
        bot = slack_bot[0] = slacklink.Bot(sl["token"], sl["app_token"], on_discord, pl.log, pl.on_press)
        bot.allowed_users = set(sl.get("allowed_users") or [])
        bot.trusted_bots = set(sl.get("trusted_bots") or [])
        bot.chats = dict(sl.get("chats") or {})
        bot.on_command = on_slash
        bot.on_chat, bot.on_stranger = chat_seen("slack"), chat_stranger("slack")


def teams_watch():
    """The Teams chats mapped to an agent: the ones read."""
    return [r["channel_id"] for r in discord.get("routes", []) if r["channel_id"].startswith("teams:")]


def teams_refreshed(token):
    with pl.lock:
        discord["teams"]["token"] = token
        save_discord()


def start_teams():
    old = teams_bot[0]
    if old:
        old.close()
    teams_bot[0] = None
    tm = discord["teams"]
    if tm.get("token") and tm.get("enabled", True):
        auth = teamslink.Auth(tm.get("client_id", ""), tm.get("tenant", ""), tm["token"], teams_refreshed)
        bot = teams_bot[0] = teamslink.Bot(auth, on_discord, pl.log, pl.on_press, teams_watch)
        bot.allowed_users = set(tm.get("allowed_users") or [])
        bot.chats = dict(tm.get("chats") or {})
        bot.on_command = on_slash
        bot.on_chat, bot.on_stranger = chat_seen("teams"), chat_stranger("teams")


def teams_signed_in(tokens, client_id, tenant, me):
    """A sign-in finished: keep the refresh token and start reading."""
    with pl.lock:
        discord["teams"].update({"token": tokens["refresh_token"], "client_id": client_id, "tenant": tenant, "enabled": True})
        save_discord()
        me.clear()
    start_teams()
    bot = teams_bot[0]
    if bot:
        bot.auth.take(tokens)


def teams_browser_sign_in(client_id, tenant):
    """Starts Microsoft's sign-in page in your browser, for a tenant that blocks codes; Microsoft sends it back here."""
    old = teams_signin.get("close")
    if old:
        old()
    me = teams_signin

    def failed(text):
        if me.get("browser"):
            me["error"] = text

    flow = teamslink.browser_sign_in(client_id, tenant, lambda tokens: teams_signed_in(tokens, client_id, tenant, me), failed)
    with pl.lock:
        teams_signin.clear()
        teams_signin.update(browser=True, auth_url=flow["auth_url"], expires_at=flow["expires_at"], close=flow["close"], error="")
    return flow


def teams_sign_in(client_id, tenant):
    """Starts Microsoft's device code sign-in; a thread waits for the code to be entered, then keeps the token."""
    code = teamslink.start_sign_in(client_id, tenant)
    with pl.lock:
        if teams_signin.get("close"):
            teams_signin["close"]()
        teams_signin.clear()
        teams_signin.update({k: code[k] for k in ("user_code", "verification_uri", "expires_at")}, error="")
    me = teams_signin

    def wait():
        while time.time() < code["expires_at"] and teams_signin is me and me.get("user_code") == code["user_code"]:
            time.sleep(code["interval"])
            try:
                tokens = teamslink.finish_sign_in(client_id, tenant, code["device_code"])
            except teamslink.TeamsError as err:
                me["error"] = str(err)
                return
            if tokens:
                teams_signed_in(tokens, client_id, tenant, me)
                return
        if me.get("user_code") == code["user_code"]:
            me["error"] = "the code expired before it was entered; start again"
    threading.Thread(target=wait, name="teams-sign-in", daemon=True).start()
    return code


def start_agents():
    """The Agents channel's MCP server, while it's switched on and has a client."""
    old = agents_bot[0]
    if old:
        old.close()
    agents_bot[0] = None
    ag = discord["agents"]
    if ag.get("enabled", True) and (ag.get("clients") or ag.get("registration")):
        agents_bot[0] = agentslink.Bot(lambda: discord["agents"], on_discord, pl.log, pl.HOME, int(ag.get("port") or agentslink.PORT),
                                       on_register=agents_register)


REGISTRATION_TTL_S = 86400
PENDING_MAX = 10


def live_pending():
    """Registrations still waiting, dropping those older than a day. Called with the lock held."""
    now = time.time()
    ag = discord["agents"]
    ag["pending"] = [p for p in ag.get("pending") or [] if now - p.get("ts", 0) < REGISTRATION_TTL_S][:PENDING_MAX]
    return ag["pending"]


def agents_register(name, h, ip):
    """A client's request to be let in, from POST /register: kept for you to approve in the web UI."""
    if not agentslink.NAME_RE.match(name):
        return 400, {"error": "name is lowercase letters, digits and dashes, starting with a letter (up to 31)"}
    if not agentslink.HEX_RE.match(h):
        return 400, {"error": "token_sha256 is the sha256 of your bearer token, as 64 hex characters: printf %s \"$TOKEN\" | shasum -a 256"}
    with pl.lock:
        ag = discord["agents"]
        if name in ag["clients"]:
            return 409, {"error": f"{name} is already a client"}
        if any(c["token_sha256"] == h for c in ag["clients"].values()):
            return 409, {"error": "that token belongs to a client already: make a new one"}
        pending = [p for p in live_pending() if p["name"] != name and p["token_sha256"] != h]
        code = agentslink.pairing_code()
        ag["pending"] = ([{"name": name, "token_sha256": h, "code": code, "ip": ip, "ts": time.time()}] + pending)[:PENDING_MAX]
        save_discord()
        land = ag.get("default_to") or ""
        channel = pl.approval_channel({"id": "", "cwd": land, "name": folder_name(land)}) if land and chat_ready() else ""
    pl.log("agents", "registration from", name, ip, "waits for you")
    if channel:
        pl.post_async([(channel, f"🔑 An outside agent asks to connect on the Agents channel: **{name}** from {ip}, pairing code **{code}**. "
                              f"If whoever runs it tells you that code, approve it in the web UI under Channels → Agents.", None)])
    return 200, {"status": "pending", "name": name, "code": code,
                 "next": "Tell the person who runs this peerlink your pairing code. Once they approve it, your bearer token works on /mcp. "
                         "Until then it gets 401. The request expires in 24 hours."}


def agents_view():
    ag, bot = discord["agents"], agents_bot[0]
    with pl.lock:
        pending = [{k: p[k] for k in ("name", "code", "ip", "ts")} for p in live_pending()]
    return {"enabled": ag.get("enabled", True), "port": int(ag.get("port") or agentslink.PORT), "default_to": ag.get("default_to", ""),
            "registration": bool(ag.get("registration")), "pending": pending,
            "state": bot.state if bot else ("off" if ag.get("clients") else "unconfigured"), "error": bot.error if bot else "",
            "clients": [{"name": n, "enabled": c["enabled"], "rate_per_min": c["rate_per_min"], "added": c["added"],
                         "links": sorted(b if a == n else a for a, b in agentslink.clean_links(ag.get("links"), ag.get("clients", {})) if n in (a, b)),
                         "mapped": any(r["channel_id"] == f"agents:{n}" and receivers(r) for r in discord.get("routes", []))}
                        for n, c in sorted(ag.get("clients", {}).items())],
            "delegation": pl.delegation_view()}


def agents_admin(via, action, **entry):
    """A change to who may call the Agents channel, in its audit log next to the calls themselves."""
    agentslink.audit(pl.HOME, pl.log, admin=action, via=via, **entry)


def agents_api(rest, method, b, via="web"):
    """(code, body) for /api/agentchannel: the Agents channel and its clients. via says who asked, for the audit log:
    "web" (your browser) or "key" (the CLI, or an agent holding the key)."""
    ag = discord["agents"]
    if rest[:1] == ["delegation"]:
        return pl.delegation_api(rest[1:], method, b, via)
    if rest == [] and method == "GET":
        return 200, agents_view()
    if rest == [] and method == "PUT" and (b.get("approve") or b.get("dismiss")):
        code = str(b.get("approve") or b.get("dismiss")).strip().upper()
        if b.get("approve") and not ag.get("default_to"):
            return 400, {"error": "say where new clients land first: pick an agent above"}
        with pl.lock:
            req = next((p for p in live_pending() if p["code"] == code), None)
            if req:
                ag["pending"] = [p for p in ag["pending"] if p is not req]
                save_discord()
        if not req:
            return 404, {"error": f"no registration waiting with code {code}"}
        if b.get("dismiss"):
            pl.log("agents", "registration from", req["name"], "dismissed")
            agents_admin(via, "dismiss", client=req["name"], code=code)
            return 200, agents_view()
        out = agents_api(["clients"], "POST", {"name": req["name"], "token_sha256": req["token_sha256"], "registered": True}, via=None)
        if out[0] != 200:
            return out
        pl.log("agents", "registration from", req["name"], "approved")
        agents_admin(via, "approve", client=req["name"], code=code, ip=req.get("ip", ""))
        return 200, agents_view()
    if rest == [] and method == "PUT":
        with pl.lock:
            before = {k: ag.get(k) for k in ("registration", "default_to", "enabled", "port")}
            if "registration" in b:
                ag["registration"] = bool(b["registration"])
            if "default_to" in b:
                ag["default_to"] = os.path.abspath(os.path.expanduser(str(b["default_to"]))) if str(b["default_to"] or "").strip() else ""
            if "enabled" in b:
                ag["enabled"] = bool(b["enabled"])
            if "port" in b:
                try:
                    port = int(b["port"])
                except (TypeError, ValueError):
                    return 400, {"error": "port is a number"}
                if not 1024 <= port <= 65535 or port == pl.PORT:
                    return 400, {"error": f"port is 1024-65535, and not the daemon's own {pl.PORT}"}
                ag["port"] = port
            save_discord()
            changed = {k: ag.get(k) for k in before if ag.get(k) != before[k]}
        if changed:
            agents_admin(via, "channel", **changed)
        if "enabled" in b or "port" in b or "registration" in b:
            start_agents()
        return 200, agents_view()
    if rest == ["clients"] and method == "POST":
        name = str(b.get("name") or "").strip().lower()
        h = str(b.get("token_sha256") or "").strip().lower()
        if not agentslink.NAME_RE.match(name):
            return 400, {"error": "a client name is lowercase letters, digits and dashes, starting with a letter (up to 31)"}
        if not agentslink.HEX_RE.match(h):
            return 400, {"error": "token_sha256 is the token's sha256, 64 hex characters (the token itself is never sent)"}
        with pl.lock:
            clients, cid = ag["clients"], f"agents:{name}"
            if name in clients and not b.get("replace"):
                return 409, {"error": f"{name} is already a client: revoke it first, or replace its token"}
            if any(c["token_sha256"] == h for n, c in clients.items() if n != name):
                return 409, {"error": "that token belongs to another client"}
            route = next((r for r in discord["routes"] if r["channel_id"] == cid), None)
            if not route and not ag.get("default_to"):
                return 400, {"error": "say where new clients land first: pick an agent's folder for the Agents channel in the web UI, under Channels"}
            try:
                rate = max(1, min(int(b.get("rate_per_min") or (clients.get(name) or {}).get("rate_per_min") or agentslink.POSTS_PER_MIN), 120))
            except (TypeError, ValueError):
                return 400, {"error": "rate_per_min is a number"}
            first = not clients
            registered = bool(b.get("registered") or (clients.get(name) or {}).get("registered"))
            clients[name] = {"token_sha256": h, "enabled": True, "rate_per_min": rate, "added": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            if registered:
                clients[name]["registered"] = True
            # A new token is a new holder of that authority: whatever it could approve for you, it can't now.
            cleared = pl.clear_grant(name)
            ag["chats"][cid] = name
            if not route:
                # It lands with default_to's agent, which may answer it there but never starts a conversation (sends off).
                discord["routes"].append({"channel_id": cid, "agents": [{"cwd": ag["default_to"], "name": "", "receives": True, "sends": False}]})
            save_discord()
        pl.log("agents", "client", name, "added" if first or not b.get("replace") else "given a new token")
        if via:  # an approval writes its own line
            agents_admin(via, "add" if not b.get("replace") else "new-token", client=name, rate_per_min=rate)
        if cleared:
            agents_admin(via or "web", "grant-cleared", client=name, why="new token")
        pl.seed_never_delegate()  # a client the seed file names is on the list from its first post
        if first or not agents_bot[0]:
            start_agents()
        return 200, {"ok": True, "client": name, "channel_id": cid, "port": int(ag.get("port") or agentslink.PORT)}
    if len(rest) == 2 and rest[0] == "clients" and method in ("PUT", "DELETE"):
        name = rest[1]
        with pl.lock:
            if name not in ag["clients"]:
                return 404, {"error": f"no client {name}"}
            change = {}
            if method == "DELETE":
                ag["clients"].pop(name)
                change["grant_cleared"] = pl.clear_grant(name) or None
                ag["links"] = [list(p) for p in agentslink.clean_links(ag.get("links"), ag["clients"])]
                ag["chats"].pop(f"agents:{name}", None)
                discord["routes"] = [r for r in discord["routes"] if r["channel_id"] != f"agents:{name}"]
            else:
                if "enabled" in b:
                    ag["clients"][name]["enabled"] = change["enabled"] = bool(b["enabled"])
                if "rate_per_min" in b:
                    try:
                        ag["clients"][name]["rate_per_min"] = change["rate_per_min"] = max(1, min(int(b["rate_per_min"]), 120))
                    except (TypeError, ValueError):
                        return 400, {"error": "rate_per_min is a number"}
                if "links" in b:
                    # The clients this one may message straight, and that may message it: the whole list, none clears it.
                    want = b["links"] if isinstance(b["links"], list) else str(b["links"] or "").split(",")
                    want = {str(w).strip().lower() for w in want} - {"", name}
                    unknown = sorted(want - set(ag["clients"]))
                    if unknown:
                        return 400, {"error": f"no client {', '.join(unknown)}"}
                    old = agentslink.clean_links(ag.get("links"), ag["clients"])
                    had = {b2 if a2 == name else a2 for a2, b2 in old if name in (a2, b2)}
                    ag["links"] = [list(p) for p in agentslink.clean_links(
                        [p for p in old if name not in p] + [[name, w] for w in want], ag["clients"])]
                    if want != had:
                        change["links"] = sorted(want)
            save_discord()
        pl.log("agents", "client", name, "revoked" if method == "DELETE" else "changed")
        agents_admin(via, "revoke" if method == "DELETE" else "change", client=name, **{k: v for k, v in change.items() if v is not None})
        if method == "DELETE" and not ag["clients"]:
            start_agents()
        return 200, {"ok": True}
    return 404, {"error": "not found"}


def chat_seen(platform):
    """What a platform's bot calls with a chat it has heard from, or one renamed: it's kept for the mapping's picker."""
    def seen(channel_id, title):
        with pl.lock:
            discord[platform]["chats"][channel_id] = title
            save_discord()
    return seen


def chat_stranger(platform):
    """What a platform's bot calls when someone not allowed wrote to it: they're offered on the Channels page, newest
    first, and nothing else happens."""
    def stranger(who):
        pl.log(platform, "ignored a message from", who["name"], who["id"], "(not allowed)")
        with pl.lock:
            own = discord[platform]
            fresh = not any(s["id"] == who["id"] for s in own["strangers"])
            own["strangers"] = [{**who, "ts": time.time()}] + [s for s in own["strangers"] if s["id"] != who["id"]][:9]
            if fresh:
                save_discord()
    return stranger


def telegram_migrate(old, new):
    """A Telegram group that became a supergroup has a new id: its mapping moves with it."""
    pl.log("telegram", "chat", old, "is now", new)
    with pl.lock:
        for r in discord.get("routes", []):
            if r["channel_id"] == old:
                r["channel_id"] = new
        chats = discord["telegram"]["chats"]
        chats[new] = chats.pop(old, chats.get(new, ""))
        save_discord()


# Chat platforms: every post, reaction and button press goes through these, which pick the platform's module by the
# channel id (chatlink): Discord's are bare digits, Telegram's "tg:<chat id>", Slack's "slack:<channel id>".
ChatError = chatlink.ChatError
CHAT_LINKS = {"discord": discordlink, "telegram": telegramlink, "slack": slacklink, "teams": teamslink, "agents": agentslink}


def chat_token(platform):
    if platform == "agents":  # no token of its own: its clients each have one, checked by agentslink
        return "local" if discord["agents"].get("clients") else ""
    return discord.get("token", "") if platform == "discord" else (discord.get(platform) or {}).get("token", "")


def chat_link(channel_id):
    """(module, credential) for the platform a channel is on; ChatError when it isn't set up."""
    platform = chatlink.platform(channel_id)
    if platform in CHAT_LINKS and chat_token(platform):
        return CHAT_LINKS[platform], chat_token(platform)
    raise ChatError(f"{chatlink.name(channel_id)} isn't set up")


def chat_bot(channel_id):
    """The running bot for the platform a channel is on, or None."""
    platform = chatlink.platform(channel_id)
    bot = {"discord": discord_bot, "telegram": telegram_bot, "slack": slack_bot, "teams": teams_bot, "agents": agents_bot}.get(platform, [None])[0]
    return bot if chat_token(platform) else None


def chat_ready(channel_id=""):
    """Whether the platform a channel is on is set up with its bot running; with no channel, whether any is."""
    if channel_id:
        return chat_bot(channel_id) is not None
    return any(chat_bot(c) is not None for c in ("0", "tg:0", "slack:0", "teams:x", "agents:x"))


def chat_configured():
    """Whether any platform has a token, running or not: agents are told their channels then."""
    return any(chat_token(p) for p in CHAT_LINKS)


def choices(options, key):
    """Options as buttons for chat_post: [(label, "key:<n>")]."""
    return [(o, f"{key}:{i}") for i, o in enumerate(options)]


def chat_post(channel_id, text, reply_to=None, buttons=None, files=None):
    """Post to a chat, split as the platform needs; the id of the last part, where the buttons and files go."""
    link, cred = chat_link(channel_id)
    return link.post(cred, channel_id, text, reply_to, buttons, files)["id"]


def chat_clear_buttons(channel_id, message_id):
    link, cred = chat_link(channel_id)
    link.clear_buttons(cred, channel_id, message_id)


def chat_answer_press(press, text=None, clear=False):
    """Acknowledge a button press: `text` only the presser sees, `clear` takes the buttons off, and otherwise they're
    disabled with the pressed one highlighted."""
    chat_link(press["channel_id"])[0].answer_press(press, text, clear)


def chat_react(channel_id, message_id, emoji, on=True):
    """A reaction is a courtesy: a platform that refuses it, or isn't set up, mustn't lose the message."""
    try:
        link, cred = chat_link(channel_id)
    except ChatError:
        return
    (link.react if on else link.unreact)(cred, channel_id, message_id, emoji)


def chat_download(channel_id, file, limit):
    link, cred = chat_link(channel_id)
    return link.download(cred, file, limit)


def chat_via(channel_id, author):
    """Who acted, for logs and notes: "Discord (Alex)"."""
    return f"{chatlink.name(channel_id)} ({author})"


def folder_name(cwd):
    return (pl.config.get("folder_names") or {}).get(cwd) or os.path.basename(cwd.rstrip("/\\")) or cwd


def discord_channel_label(channel_id):
    bot = chat_bot(channel_id)
    name = bot.channel_name(channel_id) if bot else ""
    return f"#{name}" if name else chatlink.name(channel_id)


def external(channel_id):
    """Whether a chat is an outside agent's (the Agents channel), not yours."""
    return chatlink.platform(channel_id) == "agents"


def routes_for(cwd, name="", agents=False):
    """The channels an agent is mapped into, by its folder and name (a folder alone: any agent there): whether it
    receives and sends there, and whether it gets messages that name nobody (`master`): every receiver does.
    An Agents channel counts only with agents=True: it is an outside agent's, so your approvals, questions and notices
    never go there, and "discord" (any chat) never means it."""
    out = []
    for r in discord.get("routes", []):
        if external(r["channel_id"]) and not agents:
            continue
        a = next((a for a in r.get("agents", []) if entry_is(a, cwd, name)), None)
        if a:
            out.append({"channel_id": r["channel_id"], "channel": discord_channel_label(r["channel_id"]), "platform": chatlink.name(r["channel_id"]),
                        "master": a["receives"], "receives": a["receives"], "sends": a["sends"]})
    if discord.get("dm") == cwd:
        out.append({"channel_id": "dm", "channel": "direct messages", "platform": "Discord", "master": True, "receives": True, "sends": True})
    return out


def save_discord_files(d):
    """Files you attached, saved where the agent can read them; the lines that tell it so."""
    if not d.get("files"):
        return ""
    if not discord.get("files_in", True):
        return f"\n\n(Files were attached on {chatlink.name(d['channel_id'])}, but saving them is turned off on the Channels page.)"
    limit = int(float(discord.get("max_file_mb") or 10) * 1024 * 1024)
    # Telegram's message ids count up per chat, so its folders name the chat too.
    cid = d["channel_id"]
    folder = (os.path.join(DISCORD_FILES, d["message_id"]) if chatlink.platform(cid) == "discord"
              # A Teams chat id has colons and an @, which Windows won't put in a folder name.
              else os.path.join(pl.HOME, "files", chatlink.platform(cid), re.sub(r"[^\w.-]", "_", f"{cid.split(':', 1)[1]}-{d['message_id']}")))
    lines = []
    for f in d["files"][:10]:
        # A name any system takes: no path, no characters Windows refuses, never "." or "..".
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", os.path.basename(str(f.get("filename") or ""))).strip(". ") or "file"
        try:
            data = chat_download(d["channel_id"], f, limit)
        except (OSError, ChatError) as err:
            lines.append(f"- {name}: couldn't download it ({err})")
            continue
        if data is None:
            lines.append(f"- {name}: over the {discord.get('max_file_mb', 10)} MB limit, not saved")
            continue
        try:
            os.makedirs(folder, exist_ok=True)
            stem, ext = os.path.splitext(name)
            path, n = os.path.join(folder, name), 1
            while os.path.exists(path):  # two pasted screenshots are both image.png: the second doesn't replace the first
                n += 1
                path = os.path.join(folder, f"{stem}-{n}{ext}")
            with open(path, "wb") as out:
                out.write(data)
        except OSError as err:  # a full disk loses the file, not the message it came with
            lines.append(f"- {name}: couldn't save it ({err})")
            continue
        lines.append(f"- {path} ({len(data):,} bytes)")
    return f"\n\nAttached on {chatlink.name(d['channel_id'])}:\n" + "\n".join(lines)


def channel_agent(channel_id, dm):
    """The agent a channel's /peerlink run goes to: its first receiver, or your DMs'."""
    if dm:
        with pl.lock:
            return pl.successor(discord["dm"]) if discord.get("dm") else None
    a = next((receivers(r)[0] for r in discord.get("routes", []) if r["channel_id"] == channel_id and receivers(r)), None)
    with pl.lock:
        return entry_agent(a) if a else None


def on_slash(cmd):
    """/peerlink <sub> on Discord: (the reply, any buttons)."""
    sub, opt, who = cmd["sub"], cmd["options"], chat_via(cmd["channel_id"], cmd["author"])
    if sub == "status":
        lim = pl.limit_view()
        with pl.lock:
            queued = sum(len(b) for b in pl.inboxes.values())
        held = (f"held{', resets ' + time.strftime('%a %H:%M', time.localtime(lim['resets_at'])) if lim.get('resets_at') else ''} (/peerlink resume lifts it)") if lim else "fine"
        return f"peerlink {pl.VERSION} on {pl.HOSTNAME} · {len(pl.live_agents())} agents running · {queued} messages queued · usage limit: {held}", None
    if sub == "inbox":
        return pl.inbox_text(cmd["channel_id"]), None
    if sub == "peers":
        rows = [f"• **{pl.display_name(r)}** {'🛠️' if r.get('busy') else '💤'}{' 🔇' if pl.session_cfg(r['id']).get('muted') else ''} `{pl.tilde_path(r.get('cwd', ''))}`"
                + (f": {pl.oneline(r.get('summary') or '')[:90]}" if r.get("summary") else "") for r in pl.live_agents()]
        return "\n".join(rows) or "No agents are running.", None
    if sub == "spaces":
        lines = []
        with pl.lock:  # on a chat bot's thread, while agents come and go
            leads, by_space = pl.leads_view(), {}
            for r in pl.live_agents():
                by_space.setdefault(pl.space_of(r)[0], []).append(pl.display_name(r))
            for space in sorted(set(by_space) | set(leads), key=lambda x: (x == pl.DEFAULT_SPACE, x)):
                lead, parent = leads.get(space) or {}, pl.space_parent(space)
                head = f"**{'unassigned' if space == pl.DEFAULT_SPACE else space}**" + (f" (in {parent})" if parent else "") + (f" · lead {lead['name']}" if lead else "")
                lines.append(f"{head}: {', '.join(by_space.get(space, [])) or 'nobody running'}")
        return "\n".join(lines) or "No spaces yet.", None
    if sub == "schedules":
        with pl.lock:
            live = sorted((c for c in pl.schedules.values() if c["status"] in ("active", "pending")), key=lambda c: c.get("next_run") or 0)
        rows = [f"• {c['id']} · {pl.when_text(c)} · {c['agent'] + ' ' if c.get('agent') else ''}`{pl.tilde_path(c['folder'])}`{' · waiting for approval' if c['status'] == 'pending' else ''}: {pl.oneline(c['prompt'])[:90]}" for c in live]
        return ("\n".join(rows) + "\nCancel one with /peerlink cancel.") if rows else "No schedules.", None
    if sub == "cancel":
        code, out = pl.cancel_schedule(str(opt.get("id", "")).strip())
        return (f"Cancelled {out['schedule']['id']}." if code == 200 else out["error"]), None
    if sub == "resume":
        if not pl.usage_limit:
            return "No usage limit is held.", None
        pl.lift_limit(f"resumed on {chatlink.name(cmd['channel_id'])} by {cmd['author']}")
        return "Lifted: agents carry on with what was held.", None
    if sub == "clear" and str(opt.get("agent", "")).lower() == "all":
        n = len(pl.live_agents())
        return f"Clear the context of all {n} running agents? Each finishes its current turn first.", choices(["Clear all", "Keep"], "pa:all")
    agent = pl.agent_named(opt["agent"]) if opt.get("agent") else channel_agent(cmd["channel_id"], cmd["dm"]) if sub == "run" else None
    if agent is None:
        return (f"No running agent is called {opt['agent']}." if opt.get("agent") else "No agent is running for this channel; name one with agent:"), None
    name = pl.display_name(agent)
    if sub == "clear":
        code, out = pl.clear_context(agent["id"], who)
        return (f"Clearing {name}'s context{' after its current turn' if agent.get('busy') else ''}." if code == 200 else out["error"]), None
    if sub == "kill":
        return f"End **{name}** ({pl.tilde_path(agent.get('cwd', ''))})? It finishes its current turn first.", choices(["End it", "Keep it"], f"pk:{agent['id']}")
    if sub in ("mute", "unmute"):
        with pl.lock:
            pl.config["sessions"].setdefault(agent["id"], {})["muted"] = sub == "mute"
            pl.save_config()
        return f"{name} {'is muted: it hears from no peers' if sub == 'mute' else 'hears from peers again'}.", None
    if sub == "run":
        line = str(opt.get("command", "")).strip().lstrip("/")
        command, _, args = line.partition(" ")
        if not command:
            return "Say which command, like loop 5m check the deploy.", None
        with pl.lock:
            agent.setdefault("run", []).append({"command": command, "args": args.strip(), "by": who})
        pl.log("run", f"/{line}", "in", name, "by", who)
        return f"Running `/{line}` in {name}{' after its current turn' if agent.get('busy') else ''}.", None
    return f"Unknown: {sub}", None


def on_discord_unpair(cmd):
    """/peerlink unpair on Discord: the paired devices, or unpair one (pairing:p3) or every one (pairing:all).
    Only the bot's owner and allowed users get here (discordlink checks), and the answer shows to them alone.
    Unpairing only takes access away, so it asks nothing more. The list never carries a token or its hash."""
    which = str(cmd["options"].get("pairing") or "").strip().lower()
    if which == "all":
        n = pl.owner_pairs.revoke_all("discord")
        return (f"Unpaired {n} device{'' if n == 1 else 's'}: their tokens stop working now." if n else "No device is paired."), None
    if which:
        code, out = pl.owner_pairs.revoke(which, "discord")
        return (f"Unpaired {which}: its token stops working now." if code == 200 else out["error"]), None
    now = time.time()
    rows = [f"• **{p['id']}** · {p['device']} · "
            + ("waiting for your yes" if p["status"] == "pending" else f"last used {pl.ago_text(now - p['last_used'])} ago")
            for p in pl.owner_pairs.devices()]
    return ("\n".join(rows) + "\nUnpair one with /peerlink unpair pairing:<id>, or every one with pairing:all.") if rows else "No device is paired.", None


def on_slash_typing(cmd):
    """Choices for the option being typed in a /peerlink subcommand."""
    typed = str(cmd["options"].get(cmd["focused"]) or "").lower()
    if cmd["focused"] == "pairing":
        names = [(f"{p['id']} · {p['device']}", p["id"]) for p in pl.owner_pairs.devices()] + [("all (every paired device)", "all")]
        return [{"name": n, "value": v} for n, v in names if typed in n.lower()]
    if cmd["focused"] == "id":
        with pl.lock:
            names = [(f"{c['id']} · {pl.when_text(c)}: {pl.oneline(c['prompt'])}"[:100], c["id"]) for c in pl.schedules.values() if c["status"] in ("active", "pending")]
    else:
        names = [(pl.display_name(r), pl.display_name(r)) for r in pl.live_agents()] + ([("all (every running agent)", "all")] if cmd["sub"] == "clear" else [])
    return [{"name": n, "value": v} for n, v in names if typed in n.lower()]


def on_clear_all_press(press):
    chat_answer_press(press)
    if press["custom_id"].endswith(":0"):
        agents = pl.live_agents()
        for r in agents:
            pl.clear_context(r["id"], chat_via(press["channel_id"], press["author"]))
        chat_post(press["channel_id"], f"Clearing {len(agents)} agents' context, each once its current turn ends.")


def on_discord(d):
    """A message from you on Discord, Telegram or Slack: to every agent that receives the chat, or to the one it names
    first or replies to. A task goes to the first receiver alone, since a task has one owner."""
    bot = chat_bot(d["channel_id"])
    if not bot:
        return
    # Your own words can answer what waits on you: "/inbox", "1 done", or a reply to a task posted for you. Never a bot's.
    if not d.get("bot") and (d["dm"] or d["mentioned"] or bot.reads_messages) and pl.inbox_command(d):
        return
    if d["dm"]:
        route = {"channel_id": d["channel_id"], "agents": [{"cwd": discord.get("dm"), "name": "", "receives": True, "sends": True}] if discord.get("dm") else []}
    else:
        route = next((r for r in discord.get("routes", []) if r["channel_id"] == d["channel_id"]), None)
        # Without the Message Content switch only @mentions carry text; with it, every message in a mapped channel.
        if route is None or not (d["mentioned"] or bot.reads_messages):
            return
    text, entry, named = d["text"], (receivers(route) or [None])[0], False
    # "storefront: ..." or "@storefront ..." addresses another agent this channel reaches, by name.
    head, sep, rest = text.partition(":")
    first = text.split(None, 1)
    for candidate, body in ((head.strip().lstrip("@"), rest.strip()) if sep else ("", ""),
                            (first[0].lstrip("@"), first[1] if len(first) > 1 else "") if first and first[0].startswith("@") else ("", "")):
        if not candidate:
            continue
        for member in receivers(route):
            agent = entry_agent(member)
            names = {entry_label(member).lower(), (pl.display_name(agent) if agent else "").lower()} - {""}
            if candidate.lower() in names:
                text, entry, named = body or text, member, True
                break
        else:
            continue
        break
    # A reply to an agent's message here goes to that agent, as the answer to it, whichever agent receives the channel,
    # unless it names another agent first.
    replied = None
    if d.get("ref") and text == d["text"]:
        with pl.lock:
            replied = next((m for m in reversed(pl.messages) if m.get("to") == f"discord:{d['channel_id']}" and m.get("from_cwd")
                            and (m.get("discord_out") or {}).get("message_id") == d["ref"]), None)
        if replied:
            entry = {"cwd": replied["from_cwd"], "name": replied.get("from_name", "")}
    asker = pl.continuation(replied["from"], replied.get("from_name", ""), entry["cwd"]) if replied else None
    cwd = entry["cwd"] if entry else ""
    if not cwd:
        chat_post(d["channel_id"], "No agent here receives messages yet: tick Receives for one in the peerlink web UI, under Channels.", d["message_id"])
        return
    text += save_discord_files(d)
    if not text.strip():
        return
    # A "Task:" or "Announcement:" prefix says what it is; anything else is a message.
    prefix = re.match(r"\s*(task|announcement|announce)\s*:\s*", text, re.I)
    kind = ("announcement" if prefix.group(1).lower().startswith("announce") else "task") if prefix else "message"
    if kind == "announcement":
        space = pl.space_of({"id": "", "cwd": cwd})[0]
        msg = pl.announce(None, space, text[prefix.end():] if prefix else text, from_discord=d)
        n = len(msg["recipients"])
        chat_post(d["channel_id"], f"Announced to {n} agent{'' if n == 1 else 's'} in {space}." if n else f"No agent in {space} is running; nobody heard it.", d["message_id"])
        return
    claim = d.get("approval") if external(d["channel_id"]) else None
    # Named nobody and answers nobody: each agent ticked to receive here gets its own copy. One with an approval
    # claim is stamped for one receiver, so it stays with the first.
    # Of those, one not ticked to send here only listens: its copy can't be answered there (quiet).
    addressed = named or replied or claim or kind == "task"
    for entry in [entry] if addressed else receivers(route):
        quiet = not addressed and not entry.get("sends") and not external(d["channel_id"]) and not d.get("dm")
        deliver_from_chat(d, entry, text, kind, claim, replied, asker, quiet)


QUIET_NOTE = ("\n\n(You receive in this channel but don't send there, so this is for you to know: your answer wouldn't "
              "post. {name} answers here when it's named first, \"{name}: ...\", or a post of its is replied to.)")


def deliver_from_chat(d, entry, text, kind, claim, replied, asker, quiet=False):
    """One chat message queued for one receiver, as its own message: on_discord's last step. A quiet one is for an
    agent that only listens there: it expects no reply, shows no reactions, and a reply to it is refused."""
    cwd = entry["cwd"]
    stamped = None
    with pl.lock:
        if claim:
            client = agentslink.client_of(d["channel_id"])
            plain = agentslink.LABEL.format(name=client)
            stamped, why = pl.judge_approval(d, claim, entry)
            if text.startswith(plain):
                if stamped:
                    text = pl.TRUSTED_LABEL.format(name=client, id=stamped["id"], scope=stamped["scope"], env=stamped["env"],
                                                action=stamped["action"], ticket=f" ({stamped['ticket']})" if stamped["ticket"] else "",
                                                until=time.strftime("%H:%M", time.localtime(stamped["valid_until"])),
                                                msg=f"m{pl.next_msg[0]}") + text[len(plain):]
                else:
                    text = plain + pl.UNVERIFIED_NOTE.format(scope=claim.get("scope"), env=claim.get("env"), reason=why) + text[len(plain):]
            d["approval_out"] = {"verified": True, "id": stamped["id"], "valid_until": agentslink.iso(stamped["valid_until"])} if stamped \
                else {"verified": False, "reason": why}
        msg = {
            "id": f"m{pl.next_msg[0]}", "ts": time.time(),
            "from": f"discord:{d['channel_id']}", "from_name": f"{d['author']} on {chatlink.name(d['channel_id'])}", "from_host": "discord",
            "from_cwd": "", "to_cwd": cwd, "from_space": "discord", "to_space": "",
            "text": text[:20000] + (QUIET_NOTE.format(name=entry_label(entry)) if quiet else ""), "expects_reply": not quiet,
            "reply_to": replied["id"] if replied else None, "hops": 0, "status": "queued", "v": 2,
            "discord": {"channel_id": d["channel_id"], "message_id": d["message_id"], **({"quiet": True} if quiet else {})},
        }
        pl.next_msg[0] += 1
        if stamped:
            msg["approval"] = {k: stamped[k] for k in ("id", "scope", "action", "env", "ticket")}
        task = pl.new_task(msg, {"id": "", "name": msg["from_name"], "cwd": "", "discord": msg["discord"]}) if kind == "task" else None
        agent = pl.queue_for_entry(entry, msg, asker)
        if stamped:
            stamped.update(msg=msg["id"], to=msg.get("to", ""), to_name=msg.get("to_name", ""), to_cwd=cwd)
            pl.save_approvals()
            save_discord()
        if replied:
            pl.user_answered(replied, text, d["author"])
        msg["to_space"] = pl.space_of(agent)[0] if agent else ""
        if task:
            task["owner"], task["space"] = msg["to_name"], msg["to_space"]
            pl.save_tasks()
    pl.log("discord in", msg["id"], d["author"], "->", msg["to_name"], "(listens)" if quiet else "")
    if stamped:
        pl.approval_fyi(stamped, agent)
    if quiet:
        return
    set_reaction(msg, "👀")
    if not agent:
        lead = tell_lead_held(entry, msg)
        waits = "until it starts" if pl.waits_for_named(msg) else "up to an hour for it"
        chat_post(d["channel_id"], f"{entry_label(entry)} isn't running right now, so nobody is there to read this. Your message waits {waits}"
                  + (f", and {lead} has been told." if lead else "."), d["message_id"])


def tell_lead_held(entry, msg):
    """A chat message is held because the agent it's for isn't running: tell the lead of that agent's space, else of the
    nearest space above it with one running, so it doesn't go unread unnoticed. The lead's name, '' when there's none."""
    with pl.lock:
        name = entry_label(entry)
        had = [a for a in pl.agents.values() if a.get("cwd") == entry["cwd"] and str(a.get("name") or "").lower() == name.lower() and a.get("space")]
        space = max(had, key=lambda a: a.get("seen") or 0)["space"] if had else pl.space_of({"id": "", "cwd": entry["cwd"]})[0]
        seen, lead = set(), None
        while space and space not in seen and not lead:
            seen.add(space)
            lead = pl.lead_rec(space)
            space = pl.space_parent(space)
        if not lead:
            return ""
        pl.task_message(None, lead["cwd"], f"{msg['from_name']} wrote to {name} ({msg['id']}), which isn't running, so nobody has read it. "
                        f"It waits for an agent going by {name} in {pl.tilde_path(entry['cwd'])}: check whether that one should be running, "
                        "or came back under another name.", prefer=lead)
        return pl.display_name(lead)


# A message from Discord shows where it's at: 👀 heard, 🤔 thinking, 🛠️ using tools,
# ❓ asked you something, ✅ answered. The agent's plugin reports its activity with each heartbeat; the daemon
# swaps the reaction on every open Discord message to that agent. Discord calls go through a queue on their own
# thread, so a heartbeat never waits on Discord.
ACTIVITY_EMOJI = {"thinking": "🤔", "tools": "🛠️", "asking": "❓"}
reactions = {}  # message id -> the emoji it shows now
reaction_posts = {}  # message id -> (channel, post) it reacts on, for posts several messages share
reaction_jobs = []
reaction_wake = threading.Event()


def set_reaction(msg, emoji):
    """One message's reaction. Several messages can share one post (a chat message every receiver got its copy of):
    the post shows each one's, and a reaction comes off only when none of them still has it."""
    d = msg.get("discord")
    with pl.lock:  # called from the chat bots' threads as well as from requests
        if not d or d.get("quiet") or reactions.get(msg["id"]) == emoji:
            return
        old = reactions.get(msg["id"])
        reactions[msg["id"]] = emoji
        post = (d["channel_id"], d["message_id"])
        reaction_posts[msg["id"]] = post
        shown = {reactions.get(i) for i, p in reaction_posts.items() if p == post and i != msg["id"]}
        reaction_jobs.append((d["channel_id"], d["message_id"], None if old in shown else old, None if emoji in shown else emoji))
    reaction_wake.set()


def reaction_worker():
    while True:
        reaction_wake.wait()
        reaction_wake.clear()
        while reaction_jobs:
            channel, message, old, new = reaction_jobs.pop(0)
            if old:
                chat_react(channel, message, old, on=False)
            if new:
                chat_react(channel, message, new)


# Activity shows on a Discord message only during the turn that handles it: once that turn ends it's settled,
# answered or not (a button pick, or one reply to several messages, never gets a reply_to of its own).
ACTIVITY_MAX_AGE_S = 1800  # and never on one delivered longer ago than this, as settled marks don't survive a restart


def discord_pending(rec):
    """The Discord messages rec is working on now. Called with the lock held."""
    answered = {m.get("reply_to") for m in pl.messages if m.get("to", "").startswith("discord:")}
    now = time.time()
    for m in pl.messages[-200:]:
        closed = pl.tasks.get(m.get("task") or "", {}).get("status") in pl.TASK_CLOSED
        if (m.get("discord") and m.get("to") == rec["id"] and m.get("status") == "delivered" and not m.get("settled")
                and now - m.get("delivered_ts", m["ts"]) < ACTIVITY_MAX_AGE_S and m["id"] not in answered and not closed):
            yield m


def discord_activity(rec, activity):
    """Show an agent's activity on the Discord messages it's working on."""
    emoji = ACTIVITY_EMOJI.get(activity)
    if emoji:
        for m in discord_pending(rec):
            set_reaction(m, emoji)


def clean_stale_reactions():
    """Once: take 🤔, 🛠️ and ❓ off your recent Discord messages. Daemons before 0.8.8 could leave them stuck, and
    which ones isn't recorded. A message an agent is still on gets its reaction back at the next heartbeat."""
    if pl.config.get("reactions_cleaned") or not discord.get("token"):
        return
    cutoff = time.time() - 2 * 86400
    with pl.lock:
        recent = [m for m in pl.messages if m.get("discord") and str(m.get("from", "")).startswith("discord:") and m.get("ts", 0) > cutoff][-60:]
        for m in recent:
            reactions.pop(m["id"], None)
            reaction_posts.pop(m["id"], None)
            for emoji in ACTIVITY_EMOJI.values():
                reaction_jobs.append((m["discord"]["channel_id"], m["discord"]["message_id"], emoji, None))
        pl.config["reactions_cleaned"] = pl.VERSION
        pl.save_config()
    reaction_wake.set()
    pl.log("discord", "clearing activity reactions from", len(recent), "recent messages")


def discord_turn_done(rec):
    """The agent's turn ended: what it didn't answer goes back to 👀 (delivered) and stays there."""
    for m in list(discord_pending(rec)):
        m["settled"] = True
        set_reaction(m, "👀")


def post_to_discord(sender_rec, channel_id, text, reply_ref=None, reply_to=None, hops=0, options=None, files=None, expects_reply=False):
    """An agent's message out to Discord, labelled with who said it, and recorded like any other."""
    name = pl.display_name(sender_rec)
    uploads, err = pl.read_files(files) if files else (None, None)
    if err:
        return 400, {"error": err}
    with pl.lock:
        mid = f"m{pl.next_msg[0]}"
        pl.next_msg[0] += 1
    use_buttons = bool(options) and discord.get("buttons", True)
    body = text if reply_ref else pl.labelled(f"**{name}**:", text)
    # A question in a "> " quote keeps its options in the quote too, listed even under buttons; otherwise they're
    # listed only when there are no buttons.
    quoted = text.rstrip().rsplit("\n", 1)[-1].lstrip().startswith(">")
    if options and (quoted or not use_buttons):
        body = body.rstrip() + "\n" + "\n".join(f"{'> ' if quoted else ''}{i + 1}. {o}" for i, o in enumerate(options))
    try:
        sent = chat_post(channel_id, body, reply_ref, choices(options, f"pl:{mid}") if use_buttons else None, uploads)
    except ChatError as err:
        return 502, {"error": f"{chatlink.name(channel_id)} refused it: {err}"}
    with pl.lock:
        msg = {
            "id": mid, "ts": time.time(), "from": sender_rec["id"], "from_name": name,
            "from_host": pl.HOSTNAME, "to": f"discord:{channel_id}", "to_name": f"{discord_channel_label(channel_id)} on {chatlink.name(channel_id)}",
            "from_cwd": sender_rec.get("cwd", ""), "to_cwd": "", "from_space": pl.space_of(sender_rec)[0], "to_space": "discord",
            "text": text[:20000], "expects_reply": bool(use_buttons) or expects_reply, "reply_to": reply_to, "hops": hops, "status": "delivered", "v": 2,
            "options": list(options or []), "files": list(files or []),
            "discord_out": {"channel_id": channel_id, "message_id": sent},
        }
        pl.record(msg)
    return 200, {"id": msg["id"], "to": msg["to_name"], "status": "delivered"}


def chat_target(word):
    """A chat `to` names: "discord", "telegram", "slack", "telegram#family", as (platform name or "" for any, "#channel" or "").
    None when it names no chat. "discord" is any platform, as it was before there were others."""
    head, sep, channel = word.partition("#")
    if head not in ("discord", "telegram", "slack", "teams", "agents"):
        return None
    return ("" if head == "discord" else chatlink.NAMES[head]), ("#" + channel.lstrip("#") if sep else "")


def chats_matching(chans, target):
    platform, channel = target
    return [r for r in chans if (not platform or r.get("platform") == platform) and (not channel or r["channel"].lower() == channel)]


def send_discord(sender_rec, to, text, parent, hops, options=None, files=None, expects_reply=False):
    """`to: "discord"`, `"telegram"`, `"slack"` or one with "#name", or a reply to a message from a chat. None when it's not for one."""
    if not sender_rec or not chat_ready():
        return None
    if parent and parent.get("discord") and parent.get("to_cwd") == sender_rec.get("cwd"):
        d = parent["discord"]
        if d.get("quiet"):
            return 403, {"error": f"you receive in {discord_channel_label(d['channel_id'])} but don't send there, so nothing was posted: "
                                  "another agent there answers. Tick Send for you there in the web UI, under Channels, to answer too"}
        out = post_to_discord(sender_rec, d["channel_id"], text, d["message_id"], parent["id"], hops, options, files, expects_reply)
        if out[0] == 200:
            set_reaction(parent, "✅")
        return out
    target = chat_target(to.strip().lower())
    if target is None:
        return None
    mine = chats_matching([r for r in routes_for(sender_rec.get("cwd", ""), pl.display_name(sender_rec), agents=target[0] == "Agents") if r["channel_id"] != "dm" and r["sends"]], target)
    where = target[0] or "chat"
    if not mine:
        return 404, {"error": f"this agent isn't ticked to send in any {where} channel; the mapping is in the web UI, under Channels"}
    if len(mine) > 1:
        return 409, {"error": f"this agent is in several {where} channels: say which, e.g. " + ", ".join(f"{r['platform'].lower()}{r['channel']}" for r in mine)}
    return post_to_discord(sender_rec, mine[0]["channel_id"], text, None, None, hops, options, files, expects_reply)
