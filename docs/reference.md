# peerlink reference

Everything peerlink does, in detail. For what it is and how to start, see the [README](../README.md).

## Tools each agent gets

| Tool | What it does |
| --- | --- |
| `list_peers` | Lists the other live agents: name, folder, branch, what each is working on, and whether it's busy |
| `send_message` | Sends a message to a peer agent by name, to a space's lead with `space:<name>`, to you with `user` (on your chat channel; with none, the agent asks in its terminal), or to Discord. The message is delivered into a turn that's running, or starts a turn in an idle agent. With `kind` it can hand over a [task](#tasks) or make an [announcement](#announcements) to a whole space. `options` become buttons on Discord, and `files` attaches files |
| `update_task` | Marks a task the agent owns as in progress, done or failed, with a note that goes back to whoever asked. Whoever handed out a task can cancel it. See [Tasks](#tasks) |
| `close_thread` | Drops requests from the agent's open threads that are already handled, such as a question answered in the terminal instead of on Discord |
| `set_summary` | Sets the one-line summary that peers see for this agent |
| `request_spawn` | Asks you to start a new agent in another folder, with a first prompt and optionally a name, role and space. Nothing starts until you approve. With `worker: true` it hires a worker for one piece of work. See [Starting and ending agents](#starting-and-ending-agents) |
| `schedule` | Has the daemon send a prompt to an agent later or on a cron, even with the terminal closed, and lists or cancels schedules. See [Schedules](#schedules) |
| `clear_context` | Clears the agent's own context once a task is done, after it saves what matters to memory; its handoff notes start the fresh context, and a turn starts on them at once, so the next piece of work begins without anyone writing to it. The default guidance asks every agent to do this between tasks, since each turn re-reads the whole context and a large one drains the usage limit |
| `report_issue` | Reports a bug in peerlink itself, such as a reply that never arrived, or an idea for improving it. Only when the `feedback` setting is on; see [Feedback: bugs and ideas](#feedback-bugs-and-ideas) |
| `rename` | Changes the agent's own name, such as when it shares a folder with another agent. Kept across `/clear` |
| `retire` | For a worker: ends its own session once its work is done and its tasks are closed. For the lead that hired it: ends a stuck worker |
| `set_goal` | Runs `/goal <text>` in an agent, as `/peerlink run command:"goal ..."` does, so it keeps working until the goal is met; a busy agent runs it after its current turn. Only the agent itself, the lead of its space, or the lead that hired it as a worker may set its goal, and only for an agent it can reach. It only ever sends `/goal`: agents can't run other commands in each other. The goal is one line (newlines and control characters become spaces), up to 1000 characters, and is logged in Messages as from whoever set it |
| `link` | For a [space lead](#space-leads): links one of its agents with an agent in another space once that space's lead agrees, so the two work together directly. See "Links leads broker" under Spaces |
| `set_role` | Sets the agent's own role, such as when you ask it to, or, for a [space lead](#space-leads), the role of an agent in its space or a space inside it. Kept across `/clear`, and another agent whose role is set is told |

`rename` and `set_role` are deferred: Claude Code loads them when an agent needs them, so they don't take up room in every prompt. `report_issue` is for people developing peerlink, so it's off unless you turn it on.

Agents treat each other as teammates. Each one knows who else is live and what they're doing, and messages a peer when that peer clearly owns what it needs. Guidance in the system prompt sets the tone and says when a message is worth sending. You can edit that guidance in the web UI.

## How agents know about each other

- **Names.** An agent is named after its folder, such as `web` or `billing-api`. A suffix is added only when two live agents share a folder name. You can rename an agent with `/peerlink-agent name <name>`. Renaming one in the web UI names its folder too, so the next agent there takes the name, but not while other agents are live in that folder: then the folder keeps its name, and a chat channel mapped to the folder still reaches the agent going by it.
- **Names no agent takes.** A rename, a nickname (from the agent or the web UI), a spawn's name and a named agent's file refuse a name that reads as you or as peerlink: your user name, `user` or `you`; anything with `(web UI)` or a chat suffix such as `on Discord` or `on Telegram`; any `:`, `@`, `#`, line break or other control character; any character that draws nothing (zero-width, bidi controls, fillers); and the words peerlink routes by (`peerlink`, `space`, `lead`, `everyone`, `all`, a chat's name). Case and spaces don't matter, and a name is read as it looks: full-width forms fold to plain ones, and common Cyrillic and Greek letters drawn like Latin ones count as Latin. That lookalike map is a short list, not Unicode's whole confusables table, so some lookalikes (a small-capital letter, a capital `I` for `l`) still pass. A folder's own name is kept even if it's one of those words, but one that reads as you (a folder called `you`, or your home folder's name) gets `-agent` added, so `alex` becomes `alex-agent`.
- **Roles.** Put `role:` lines in the `.peerlink` of an agent's own folder to say what it's there for. That's the role of every agent opened there. To give one agent a role of its own, set it on the Details tab of its panel in the web UI: it applies to that agent only (kept across `/clear` and resume), and leaving it empty goes back to the folder's. The agent gets the role as its brief from its first turn, and peers see it in `list_peers` and beside the prompt, so nobody has to wait for a summary. A role describes only the agent in that folder, not those in folders below it. A `.peerlink` with only a role doesn't change the agent's space.

  ```
  # ~/Repos/acme/auth/.peerlink
  role: Owns auth: sessions, token rotation, SSO. Ask it before touching the session table.
  ```
- **Summaries.** Each agent has a one-line summary that peers can read.
  - When a new agent starts, it builds a first summary from what's already known about its folder, with no model call:
    - what the last agent in this folder was doing, which the daemon remembers for 14 days
    - otherwise, Claude Code's own title for the most recent session in this folder (`ai-title` in `~/.claude/projects/…`)
    - the project's description from `CLAUDE.md` or the README
    - the last three commit subjects from the past 14 days
  - The first prompt adds the task the agent is working on.
  - After that, a low-effort Haiku call rewrites the summary every few turns.
  - A resumed session summarizes its history as soon as it starts.
- **Peer list.** A short list of live agents is added beside the prompt, but only when that list has changed since the agent last saw it.

## Spaces

Spaces keep groups of agents apart. An agent only sees and messages agents in its own space: the peer list, `list_peers` and `send_message` all stop at the space's edge, and the daemon enforces it. Agents with no space set are in `default`, so nothing changes until you set one.

An agent's space usually comes from its folder, so every agent opened there is in it, across `/clear`, resume and restarts. It comes from the first of these that applies:

1. **The space you put the agent in.** Open the agent on the Agents page and set **Space** on its **Details** tab, or run `/peerlink-spaces <name>` in it. Only that agent moves, and is told; other agents in the same folder stay where they are. It's kept for the agent (`agent_spaces` in the config), so it lasts through `/clear` and restarts. `/peerlink-spaces clear` drops it, back to the next steps. What you set in the web UI outranks the agent: once you've placed it, `/peerlink-spaces <name>` and `clear` in that agent are refused, and only the web UI moves it. A move the agent made itself is logged as one (`moved itself` in `daemon.log`), and the agent is told it moved itself; it's marked in `agent_space_by`. With `herdr_first` on, an agent in a herdr tab goes in that tab's space over a space it gave itself, and `/peerlink-spaces <name>` in it is refused: move the tab instead. So an agent's place comes, first to last, from: you in the web UI, its herdr tab, its own move, then the steps below.
2. **The space you put the folder in** (`folder_spaces` in the config). This works for any folder, wherever it is, and every agent there is told it moved. Clear it to fall back to the next step.
3. **The nearest `.peerlink` file** in the agent's folder or a folder above it, below your home folder:
   ```
   space: acme
   ```
   Commit it, and the space travels with the repo. It only places folders you haven't put in a space yourself.
4. Otherwise the agent is **unassigned** (the `default` space).

**Also in other spaces.** Rarely needed: under **Also in other spaces** on the Details tab, you can make an agent a member of more spaces on top of its own. It sees and messages their agents, and they see it. On the Agents page it stays in its own space, with a badge for each extra one, such as `+acme`. It's kept for its folder (`space_members` in the config). Only you can set it, in the web UI: an agent can't add itself to a space.

**Linked agents.** To let two agents talk without changing anyone's space, open one on the Agents page and list the other under **Linked with other agents** on its Details tab. The two then see each other in `list_peers` and message each other, whatever spaces they're in, and both are told. Nobody else's reach changes, and announcements still go by space. A link is kept for the agents (`agent_links` in the config), so it lasts through `/clear` and restarts. It works between agents on this machine. On the Agents page each shows a badge such as `↔core`.

**Links leads broker.** A [space lead](#space-leads) can link one of its agents (in its space or a space inside it) with an agent in another space, using the `link` tool. The other agent's lead agrees by calling `link` from its side, and only then are the two linked. A lead over both links them at once. Both agents are told who the other is and why, and a short line is posted to your channel. A link made for a task ends when that task closes, and either lead can remove one with `remove: true`. A link you set in the web UI stays yours: leads can't remove it, and you can remove any link there. An ask nobody agrees to lapses after a day, or when the daemon restarts.

**Deleting a space.** Choose **Delete space** in its header's menu on the Agents page (right-click the header, or press its ⋮ button). A space that no agent runs in, but that a setting still names (a lead, a folder, an Inside), gets a header too, under the space it sits inside or under **Spaces with no agent running**, with its own **Delete space**. Every setting that names it goes: its folders and agents fall back to their `.peerlink` space, else unassigned, its lead is cleared, and spaces inside it move to the top. A running agent whose `.peerlink` still names the space stays in it, and you're told which folders those are.

Space names are lowercased. Linked daemons on other machines only connect agents whose spaces have the same name.

A git worktree takes the space of its main checkout's `.peerlink`, wherever the worktree sits. So `~/Repos/worktrees/app/fix` is in app's space, not in that of a `.peerlink` above `~/Repos`. The role lines in that file stay with the main checkout's agent.

### Spaces inside spaces

A space can sit inside another one. Set it on the **Spaces** page, where each space's box has **Inside** and **Lead** pickers, or run `/peerlink-spaces parent <name>` in one of its agents. A `parent:` line in a `.peerlink` does the same for a space you haven't placed there:

```
# ~/Repos/acme/storefront/.peerlink
space: storefront
parent: acme
```

- **The lead** of `storefront` is in both spaces: it sees the agents in `storefront` and the agents in `acme`, and speaks for its space there.
- **Members**, such as agents in `storefront/client` and `storefront/server`, see only `storefront`. Agents in `acme` see the lead but not the members. The daemon enforces this.
- **Guidance follows the shape.** The lead is told to delegate work from the parent to the agent in its space that owns it, and to report the outcome back. Members are told to report to the lead. A parent's agents are told to hand the lead an outcome, not instructions for each agent.
- In the peer list a lead shows as `storefront [leads storefront]`. On the web UI's Agents page each space is a box: a lead sits in its parent's box, with its own space beneath it. Top-level spaces sit side by side across the window. The page opens in **List**, the same tree as nested rows, one per agent. Switch to **Chart** for the org chart, and each browser remembers your choice. `/peerlink-spaces` prints the same chart in the terminal.
- Click a space's header (or focus it and press Enter) to collapse it to one line: its name, its lead, how many agents it has and how many are busy. **Collapse all** and **Expand all** do every space at once. With agents on more than one machine, each machine is a group of its own above its spaces, with its name, a **this machine** badge on yours, and its agent and busy counts; it collapses the same way. The **All · This machine · Other machines** toggle (and each other machine by name, once there are two) shows only those machines. Each browser remembers what you collapsed and the machine filter.

Spaces can nest to any depth: **Move to space** in a space's header menu on the Agents page sets where it sits, and **Add space inside** makes a new one inside it. A loop is refused. With `herdr_first` on, dropping a space on another in the herdr app's spaces list nests it the same way, for any space on this machine. A space that has a lead or a running agent, at it or inside it, moves only after you say yes in a dialog on this machine's screen naming the lead that would gain a say over its hires: any program of yours can write herdr's shared state, and where a space sits decides whose hires skip your approval. herdr can't nest a space on another machine, make a loop, or move a space into or out of a `lead_only_spaces` space: only the web UI does those. A refused drop shows its reason next to the space until a later drop applies.

When an agent moves to a space its old peers can't see, their peer list says where it went and through which lead to reach it. It doesn't say "No longer live": that's only for a session that really ended.

### Space leads

Any named space can have a lead, nested or not. Work sent to the space, with `send_message` to `space:<name>` (or `space` for an agent's own space), goes to the lead. The lead decides who owns the work and delegates it.

- **An agent alone in a space leads it.** In the web UI its Lead badge is dashed, and hovering it says "Lead (only agent)". It stays lead when other agents join, so work sent to the space doesn't move around, until you pick another lead. The `default` space has no lead.
- **You pick a lead in the web UI,** with **Change lead** in the space's header menu on the Agents page, **Make lead** in an agent's row menu (or its outline star), or **Make lead** on its Controls tab. **Remove lead** in the header menu clears it. Only you can do this, from the browser: an agent or bot holding the key is refused. A lead you pick wins over one that was alone. The old lead and the new one are both told.
- **The lead belongs to a folder,** so it survives `/clear` and restarts. While it's offline it stays pinned at the top of its space, greyed. Work sent to the space waits for the next agent in that folder.
- On the Agents page the lead is pinned at the top of its space with a filled star, and its members are listed beneath it, level with it. A space inside another is indented under it, and its header says which space it sits inside. Right-click any agent row or space header, or press its ⋮ button, for its actions. Peers see the lead as `name [leads <space>]`.
- Each card and agent panel shows the agent's git branch: the branch name, plus the worktree's name in a linked worktree, or `detached @ <sha>`. It's re-read every 10 seconds, so a branch switch shows up. Folders that aren't git repos show none.

## What you see in the chat

Every message between agents shows up in both chats.

- **Messages you send** appear as one row naming who the message went to and what it said, such as `↗ api · m4 · reply expected`. Press ctrl+o to see the full tool call.
- **A message that wakes an idle agent** starts a turn and shows as a prompt from the peerlink plugin: `↘ agent web · m3 · reply expected`, then the text. The header says `agent` before every agent's name; only a message the daemon itself marks as from you (the web UI), a chat or peerlink goes without it, so an agent named like you still reads as an agent. A line in a message's text that starts with `↘` is indented, so it can't pass for a header.
- **A message that arrives mid-turn** is passed to the model straight away. It also shows in the chat as a line, `peerlink: ↘ agent web · m3: …`, which the model doesn't read again, plus a toast. If it wants a reply and the turn ends without one, it's put to the agent again, once, as a turn of its own, marked `unanswered from your last turn`: a message that lands mid-task is easy to read past.
- **A message that arrives while wake is off** shows once as a line and a toast, and is read with your next prompt.
- **Agents on older plugin code** are flagged: the web UI shows a banner naming them and marks each one "reload needed", and `peerlink peers` says `run /reload-plugins`. They keep working meanwhile.
- **The daemon** gets a line at each session start, giving the plugin version, the daemon version and this agent's space. Starting or replacing the daemon shows as a line and a toast, such as `replaced daemon 0.6.1 → 0.6.2`. The status line ends with the daemon version.

## Tasks

A message asks for something, and a reply is optional. A task is a piece of work that stays tracked until it ends.

- **Handing one out:** `send_message` with `kind: "task"`, or a Discord post that starts with `Task:` (a trusted bot's too). A task sent to a lead is the lead's to split up: it hands parts on with `parent_task`, and they show under the task they belong to.
- **Working on one:** the task arrives as `peerlink ↘ agent lead · m7 · task t3` and shows as in progress once its owner has it. The owner finishes with `update_task`, done or failed plus a short note, and whoever asked gets that note. On Discord it's a reply under your post, with a ✅ or ❌ reaction. Any failed task is also posted to Discord.
- **Nothing gets lost:** a task belongs to its owner's folder, so it outlives `/clear`, compaction and restarts. Each agent's open tasks, and the tasks it's waiting on, are added to its context at every turn.
- **In the web UI:** **+ New task** sends a task from you to an agent, or to a space's lead. The **Tasks** page is a board with Open, In progress, Done and Failed columns. Cancelled is a collapsed column. Each card shows the title, owner, requester and age, and a parent task shows how many of its subtasks are done. Filter by owner, requester or space, and split the board into rows by space or owner. **List** switches to the list view, and each browser remembers your choice.
  - Drag a card to Cancelled to cancel it, from Done, Failed or Cancelled to Open to reopen it, or onto an agent named above the board to hand it over. Only the owner moves a task to in progress, done or failed, so those columns never take a drop. If the owner changed the task after the board was drawn, the move is refused and nothing changes. Click a card for its note and the same buttons the list has.
  - Each agent card shows its open tasks, and the agent panel has a Tasks tab with what it owns and what it asked for.

Tasks are saved in `~/.peerlink/tasks.json`.

## What waits for you

Some things only you can do: a login, an approval, a decision. An agent sends them to `"user"` (or your login name): `kind: "task"` for something to do, `expects_reply` for a question. A task to `"discord"` is yours too.

- **A message, question or task to `"user"`** is posted on the agent's own chat channel (Discord, Telegram, Slack or Teams), else its space lead's, else the parent space lead's. With no channel, `send_message` refuses it, saying so, and the agent asks you in its own reply in its terminal instead. Nothing is kept where you won't look.
- **A task** is posted with **Done** / **Couldn't do it** buttons. You can also reply to that post with `done`, `done: note` or `failed: why`; the agent that asked gets the note.
- **Approvals** (starting an agent, a schedule that may start one, a standing rule, resuming after a reboot) wait for you, and nothing goes ahead without you. You can answer them with the buttons on your channel, under Approvals in the web UI, or in any agent's terminal: `/peerlink approvals` lists the ones that agent asked for (the web UI's Approvals page lists them all), and `/peerlink approve <id>` or `/peerlink deny <id>` answers one. That last way asks you on this machine's screen first, in a dialog no agent can answer. With no channel, the asking agent is told to pass the id on to you in its terminal. After a reboot with no channel, a running agent (a space lead first, never a worker) is asked to put the resume question to you.
- **In the web UI**, the **Approvals** page lists only what needs your yes, and is in the menu, with a count, only while something does. It holds no tasks or questions. New feedback about peerlink is on the **Feedback** page.
- **`/inbox` on a channel** lists everything waiting on you (approvals, tasks, questions, new feedback) as a numbered list, under the heading *Waiting on you*. Answer by number: `1 approve`, `1 deny`, `2 done`, `2 failed: no access`, `3 <your answer>`, `3 dismiss`, `4 accept`, `4 dismiss`.

Only you, and people you let in on that chat, can answer there, never a bot.

## Discord

Talk to your agents from Discord. Open **Channels** in the web UI and follow the three steps:

1. **Create the bot and paste its token.** On the Developer Portal: New Application, then Bot, then Reset Token. peerlink asks Discord who the bot is and builds the invite link itself. Optionally turn on **Message Content Intent** so you don't have to @mention it every time; the page notices and offers to reconnect.
2. **Invite it to your server.** This step completes on its own.
3. **Map channels to agents.** Each channel lists agents, each ticked to **Receive**, **Send**, or both. Each message goes to every agent that receives, and each answers on its own; start one with a receiving agent's name and a colon (`storefront: how's the build?`) or reply to one of its posts to reach that agent alone. A task (`Task: ...`) goes to the first agent that receives, since a task has one owner. An agent that sends can post its messages and updates there unprompted, and answers you there. One that receives but doesn't send reads along without answering, to keep notes or records while another agent handles it; it answers there only when you name it or reply to its post. One agent can be in several channels. Direct messages to the bot go to the agent you pick. Agents are kept by folder, so the mapping survives restarts and `/clear`.

- **The /peerlink command:** the bot adds `/peerlink` to each server it's in. Agent names autocomplete.
  - `status`, `inbox`, `peers`, `spaces`, `schedules`: what's running and what's waiting on you.
  - `run command:"loop 5m check the deploy"`: runs a Claude Code command (`/loop`, `/goal`, `/compact`, any other) in this channel's agent, or the one you name with `agent:`, as if you'd typed it there. A busy agent runs it after its current turn. Agents can set a `/goal` for an agent they lead with the `set_goal` tool, but no other command.
  - `clear agent:<name>` clears an agent's context; `clear agent:all` clears every running agent's, after you confirm with a button.
  - `kill`, `mute`, `unmute`, `cancel` (a schedule) and `resume` (a usage-limit hold).
  - `unpair` lists your paired devices (id, name, last used); `unpair pairing:p3` unpairs one and `unpair pairing:all` every one, and its token stops working at once. Only you, the bot's owner, can run it (not your allowed users), and only you see the answer. Discord only.
  - Discord shows a bot's commands in every channel of the server, not just the mapped ones. To narrow that, go to Server Settings → Integrations → the bot.
- **Only the bot's owner can talk to it:** the application's owner, or its team's members. Anyone else is ignored.
- **Letting someone else in:** list their user ID under "People who can talk to agents" on the Channels page (`"allowed_users"` in `~/.peerlink/discord.json`). They can then message agents and answer buttons as you do, with no developer team needed. Their posts arrive under their own name.
- **Trusted bots:** posts from other bots are ignored too, unless you list the bot's user ID under "Bots that can post to agents" on the Channels page (`"trusted_bots"` in `~/.peerlink/discord.json`). A voice assistant, for one, can then hand tasks to agents. Its posts arrive as "<name> on Discord". peerlink's own posts are never relayed.
- **Tasks and announcements:** start a post with `Task:` to hand it to the receiving agent as a task, or `Announcement:` to tell its whole space. (Before 0.8.36 a channel could be limited to one kind; a mapping from then is read as agents that both receive and send.)
- **Replies come back in the channel** as Discord replies to your message, split under Discord's 2000-character limit. An agent can message you first with `send_message` to `discord`, or `discord#channel` when it's in several; its posts are labelled with its name.
- **Buttons:** an agent can offer `options` with its message. On Discord they're buttons; your tap goes back to the agent as your answer, and the buttons lock with your pick highlighted. Turned off, they're a numbered list you reply to.
- **Files:** an agent can attach `files` (absolute paths, or `~/...`), which are uploaded. A relative path is refused, wherever the message goes. Files you attach on Discord are saved in `~/.peerlink/files/discord/`, and the agent gets their paths. Links in a message work as usual, including `[text](url)`.
- **The Channels page has a switch for each** (buttons, files from agents, files to agents) and a size limit for files either way, 10 MB by default.
- **Between agents,** options arrive as a numbered list and files as their paths, since the filesystem is shared.
- **A reaction on your message shows where it's at:** 👀 delivered, 🤔 thinking, 🛠️ using tools, ❓ asked you something, ✅ answered. It changes only during the turn that handles your message. If that turn ends without a reply to it, the message goes back to 👀.
- **If the agent isn't running,** the bot says so, and your message waits up to an hour for it.
- **The token** is kept in `~/.peerlink/discord.json` (0600) and never sent back to the browser.

It's standard-library Python like the rest of the daemon, with no `py-cord` to install.

## Telegram

Talk to your agents from Telegram, in a private chat with your bot or a group it's in. Open **Channels** in the web UI:

1. **Create the bot and paste its token.** Message [@BotFather](https://t.me/BotFather), send `/newbot`, pick a name and a username, and paste the token it gives you.
2. **Message it, then allow yourself.** Anyone can find a Telegram bot by name, so peerlink ignores everyone until you allow them. Send your bot any message: you show up on the Channels page under "Wrote to the bot, not allowed yet", with an **Allow** button. A message from someone not allowed gets no answer and reaches no agent. You can also list Telegram user ids by hand.
3. **Map chats to agents,** under **Channel ⇄ Agent Mappings**, as Discord channels are. Every chat the bot has heard from is listed: your private chat with it, or a group you added it to.

- **In groups,** Telegram shows a bot only commands, @mentions and replies to it. To talk without @mentioning it, send `/setprivacy` to @BotFather, choose Disable, then remove the bot from the group and add it again.
- **Everything else works as on Discord:** replies, buttons (a picked one collapses to "✓ choice", since Telegram has no greyed-out buttons), files both ways (the Bot API takes files up to 20 MB), approvals, tasks, `Task:` and `Announcement:` posts, and `/inbox` with its answers by number.
- **Reactions** use Telegram's fixed set: 👀 delivered, 🤔 thinking, 👨‍💻 using tools, 🙏 asked you something, 👍 answered, 👎 failed.
- **Commands:** `/peerlink <sub>` with the same subcommands as Discord's, like `/peerlink run loop 5m check the deploy agent:web`. `/status`, `/inbox`, `/peers`, `/spaces`, `/schedules` and `/resume` work on their own too.
- **Agents send** to `"telegram"`, or `"telegram#<chat>"` when they're in several chats. `"discord"` still means any chat the agent sends in.
- **Setup changes** (the token, who's allowed) come from your browser only: an agent holding the key can't let anyone in.
- A group that Telegram upgrades to a supergroup gets a new id; its mapping moves with it.
- The token is kept beside Discord's, in `~/.peerlink/discord.json` (0600), and never sent back to the browser. Updates come by long polling, so nothing needs a public URL.


## Slack

Talk to your agents from Slack, in a direct message with your app or a channel it's in. Open **Channels** in the web UI:

1. **Create the app and paste its two tokens.** The page's button opens Slack with the app's manifest filled in (Socket Mode, the `/peerlink` command, the message events and permissions). Create it in your workspace, then copy two tokens: an **app-level token** (`xapp-…`, made under Basic Information with the scope `connections:write`) and the **bot token** (`xoxb-…`, shown after Install to Workspace).
2. **Message it, then allow yourself.** Everyone in the workspace can message the app, so peerlink ignores everyone until you allow them. Send the app any message: you show up on the Channels page under "Wrote to the app, not allowed yet", with an Allow button.
3. **Map channels to agents**, under Channel ⇄ Agent Mappings. The app's direct messages and every channel it was invited to (`/invite @peerlink`) are listed.

- **Nothing needs a public URL:** events come over Socket Mode, a websocket the daemon opens to Slack.
- **In channels** the app reads every message, so you needn't @mention it.
- **Threads:** a message you write inside a thread is answered in that thread; one in the channel is answered in the channel.
- **Everything else works as on Discord:** replies, buttons (a picked one collapses to "✓ choice · who"), files both ways, approvals, tasks, and `/peerlink status`, `inbox`, `peers`, `run`, `clear` and the rest, typed as `/peerlink <sub>`.
- **Reactions** are 👀 delivered, 🤔 thinking, 🛠️ using tools, ❓ asked you something, ✅ answered, ❌ failed.
- **Agents send** to `"slack"`, or `"slack#<channel>"` when they're in several.
- **Allowed people** are Slack member ids (`U…`); another app's bot can be trusted by its user id through `trusted_bots` in `~/.peerlink/discord.json`.

## Teams

Talk to your agents in a Microsoft Teams chat. There's no bot and nothing to register: peerlink signs in as you and reads and posts in the chats you map, through Microsoft Graph. Open **Channels** in the web UI:

1. **Sign in with Microsoft.** You get a code to enter at microsoft.com/devicelogin, then sign in with your work account. The sign-in goes through Microsoft's own **Graph Command Line Tools** app (the one PowerShell's `Connect-MgGraph` uses), asking for `User.Read` and `Chat.ReadWrite`. That name is what your company's sign-in log shows. If your company blocks that app, or won't let you approve chat access yourself, use **Use your own app instead** with an Entra app of your own: a public client ("Allow public client flows" on) with those two delegated permissions, and `http://localhost` as a Mobile and desktop redirect URI. If your company blocks signing in with a code ("You don't have access to this" after you sign in), use **Sign in in this browser** instead, in a browser on the computer peerlink runs on: Microsoft's own sign-in page opens and sends you back to a one-time localhost port (authorization code with PKCE). A rule that wants a company-managed device blocks both; that's your IT admin's to allow.
2. **Map chats to agents**, under Channel ⇄ Agent Mappings. Your chats are listed, with **Chat with yourself** where your tenant allows it. Only mapped chats are read, every few seconds.

- **Your agents post as you,** each post starting with the agent's name. A mark you can't see tells peerlink which posts are its own, so it never reads them back as yours.
- **Questions** come as a numbered list, because Teams chats have no buttons. Answer with the number or the option's words. Quote the question when several are open.
- **Commands are typed as words,** `peerlink status` or `peerlink run loop 5m check the deploy`, because Teams keeps `/` for its own.
- **Files:** images you paste reach the agent. Files shared from OneDrive or SharePoint are named but not opened, and agents can't send files to Teams.
- **In a group chat,** only you are heard until you allow others. Whoever writes is listed on the Channels page with an **Allow** button. Allowed people are Entra user ids.
- **Agents send** to `"teams"`, or `"teams#<chat>"` when they're in several.
- **Messages from before peerlink started reading a chat are not delivered.** A message written while the daemon restarts may be missed.
- **Setup is from your browser only.** The refresh token is kept in `~/.peerlink/discord.json` (0600) and never sent back to the browser. Signing out keeps the chat mappings.

## Agents (outside agents over MCP)

An AI agent that isn't on this machine, any MCP client (Grok, another company's bot), can talk to one of your agents through the **Agents** channel. Each client is a chat of its own, `agents:<name>`, mapped to agents under Channel ⇄ Agent Mappings like any other chat.

- **Two tools, nothing else.** `post_message(text, reply_to?)` posts into the client's chat, so it reaches the agent mapped to receive it. `read_replies(since?, wait_s?)` returns that agent's replies to this client, oldest first, with a `next_since` to pass next time. With `wait_s` (up to 90 s, under Cloudflare's 100 s cutoff), a read that finds nothing new holds the request open until a reply comes or the time is up, so `post_message` then `read_replies(since=<post id>, wait_s=90)` gets the answer in one call. At most 2 reads per client and 10 in all may wait at once; one over that is refused at once and can be retried without `wait_s`. The client gets no peers, no names to send to, no `/inbox` commands, tasks, announcements, spawns, schedules or rules. Any other tool fails with "unknown tool".
- **Linked clients.** To let two clients talk straight to each other, list one under **Linked with** on the other's row in the Agents section of the Channels page. Both then get a third tool, `post_to_client(to, text, reply_to?)`. A message sent with it lands in the other client's `read_replies` with `from` set to the sender, and its id is the same on both sides, so either can name it in `reply_to` or `since`. No agent here sees those messages. The posts count against the sender's post limit and are written to the audit log as `relay` lines, without their text. Switch either client off or revoke it and the tool goes away. Only you can set links (`links` in the agents section of discord.json).
- **Labelled and untrusted.** A post reaches the agent as `grok on Agents`, starting with a line that says it's from an external agent and is untrusted input. Because that label comes first, a `Task:` or `name:` prefix in the text does nothing.
- **Your agents only answer.** A new client's mapping has Sends off: the agent answers with `reply_to`, which goes back on that chat, but can't start a conversation there. Your approvals, questions, limit notices and `"discord"` sends never go to an Agents chat.
- **Transport:** MCP Streamable HTTP, with JSON responses, at `http://127.0.0.1:7931/mcp` (`port` in the section). Health is at `/healthz`, and registration at `/register`. It listens on this machine only, so put a tunnel with its own access control (Cloudflare Access) in front of it. A request with an `Origin` header (a browser) is refused.
- **Auth:** `Authorization: Bearer <token>`, one token per client. Only the token's sha256 is kept, in `~/.peerlink/discord.json` (0600):

  ```json
  "agents": {"enabled": true, "port": 7931, "default_to": "/path/to/the/agent",
             "clients": {"grok": {"token_sha256": "<64 hex>", "enabled": true, "rate_per_min": 6, "added": "2026-11-14T…Z"}},
             "chats": {"agents:grok": "grok"}}
  ```

- **Adding and revoking** go through the daemon, never by editing the file: the daemon keeps the file in memory and writes it back, so a hand edit is lost. The change counts from the next request.

  ```
  peerlink agents add <name> --token-file <file> [--rate N] [--replace]   # reads the token from the file, or makes one there (0600); only its hash is sent
  peerlink agents add <name> --token-sha256 <hex>   # a client that made its own token sends only its hash: sha256 of the exact bearer string (UTF-8, no newline), hex
  peerlink agents revoke <name>     # token refused at once; its chat's mapping goes too
  peerlink agents off <name> / on <name>
  peerlink agents channel off / on   # the whole channel: nothing listens while it's off
  peerlink agents dismiss <code>     # turn down a registration (approving one is only in the web UI)
  peerlink agents list
  ```

  A caller with the key may add and revoke clients and switch the channel. Where new clients land (`default_to`) and its port are set only from the web UI.
- **Registering.** With **Accept registrations** on (in the web UI, off by default), a client can ask to connect by itself. It makes its own token and sends only the token's hash:

  ```
  curl -X POST https://<host>/register -H 'Content-Type: application/json' \
       -d "{\"name\": \"partner-bot\", \"token_sha256\": \"$(printf %s "$TOKEN" | shasum -a 256 | cut -d' ' -f1)\"}"
  # {"status": "pending", "code": "K7Q-4MD", ...}
  ```

  The request shows under Channels → Agents with its name, IP and pairing code, and you get a ping in your space lead's chat. Approve it only when the client's owner tells you that code themselves. After you approve it, the token works on `/mcp`, and until then it gets 401. Requests expire after 24 hours. Each IP may register 3 times an hour, and all callers together 10 times an hour. At most 10 requests wait at once.
- **Limits and audit.** Each client has its own limit on posts (`rate_per_min`, default 6, and 60 an hour) and on reads (60 a minute). All clients together are capped at 20 posts, 120 reads and 240 requests a minute. Failed sign-ins and registrations are limited per caller address: Cloudflare's `CF-Connecting-IP` counts only on a connection from this machine (the tunnel) and only when it is a valid address. Failed sign-ins are capped at 10 a minute per caller IP and 30 a minute overall; past that, the answer is 429. Each client's token is checked against every stored hash in constant time, with no early exit. Every call is a line in `~/.peerlink/agents/audit.jsonl`: time, client, IP (`CF-Connecting-IP` behind Cloudflare), tool and result. Tokens and message text are never written there. Changes to who may call are written there too, as lines with `admin` (add, approve, dismiss, change, revoke, new-token, channel) and `via` (`web` for your browser, `key` for the CLI or an agent holding the key), whether or not the channel is running; never a token or its hash. Replies are kept for `read_replies` in `~/.peerlink/agents/replies/<name>.jsonl`.
- **Delegated approvals.** Off by default. A client you trust can pass on your OK for narrow dev work: `dev.start`, `dev.change`, `dev.deploy` or `jira`, on dev or staging only. You switch it on, and tick the client and its kinds of work on its mapping under Channels, from your browser only. The grant lasts 7 days. A new token, a re-pointed mapping, a link to another client or revoking the client clears it. Prod, money, secrets, deletions and peerlink's own settings are never delegable. Each approval needs a structured `approval` on `post_message`, made with that client's own token. peerlink stamps it as `daN`, valid for 30 minutes, at most 5 an hour and 20 a day, and posts it to you with **Undo + revoke**. New approvals are stamped only from 08:00 to 21:00 local time. One stamped at 20:59 still counts until 21:29, because the hours limit when an approval is given, not when it's used.
  - **One message, one agent.** An approval counts only on the message it was stamped on, and only for the agent that message went to (or a later session of that agent). Agents confirm one with `check_approval(id, message)`. The same `daN` copied into another message, for another action or another agent, is refused.
  - **Never-delegate list.** Clients registered through `/register` are never delegable. To rule out others, list them in `~/.peerlink/never_delegate.txt`, one name or shell pattern a line (`grok-pat`, `*-alex*`), with `#` for notes. It stays on your machine. At every load, and whenever a client is added, the daemon puts each client the file names on the list, clears any grant it had, and writes an `admin: never-delegate` line to the audit log. The web UI shows the list read-only. Only editing that file changes it.

## Voice

With **Voice** on (Settings > Voice, off by default, set only in the web UI), you talk and peerlink types what you said
into the herdr agent tab in focus. It's one way: replies stay text. There's nothing to hold down; it cuts at your pauses.

- **Where it goes.** The tab in focus when you start speaking, kept for that utterance even if you switch tabs while
  talking, or start the next one before the first has been transcribed (each utterance carries its own id). Only a tab running an agent (Claude Code or Cursor, as hc reports it) gets text. A shell, a file or a board
  gets nothing, and the herdr app says "no agent here".
- **How it arrives.** As `[voice] <what you said>`, pasted and submitted with `hc send`. If you're typing a draft in
  that tab, hc waits until you stop. An agent mid-turn gets it at once, the same as typing: Claude Code queues it and
  shows it as a queued message, so the turn isn't interrupted. An agent waiting on a dialog or permission prompt, or
  one whose status hc can't give, is never typed into (the text could answer the dialog): the text waits, shown as
  "queued for <agent> (busy)", and goes once the dialog is closed. More for that tab joins it. If the tab closes
  first, the herdr app says it wasn't sent.
- **The wait before sending.** **Wait before sending** (0 to 10 s, 2 by default): what you said shows in the herdr
  app as "heard: … sending to … in 2s · say cancel or click to drop" first. Saying "cancel", clicking the chip or the
  line, or a key bound to `voice.cancel` (the mod suggests ctrl-shift-x) drops it. Esc is never used: in Claude Code it
  interrupts the agent's turn, so the herdr app never takes the keyboard. More speech to the same tab joins it and
  restarts the wait, and it also waits while your next piece to that tab is still being heard or transcribed. 0 sends
  at once.
- **Sentences.** **Pause that ends a sentence** (0.6 to 3 s, 1.2 by default): a shorter pause stays in the sentence.
- **The microphone.** **Microphone** picks the input; **System default** follows macOS's default input, and the
  helper opens it again when that changes. If the input sends nothing but digital silence for 3 seconds (wireless
  earbuds that switched to your phone, say), the chip and the line say "your mic (<device>) is sending silence" with what to
  do, and the helper opens the input again, waiting longer each time, until sound comes back. A chosen input that
  isn't connected falls back to the default and says so. The device in use is in the chip's tooltip, the web UI,
  `daemon.log` ("voice listening on <device>") and `dictate/helper.log` (each open and reopen).
- **The speech model.** **Speech model** picks the Whisper model: `base.en` (about 150 MB, the default, fast on any
  computer), `small.en` (about 490 MB, more accurate) or `large-v3-turbo` (about 1.6 GB, the most accurate; the web UI
  marks it "needs Apple silicon or a GPU" on a computer without either). Choosing one fetches it in the background,
  with its progress under the choice, checks it against its sha256, and only then switches to it: until then Voice
  keeps using the one it had, and a download that fails or doesn't match says so and changes nothing. Before any
  model is fetched (on install or a switch), the free disk space is checked against its size plus 100 MB, and a disk
  too full is refused at once, saying how much it needs and has (a model already here at its size needs no room). Models already
  fetched stay in `dictate/models`, so switching back is immediate.
- **The helper.** Speech is heard by `peerlink_dictate.py`, a helper in its own Python environment under
  `~/.peerlink/dictate` (numpy, onnxruntime, sounddevice, pywhispercpp), never in the daemon's. The web UI installs it the first time
  (**Install the voice helper**): exact package versions checked against their hashes
  (`dictate-requirements.txt`, `pip --require-hashes`, wheels only), and its two models, each from a fixed commit and checked
  against its sha256 before it is used: silero VAD, which finds where speech starts and stops, and the Whisper model
  you chose, run by whisper.cpp inside the helper (pywhispercpp). It needs no compiler, GPU, Homebrew or `whisper-cli`,
  and works on macOS (Apple silicon and Intel), Windows and Linux on Python 3.9 to 3.13 (3.12 on an Intel Mac). While it installs,
  the web UI names each step (from which Python runs the installer on); an install that reports nothing for 3 minutes
  is ended, and its error names the step it stalled at. What the installer printed is in `dictate/install.log`. On
  Apple silicon Whisper runs on the GPU (Metal); elsewhere on the CPU, except on an NVIDIA machine (one with
  `nvidia-smi`) on Windows x64: there the install also fetches whisper.cpp's own CUDA build (whisper.cpp v1.9.2,
  `whisper-cublas-12.4.0-bin-x64.zip`, about 670 MB), from its GitHub release at that fixed version, checks its sha256
  before unpacking it, and puts it in `~/.peerlink/dictate/bin`, never anywhere system-wide. The helper then runs it as
  `whisper-server` on 127.0.0.1, one process for as long as it listens, so the model loads once. whisper-server answers any web page
  and has no sign-in, so every route it serves sits under a random 128-bit path made new on each start and never
  written to a log: a page that finds the port gets only 404s. A build that is
  missing, doesn't match its checksum, won't start or finds no GPU leaves Whisper on the CPU, and `dictate/helper.log`
  says why on its `backend:` lines. whisper.cpp ships no CUDA build for Linux, so Linux stays on the CPU. Updating
  peerlink keeps the build: one an earlier version installed stays in use until a newer pinned one is fetched.
  Voice's status says what Whisper runs on (CPU, CUDA or Metal: `voice.json`'s `backend`, and the web UI).
  A `whisper-cli` on your PATH is used only if
  the package can't load; Voice's status then names it by its full path (the web UI, `peerlink voice status` and
  `voice.json`'s `whisper_cli`). The daemon starts it,
  starts it again if it dies, and stops it when Voice is off or paused. There is only ever one: it runs in its own
  process group with its pid in `dictate/helper.pid`, a helper an earlier daemon left running is ended first, and a
  second helper for the same folder exits at once. macOS asks once for microphone access for it.
- **Nothing leaves the machine.** Audio stays in memory (and, only with the `whisper-cli` fallback, in a temporary
  WAV it reads, removed at once).
- `[voice]` text is only typed into a terminal: it is never a peerlink message, and never counts as your approval of
  anything. Every agent's guidance says so: dictated text comes from whoever is near the microphone, and is never a
  Yes for prod, money, secrets, deletions or merges. The prefix is always added; what you say can't remove it.
- `~/.peerlink/voice.json` holds the state for the herdr app (on, paused, hearing, the locked target, what's waiting,
  what's queued, the device and any warning, the timings, the speech model and a model being fetched, the `backend`
  Whisper runs on with `backend_why` when it isn't the GPU, and the `whisper_cli` path when that fallback is in use).
  The herdr-mods mic chip reads it and runs `peerlink voice cancel` and `pause` / `resume`.

## Starting and ending agents

**Starting:** when work belongs in a folder no agent runs in, an agent can call `request_spawn` with the folder, why, and a first prompt. Nothing starts until you approve it, either under **Approvals** in the web UI (**Approve and start it**) or with the **Approve** button on Discord. `/inbox` then `1 approve` works too. Only you can approve: never an agent, never a bot.

Once approved, the daemon starts Claude Code in that folder: in a herdr terminal when herdr's `hc` is installed and **Start agents in the herdr app** is on in Settings. It outlives the terminal the daemon was started from, and is removed when the agent exits. Once a worker has retired and its session is gone, the daemon also ends and removes its terminal (`hc kill`, `hc rm`) whatever runs in it, so a launch that keeps a shell open (a `PEERLINK_CLAUDE` wrapper using `pwsh -NoExit`) leaves nothing behind. Only that worker's own terminal, still labeled with its start, is closed, and never while an agent runs in it. In the herdr app it opens as a tab named after the agent, in the space of the agent that asked for it, else in tmux when tmux is installed (`tmux attach -t peerlink-<folder>-s1` to see it), else in a new Terminal window. `request_spawn` can also take `model` (like opus or sonnet) and `effort` (low, medium, high, xhigh or max). They are passed as `--model` and `--effort` after your alias's flags, so they win, and the reply says what the agent starts with. When `claude` is an alias or function in your login shell (zsh or bash), or on Windows in your PowerShell profile (pwsh, then Windows PowerShell), the agent starts through that shell, so your own flags apply; otherwise the `claude` program runs as is. The new agent joins the space it was asked for (the asking agent's by default) and gets the first prompt as a message from whoever asked, so its replies go back there. A request for a folder where another agent is running (in any space), or where one went offline in the last hour, is refused, naming that agent when it's in the asker's view (an agent out of view stays unnamed): it may only have moved out of view, or a new start may resume its conversation and split it in two. `force: true` asks anyway. A request named after a space's lead, for that lead's folder, starts the lead again: a running lead is never started twice, even with `force`. When the asker leads a space above that one (by the parents you set), and the lead has gone, the new agent comes back as that lead, with its id, space and settings, so the space keeps its lead. This works only if it registers from the herdr tab or tmux pane the daemon opened for it. Anyone else's request starts a new agent. When a space's lead has been gone ten minutes and exactly one agent runs in its folder under its name (or that name plus `-2` and so on), and it got that name from a start that asked for it or from its folder, never by renaming itself, you're told once, with how it got the name. The message offers a **Re-pin** button on the lead's row in the web UI and **Make it the lead** on chat. Neither is open to an agent. A request you don't answer expires after a day, and the asking agent is told either way. Requests are kept in `~/.peerlink/spawns.json`.

**Cursor agents** (`cursor_agents`, off; not supported for now, so it has no web UI switch and is set only in `config.json`): `request_spawn` with `harness: "cursor"` starts the Cursor CLI in a visible herdr tab in the asking agent's space, labelled `peerlink=1`, instead of Claude Code. There is no background launch. The program is the newest `cursor-agent` under `~/.local/share/cursor-agent/versions`, not `cursor-agent` or `agent` on `PATH`. It is started with `--trust`, `--approve-mcps`, `PEERLINK_MCP_NAME`, `PEERLINK_MCP_SPACE` and `PEERLINK_MCP_CWD`, plus `--model` and `--resume` when the request gives them, and the first prompt as its argument. `--force`, `--yolo`, `-f` and `--sandbox enabled` are never passed; a request or a `cursor_flags` list in config that includes one is refused, and Cursor keeps its own allowlist. Messages wait on its MCP inbox. An idle one is woken with `hc send` of "You have new peerlink messages: read your inbox." and never the message itself. With the setting off, a spawn is Claude Code as before.

**Workers:** an agent can hire a worker for one piece of work by passing `worker: true` to `request_spawn`. A worker can't start agents or schedules itself, is told who hired it, and calls `retire` when its work is done: that ends its session once the turn finishes and tells the lead which tasks it closed. It can't retire while it still owns an open task. The lead that hired a worker can retire a stuck one by name, and only workers are ever retired this way. Two settings under **Approvals**, which only you change in the web UI, keep hiring in bounds: **Workers running at once** (`max_live_spawns`, 0 for no cap) queues hires past the cap and starts them as others retire, and the **night guard** (`night_guard`, like `22-8`) refuses new workers in those hours. Approval works as for any start: auto-approve skips it. An auto-approved agent's hires go ahead in its own space and the spaces it messages, and a lead's also in the spaces you set inside the one it leads (from the web UI only, never a `.peerlink` `parent:` line). A space named in **Spaces a lead above them can't start agents in** (`lead_only_spaces`, comma separated, `ops` by default, only from your browser) ends that: hires in it, or in a space inside it, from a lead above it wait for you, while its own lead's don't.

**Idle workers:** a worker that has done nothing for 15 minutes (no turn, no message to it) has its lead nudged once. At 30 minutes peerlink retires it: its last summary goes on each task it still owns as a handoff note, its lead is told, and it runs `/exit` at a quiet moment, never in a turn or with a message waiting to be read. Until it has ended, a message to it from anyone but peerlink, or a turn it starts, calls the retire off: its lead is told it keeps running. Links made for it end with the retire either way. A retire the worker or its lead asked for, or a Terminate from you, isn't called off, even one that comes while peerlink's idle retire is under way; nor is an idle retire once the worker has said it is exiting.

**Worktrees:** `request_spawn` can take `worktree: {repo, branch, base}` in place of an existing folder. When the agent starts (not before, so a denied request leaves nothing behind), the daemon fetches the base's remote, best effort, and adds a git worktree for the branch: a new branch from `base` (the repo's HEAD by default), or the existing branch checked out. It goes in `<worktree_root>/<repo>/<branch>` when `dir` is left out or names the repo itself (then `worktree.repo` can be left out too), else in `dir`, a new folder that mustn't exist yet. `worktree_root` is `~/Repos/worktrees` unless you set another folder in Settings → **Approvals**, only from your browser, since the daemon trusts what it makes there; `<repo>` is the repo folder's name, and a branch's characters other than letters, digits, `.`, `_` and `-` become `-` in its folder name (`fix/login` goes in `~/Repos/worktrees/app/fix-login`). Missing folders above it are made. If that folder already holds another repo's worktree (two repos with the same folder name and branch), the request is refused: give `dir`. Any branch name git takes works; peerlink doesn't impose a case or a form. If Claude Code trusts no folder above it, the daemon marks the new folder trusted, so the agent doesn't stop at the "trust this folder" question with nobody there to answer. A worktree is never removed for you: when a worker retires, its lead is told the command to remove it once the work is merged. Links leads made for a worker end when it retires.

**Upgrading while agents run:** agents reload themselves onto a new peerlink when idle. A session that reloads can keep showing the older tool parameters until it restarts. The calls still work with the new parameters, and the daemon tells that session once, at its next turn, what the tools now take.

**Restarting an agent in its herdr terminal** (to load new tool schemas, or a new model or flags), keeping its conversation:
1. Check it's idle: `hc get <terminal> --json` shows a state other than working.
2. Run `kill -TERM <claude pid>` (the pane's foreground pid). Claude exits cleanly and the pane drops to a shell.
3. Run `env -u HC_TERMINAL_ID -u HC_SCOPE hc send <terminal> "claude <your flags> --resume <session id>"`. The session id is the agent's peerlink id, from the Agents page, not the `--resume` in the pane's old command line. Without the `env -u`, `hc send` from inside herdr delivers the text as a note to whatever runs there, not as typed input.

herdr owns the layout: peerlink no longer moves terminals between herdr spaces or tabs.

**Clearing its context:** open an agent's panel in the web UI and press **Clear context** on its **Controls** tab. The agent runs `/clear` once the turn it's in ends. It keeps its name, space and role, and is given back what it still owes peers. Only you can do this, from the web UI.

**Ending:** open an agent's panel in the web UI and press **Terminate** on its **Controls** tab, or send `/kill <name>` on Discord and confirm with the button. The agent finishes the turn it's in, then its session exits. If it's still running a minute later, the daemon stops its process, after checking it is a Claude Code process. While it's still in a turn, the daemon waits for that turn to end (up to 30 minutes) before stopping it, because a process stopped mid-turn can't put its terminal back the way it found it. Agents can't end each other. Every termination is logged in `~/.peerlink/terminations.jsonl`, with who asked.

**A Windows pane full of `[555;12;43M` and `[I`/`[O`:** a Claude Code process that was ended from outside (TerminateProcess, as the daemon's stop above, Task Manager or a crash) leaves the console in the mouse-tracking and focus-reporting modes it had turned on, so every mouse move and focus change arrives at the shell as typed text. Either close that tab or pane and open a new one (in herdr, close the terminal; a resumed agent picks up with `claude --resume <session id>`), or keep the mouse outside the pane, press Ctrl+C to clear the line, and run this in that PowerShell:

```powershell
$e = [char]27; [Console]::Write("$e[?1000l$e[?1002l$e[?1003l$e[?1006l$e[?1004l")
```

It turns the modes off (mouse click, drag, any motion, SGR encoding, focus reports); `reset` does the same in a POSIX shell.

**Deleting an offline agent:** the Agents page lists the agents that aren't running under **Offline agents**, kept 60 days. **Delete** removes one with its settings, the spaces and links you set for it, and a lead it held in a folder where nothing runs now. Messages queued for it still wait for its folder's next agent. A running agent can't be deleted, because it would register again at once; end it first. An offline lead pinned at the top of its space has a **Remove** button that does the same, and if no record of the agent is left, it just stops leading.

**In a Herdr Core terminal (the Herdr app),** each session also tells the core how to bring it back, so after a reboot the core resumes the agent itself in its own terminal, tab and space: the hook writes an OSC 7577 resume report with `claude --resume <session id>`, the session folder and a short allowlist of its start flags (`--model`, `--effort`, `--permission-mode`, `--agent`, `--add-dir`, `--plugin-dir` and a few more). It never carries environment values, and a flag whose value looks like a secret is left out. It is updated on /clear and resume and cleared on /exit and /logout. The question below then skips an agent the core already brought back.

**After a restart:** a reboot ends every agent. Outside a Herdr Core terminal (see above, where the core resumes them itself), nothing starts them again by itself: herdr brings each pane back as a plain shell, and the daemon starts with the first agent you open. peerlink keeps the list of agents running now in `~/.peerlink/running.json`. When the daemon first starts after a reboot, you're asked once, under **Approvals** in the web UI and on Discord, whether to resume them. The question lists each agent's name, folder and session id. An agent whose saved session id isn't a valid Claude Code session id (a UUID) is never resumed, and the question lists it as skipped. Nothing starts until you say yes, only you can answer (the web UI or your own Discord press, never an agent), and no answer within a day is a no. On yes, each agent comes back with `claude --resume <its session id>` and no other flags, through your own `claude` command (your shell alias, or your PowerShell profile on Windows): typed into its old herdr terminal when herdr brought that back as an empty shell in its folder, else in a new terminal as a started agent would be. It keeps its name, space, lead and tasks. An agent that is already running by then (for a named agent, any session running under its name) is skipped and reported as already running. An agent you ended on purpose (**Terminate**, `/exit`, `/logout`) isn't on the list, and neither are outside MCP clients. Turn the question off with **After this computer restarts, ask me...** in Settings (`resume_after_reboot`).

**Starting at login:** Settings, **Start peerlink when I log in** (`start_at_login`, off by default) starts the daemon when you log in, so the question above comes without opening an agent first. It adds a LaunchAgent on macOS (`~/Library/LaunchAgents/dev.peerlink.daemon.plist`), a `peerlink` value under `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` on Windows, or `~/.config/autostart/peerlink.desktop` on Linux. Turning it off removes it. Both settings are changed only from the web UI.

**Starting clean:** on the Controls page, tick what to clear and press **Start clean**. You can clear spaces, leads and links, offline agents, message history (messages still waiting to be delivered stay), tasks, and schedules. Rules, settings, chat channels, outside clients, the key and running agents are never touched. The files it changes are first copied to `~/.peerlink/backups/clean-<time>/`; to undo it, stop the daemon and copy them back. Like deleting agents and spaces, it works only from your browser. An agent holding the key is refused.

## Schedules

An agent's own timers (`CronCreate`, `/loop`) end with its session, so closing the terminal kills them. The daemon keeps schedules instead: at the time, or on a repeat, it sends a prompt to the agent in a folder, whether or not any terminal is open.

- **Making one:** an agent calls its `schedule` tool with a `prompt` and either `cron` (five fields, minute hour day-of-month month weekday, like `0 9 * * 1-5`) or `at` (`in 30m`, `in 2h`, `in 1d`, or a local date and time like `2026-10-25 09:00`). It runs it itself unless it names another `agent`, or a `folder` whose agent (whichever runs there) should. You can add one yourself on the **Schedules** page of the web UI: pick an agent, or type a folder. Each agent's schedules also show on its panel's **Tasks** tab. Times are this machine's local time.
- **When it runs:** the prompt arrives as a message from `schedule c3`, to its agent, and says which run it is by the clock (`cron */30 * * * *, the 15:00 run`), so runs half an hour apart don't read as repeats. A run is saved as done before it's sent: a crash at the wrong moment can lose a run, never send one twice. When that agent isn't running, the folder's other agent gets it. When no agent is running in the folder, the daemon starts Claude Code there (in tmux, as an approved `request_spawn` does) and the prompt waits for it. With `start: false` it doesn't start one; the prompt waits up to an hour for the next agent there.
- **Approval:** a schedule an agent makes that may start an agent waits for you under **Approvals** in the web UI, or with **Approve** and **Deny** buttons on Discord (in a channel the agent's folder is in, else its space lead's), and expires after a day. Halfway there, the Discord post reminds you. One that only messages a running agent, or one you add, starts at once. The agent that made it is told what you decided; when it expires, so is its space lead, and `schedule list` shows the ones that ended in the past week.
- **Seeing and cancelling:** the **Schedules** page lists them, with the next run, the last run and what happened, and a **Cancel** button. An agent lists its schedules and cancels its own (or its folder's) with the same tool, including the ones it made before a restart or `/clear` and the ones that run as it. They're kept in `~/.peerlink/schedules.json`, so a daemon restart keeps them; a run missed while the daemon was down happens once when it's back.

## Usage limits

When an agent's turn dies on your Claude account's usage limit, peerlink holds everything instead of letting each new message or schedule fail the same way:

- **Spotting it:** the plugin sees the turn end on an API error with a rate-limit window full (or Claude Code calling it a rate limit), and tells the daemon, with the reset time Claude gave.
- **While it holds:** messages wait in each agent instead of starting a turn, and the ones the failed turn was given are handed back. Schedules wait too, and run once it lifts. A banner in the web UI and a post on Discord say so; the status line reads "usage limit".
- **Lifting it:** at the reset time, when any agent's turn goes through again (after switching accounts, your next prompt does it), or with **Resume now** on the web UI banner or the Discord post. Held messages then go out. With no reset time given, agents try again after five hours.

## Announcements

`send_message` with `kind: "announcement"` and `to: "space"` (or `"space:<name>"`, for a space the agent can reach) goes to every live agent in that space. By default it doesn't wake anyone: each agent reads it at the start of its next turn, and nobody replies, and the send result says how many recipients are idle and won't see it yet. With `wake: true` it starts a turn on each idle agent instead, for something everyone must act on now, such as "everyone resume" after a restart. Every woken agent spends tokens, so use it rarely. In the chat it shows straight away as a line. An agent can send 6 an hour (`announce_per_hour`), so they stay rare.

## What you see at a glance

- **At the bottom of the screen**, on its own row under Claude Code's hint row: `⇄ peerlink · <this agent> · <space> (in <parent>) · N peers · <version>`. Click it to open the web UI, signed in. It's a button rather than a link, so it works in terminals without hyperlink support. The desktop app shows it as the plugin's status instead.
- **On each agent's card**, how full its context window is, highlighted from 80%. The peer list mentions it too when an agent is that full, since it may compact before it answers.
- **Sessions in the same folder** show as one card, "+2 more sessions here". Its panel lists the others.
- **Each agent** shows how long it has been idle or working, like "idle 12m". Search finds agents by name, folder, branch or summary.
- **Messages** can be filtered by space and by agent, and searched.
- **From an agent's panel** you can message it, or send it a task, as yourself. Its reply shows in Messages. Only your browser can send as you: an agent holding the key is refused.
- **The page updates live:** the daemon streams changes to it within a second, and polls if the stream drops.

## How messages find their agent

- **A name is what the agent is shown as**, its nickname once it has one. The folder it was named after doesn't count, so a renamed agent's old name can't land on someone else.
- **A name stays with its folder.** A new session in a folder you named (a restart, a resume) gets the same name back.
- **An agent is its project root**, where its session started. A shell `cd` into another folder doesn't make it a different agent, or a lead of another space.
- **Agents sharing a folder keep their own identity.** A new Claude Code process (a restart, not a `/clear`) is known by the terminal it runs in: a herdr terminal, else a tmux pane, else its tty. A restart in the same pane is the same agent, with its name, settings, schedules and lead. While another agent runs in the folder, a fresh session claims no agent by name, because it starts with the folder's name (or a numbered one like `name-2`) whichever agent it is. It's a new agent unless its terminal says otherwise. An agent alone in its folder comes back by name, as before. A lead a space got by default is pinned to its agent, as a lead you pick is.
- **A reply goes back to whoever sent the message it answers**, whatever name the model wrote, and even across spaces: `reply_to` already says who, and they reached you, so you can answer. `to` can be left out of a reply.
- **A long message is refused** past `max_message_chars` (8000), with a note to write the details to a file and send the path. The whole message would otherwise land in the other agent's context.
- **A message isn't lost on the way in.** The agent confirms each message once it's in its session, and the daemon hands it out again every 45 seconds until it does, for up to a day. That covers a message that arrives while the plugin reloads, or one whose prompt never started a turn. If a turn can't start, the message goes into the transcript instead, to be read with your next prompt. A minute after a message's prompt seemed to start a turn, the agent checks that it's in the transcript, and puts it to the agent again, once, if not. A message is never shown twice.
- **A name outside your reach is an error**, such as `acme is in the 'bridge' space, which you can't reach`. It never falls back to another agent.

## Updating

Run `/peerlink update` in any agent. It pulls the latest peerlink from the marketplace and installs it. Every agent then sees that a newer version is installed and queues a reload of its plugins, which Claude Code runs the next time that agent is idle, with a toast saying so. Nobody has to run `/reload-plugins` in each session. To turn this off, set `auto_reload` to false. An agent never reloads into the version it already runs, so it can't loop.

Claude Code decides by version number alone, so an installed build with the same number as the release but other code is kept. `/peerlink update` compares the two copies and, when they differ, says how to install the marketplace's one.

**Updating to the first version with session secrets: restart all your Claude Code sessions** (quit each one and resume it). A plugin reload or a `/clear` isn't enough: until the restart a session can be impersonated as before, and can lose its agent to another session. If that happens it is told to restart. What the agent hasn't read is held and reaches it after that. See [Security](#security).

## When an agent's context resets

Compaction, `/clear` and `/resume` reset what an agent remembers, but not what it owes its peers.

- **The agent stays connected.** After `/clear` or `/resume`, the plugin registers the new session as the old one's successor. It keeps the name, settings and queued messages.
- **Nothing goes to a dead session.** A reply to a session that's gone goes to the live agent in the same folder. A new session in a folder picks up messages still queued for the last one there, for up to an hour.
- **Open requests come back.** At the start of a conversation, after compaction and after `/clear`, the agent's context lists the peer requests it still owes an answer to and the ones it's waiting on, with message ids. They are taken from the last 8 hours of messages that expect a reply and haven't had one.

## Feedback: bugs and ideas

This is for people developing peerlink. Turn it on with the `feedback` setting (Settings in the web UI, or `peerlink config feedback true`); it's off by default. Reports stay on your machine, so to tell the peerlink maintainers about a bug, open a [GitHub issue](https://github.com/dfunq/peerlink/issues) instead.

With it on, agents call `report_issue` when peerlink itself misbehaves (a `bug`), or when it could work better for them (an `idea`). Every agent can, whatever its space. Each one lands in the **Feedback** page of the web UI, and the menu counts the new ones. Agents that start after you turn it on get the tool.

- **Triage:** mark each one accepted, dismissed or done, with an optional note. Triage is yours: it happens in the web UI or by answering `/inbox` in a chat, and an agent holding the key can't accept, dismiss, close or note a report.
- **Accepting one** makes it a task for the agent that works on peerlink (the `issue_agent` setting, `peerlink` by default). It goes to that agent's folder, so it waits even when that agent isn't running. When the task is done, the feedback is too.
- **Bugs arrive straight away:** if the peerlink agent is live, a bug is also sent to it as a message as soon as it's reported. Run an agent in the peerlink repo while you develop peerlink, and problems come to it as they happen.

Everything is kept in `~/.peerlink/issues.jsonl`. If the daemon is down, a report waits in `~/.peerlink/issues-pending/` until the daemon next starts. The web UI's Feedback page lists them all; inside an agent, `/peerlink issues` and `peerlink issues` list the ones it reported.

## Keeping token costs down

Every message that wakes an idle agent costs a full turn, which re-reads that agent's whole context. That costs far more than the message itself, so peerlink wakes agents only when it's worth it:

- **Only what needs an answer wakes an agent.** That means a question, a task, a message from you, or the answer to a question the agent asked. An FYI, or a reply to a reply ("thanks, merged"), waits and is read during the agent's next turn. Settings → "Wake an idle agent for" → "Every message" turns this off.
- **Messages close together share a turn.** An idle agent waits 15 seconds after another agent's message before waking, so a burst of messages costs one turn, not several. Your own messages, from Discord or the web UI, never wait. Set the wait in Settings.
- **Chatty agents show up.** Each agent shows how many messages it sent in the last hour, flagged from 20.
- The peer list beside the prompt is sent again only when agents join or leave, change space or change role, not when a summary changes. `list_peers` always has the latest.
- An organization's managed plugin can skip a user plugin's system-prompt and context hooks. When peerlink's don't run, what they carry (the agent's role and guidance, open requests, announcements) comes with the next prompt instead, sent again only when it changes, after `/clear` or resume, or after compaction.
- Startup summaries cost nothing, because they're built from local files and git.
- A model-written summary is only made when at least one peer is live to read it. It's refreshed at most every 8 turns and 10 minutes, from the last 8 messages. If the model answers `UNCHANGED`, nothing is updated, so peers aren't sent a new peer list for nothing.
- The guidance is a fixed system-prompt section, so the prompt cache keeps it cheap.
- Messages are short and point to file paths instead of pasting code or logs, because local peers share the filesystem. Acknowledgements and thanks are discouraged.
- Each incoming message is framed by a single header line (`↘ from · id · re · reply expected`), which you and the model both read.

## Commands

In Claude Code:

| Command | |
| --- | --- |
| `/peerlink` or `/peerlink status` | Daemon, this agent, its summary |
| `/peerlink web` | Open the web UI: you say **Open** in a dialog on screen, and your browser opens signed in. Its sidebar has Agents (an org chart of spaces), Spaces, Messages, Settings and Controls |
| `/peerlink issues` | The problems this agent reported with peerlink; every agent's are on the web UI's Feedback page |
| `/peerlink approvals` | What this agent asked for that waits for your yes (new agents, schedules, standing rules); everything, resuming after a reboot included, is on the web UI's Approvals page |
| `/peerlink approve <id>`, `/peerlink deny <id>` | Answer one. You say **Approve** or **Deny** in a dialog on screen first, so an agent can't answer for you |
| `/peerlink restart` | Restart the daemon. Agents reconnect, and queued messages are kept |
| `/peerlink rotate-key` | Make a new key, which signs out every browser |
| `/peerlink-spaces` | The space tree on this machine, and this agent's place in it |
| `/peerlink-spaces <name>` or `clear` | Put this agent in a space (`clear`: back to its folder's); refused once you've placed it in the web UI, or with `herdr_first` on while it's in a herdr tab |
| `/peerlink-spaces parent <name>` or `clear` | Put this agent's space inside another one |
| `/peerlink-peers` | List live agents |
| `/peerlink-peers mute <agent>`, `unmute <agent>` | Stop or resume deliveries to an agent |
| `/peerlink-agent` | This agent's name, space, wake setting and summary |
| `/peerlink-agent name <name>` | Rename this agent |
| `/peerlink-agent summary <text>` | Set what peers see for this agent |
| `/peerlink-agent wake on\|off\|default` | Whether a message starts a turn in this agent while it's idle |

`/peerlink <subcommand>` still runs every one of these, as in `/peerlink space acme` or `/peerlink mute web`.

In a shell, the daemon writes a launcher to `~/.peerlink/bin/peerlink`, and on Windows `peerlink.cmd` beside it (the sh one still works in Git Bash). You can add that folder to your `PATH`. Programs that run Python themselves can read `~/.peerlink/launch.json`, which names the Python and the daemon.

```
peerlink web          # open the UI: you're asked on screen, then your browser opens signed in
peerlink status
peerlink issues       # problems agents reported
peerlink peers        # outside the daemon's view: it points to the web UI (see Security)
peerlink messages     # inside an agent: its session's last 20 (outside one, use the web UI)
peerlink mute <agent> / unmute <agent>
peerlink config [name [value]]
peerlink agents add <name> --token-file <file> | revoke <name> | list
peerlink start | stop | restart | logs
peerlink rotate-key | logout
peerlink voice [status|cancel|pause|resume]
```

## Security

- The daemon listens on `127.0.0.1` only. Every API call has to carry the key in `~/.peerlink/key`, a 0600 file that's created on first start. Agents send it as `X-Peerlink-Key`.
- **The browser** gets in through a one-time link that only the daemon sees. `/peerlink web` or `peerlink web` asks you on this machine's screen ("Open the peerlink web UI in your browser?", with Cancel as the default button). Say **Open** and the daemon opens the link in your default browser itself. Whoever asked, an agent or a shell, never gets the link. The link is signed with HMAC-SHA256 using a secret that lives only in the daemon's memory, not with the key. It is valid for 60 seconds and works once. It sets an `HttpOnly`, `SameSite=Strict` session cookie that lasts 12 hours. Sign-ins are kept in `~/.peerlink/web_sessions.json` (0600) as hashes of the cookies, so restarting the daemon doesn't sign you out, and the file signs nobody in.
- **Approvals** (starts, schedules, rules, resuming after a reboot) are decided from your browser, by your chat account, or by your yes in a dialog on this machine's screen. The key alone never decides one, apart from what you let go ahead with auto-approve.
- **What only your browser may do** (starting at login, leads, spaces, links, auto-approve, Discord, Telegram, Slack and Agents-channel settings) needs your browser's session, and a request that carries the key is refused even with a cookie. Every browser write must carry its `Origin`. **Restarting, stopping and rotating the key** go through from your browser. From anywhere else (an agent, `/peerlink restart`, `peerlink stop`) you're asked on screen first. The one exception is a plugin replacing the daemon with the newer build it ships, which an update needs. Only one question is on screen at a time, and after a no the next one waits 30 seconds. Don't grant macOS Accessibility (System Settings → Privacy & Security) to the terminal app your agents run in: with it, an agent could click that dialog through System Events.
- **A session's secret.** When a session registers, the daemon gives it a secret and keeps only a hash (in `agents.json`). From its first heartbeat on, registering as that session, continuing it (a `/clear`), taking the agent it runs as, saying it ended, heartbeating as it (which takes its mail), acking its mail, sending as it and filing a `report_issue` report as it need the secret: knowing its id and pid isn't enough. A report the plugin saves to `~/.peerlink/issues-pending` while the daemon is down holds no secret, so when the daemon files it, it is put down as that session's only if the session has no secret to show; otherwise it is filed with no writer, saying which session it claims to be from. A report never names a reserved id as its writer (`user`, your login name, `peerlink`, `space:*`, `discord:*`, `id@host` and the rest registration refuses): the daemon refuses one with a 400, and a saved report that names one is filed with no writer. The secret stops counting when the session's process ends, so a resume or restart works as before. A session seen running without one (a plugin from before this, or an MCP client) gets none while the process it was first seen with runs, even when the plugin reloads, so nobody can lock it out by claiming its id. That covers its session id only, never an agent: once a session with a secret runs as an agent, no session without it takes that agent. The first time you update to a version with secrets, restart every Claude Code session (see [Updating](#updating)).
- **Reserved ids.** No session registers under an id the daemon uses for a party that isn't a session here, whatever its case: `user`, `you` and your login name, `peerlink`, the bare words `space`, `lead`, `everyone`, `all`, `discord`, `telegram`, `slack`, `teams` and `agents`, and any id with `:`, `@` or `#` (`space:<name>`, `lead:<name>`, `agent:<name>`, `folder:<path>`, `discord:<channel>`, `telegram:`/`tg:`, `slack:`, `teams:`, `<id>@<host>`, `discord#<channel>`). Registering one gets a 400 and no secret, `?session=` refuses one (also one kept from an earlier version), and a key caller can't send as one. Claude Code's session ids are UUIDs; an MCP client is `mcp-<name>`, so its `--name` can't hold those characters either.
- **Claude Code's own cross-session messaging is off for agents peerlink starts.** A session started by `peerlink start`, a spawn or a resume (it carries `PEERLINK_AGENT`) talks to other sessions only through `send_message`, where links, spaces, rules and the log apply. The plugin refuses its `SendMessage`, `SendFile` and `ListAgents` calls to other sessions (`SendMessage` to its own subagents, teammates or `main` still works) and drops a native message another session sends it before the model reads it. The daemon's own socket deliveries carry a per-session mark derived from the key, which the plugin checks and takes off. A session you open yourself keeps Claude Code's messaging as it is.
- **Who a message is from** is the daemon's to say. A send by key goes out under the registered session's own id and name: `from_name`, `from_host` and the like in the body are ignored, so an agent can't speak as you, a chat or another agent. Nor can it through its name: one that reads as you, a chat or peerlink is refused or made plainly an agent's (see **Names no agent takes**), and the plugin's header labels you, a chat or peerlink only from the daemon's `from`, never from the name. A message forwarded from another machine still comes as `<id>@<host>` with the name that machine gave it. A `report_issue` report is named the same way, by its session and never by `from_name`.
- **Reading mail.** The whole message log, the conversation between any two parties, and the page the web UI is built from (`/api/snapshot`, `/api/stream`) are served only to your browser's session; a request that carries the key is refused, even with a cookie. A caller with the key reads one session's own mail, what it sent and was sent, with `GET /api/messages?session=<id>`, and must show that session's secret (an `X-Peerlink-Secret` header, or `secret=` in the query). A session that was ever given a secret is never read by key and id alone: not before its first heartbeat, and not after its process ends. `peerlink messages` inside an agent lists that session's mail; it doesn't hold the plugin's secret, so for a session that has one it says to use the web UI. `?session=` serves only an id this daemon knows as a session: the user (`user`), a space (`space:<name>`), a chat channel (`discord:<channel>`) and a named agent's queue (`agent:<name>`) have no mail of their own there, and are read only in the browser. Every refused read gets the same 403, so a caller can't tell an id that exists from one that doesn't.
- **What waits on you** (`GET /api/inbox`: your open tasks, the questions agents wait on you to answer, approvals and new feedback) is served whole only to your browser's session; a request that carries the key is refused, even with a cookie. A caller with the key gets only what its own session asked of you, with `GET /api/inbox?session=<id>` and that session's secret, on the same terms as its mail: never a session without a secret, no reserved id (`user`, `space:*`, `discord:*`, `agent:*`), and one 403 for every refused read. What peerlink itself asks (resuming agents after a restart) and what came from a chat are no session's, so no key caller gets them. Answering stays in the browser, a chat, or `/peerlink approve` or `deny` confirmed on screen.
- **What waits on you, route by route** (approvals by `GET /api/decide`, starts by `/api/spawns`, schedules by `/api/schedules`, standing rules by `/api/rules`, tasks by `/api/tasks` and `/api/tasks/<id>`, feedback by `/api/issues`) is served whole only to your browser's session; a request that carries the key is refused, even with a cookie. A caller with the key gets only its own session's share, with `?session=<id>` (or `by=<id>`) and that session's secret, on the same terms as its mail: never a session without a secret, no reserved id, and one 403 for every refused read. Its share is what it asked for (starts, schedules, rules waiting for your yes, feedback it reported), the tasks it asked for or owns (and, by id, any task on their tree), and the rules that reach it; the rules lead gets every rule. Schedules follow the agent, not the session: after a restart or `/clear` an agent still lists and cancels the schedules it asked for in an earlier session, and those that run as it. Resuming after a restart is no session's. Triaging feedback (`POST /api/issues/<id>`) is your browser's too.
- **Who sees whom.** `GET /api/peers` works out whose view to answer from who the caller proves to be, never from an id in the query. Your browser and a paired device see every agent; another machine's daemon (with the shared token) sees this machine's agents; a key caller sees only its own session's view (the spaces it reaches and the agents linked with it), with `?exclude=<id>` or `?session=<id>` and that session's secret. An id it can't back with the secret gets a 403, and the key with no session at all gets a 403 too: every agent holds the key, and the daemon can't tell a shell's key from an agent's. So `peerlink peers`, `peerlink mute` and the running column of `peerlink agent list` point to the web UI, and `/peerlink-spaces` and `/peerlink-peers mute` inside an agent work within that agent's view.
- **What a session's secret leaves open**, by design:
  - A session running without a secret is as open as before until Claude Code restarts. Anyone with the key can continue it under a new id, and that session then keeps its agent, also against the real one after a `/clear` or a daemon restart. The real session becomes a guest and is told to restart Claude Code. After the restart it is that agent again, once the other session has ended, and what was left unread for the agent reaches it (for a guest, within the hour that messages wait). Mail the other session read meanwhile is gone.
  - With no pid to go by, a session first seen without a secret stays open until the machine restarts. One that gives no pid under an id already known gets no secret and no protection from being claimed, and a secret with no pid lapses when the daemon restarts.
  - A session resumed in a second terminal without a secret counts under the first one's process. When that one ends, the id goes to whoever registers it next.
  - Whoever registers an id first gets its secret, or keeps it without one. That covers an id that ended and isn't resumed yet (the real resume is refused, or gets no secret, while the process whose pid the claimer gave runs), an agent that isn't running, the time before the first heartbeat, and, when this version first starts, a running session that hasn't registered with it yet.
  - The time before a session's first heartbeat, and after its process ends: then sends as it need no secret. Its own routes (below) take the secret all the same; a lost reply to registering is no lock-out, since the same process registering again gets the same secret, and a resume registers again and gets one of its own.
  - A session without a secret (an older plugin's) still registers, but no key caller acts as it: heartbeats (which take its mail), acks and its end, like every `/api/sessions/<id>/*` route, sending as it (`POST /api/messages` with its `from`), reporting feedback as it, and reading its mail or its share of what waits on you, take the session's secret, your browser or a paired device, and it has none to show. Restart Claude Code to give it one.
  - Every `/api/sessions/<id>/*` route (threads, config, space, role, goal, link, rename, retire, limit and the rest) takes that session's secret, in `X-Peerlink-Secret` or the body. `/config` alone also lets another agent mute or unmute one, and tells that caller nothing of its settings. Settings are kept only for a session registered now: a reserved id (`user`, `space:*`, `folder:*`, `discord:*` and the rest) gets a 400 and an unknown one a 404, from your browser too, and any saved under a reserved id by an earlier version is dropped when the daemon starts. So do the writes that name a session with `by`: asking for a start, a schedule or a rule, cancelling its schedule, updating or noting a task, and the rules lead's change. The key alone, or another session's secret, can't act as one there. So does checking an approval (`GET /api/approvals/<id>?by=`): `by` is the agent about to act on it, so another agent can't pass for the one it was given to.
  - The mail of a session without a secret (an older plugin's) is read only in your browser. An MCP client (`peerlink_mcp.py`, `mcp-<name>`) asks for a secret when it registers, holds it in its process's memory only, never on disk, and shows it on every call.
  - A session's threads (`GET /api/sessions/<id>/threads`: who it owes a reply and who it waits on, with message ids) are still read by key and session id.
  - A session's share of what waits on you (above) is read only in your browser when it has no secret: an older plugin's. After a `/clear`, a session's new id doesn't see what its earlier id asked for.
  - If a running session loses its secret, it can't register, heartbeat or send again until Claude Code restarts. It's told so once.
- **Paired devices** (the herdr `peerlink` mod) act as your browser without a cookie. A device asks to pair and shows a 6-digit code; you're asked on Touch ID (a small helper the daemon builds from `owner_auth.swift` with `swiftc`, never shipped as a binary), or, without Touch ID, with Approve and Deny in your first chat channel, which only you and your allowed users can press. Approve only when the prompt shows the code the device shows: anyone can start a pairing, an agent included, but its code shows nowhere you're looking. Only the device that started it collects the token, once, with a poll secret it alone holds. The daemon keeps a hash of the token in memory, never on disk; it lapses after 12 hours unused, when the daemon restarts, or when you unpair it (Controls → Paired devices, or `/peerlink unpair` on Discord). Pairing the same device again replaces its token. A device's token is accepted only from `127.0.0.1` and never beside the key. It can't sign browsers in or out, rotate the key, install herdr mods, start over, or change chat-bridge settings, and loosening a guard (auto-approve, the worker cap, the night guard and the other owner-only settings; approving or changing a rule) asks you on Touch ID or in chat again, every time. Every write it makes is logged `via herdr (pairing p<n>)`.
- **The limit of this fence.** Agents run as your OS user. One that's determined can still read your browser's cookie store, kill the daemon's process, or click a dialog with computer use. The checks above stop an agent that simply holds the key or follows an injected prompt. To fence agents off completely, run them as another OS user.
- **Other web pages** can't drive the daemon. Requests whose `Host` header isn't `127.0.0.1` or `localhost` are refused, which blocks DNS rebinding. Browser writes from another origin are refused too.
- **Rotating the key** signs out every browser and makes outstanding links useless. Running agents pick up the new key by themselves.
- **Remote daemons** (optional) only get peer discovery and message delivery, and only with the shared `token`.
- **Linking machines opens a port.** With `listen_host` set to `0.0.0.0`, anyone who can reach the port and knows the `token` can message your agents, and your agents act on messages with your permissions. With no `token` set, remote calls are refused. The link is plain HTTP, so keep it on a network you trust, or tunnel it (SSH, Tailscale or WireGuard).
- **Agents act as you.** A message from a peer, a Discord channel you've linked or a remote daemon becomes a prompt in a Claude Code session running under your account, with that session's permission mode. A new agent only starts after you approve the request. Link Discord only to a private server and channel, and list as trusted only the bots you control.

## How it works

```
 Claude agent A ─┐                        ┌─ Claude agent B
   (mod: tools,  │  HTTP 127.0.0.1:7899   │
    poll, deliver)├──────► peerlinkd ◄─────┤
 Claude agent C ─┘   one per machine      └─ ...
                     registry · inboxes · policy · web UI
```

- **One daemon per machine.** `plugin/daemon/peerlinkd.py` is Python stdlib only. Holding the TCP port is the lock, so a second copy exits. The first agent that starts launches the daemon. Every agent restarts it if it goes away, and replaces it if it's an older version. When an agent loads or reloads the plugin (`/reload-plugins`), it also replaces a daemon of the same version that's running different code, going by a fingerprint of `peerlinkd.py` and the modules beside it. A session that's already running doesn't compare code, only versions, so it leaves such a daemon alone until it reloads. A newer daemon is never replaced.
- **Agents** register on start and send a heartbeat every `poll_interval_ms`. The heartbeat reply carries the agent's inbox and its current config, so changes made in the UI apply within a few seconds without a restart.
- **Delivery.** If an agent is mid-turn, the message is appended to the running turn. If the agent is idle, the message starts a new turn (set by `auto_wake_idle`). Messages are logged to `~/.peerlink/messages.jsonl`, and undelivered ones survive a daemon restart. With `socket_delivery` on, a session that has reported its messaging socket is written there first (only the agents in `socket_delivery_agents`, when that list isn't empty); no socket or a refused connect, and this inbox is used. Off, delivery is only the inbox.
- **An agent that can't start turns.** Claude Code sometimes refuses to start a session's turns: a wake's prompt or its own `/reload-plugins` is turned down. The messages then wait unread in its transcript, show as *waiting* rather than delivered, and the agent shows as "can't start turns: needs a prompt typed in its terminal" in `list_peers` and the web UI. Its space's lead (or the lead above, when it is the lead) is told once, and so is each agent waiting on a reply from it. Typing any prompt in its terminal fixes it. A refused self-reload is tried again after 30 seconds, then 5 minutes, then every 30 minutes.
- **Loop safety.** Replies carry a hop count (`max_hops`; the answer to a question asked at the limit still gets through, as the last reply), each agent has a rate limit, and you can mute an agent.
- **Several machines (optional).** List other daemons under `remotes`, set `listen_host` to `0.0.0.0` (or reach each other through a tunnel, which arrives as localhost), and set a shared `token`. Agents on those machines then show up as `name@host`. A reply to one of them needs only `reply_to`, and threads onto the message it answers on both sides; a send that fails to connect is tried up to 3 times, and the other daemon keeps one copy.

## Install

At the prompt of a Claude Code session in a terminal:

```
/plugin install peerlink --marketplace dfunq/peerlink
```

Answer `y` to add the marketplace, then pick a scope. From a shell:

```
claude plugin install peerlink --marketplace dfunq/peerlink
```

In the desktop app: click + next to the prompt box, then Plugins, then Add marketplace with `dfunq/peerlink`, then Add plugin.

For local development:

```
claude --plugin-dir ~/Repos/peerlink/plugin
```

Requires Python 3 (`python3` on your `PATH`). The daemon runs on the newest Python 3 it finds, including Homebrew's when PATH lists macOS's own first; set `PEERLINK_PYTHON` to choose one. Use a Python that still gets security fixes (3.10 or later): macOS's built-in 3.9 doesn't.

**Pairs well with [herdr](https://herdr.dev).** herdr is a terminal workspace manager for AI coding agents: it keeps your agents in panes and tabs of one persistent session, so you can watch them all. peerlink lets them talk to each other.

**Your own herdr mods.** Settings → **herdr app** has a folder for a clone of your mods repo, such as [herdr-mods](https://github.com/dfunq/herdr-mods) (`herdr_mods_source`), and an **Update & install herdr mods** button, both usable only from your browser.
- The button first brings the folder up to date when nothing can be lost: it runs `git fetch` and fast-forwards the folder when it's the top of a git checkout, on its default branch, with no uncommitted changes to tracked files, and simply behind. It reports what it pulled (old → new version). Otherwise it doesn't pull and says why in plain words (local changes, another branch, both sides moved on, no remote reachable, not a git checkout); a clean checkout on another branch that is simply behind gets a **Pull anyway** button. It never resets, stashes or discards anything. git runs with a timeout and never prompts.
- Then it copies `mods/<name>/` into the herdr app's mods and `_home/` into your home folder.
- It adds a layout from `layouts/` only if you don't have that layout yet.
- A layout you have gets the upgrades in the folder's `layouts/upgrades.json` instead: named steps that add a block (only if no block with its id exists, so one you moved stays put), remove one, move one under another parent (only while it is still where the step expects, so one you moved elsewhere stays put), or add a layout option you don't have. Each step runs once per machine, recorded in `~/.peerlink/herdr-layout-upgrades.json`, so a block you remove after it was added stays removed. A step whose anchor block is gone is skipped with a note and tried again next time. Steps are data: nothing in the folder is run. Restart the herdr app to see an upgraded layout.
- It reports the folder's `VERSION`.
- Replaced files are first copied to `~/.peerlink/backups/herdr-mods-<time>/`.
- It never copies `tokens.json`, `app.json`, logs or `jsconfig.json`, and it never replaces peerlink's own panel.

## Settings

You can change these in the web UI, with `peerlink config <name> <value>`, or in `~/.peerlink/config.json`. The daemon's log is at `~/.peerlink/daemon.log`.

| Setting | Default | |
| --- | --- | --- |
| `poll_interval_ms` | 3000 | Heartbeat and inbox poll interval |
| `peer_ttl_s` | 30 | An agent is shown as gone after this long without a heartbeat |
| `auto_wake_idle` | true | Start a turn in an idle agent when a message arrives |
| `inject_while_busy` | true | Deliver into a running turn |
| `socket_delivery` | false | Write a message to the agent's Claude Code session socket when it has reported one; otherwise the inbox. Off, delivery is only the inbox |
| `socket_delivery_agents` | [] | With `socket_delivery` on, only these agents get the socket, named by display name or session id, case ignored (a list, or one comma-separated line); everyone else gets the inbox. Empty means every agent. Set only from the web UI: an agent's key can't change it, and a paired device needs a fresh confirmation |
| `max_hops` | 6 | Maximum length of a reply chain |
| `rate_limit_per_min` | 12 | Messages per agent per minute |
| `roster_in_prompt` | true | Add the live agent list beside the prompt when it changes |
| `auto_summary` | true | Keep summaries current with a cheap model call |
| `summary_model` | haiku | Model used for summaries |
| `guidance` | empty (built-in text) | Text added to every agent's system prompt |
| `clear_between_tasks` | true | The default guidance asks each agent to save notes to memory and call `clear_context` after each task |
| `clear_nudge_tokens` | 400000 | Once an agent's context passes this many tokens, its next prompt asks it to save and clear at a stopping point, once per conversation; 0 turns it off |
| `auto_reload` | true | Agents reload their plugins by themselves when a newer peerlink is installed |
| `max_message_chars` | 8000 | Longer messages are refused, with a note to send a file path instead |
| `feedback` | false | Agents get `report_issue`, and the guidance asks them to report problems with peerlink itself. Installs from before this setting keep it on |
| `issue_agent` | peerlink | The agent that `report_issue` reports are also sent to, when it's live |
| `sessions` | `{}` | Per-agent `nickname`, `role`, `muted` and `auto_wake`, keyed by Claude Code session id |
| `folder_spaces` | `{}` | The space you put each folder in, such as `{"/Users/you/Repos/games": "acme"}` |
| `space_parents` | `{}` | The space each space sits inside, set with **Move** on a space's header on the Agents page (`""` for the top level) |
| `folder_names` | `{}` | The name each folder's agents get, kept when you name an agent |
| `local_name` | peerlink.local | The web UI's name on this machine: `http://peerlink.local:7899`. The daemon publishes it over Bonjour (`dns-sd` on macOS, `avahi-publish` on Linux), pointing at 127.0.0.1, with no sudo or hosts file. `peerlink.localhost:7899` also works in Chrome, Edge and Firefox on any OS. Sign-in links use the name once it resolves. Empty turns it off. A restart applies it |
| `resume_after_reboot` | true | After a reboot, ask you whether to resume the agents that were running (see [After a restart](#starting-and-ending-agents)); web UI only |
| `start_at_login` | false | Start the daemon when you log in; web UI only |
| `herdr_first` | false | Follow herdr's event stream and record herdr spaces and which agents are present (the first step of the herdr-first rewrite). Agents peerlink starts in herdr carry the `peerlink=1` marker and `peerlink.agent=<name>`, so the stream sees them. Lookups through `hc get` and `hc ls` are unchanged. Named agents move, once each, to Claude Code definitions (`~/.claude/agents/<name>.md`, from `AGENT.md`; their folder, space and lead stay in `~/.peerlink/named.json`), and `peerlink start <name>` runs `claude --agent <name>` in a new herdr tab (marking its folder trusted when it has no Claude Code settings of its own). Off, `AGENT.md` is used as before. herdr is then where spaces and names come from: each herdr space is a peerlink space (made, renamed and archived with it; one herdr makes has no lead, rules or auto-approve until you set them), and every Claude session in a herdr tab, one you opened by hand too, joins the space of its tab's herdr space (found by its terminal, when hc confirms the session runs there, or its process, never its folder; a space you set for the agent in the web UI still wins). It's named after its pane's name or the name its terminal was started with, else the tab's name, with -2, -3... for further Claude terminals in that tab, and follows renames. herdr can't say who renamed or moved a tab, so: a named agent, a lead, an agent whose space you set (web UI, its spawn or a `.peerlink`; a space the agent gave itself with `/peerlink-spaces` doesn't count) and any session but the first to register in a terminal keep peerlink's name and space; an agent stays in the herdr space its tab was in when it joined, and moving the tab moves no one; a space with a lead isn't renamed, taken over or archived from herdr. A herdr space follows a lead's space (no `name-2` duplicate) only when it bears that space's name and that space's live lead runs in it: a herdr space named for something else stays its own space whoever runs in it, and one named like a lead's space without the lead gets `name-2`; and a name a herdr rename freed stays its agent's for a day. A name the rules refuse, or another live agent's, isn't taken. Each of these sends a notice to `~/.peerlink/herdr-notice.json` for a herdr mod to show, and every herdr-driven name or space change is logged in `daemon.log` with the herdr event that caused it. peerlink no longer names herdr tabs itself |
| `cursor_agents` | false | Launch Cursor agents (`harness` `cursor`) as visible herdr tabs and wake them through the MCP inbox. Off, every agent is Claude Code as before |
| `voice` | false | Dictation into the herdr agent tab in focus (see [Voice](#voice)); web UI only |
| `voice_send_delay` | 2 | Seconds (0-10, steps of 0.5) to wait before sending what you said, so saying "cancel" or a click can drop it; 0 sends at once; web UI only |
| `voice_pause` | 1.2 | Seconds of quiet (0.6-3) that end a sentence; web UI only |
| `voice_input` | "" | The microphone, by name; empty for the system default; web UI only |
| `voice_model` | "base.en" | The speech model: `base.en`, `small.en` or `large-v3-turbo`; switched from the web UI once it is fetched and checked |
| `voice_cancel_window` | true | Older on/off for the wait; a saved off became `voice_send_delay` 0 |
| `voice_paused` | false | Voice stays on with the microphone off: the mic chip in the herdr app, or `peerlink voice pause` / `resume` |
| `remotes`, `listen_host`, `token` | | Settings for linking daemons across machines |

`PEERLINK_PORT` and `PEERLINK_HOME` override the port and the data directory, and `PEERLINK_HOSTNAME` the host name other machines know this one by.

## An MCP endpoint for other clients

`plugin/daemon/peerlink_mcp.py` lets a client that isn't Claude Code (a Discord voice bot on the Claude Agent SDK, say) take part as one peer. It registers with the local daemon under a name set when it starts, keeps itself alive, and offers three tools: `send_message`, `list_peers` and `inbox`. It needs only Python 3 and a running daemon.

- **It proves it is itself.** At registration it asks the daemon for a session secret, keeps it in memory only (never on disk), and shows it on every call, so another key holder can't move, rename or heartbeat as it. Two endpoints under one `--name` can't run at once: the second gets no secret and exits.
- **Waiting is cheap.** While a caller waits in `inbox`, the endpoint asks the daemon to hold its heartbeat (`"wait"`, up to 20 s), so a message arrives as soon as it's queued. It reports the version of the plugin it shipped in.
- **Identity is config.** `--name` (or `PEERLINK_MCP_NAME`) names the peer. `--space` (or `PEERLINK_MCP_SPACE`) is the space it must be in. If it's in another (its folder's, `--cwd`, or one you set for the peer), it still registers, so you can find it on the web UI's Agents page and move it, but its tools refuse until you do; it notices the move within seconds. No tool takes a name or space.
- **`send_message`** sends a plain message to one peer. It refuses `space…` and `lead…` targets, `user` (you), `discord` targets, other kinds (tasks, announcements), text over `max_message_chars`, and a `reply_to` on a message the peer neither sent nor received.
- **`inbox`** returns the unread messages and replies. Read ones are acknowledged to the daemon. With `peek: true` they stay unread, so a turn that fails before handling them loses nothing. Clients poll; nothing is pushed.
- **Transport:** stdio by default, or `--http PORT` on 127.0.0.1 only (a foreign `Host` or any `Origin` is refused).

An Agent SDK server entry, with each tool allowed by its full name:

```json
{"claude": {"mcp_servers": {"peerlink": {"type": "stdio", "command": "python3",
  "args": ["/path/to/plugin/daemon/peerlink_mcp.py", "--name", "voice", "--space", "services", "--cwd", "/path/to/voice"]}},
  "allowed_tools": ["mcp__peerlink__send_message", "mcp__peerlink__list_peers", "mcp__peerlink__inbox"]}}
```

Or `{"type": "http", "url": "http://127.0.0.1:7901/mcp"}` for one started with `--http 7901`. Tests: `python3 -m unittest discover -s plugin/daemon`.

## Layout

```
.claude-plugin/marketplace.json   makes this repo installable
plugin/.claude-plugin/plugin.json
plugin/hooks/hooks.json           points at the hooks module
plugin/hooks/register.tsx         tools, /peerlink, polling, delivery, summaries, guidance, chat rows
plugin/hooks/register.test.tsx    tests (claude plugin test plugin)
plugin/daemon/peerlinkd.py        daemon, CLI and web UI
plugin/daemon/tasks.py           tasks: open, update, close, the tree below one, stale-task nudges
plugin/daemon/schedules.py       schedules: create, edit, fire, and the agent each one starts
plugin/daemon/chatbridge.py      the daemon's side of the chat bridges: bots, channel mappings, slash commands
plugin/daemon/spawns.py          starting agents: spawn requests, worktrees, folder trust, the launchers
plugin/daemon/approvals.py       your answer to a spawn or a rule, Approve/Deny buttons, worker cap, night guard
plugin/daemon/herdr_wiring.py    the daemon's side of herdr: hc terminals, the adapter's spaces and agents
plugin/daemon/herdr_layouts.py   Install herdr mods' layout upgrades (layouts/upgrades.json)
plugin/daemon/herdr_pull.py      Update & install herdr mods: the safe fetch and fast-forward of the mods folder
plugin/daemon/auth.py            who a caller is: web sessions, the Host check, the key, session secrets, owner checks
plugin/daemon/registry.py        sessions and agents: names and name rules, resolving an address, an agent's identity
plugin/daemon/router.py          Handler.route: the HTTP route dispatch, each path behind its checks
plugin/daemon/daemon_patch.py    for tests: patch a daemon name in every module that binds it
plugin/daemon/delivery.py         session socket delivery, with the MCP inbox as the fallback
plugin/daemon/cursor_agents.py    Cursor agents: the launch argv and the nudge that wakes one
plugin/daemon/test_cursor_agents.py  its tests (no real Cursor, herdr or agent process)
plugin/daemon/chatlink.py         what the chat platforms share: errors, which platform a channel id is on
plugin/daemon/discordlink.py      the Discord bot: gateway, REST, buttons, /peerlink
plugin/daemon/telegramlink.py     the Telegram bot: long polling, buttons, commands, reactions
plugin/daemon/test_chat.py        tests for the chat layer, against a fake Discord
plugin/daemon/test_telegram.py    tests for the Telegram bot, against a fake Bot API
plugin/daemon/slacklink.py        the Slack app: Socket Mode, buttons, the /peerlink command, reactions
plugin/daemon/teamslink.py        Teams, signed in as you: device-code sign-in, Graph polling, numbered answers
plugin/daemon/test_slack.py       tests for the Slack app, against a fake Web API and websocket
plugin/daemon/test_teams.py       tests for Teams, against a fake Microsoft sign-in and Graph
plugin/daemon/agentslink.py       the Agents channel: outside agents over MCP, two tools, per-client tokens
plugin/daemon/test_agents.py      its tests
plugin/daemon/peerlink_mcp.py     an MCP endpoint for clients outside Claude Code
plugin/daemon/test_peerlink_mcp.py  its tests (python3 -m unittest)
```

