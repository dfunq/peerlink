# peerlink protocol

**Protocol version 2.** This describes what peerlink 0.12 does today: its objects, the daemon's HTTP API, the
web UI's event stream, the MCP tools agents get, how messages are delivered, and the adapter contract of the planned
rewrite (a small core, with herdr and plain Claude Code as adapters). What isn't built yet is marked **planned**.

The version goes up by one for any change that breaks a client written against this page: a route removed or renamed,
a field that changes meaning, a required field added. Adding a route, an optional field or an event type doesn't
change it. A change to this file that changes the protocol says so in its pull request.

For what each feature does for people, see the [reference](reference.md). This page is for code that talks to the daemon.

## Contents

- [Objects](#objects)
- [External refs](#external-refs)
- [Runtime](#runtime)
- [Transport and auth](#transport-and-auth)
- [HTTP routes](#http-routes)
- [Event stream](#event-stream)
- [MCP tools for agents](#mcp-tools-for-agents)
- [Delivery](#delivery)
- [Adapter contract (planned)](#adapter-contract-planned)

## Objects

The daemon keeps its state in `~/.peerlink` as JSON (see CLAUDE.md for the files). Ids are short strings with a
one-letter prefix and a counter that never reuses a number.

| Object | Id | Stored in | Main fields |
| --- | --- | --- | --- |
| Session | Claude Code's session id | memory; settings in `config.json` `sessions` | `id`, `name`, `cwd`, `agent`, `pid`, `terminal`, `branch`, `model`, `busy`, `summary`, `last_seen` |
| Agent | `a<n>` | `agents.json` `agents` | `id`, `name`, `cwd`, `sid` (its last session), `declared` (a named agent's name), `created`, `seen`, `terminal`, `refs`, `runtime` |
| Space | its name | `config.json`, spread over several keys (below) | name, parent, lead, members, `refs` |
| Message | `m<n>` | `messages.jsonl` | `id`, `ts`, `from`, `from_name`, `from_host`, `from_cwd`, `from_space`, `to`, `to_name`, `to_cwd`, `to_space`, `text`, `expects_reply`, `reply_to`, `hops`, `kind`, `status`, `v` |
| Task | `t<n>` | `tasks.json` | `id`, `title`, `text`, `requester`, `owner`, `owner_agent`, `space`, `status`, `note`, `msg`, `parent`, `created`, `updated` |
| Schedule | `c<n>` | `schedules.json` | `id`, `folder`, `agent`, `agent_id`, `prompt`, `prompt_file`, `cron` or `at`, `requester`, `status` |
| Spawn (an approval to start an agent) | `s<n>` | `spawns.json` | `id`, `dir`, `purpose`, `prompt`, `name`, `role`, `space`, `worker`, `requester`, `status`, `note` |
| Rule | `r<n>` | `rules.json` | `id`, `space`, `text`, `status`, `created`, `updated` |
| Issue (feedback) | `i<n>` | `issues.jsonl` | `id`, `ts`, `from_name`, `text`, `status` |

**Session and agent.** A session is one running Claude Code; an agent is who that session is, kept across `/clear`,
resume and restarts. An agent runs in at most one session at a time. Several agents can share a folder, so code never
looks an agent up by folder alone.

**Space.** Spaces have no record of their own yet; a space is its name (lower case, `[a-z0-9._-]`, at most 40
characters) wherever it appears:

| `config.json` key | Shape | Meaning |
| --- | --- | --- |
| `folder_spaces` | folder -> space | the space a folder's agents join, set in the web UI (wins over a `.peerlink` file) |
| `agent_spaces` | agent id -> space | one agent's own space |
| `agent_space_by` | agent id -> `"self"` | marks an `agent_spaces` entry the agent set itself (`/peerlink-spaces`); an entry with no mark was set in the web UI |
| `space_parents` | space -> space | nesting |
| `space_leads` | space -> `{cwd, agent, how, ts}` | the lead |
| `space_members`, `agent_members` | folder or agent id -> [space] | extra spaces |
| `agent_links` | [[agent id, agent id]] | links leads brokered across spaces |
| `space_refs` | space -> [ref] | external refs, below |

A space with none of these comes from a `.peerlink` file in the folder (`space:`, `parent:` lines), or is `default`.

**Statuses.** Message: `queued` and `waiting` until delivered, then `delivered`, or `forwarding`/`forwarded` to
another machine. Task: `open` and `in_progress` (both open), then `done`, `failed` or `cancelled`. Spawn: `pending`
until you answer, `started` once the agent runs (`retired` for a worker that ended). Schedule: `pending` until you
approve it, then `active`. Rule: `pending` (proposed), `active` or `off`. Other end states exist; clients should
treat an unknown status as ended.

## External refs

A ref says what a space or agent is called in another system, so an adapter can find its own object again:

```json
{"source": "herdr", "machine": "box", "id": "sp3"}
```

- `source`: the system, such as `herdr` or `claude`. Required.
- `machine`: the machine in that system's terms; empty when the system has one per machine.
- `id`: the object's id there (a herdr space id, a terminal id). Required.

All three are text. A space or agent has a list of up to 16 refs, without duplicates. Agents keep theirs in
`agents.json` (`refs` on each agent), spaces in `config.json` (`space_refs`, keyed by space name). Deleting a space,
or starting spaces clean, drops its refs.

**Migration.** Loading state written before refs existed gives every agent `refs: []` and the config an empty
`space_refs`. Malformed refs are dropped on load. With `herdr_first` on, the herdr sync (`herdr_wiring.py`) writes
`{source: "herdr", machine, id}` on the space each herdr space made or took over (`machine` is the daemon's host name for
this machine's herdr). Beside them in `config.json`: `herdr_made` (spaces a herdr space made, which get no lead until
you pick one), `archived_spaces` (spaces whose herdr space closed) and `herdr_slots` (terminal address to its tab and
number, for the second and later unnamed Claude terminals in one tab) and `herdr_owners` (terminal address to the agent
of the first session that registered in it: only that agent follows the terminal's tab). A name a herdr rename freed is
kept for its agent for a day in `name_holds`. Refs aren't shown or set through the HTTP API in
protocol version 2.

## Runtime

What an agent runs on, beside its refs in `agents.json`:

```json
{"harness": "claude-code", "model": "", "local": false}
```

- `harness`: the program around the model: `claude-code`, `cursor` (the Cursor CLI), `mcp` (a client of the Agents channel), or another, as a
  short lower-case name. `claude` is stored as `claude-code`.
- `model`: the model's name, when known; empty otherwise.
- `local`: `true` when the model runs on this machine rather than at a provider.

An agent that doesn't run in Claude Code, such as a local model behind an MCP client or a Cursor agent, is a peer like any other: it
has a name, a space, refs and a runtime, and the same routes apply to it. Agents saved before `runtime` existed ran in
Claude Code, and load as `{"harness": "claude-code", "model": "", "local": false}`; a malformed one is reset to that.
A missing runtime means Claude Code. With `cursor_agents` on, a spawn with `harness` `cursor` is stored as that and
launched as a visible herdr tab; it is reached through the MCP inbox, and an idle one is woken with `hc send` of a
fixed sentence, never the message text.

## Transport and auth

The daemon listens on `127.0.0.1:7899` (`PEERLINK_PORT`). Requests and answers are JSON. An error answers
`{"error": "<why>"}` with a 4xx status.

| Caller | Proves itself with | May use |
| --- | --- | --- |
| Agent plugin, CLI, local tools | `X-Peerlink-Key` header (the key in `~/.peerlink/key`) | everything except owner-only routes |
| A session's own mail and acts | the key plus `X-Peerlink-Secret` (or `secret` in the body), the session's secret | its own messages, inbox and threads, and every write that names it as `by` or `from` |
| Your browser | the sign-in cookie from a one-use `/login?t=` link; writes must send a matching `Origin` | everything, including owner-only routes |
| A paired device (the herdr mod) | `Authorization: Owner <token>` from `POST /api/owner/pair`, approved by you on Touch ID or a chat button; from `127.0.0.1` only, no key | owner-only routes as your browser, short of a few (below) |
| Another machine's daemon | `X-Peerlink-Token` (the shared `token` setting) | `GET /api/peers` and `POST /api/messages` only |

Owner-only routes answer 403 to a key caller, even one that also has a cookie: no agent can give itself what only you
may give. They are marked **owner** below.

A paired device never gets `/web/*`, `/key/*`, `/herdr/install-mods`, `/clean`, `/stream` (it reads `/snapshot`), or
writes to the chat-bridge settings (`/discord`, `/telegram`, `/slack`, `/teams`, `/agentchannel`). A call that loosens
a guard (a `PUT /config` that changes an owner-only setting, approving a rule, changing or removing a rule) answers
**428** until you confirm it again: `POST /owner/step-up`, then the same call within 60 s. One yes covers one call.

## HTTP routes

All under `/api`. `{sid}` is a session id, `{id}` the object's id.

### Daemon

| Route | Who | What |
| --- | --- | --- |
| `GET /health` | anyone local | `{ok, version, code, pid, host}`, without auth |
| `GET /status` | key | version, pid, host, port, live sessions, queued messages, paths |
| `GET /config`, `PUT /config` | key; some settings **owner** | settings; a PUT takes only known settings, typed |
| `POST /restart`, `POST /shutdown`, `POST /key/rotate` | key asks you on screen; browser acts | the daemon itself |
| `POST /web/link`, `POST /web/logout` | key asks you on screen | sign the browser in or out |
| `POST /clean` | **owner** | start parts over: `spaces`, `agents`, `history`, `tasks`, `schedules` |
| `GET /herdr/mods` | key | herdr mods versions: `installed` (what Install herdr mods wrote to herdr-app's `mods/peerlink-version.json`), `loaded` (what the herdr app's Spaces list recorded at start, shared key `herdr-mods.loaded`), `source` (the mods folder's version, commit, and whether origin is ahead), `restart` and `newer` |
| `POST /herdr/install-mods` | **owner** | fast-forward the mods folder when safe (`pull_anyway: true` also pulls a clean checkout on another branch that is behind), then copy herdr mods; `pull` in the reply says what was pulled or why not, `before` and `installed` the versions it replaced and installed |
| `POST /limit/resume` | key | resume agents paused at a usage limit |
| `GET /voice` | key | Voice's state: `{on, paused, cancel_window, installed, helper, hearing, target, pending, last, error}` |
| `POST /voice/cancel`, `POST /voice/pause` | key | drop what's waiting to be sent; `{paused}` turns the microphone off or back on while Voice is on |
| `POST /voice/install` | **owner** | install the voice helper (its venv and models) |

### Owner pairing

| Route | Who | What |
| --- | --- | --- |
| `POST /owner/pair` `{device}` | anyone local | starts a pairing: `{pair, code, poll, expires_in_s}`; you're asked with the code; one at a time, 30 s pause after a no |
| `GET /owner/pair/{pair}` | the starter, with `X-Pair-Poll: <poll>` | `{status}`: pending, denied, expired, or `paired` with the `token`, once |
| `GET /owner/me` | paired device | `{pair, device}` |
| `POST /owner/step-up` `{what}`, `GET /owner/step-up/{id}` | paired device | ask you again for one risky call: `{step_up}`, then `{status}` pending, yes or no |
| `GET /owner/devices` | **owner** | the paired devices |
| `DELETE /owner/devices/{pair}` | **owner**, or that device itself | unpair |

### Sessions (what the agent plugin calls)

Send `secret` when registering, empty the first time, and the answer carries the session's secret. Every
`/sessions/{sid}/*` route below takes it back (`X-Peerlink-Secret`, or `secret` in the body); a session registered
without one is acted as only by the owner. The same goes for the writes that name the session in the body as `by`:
`POST /tasks/{id}`, `/tasks/{id}/note`, `/spawns`, `/schedules`, `/schedules/{id}/cancel`, `/rules` and
`/rules/lead(/confirm)` answer 403 to the key without that session's secret. `/sessions/{sid}/config` answers 400 for a reserved id and 404 for an id
that isn't a registered session.

| Route | What |
| --- | --- |
| `POST /sessions` | register: `{id, secret, succeeds, name, had_name, agent, cwd, repo, branch, model, busy, summary, plugin, pid, terminal}`; answers the name, config and the session it continues |
| `POST /sessions/{sid}/heartbeat` | every few seconds: busy, activity, context, branch, model, acks; answers queued messages and changed settings. `wait` holds it until a message arrives |
| `POST /sessions/{sid}/ack` | messages that reached the session |
| `POST /sessions/{sid}/exiting`, `DELETE /sessions/{sid}` | the session is ending |
| `POST /sessions/{sid}/config` | its own settings (nickname, mute, auto wake) |
| `POST /sessions/{sid}/space`, `/space-file` | `{space}` moves only that agent (`""` clears it); `{parent}` sets the parent of the space it's in |
| `POST /sessions/{sid}/role`, `/rename`, `/goal`, `/retire`, `/link` | the tools of the same names |
| `GET /sessions/{sid}/threads`, `POST /sessions/{sid}/threads/close` | its open threads |
| `POST /sessions/{sid}/limit` | it hit, or got past, a usage limit |
| `POST /sessions/{sid}/clear`, `/terminate` | **owner**: clear its context, end it |

### Peers, messages and inbox

| Route | What |
| --- | --- |
| `GET /peers` | live agents here and on linked machines (`?local=` for this machine's only). Whose view it is comes from the caller: your browser or a paired device gets every agent, a remote daemon this machine's, and a key caller its own session's view, with `?exclude=<id>` (itself left out) or `?session=<id>` (itself kept) and that session's secret; with no session, or one it can't back, 403. Protocol 1 gave the key alone the unfiltered list. `?known=a,b@host` (with `exclude`): `moved` gives `{space, lead}` for each named peer that still runs but is out of the asker's view. Only names this daemon listed in that agent's previous answer count |
| `POST /messages` | send: `{from, to, text, expects_reply, reply_to, kind, options, files, ...}`; also how remote daemons deliver |
| `GET /messages?session={sid}` | that session's own mail, with its secret. Without `session`: **owner**, the whole log |
| `GET /conversation` | **owner**: two parties' messages |
| `GET /inbox?session={sid}`, `POST /inbox` | what waits on a session; without `session`, **owner**: what waits on you |
| `POST /web/send` | **owner**: a message in your name |
| `GET /decide`, `POST /decide` | a pending yes/no you're asked (spawns, schedules, rule changes) |
| `GET /approvals/{id}`, `POST /approvals/{id}/revoke` | a delegated approval (`check_approval`); a key caller's `?by=<id>` takes that session's secret |

### Spaces and agents (owner)

| Route | What |
| --- | --- |
| `POST /spaces/{space}/lead` | set the lead |
| `POST /spaces/{space}/repin` | take the offer to make the agent standing in for a gone lead the lead again (`id`: its session) |
| `POST /spaces/{space}/parent` | nest it |
| `POST /spaces/{space}/delete` | delete it and every setting that names it |
| `POST /folders/space` | put a folder, or one agent (`id`), in a space |
| `POST /members` | an agent's extra spaces |
| `POST /links` | links between agents |
| `POST /agents/{id}/delete` | delete an agent that isn't running |

### Tasks, schedules, spawns, rules, issues

| Route | What |
| --- | --- |
| `GET /tasks`, `GET /tasks/{id}?by={sid}` | list, or one task's record |
| `POST /tasks/{id}`, `POST /tasks/{id}/note` | update a task you own (`status`, `note`), add a note |
| `GET /schedules?session={sid}`, `POST /schedules` | list yours, create |
| `POST /schedules/{id}`, `/enable`, `/cancel` | change, switch, cancel |
| `GET /spawns`, `POST /spawns` | list, ask to start an agent (`request_spawn`); 409 when an agent runs in the folder or went offline there lately, unless `force`; one out of the asker's view isn't named |
| `GET /rules?by={sid}`, `POST /rules`, `POST /rules/{id}` | standing rules; changes are **owner** |
| `POST /rules/lead`, `POST /rules/lead/confirm` | the rules lead proposes a change and confirms it |
| `GET /issues`, `POST /issues`, `POST /issues/{id}` | the feedback queue |

### Chat bridges

`/discord/…`, `/telegram/…`, `/slack/…`, `/teams/…` and `/agentchannel/…` set up each bridge. Changes to who may
talk to your agents are **owner**; the Agents channel lets a key caller add and revoke clients.

## Event stream

`GET /api/stream` (**owner**) is server-sent events. Today it carries one kind of event: an unnamed `data:` line
holding the whole page, the same JSON as `GET /api/snapshot`, sent whenever it changes (checked once a second), and a
`: ping` comment every 15 s. The snapshot holds:

```
status     version, pid, host, port, sessions, queued, messages, browsers, limit
peers      host, peers (live agents here and remote), leads, offline (agents not running)
messages   the last 100 messages
tasks      open tasks, and those ended in the last 14 days (text clipped)
schedules  active and pending schedules, and recent ones
issues     the feedback queue
inbox      what waits on you
```

**Planned** (added beside the snapshot, so today's web UI keeps working): typed events, each
an SSE `event:` name with one object as `data:`:

| Event | Data |
| --- | --- |
| `agent.state` | an agent: id, name, space, busy, live, refs |
| `message` | a message, as stored |
| `task` | a task, as stored |
| `approval` | a spawn, schedule or rule change waiting on a yes |
| `space` | a space: name, parent, lead, refs |

## MCP tools for agents

The agent plugin (`plugin/hooks/register.tsx`) gives every Claude Code session these tools, under
`mcp__peerlink__`. Each calls the routes shown. The rewrite keeps these names and arguments, so prompts and rules
keep working.

| Tool | Route |
| --- | --- |
| `list_peers` | `GET /peers` |
| `send_message` | `POST /messages` |
| `update_task` | `POST /tasks/{id}` |
| `task` | `GET /tasks/{id}`, `POST /tasks/{id}/note` |
| `request_spawn` | `POST /spawns` |
| `schedule` | `GET`/`POST /schedules`, `POST /schedules/{id}/cancel` |
| `retire` | `POST /sessions/{sid}/retire` |
| `set_goal` | `POST /sessions/{sid}/goal` |
| `link` | `POST /sessions/{sid}/link` |
| `set_role` | `POST /sessions/{sid}/role` |
| `rename` | `POST /sessions/{sid}/rename` |
| `close_thread` | `POST /sessions/{sid}/threads/close` |
| `set_summary` | `POST /sessions/{sid}/heartbeat` (`summary`) |
| `rule` | `GET /rules`, `POST /rules/lead`, `POST /rules/lead/confirm` |
| `check_approval` | `GET /approvals/{id}` |
| `report_issue` | `POST /issues` (only with the `feedback` setting on) |
| `clear_context` | none: the plugin clears the context itself when the turn ends |

Clients outside Claude Code reach the daemon through the Agents channel (`plugin/daemon/peerlink_mcp.py`), with
`peerlink`, `list_peers`, `send_message`, `inbox` and `check_approval`.

## Delivery

How a message reaches a running agent. The core tries each path in order and keeps the message queued until one
takes it.

1. **Session socket (preferred when `socket_delivery` is on; off by default).** Claude Code gives each session a Unix
   socket (`CLAUDE_CODE_MESSAGING_SOCKET`, with a token). When a session reports both, the daemon writes two JSON
   lines on one connection and does not read a reply: an auth line, then a user message wrapped as
   `<cross-session-message from-name="…">`, so the sender shows as `@name`. An idle session starts a turn (delivery
   to a busy session is untested). No socket, a socket this user doesn't own, a connect that fails, or an agent the
   usage limit holds, and the message takes the inbox path. The token is kept in memory only: never logged, saved,
   synced to other machines or shown.
2. **MCP inbox (today, and the fallback).** Queued messages come back in the answer to the session's heartbeat
   (`POST /sessions/{sid}/heartbeat`). The plugin puts them into the running turn, or starts a turn in an idle
   session, and acks them (`POST /sessions/{sid}/ack`). A message not acked is handed again, with backoff.
   A Cursor agent has no session socket, so this is its path. With `cursor_agents` on, the daemon also runs
   `hc send <terminal>` with the fixed text `You have new peerlink messages: read your inbox.` so an idle one
   wakes and reads the inbox. That send never includes the message.
3. **Channels: not used for now.** Claude Code's channel push (`notifications/claude/channel`) needs a development
   flag and a dialog on every launch until the plugin is allowlisted.

Another machine's daemon takes a message with `POST /api/messages` and delivers it the same way.

## Adapter contract (planned)

An adapter connects the core to a system that runs agents. The core stays system-agnostic: it knows spaces and agents
with refs, and adapters fill them in. Two are planned: herdr (`hc`) and plain Claude Code (`claude --bg`).

```python
class Adapter:
    source: str                                  # the refs' "source", such as "herdr"

    def start(self, registry) -> None:
        """Begin watching; report what exists now, then changes, through registry events."""

    def spawn(self, agent, space) -> dict:
        """Start an agent in a space. Returns its ref."""

    def deliver(self, agent, message) -> bool:
        """Put a message in front of a running agent. False when it can't; the core keeps it queued."""
```

Events from an adapter into the registry, each naming the object by its ref:

| Event | Effect |
| --- | --- |
| `space.seen(ref, name)` | create or rename the space linked by that ref |
| `space.gone(ref)` | archive the space (messages, tasks and rules kept) |
| `agent.seen(ref, name, space_ref)` | the agent is online in that space |
| `agent.state(ref, busy)` | busy or idle |
| `agent.gone(ref)` | offline |

Structure flows one way, from the system into peerlink. peerlink acts on the system only through `spawn` and
`deliver`, never by changing its layout.
