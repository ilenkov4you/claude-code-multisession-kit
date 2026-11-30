#!/bin/bash
# Save a service's API token without the clipboard and without showing it on screen.
#
#   bash scripts/save-token.sh myservice
#
# The script asks for the token in the terminal: paste it (the characters are not shown) and press Enter.
# The token goes to ~/.config/<service>/token, readable only by the owner; Claude reads it with
# T=$(cat ~/.config/<service>/token) and never prints it.
# Why: instructions like "copy the token, then paste a command that uses pbpaste" break in practice -
# copying the command overwrites the token in the clipboard. Typing the token into a hidden prompt avoids
# both the clipboard and the chat.
set -euo pipefail

svc="${1:-}"
if [ -z "$svc" ]; then
  echo "Name the service: bash scripts/save-token.sh myservice" >&2
  exit 1
fi
case "$svc" in
  *[!a-z0-9_-]*) echo "Service name: lowercase latin letters, digits, '-' and '_', for example myservice" >&2; exit 1 ;;
esac

dir="$HOME/.config/$svc"
file="$dir/token"
if [ -f "$file" ]; then
  echo "A $svc token is already saved - the new one will replace it."
fi

printf 'Paste the %s token and press Enter (characters are hidden): ' "$svc"
IFS= read -r -s tok || true
echo
tok="$(printf '%s' "$tok" | tr -d '[:space:]')"
if [ -z "$tok" ]; then
  echo "Empty - nothing saved." >&2
  exit 1
fi

umask 077
mkdir -p "$dir"
chmod 700 "$dir"
printf '%s' "$tok" > "$file"
chmod 600 "$file"
echo "Saved to ~/.config/$svc/token, ${#tok} characters."
