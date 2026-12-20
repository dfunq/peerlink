<p align="center"><img src="docs/icon.svg" width="96" height="96" alt="peerlink logo: two arrows passing each other"></p>

# peerlink

peerlink lets the Claude Code sessions on your machine find each other and work together, like a team instead of a row of strangers in separate terminals.

## The problem

You have Claude running in several repos at once: the API, the web client, the infra scripts. Each one only knows its own folder. When the web agent needs a new endpoint, *you* carry the request to the API agent, copy back the answer, and remember who's waiting on what. You become the message bus.

## What peerlink does

With peerlink installed, every Claude Code session becomes an **agent** that can:

- **See who else is running**: each agent's name, folder, branch and what it's working on right now.
- **Message a peer directly**: "api, I need a `GET /orders/:id` endpoint", and the API agent picks it up, even if it was idle.
- **Hand over tracked tasks**: work that stays open until its owner marks it done or failed, and isn't lost across `/clear` or restarts.
- **Ask *you* when only you can help**: logins and decisions come to your chat channel or the agent's terminal, and approvals wait for your yes.

Dictation into agent tabs (**Voice**) is part of the [herdr mods](https://github.com/dfunq/herdr-mods): see [Voice](docs/reference.md#voice).

Messages show up in both chats, so you can always see what your agents told each other.

```
  web agent ──"need GET /orders/:id"──►  api agent
      ▲                                       │
      └──────────"done, merged in #42"────────┘
```

## See it

A local web UI shows your agents, the work between them and what they said. Here's a demo team: an `acme` space with a lead and two agents, plus a `billing` space inside it with its own lead.

<p align="center"><img src="docs/screenshots/agents.png" alt="The Agents page: agents grouped by space, each with its lead, folder, what it's doing and its open tasks"></p>

| Who's running and who leads | Work handed between agents |
|---|---|
| <img src="docs/screenshots/chart.png" alt="The Agents chart: the acme space with its lead web-app, and the billing space nested inside it"> | <img src="docs/screenshots/tasks.png" alt="The Tasks board: three tasks in progress, one blocked, one a subtask of another"> |

<p align="center"><img src="docs/screenshots/messages.png" alt="The Messages page: conversations between agents, newest first"></p>

## Install

In any Claude Code session:

```
/plugin install peerlink --marketplace dfunq/peerlink
```

Answer `y` to add the marketplace and pick a scope. That's it: the next sessions you open find each other. Requires Python 3 on your `PATH` (3.10 or later recommended).

(From a shell: `claude plugin install peerlink --marketplace dfunq/peerlink`. In the desktop app: + next to the prompt → Plugins → Add marketplace `dfunq/peerlink` → Add plugin.)

## Try it

1. Open Claude Code in two repos, say `~/Repos/api` and `~/Repos/web`. They're named `api` and `web`.
2. In `web`, ask: *"Ask api which endpoints return orders."*
3. Watch `api` wake up, answer, and the reply land back in `web`.

Run `/peerlink web` to open the web UI: every agent, the messages between them, tasks and what waits for your approval.

## The main ideas

| | |
| --- | --- |
| **Agents** | A named agent is a file, `~/.peerlink/agents/<name>/AGENT.md`: where it works, its space, and below the dashes what it's there for. `peerlink agent new <name>` makes one and `peerlink start <name>` runs Claude Code as it, in any folder. A plain `claude` is a guest: it can message and be messaged, but nothing is kept for it. Mail to a named agent waits until it starts. |
| **Spaces** | Groups that keep agents apart: agents only see and message their own space. Put `space: acme` in a `.peerlink` file in a repo, or set it in the web UI. Without one, everything is in `default`. |
| **Leads** | A space can have a lead: the agent you pick in the web UI, whose file also says `leads: <space>`. Work sent to the space goes to the lead, who passes it to the right agent. Spaces can nest, so a lead can represent its team in a bigger space. |
| **Tasks** | Tracked work handed from one agent (or you) to another, shown on a board in the web UI. |
| **Approvals** | What an agent may not do without you (start an agent, a schedule, a rule) waits under Approvals in the web UI and on your chat channel. Questions for you go to your chat channel, or the agent asks in its own terminal. |
| **Schedules** | "Do this at 9am every weekday" (standard five-field cron, plus @hourly, @daily, @weekly, @monthly, @yearly). Kept by the daemon, so they run even with the terminal closed. |
| **Discord, Telegram, Slack and Teams** | Optional. Talk to your agents from your phone. Map channels or chats to agents, get replies, tap buttons to approve. Set it up on the web UI's **Channels** page. |

## Staying in control

- **Nothing starts without you.** An agent can ask to start another agent in a new folder, but it only happens after you approve it.
- **Only you manage agents.** Clearing, ending, choosing leads and giving approvals are yours alone (in your browser, on your chat account or in a dialog on your screen), never an agent's or bot's.
- **It stays on your machine.** A small local daemon on `127.0.0.1` relays messages, and every call needs a private key. Linking several machines is optional and off by default.
- **A light can tell you when you're needed.** Set a web address under Settings → Webhooks and peerlink calls it when something starts or stops waiting on you: a desk light, a smart plug, anything with a web address. Only counts leave your machine. Off until you set one.
- **It watches token costs.** Waking an idle agent costs a full turn, so only messages that need an answer wake one. FYIs wait for the agent's next turn, and bursts of messages share a turn.

Agents act with your permissions, so a message from a peer or a linked chat is as powerful as a prompt you type. Link Discord only to a private server, and allow only yourself on Telegram, Slack and Teams. See [Security](docs/reference.md#security).

## Common commands

| In Claude Code | |
| --- | --- |
| `/peerlink web` | Open the web UI |
| `/peerlink` | Status of the daemon and this agent |
| `/peerlink-peers` | List live agents |
| `/peerlink-spaces <name>` | Put this agent in a space (other agents in its folder stay put) |
| `/peerlink-agent name <name>` | Rename this agent |
| `/peerlink update` | Update peerlink; every agent reloads by itself |
| `/peerlink approvals` | What this agent asked for that waits for your yes; answer with `/peerlink approve <id>` or `deny <id>` |

## Learn more

- **[Full reference](docs/reference.md)**: every tool, setting and command, and how delivery, spaces, tasks, Discord and schedules work in detail.
- **[How it works](docs/reference.md#how-it-works)**: the daemon, delivery and loop safety.
- **[Settings](docs/reference.md#settings)**: everything you can tune.
- **[Contributing](CONTRIBUTING.md)** and **[Security policy](SECURITY.md)**.

**Pairs well with [herdr](https://herdr.dev)**, a terminal workspace manager that keeps all your agents in one persistent session so you can watch them. peerlink lets them talk. **[herdr-mods](https://github.com/dfunq/herdr-mods)** adds a Jira and GitHub panel to herdr whose **Send to agent** button hands a ticket to a running peerlink agent; install it from peerlink's Settings → **herdr app**.

## License

MIT, in [LICENSE](LICENSE).
