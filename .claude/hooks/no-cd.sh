#!/bin/bash
# PreToolUse hook for Bash: stops a command that runs cd. In the main session cd moves the session's
# working directory for the following commands, so relative paths and file links in chat start pointing
# to the wrong place. Requires jq.
cmd=$(jq -r '.tool_input.command // empty')
if printf '%s\n' "$cmd" | grep -Eq '(^|[;&|(])[[:space:]]*cd([[:space:]]|$)'; then
  echo 'The no-cd hook blocked this command: cd moves the session working directory and breaks file links. Use absolute paths, and git -C <folder> for git.' >&2
  exit 2
fi
exit 0
