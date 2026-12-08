# peerlink — notes for agents working on this repo

Read [CONTRIBUTING.md](CONTRIBUTING.md) first: layout, tests, rules for changes. This file is the handoff: how a change ships, and the traps that cost retries.

**This repo is public.** Nothing committed may name a real person, company, machine, home folder, ticket key or private project, including in commit messages, PR titles, branch names and release notes. Use made-up names (alex, acme, `/Users/x`). Before every push: `git grep -niE '<the names you know from this machine>'` and `git log -1 --format=%an` (it must be the repo's configured author, not your real name). On macOS, `git grep` and BSD `sed` have no `\b`; use perl for word-boundary edits.

## Shipping a change

1. Branch off `main` (name it after the change, not a ticket key), commit, push, open a PR. `main` has a ruleset: no force push, no deletion. Every PR gets an independent review before merge.
   **Push only from the Mac.** No agent pushes or opens a PR from Windows, where `gh` is signed in as a different account. If a Windows test needs a code change, write it out with `git format-patch -1 -o <folder>` and hand the patch back to the Mac. From the Mac, push to this repo, never a fork: `gh api user --jq .login` must be the repo owner (`gh repo view --json owner --jq .owner.login`).
2. Before merging, check `gh pr view N --json headRepositoryOwner --jq .headRepositoryOwner.login`. If it isn't the repo owner, don't merge: push the commit to a branch here, open a new PR with the same title and body, and close the fork PR as superseded.
3. CI (`.github/workflows/ci.yml`) runs the daemon suite on Ubuntu and macOS (Python 3.9 and 3.13) plus the hooks module. Check for `fail` yourself before merging: `gh pr checks N --watch | tail && gh pr merge` merges even when a check failed, because the pipe hides the exit code.
4. A release bumps the version in all four places listed in CONTRIBUTING.md (`peerlink_mcp.py` reads it from `plugin.json`). Installs follow the `release` branch, not `main`: a merge without a release reaches no one. In `register.test.tsx` the reload loop's `[[next, true], [current, false]]` must stay one version ahead, so don't blanket-`sed` the old version.
5. Merge, then tag the merge commit, move `release` to it (a fast-forward) and publish the release:
   ```bash
   git tag -a vX.Y.Z -m vX.Y.Z <merge sha> && git push origin vX.Y.Z
   git push origin <merge sha>:refs/heads/release
   gh release create vX.Y.Z --target <merge sha> --title X.Y.Z --notes "<what changed for users>"
   ```
6. Install it locally: `command claude plugin marketplace update peerlink` then `command claude plugin update peerlink@peerlink`. The daemon restarts on the new version within ~20 s; agents reload when idle. Check `curl -s localhost:7899/api/health`.

## Tests

- Hooks module: `command claude plugin test plugin` from the repo root. Plain `claude` may be a shell alias with flags, and `claude plugin test` refuses to run through it. `console.log` is hidden there: trace with `$.ui.log` and collect it in an `on('ui.log')` handler. A hook such as `clock.now` registers once, before the first `$` call.
- Daemon: `python3 -m unittest discover -s plugin/daemon`. To run one module, use `discover -s plugin/daemon -k <name>` (running a module directly hits a KeyError in setup). A ship one-liner needs `set -o pipefail`, or a failing suite still ships.
- Scenario tests run the real daemon in its own process with fake agents: `plugin/daemon/rig.py`, `test_scenarios.py`. `Rig(env={"PEERLINK_TEST": "1"})` hands back a web sign-in link; `crash()` is kill -9 plus start; two rigs with different `PEERLINK_HOSTNAME` and a shared token act as two machines. A rig's daemon gets `PEERLINK_NO_LAUNCH=1`, a stub `claude` (`rig.real_claude_runs()` lists any run) and `use_herdr` off: it never finds the real `claude` or `hc`, and a test that needs a fake hc passes it as `PEERLINK_HC`, not on PATH.
- Every test module imports `testdirs` first: every `mkdtemp` in the run lands in one folder removed when the run ends, the run defaults to `PEERLINK_NO_LAUNCH=1`, and `launchguard.py` refuses any real `claude`, `hc`, `tmux` or `osascript` (in the test process and in rig daemons) and fails the run if one was tried. Stubs go under the run's temp folder.
- The voice helper's lock (`plugin/daemon/dictate-requirements.txt`): recompile it with the command in its header, then run `python3 plugin/daemon/test_voice_lock.py --refresh` (rewrites `testdata/dictate-wheels.txt` from PyPI). `test_voice_lock` then checks offline that every pin has a wheel for every Python `peerlink_dictate.supported()` picks, on each OS. Don't check the lock with `pip download --python-version X -r`: pip evaluates the lock's markers against the Python running it, not X, so it fails or passes for the wrong reasons. Raise `SUPPORTED` in `peerlink_dictate.py` only when onnxruntime ships wheels for that Python.
- A new daemon module beside `peerlinkd.py` must be added to the fingerprint list near the top of `peerlinkd.py`.
- The web UI's JS is a string inside `peerlinkd.py`. Syntax-check it by extracting the `<script>` text and running `node --check`. Click-throughs use Playwright on a rig daemon, in dark mode; save screenshots under the repo (for example `.playwright-mcp/`) and delete them afterwards.
- CI on macOS: arm64 jobs can wait 10+ minutes for a runner, or be cancelled with zero steps. Check the job's step count before calling it a hang, then `gh run rerun <id> --failed`. A real hang fails within 2 minutes with stack traces. GitHub's macOS runners have slow DNS, so anything that blocks on a lookup hangs there first. Known flaky tests: `test_teams` (Py3.9 macOS) and the switching-off case in `test_agents` (Py3.13 macOS); compare with main's run.

## The live daemon: traps

- **Agents replace the daemon.** A daemon whose version matches a session's plugin but whose code differs is replaced when a session starts or runs `/reload-plugins`; sessions already running compare versions only, so after a same-version change nothing happens until one loads. To live-test repo code, bump the version first so the repo is newer than what's installed.
- **A version number installed locally is spent.** `claude plugin update` skips a same-numbered build whatever its code, and sessions don't reload for it. Never install a test build under a number that will be released: release under a higher one. Use plain `X.Y.Z` numbers; suffixes such as `-dev` don't compare. `/peerlink update` warns when the installed code differs; the fix is `claude plugin uninstall peerlink@peerlink --keep-data`, `claude plugin install peerlink@peerlink`, then `/reload-plugins`.
- After `peerlinkd.py stop`, an agent hook may restart the *old installed* daemon before you `start` yours. Check `/api/health`'s version and the version inside `~/.peerlink/bin/peerlink`; stop and start again if it's stale. `restart` brings back the installed copy, not yours.
- **Don't trigger owner prompts casually.** A key-authenticated web sign-in (`POST /api/web/link`), `restart`, `shutdown` and `rotate` pop a confirmation dialog on the owner's screen and give the agent no link. Agents can't sign in to the live web UI; live web-UI setting changes (including **Install herdr mods** and `herdr_mods_source`) are the owner's to make. Do UI work on a rig daemon.
- **Never set `crossSessionInbound: refuse` for a managed agent.** Native cross-session messages are refused by the hook (`nativeMessaging` in `register.tsx`), not by that setting: `refuse` turns away everything at the session's messaging socket, including the daemon's own marked deliveries when `socket_delivery` is on. Only the hook can read the mark.
- For a scratch daemon: `PEERLINK_HOME=<scratch dir> PEERLINK_PORT=7998 python3 plugin/daemon/peerlinkd.py serve`.

## `~/.peerlink` (runtime state)

- `daemon.log`: one line per event (spawns, messages, issues). `grep` it by message id (`m123`), spawn id (`s93`), agent id or name.
- `agents.json`, `config.json`, `tasks.json`, `schedules.json`, `spawns.json`, `rules.json`: state files, written atomically through `write_json` (with `.bak` and `.corrupt` copies). Don't hand-edit them while the daemon runs; it will overwrite you.
- `issues.jsonl`: the Feedback queue (`report_issue`). An issue is closed by appending a line with its id and `"status": "done"` plus a note.
- `running.json`: the agents running now and the pending question after a reboot (rewritten when it changes, and hourly).
- `messages.jsonl` (+ `.1` rotation), `terminations.jsonl`, `backups/` (what Install herdr mods replaced).
- Several agents can share one folder: never look an agent up by folder alone.

## herdr

- peerlink must never require herdr. The `hc` launcher is used only when herdr is installed and `use_herdr` is on.
- peerlink no longer generates herdr-app panels: `herdr_mod.py` and the herdr sync went in 0.10.0. The panels live in the herdr-mods repo, and **Install herdr mods** (`install_herdr_mods` in `peerlinkd.py`) copies them from `herdr_mods_source` into `~/.config/herdr-app/mods/`, so an install overwrites any live-patched copy there. herdr-app keeps the agents-list sort in memory, so editing `shared.json` while it runs has no effect. A `turn.step` hook must be an `async function*`.
- Restart an agent in its herdr pane: SIGTERM its `claude` process, then `hc send <terminal> ...` with `HC_TERMINAL_ID` unset.
- The user's other herdr mods live in [herdr-mods](https://github.com/dfunq/herdr-mods), which has its own release flow (see its CLAUDE.md).

## Git

- In a rebase, `git checkout --theirs`/`--ours` takes a whole file and drops the other side's changes. Resolve only inside the conflict hunks (usually the version lines).
