#!/usr/bin/env bash
# Opt-in Git sync for the personal data repository. Disabled by default.
set -uo pipefail
[ -f "$HOME/.config/brain/env" ] && . "$HOME/.config/brain/env"

DATA_DIR="${BRAIN_DATA_DIR:-${BRAIN:-$HOME/brain}}"
LOG="$DATA_DIR/logs/sync.log"
ERR="$DATA_DIR/logs/sync.err.log"
SSHCMD="ssh -o BatchMode=yes -o ConnectTimeout=8 -o StrictHostKeyChecking=accept-new"
mkdir -p "$DATA_DIR/logs"
cd "$DATA_DIR"

if [ "${BRAIN_AUTO_SYNC_PUSH:-0}" != "1" ]; then
  exit 0
fi

if [ -f "$DATA_DIR/.gitmodules" ]; then
  if ! GIT_SSH_COMMAND="$SSHCMD" git submodule update --init --remote --merge --recursive >>"$LOG" 2>>"$ERR"; then
    echo "[$(date '+%F %T')] submodule update skipped; local changes, conflict, or offline" >> "$LOG"
  fi
fi

BRANCH="${BRAIN_GIT_BRANCH:-$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo main)}"
git add -A
staged=0
git diff --cached --quiet || staged=1
ahead=$(git rev-list --count "origin/$BRANCH..HEAD" 2>/dev/null || echo 0)
if [ "$staged" -eq 0 ] && [ "${ahead:-0}" -eq 0 ]; then
  exit 0
fi
if ! GIT_SSH_COMMAND="$SSHCMD" git ls-remote origin HEAD >/dev/null 2>>"$ERR"; then
  echo "[$(date '+%F %T')] offline, retry next cycle" >> "$LOG"
  exit 0
fi
if [ "$staged" -eq 1 ]; then
  git -c user.name="second-brain" -c user.email="second-brain@local" commit -qm "sync: $(date '+%F %T')"
fi
if GIT_SSH_COMMAND="$SSHCMD" git push -q origin "$BRANCH" 2>>"$ERR"; then
  echo "[$(date '+%F %T')] pushed $BRANCH ($(git rev-parse --short HEAD))" >> "$LOG"
else
  echo "[$(date '+%F %T')] push failed, retry next cycle" >> "$LOG"
fi
