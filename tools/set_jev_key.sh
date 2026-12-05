#!/usr/bin/env bash
# set_jev_key.sh — Configure Jev (TypeSafe) API Key outside the repository and run probe.
set -euo pipefail

ENV_DIR="${HOME}/.config/jev"
ENV_FILE="${ENV_DIR}/env"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENGINE_DIR="${BRAIN_ENGINE_DIR:-$(cd "$SCRIPT_DIR/.." && pwd)}"
KEY="${1:-}"

if [ -z "$KEY" ]; then
  printf 'JEVC_API_KEY (from https://console.typesafe.ai/keys, hidden input): '
  read -rs KEY || true
  echo
fi
if [ -z "$KEY" ]; then
  echo "No key entered, cancelled." >&2
  exit 1
fi

mkdir -p "$ENV_DIR"
touch "$ENV_FILE"
chmod 600 "$ENV_FILE"

tmp="$(mktemp)"
grep -v '^JEVC_API_KEY=' "$ENV_FILE" > "$tmp" || true
printf 'JEVC_API_KEY=%s\n' "$KEY" >> "$tmp"
grep -q '^JEVC_BASE_URL=' "$tmp" || printf 'JEVC_BASE_URL=https://api.typesafe.ai/v1\n' >> "$tmp"
grep -q '^JEVC_LLM_PRICE=' "$tmp" || printf 'JEVC_LLM_PRICE=2.5\n' >> "$tmp"
mv "$tmp" "$ENV_FILE"
chmod 600 "$ENV_FILE"

echo "==> wrote $ENV_FILE (chmod 600)"
if [ -n "${1:-}" ]; then
  echo "    note: key passed on CLI may remain in shell history"
fi

if [ -f "$ENGINE_DIR/tools/jev_recall.py" ]; then
  echo "==> probing Jev (python3 $ENGINE_DIR/tools/jev_recall.py probe)"
  python3 "$ENGINE_DIR/tools/jev_recall.py" probe || true
fi
