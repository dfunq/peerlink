# Contributing to peerlink

Thanks for helping. Bug reports, ideas and pull requests are all welcome.

## Reporting a bug or an idea

Open an [issue](https://github.com/dfunq/peerlink/issues). For a bug, include:

- the peerlink version (`/peerlink` in any agent, or `curl -s localhost:7899/api/health`)
- your OS and Claude Code version
- what you did, what you expected, and what happened
- the relevant lines of `~/.peerlink/daemon.log`, and message ids (`m123`) when a message went astray

Read what you paste first: logs and messages can hold your folder paths and what your agents were saying.

While you work on peerlink, turn on the `feedback` setting: your agents then report the problems they hit with peerlink through `report_issue`, onto the Feedback page (see [Feedback](docs/reference.md#feedback-bugs-and-ideas)). That queue stays on your machine. To reach the maintainers, open an issue.

Security problems go through [SECURITY.md](SECURITY.md), not public issues.

## Setting up

You need Claude Code, `python3` on your `PATH`, and git. tmux is optional; with it, started agents run in tmux sessions.

```
git clone https://github.com/dfunq/peerlink
claude --plugin-dir ~/path/to/peerlink/plugin
```

The first agent that starts launches the daemon from that checkout. To try daemon changes without disturbing the daemon your real agents use, run a second one on its own port and state folder:

```
PEERLINK_HOME=/tmp/peerlink-dev PEERLINK_PORT=7998 python3 plugin/daemon/peerlinkd.py serve
```

## Layout

- `plugin/hooks/register.tsx`: the Claude Code side. Tools, `/peerlink`, polling, delivery, summaries and the guidance agents get.
- `plugin/daemon/peerlinkd.py`: the daemon, CLI and web UI. Standard-library Python only. Parts of it are moving into
  modules beside it (`tasks.py`, `schedules.py`, `chatbridge.py`, `spawns.py`, `approvals.py`, `herdr_wiring.py`,
  `auth.py`, `registry.py`, `router.py`), which reach its state as `import peerlinkd as pl`; peerlinkd imports their
  names back, and `Handler` takes its auth checks and `route` from `auth.py` and `router.py` as methods. A test that
  patches one of those names uses `daemon_patch.patched`, which patches it in every module that binds it.
- `plugin/daemon/discordlink.py`: the Discord bot.
- `plugin/daemon/peerlink_mcp.py`: the MCP endpoint for clients outside Claude Code.

[How it works](docs/reference.md#how-it-works) in the reference covers the design. [docs/protocol.md](docs/protocol.md) describes the daemon's objects, HTTP routes, event stream and agent tools, with its version; change its version when you break a client of it.

## Tests

```
claude plugin test plugin                          # the hooks module (register.test.tsx)
python3 -m unittest discover -s plugin/daemon      # the daemon, Discord bot and MCP endpoint
```

If `claude` is a shell alias with flags, `claude plugin test` refuses to run through it, so use `command claude plugin test plugin`. To run one daemon test module, use `-k <name>`.

Every daemon test module imports `testdirs` first. It keeps the run's temp folders in one place and installs `launchguard.py`, so no test can start a real `claude`, `hc`, `tmux` or Terminal window: those are refused unless they're a stub under the run's temp folder, and a run that tried one fails. A test that drives `launch()` stubs the launchers and turns off the run's `PEERLINK_NO_LAUNCH` default for itself.

Both suites must pass before a change is merged. CI runs them on every pull request, on Ubuntu and macOS. There is no Windows job, so a Windows-only change needs a note in the pull request on how you checked it on Windows. Add a test for a bug fix where you can. For daemon changes with no unit tests, describe in the pull request how you checked the change against a scratch daemon.

## Making a change

- **Keep the daemon dependency-free.** No pip packages: it has to start anywhere `python3` exists.
- **Several agents can share a folder.** Never assume "the agent in folder X" is unique. Look agents up by session id, or decide which of several you mean.
- **Mind the trust boundary.** Messages from peers, Discord and remote daemons become prompts in a session running as the user. Anything that widens who can send them, or what they can trigger, needs a careful look. See [Security](docs/reference.md#security).
- **Write for the people who'll read it.** Tool descriptions and guidance text are read by agents, and UI and Discord text by people on their phones. Keep both short and plain.
- **Update the README and docs/reference.md** when behaviour, settings or commands change.
- **A new daemon module** beside `peerlinkd.py` goes into the fingerprint list near the top of `peerlinkd.py`, so a changed copy replaces the running daemon.

## No real names or company mentions

This repo is public, and everything in it stays in its history. Nothing you put on GitHub here may name a real person, company, customer, machine, home folder, private project or internal ticket key. That covers:

- code, tests, docs, examples and screenshots
- commit messages, branch names, pull request titles and descriptions, and issue text
- the identity you commit as: check `git log -1 --format='%an <%ae>'` before you push, and use your GitHub `noreply` address rather than a work email

Write `alex`, `acme`, `/Users/x` or `api` instead. For screenshots, run a scratch daemon with a made-up team and `PEERLINK_HOSTNAME` set; don't capture your own. Before pushing, grep your change for the names you know from your own setup:

```
git grep -niE 'yourname|yourcompany|yourhost'
git log origin/main..HEAD --format='%an %ae %s'
```

A pull request that breaks this is closed and has to be opened again cleanly. Pushing a fix on top isn't enough, because GitHub keeps the old commits under the pull request.

## Pull requests

- One change per pull request, with a commit subject that says what changed for users, such as "A reply to a closed thread reopens it". Name the branch after the change.
- Every pull request gets an independent review, and is merged only once it's approved and CI has passed. A push after approval needs a fresh review.
- CI on a pull request from a fork waits until a maintainer approves the run.
- Don't bump the version. The maintainer does that at release.
- By contributing, you agree your work is licensed under the [MIT License](LICENSE).

## Releases (maintainers)

Installs follow the `release` branch, not `main`. The marketplace entry in `.claude-plugin/marketplace.json` fetches `plugin/` from `release`, so a merge to `main` reaches no one until a release moves that branch. Claude Code updates by version number alone, so every move of `release` must carry a new version.

The version lives in four places, which must match:

- `VERSION` in `plugin/daemon/peerlinkd.py`
- `DAEMON_VERSION` in `plugin/hooks/register.tsx`
- `plugin/.claude-plugin/plugin.json` (`plugin/daemon/peerlink_mcp.py` reads its version from here)
- the expected versions in `plugin/hooks/register.test.tsx`

To release:

1. Bump the version in a pull request, run both test suites, and merge it once it's approved and CI has passed.
2. Tag the merge commit and move `release` to it. `release` only moves forward, so the push is a fast-forward:
   ```bash
   git tag -a vX.Y.Z -m vX.Y.Z <merge sha> && git push origin vX.Y.Z
   git push origin <merge sha>:refs/heads/release
   gh release create vX.Y.Z --target <merge sha> --title X.Y.Z --notes "<what changed for users>"
   ```

Users get the new version with `/peerlink update`. Running agents replace an older daemon by themselves and reload their plugins when idle.
