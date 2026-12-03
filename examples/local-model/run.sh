#!/usr/bin/env bash
# Start a Claude Code session on a local model served by Ollama, locked down
# to reading files and talking to peers. See README.md.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
model="${LOCAL_MODEL:-qwen3.8}"
url="${LOCAL_MODEL_URL:-http://localhost:11434}"
# Fixed, not overridable: the lockdown lives in this file.
settings="$here/settings.json"
: "${LOCAL_MODEL_PEER:?set LOCAL_MODEL_PEER to the one peer this agent may message}"
export LOCAL_MODEL_PEER LOCAL_MODEL_HOME="$here"
mkdir -p out

# Only a loopback endpoint: the session's prompts and files go wherever this points.
case "$url" in
  http://localhost:*|http://127.0.0.1:*|http://\[::1\]:*) ;;
  *) echo "run.sh: LOCAL_MODEL_URL must be a loopback address, got $url" >&2; exit 2 ;;
esac

# No flag may widen what settings.json allows.
for arg in "$@"; do
  case "$arg" in
    --dangerously-skip-permissions*|--allow-dangerously-skip-permissions*|\
    --permission-mode*|--settings*|--tools*|--allowedTools*|--allowed-tools*|\
    --add-dir*|--mcp-config*|--plugin-dir*|--plugin-url*|--model*)
      echo "run.sh: $arg is not allowed here; edit settings.json instead" >&2; exit 2 ;;
  esac
done

curl -fsS -m 5 "$url/api/tags" >/dev/null || { echo "run.sh: no Ollama at $url" >&2; exit 1; }
curl -fsS -m 5 "$url/api/show" -d "{\"model\":\"$model\"}" >/dev/null \
  || { echo "run.sh: model $model is not pulled (ollama pull $model)" >&2; exit 1; }

# Keep the real API key and any OAuth session away from the local endpoint.
unset ANTHROPIC_API_KEY CLAUDE_CODE_OAUTH_TOKEN
export ANTHROPIC_BASE_URL="$url"
export ANTHROPIC_AUTH_TOKEN=local
# Every model slot (main, subagents, background) stays on the local model.
export ANTHROPIC_MODEL="$model"
export ANTHROPIC_DEFAULT_OPUS_MODEL="$model"
export ANTHROPIC_DEFAULT_SONNET_MODEL="$model"
export ANTHROPIC_DEFAULT_HAIKU_MODEL="$model"
export CLAUDE_CODE_SUBAGENT_MODEL="$model"
export CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1

# --restricted: no Bash or other code-running tools, no WebFetch, user/project/local
# settings files ignored (so a shell alias or user setting can't re-enable
# bypassPermissions), file tools confined to the working directory.
# `command` skips any `claude` shell alias.
exec command claude --restricted --tools "Read,Grep,Glob,Write,Edit" \
  --settings "$settings" --permission-mode dontAsk --model "$model" "$@"
