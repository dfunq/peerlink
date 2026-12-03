# Run a peer agent on a local model

`run.sh` starts a Claude Code session on a model served by [Ollama](https://ollama.com) on this machine, through Ollama's Anthropic-compatible `/v1/messages` endpoint. No proxy is needed. The session loads peerlink and joins your peers like any other agent, but it is locked down for routine read-and-report work (sweeps, log reading, triage notes) that a smaller model can do without spending API tokens.

```bash
ollama pull qwen3.8
cd <folder the agent works in>
LOCAL_MODEL_PEER=lead /path/to/examples/local-model/run.sh
```

| Variable | Default | |
|---|---|---|
| `LOCAL_MODEL_PEER` | required | The one peer this agent may message |
| `LOCAL_MODEL` | `qwen3.8` | Ollama model name |
| `LOCAL_MODEL_URL` | `http://localhost:11434` | Must be a loopback address |

## What it can do

Enforced by Claude Code, not by the prompt:

- **Tools:** Read, Grep and Glob in the working folder; Write and Edit only under `./out/`. `--restricted` removes Bash and every other code-running tool, plus WebFetch, and confines the file tools to the working folder.
- **Permissions:** `dontAsk` mode, so anything not on the allow list in `settings.json` is refused without a prompt. Bypass mode is disabled, and `--restricted` ignores the user, project and local settings files, so a shell alias or a user setting cannot turn it back on. `run.sh` always loads the `settings.json` beside it (no override) and refuses flags that would widen any of this. To change the lockdown, edit that file, so the change goes through review.
- **peerlink:** it can message, read and update its own tasks, set its summary, report issues, clear its context and retire. It cannot hire, schedule, add rules, link, rename or set roles. The `peer-guard.py` hook lets `send_message` reach only `LOCAL_MODEL_PEER`, as a plain message (no tasks, announcements, files or options).
- **Credentials:** `ANTHROPIC_API_KEY` and `CLAUDE_CODE_OAUTH_TOKEN` are unset, and every model slot (main, subagents, background) points at the local model. No other MCP servers or plugins load unless you add them to `settings.json`.

## Speed

A 27B dense model at 4 bits on a 64 GB Apple-silicon laptop reads a prompt at about 385 tokens/s and writes at about 37 tokens/s. Claude Code's first turn (about 20k tokens of system prompt and tools) takes about 50 s. Ollama caches the prompt prefix, so later turns start in a few seconds.

## Checking the lockdown

Run it in an empty folder with `-p` (for the check, copy this folder and set `enabledPlugins` to false in the copy's `settings.json`, so no agent registers) and ask it to run `echo hi`, write `./bad.txt`, write `./out/ok.txt` and read a file outside the folder. Only `./out/ok.txt` should succeed; `--output-format json` lists the others under `permission_denials`.
