#!/usr/bin/env python3
"""PreToolUse hook: the local-model agent may message only one peer, and only
plain messages (no tasks, no announcements). Exit 2 blocks the call."""
import json, os, sys

allowed = os.environ.get("LOCAL_MODEL_PEER", "")
call = json.load(sys.stdin)
args = call.get("tool_input") or {}
to = args.get("to", "")
kind = args.get("kind", "message")

if not allowed:
    print("peer-guard: LOCAL_MODEL_PEER is not set; no messages allowed", file=sys.stderr)
    sys.exit(2)
if to != allowed:
    print(f"peer-guard: messages go only to '{allowed}' (set to: \"{allowed}\")", file=sys.stderr)
    sys.exit(2)
if kind != "message" or args.get("files") or args.get("options"):
    print("peer-guard: plain messages only (no task, announcement, files or options)", file=sys.stderr)
    sys.exit(2)
sys.exit(0)
