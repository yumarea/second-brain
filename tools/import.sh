#!/usr/bin/env bash
# Optional local session corpus distiller and raw-note importer into DATA_DIR.
set -uo pipefail
[ -f "$HOME/.config/brain/env" ] && . "$HOME/.config/brain/env"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENGINE_DIR="${BRAIN_ENGINE_DIR:-$(cd "$SCRIPT_DIR/.." && pwd)}"
DATA_DIR="${BRAIN_DATA_DIR:-${BRAIN:-$HOME/brain}}"
LOG="$DATA_DIR/logs/import.log"
mkdir -p "$DATA_DIR/logs" "$DATA_DIR/kb/_inbox" "$DATA_DIR/kb/_meta" "$DATA_DIR/private/profile"
log() { echo "[$(date '+%F %T')] $*" >> "$LOG"; }

file_hash() {
  local f="$1"
  md5 -q "$f" 2>/dev/null || md5sum "$f" 2>/dev/null | cut -d' ' -f1
}

if [ "${IMPORT_RAW:-0}" = "1" ]; then
  MANIFEST="$DATA_DIR/kb/_meta/import-manifest.md"
  touch "$MANIFEST"
  need_import() { grep -qF "$(file_hash "$1")" "$MANIFEST" 2>/dev/null && return 1 || return 0; }
  mark_imported() { echo "$(date '+%F %T') | $(file_hash "$1") | $1" >> "$MANIFEST"; }
  collect_md() {
    local src_root="$1" tag="$2"
    [ -d "$src_root" ] || return 0
    find "$src_root" -name "*.md" -not -path "*/.git/*" -not -path "$DATA_DIR/*" 2>/dev/null | while read -r f; do
      [ -f "$f" ] || continue
      if need_import "$f"; then
        local base; base="$(basename "$f")"
        cp "$f" "$DATA_DIR/kb/_inbox/${tag}-${base}"
        mark_imported "$f"
        log "imported $f -> kb/_inbox/${tag}-${base}"
        echo "    · $f -> _inbox/${tag}-${base}"
      fi
    done
  }
  echo "==> (IMPORT_RAW=1) scanning existing AI tool content"
  collect_md "$HOME/.codex/memories" "codex"
  collect_md "$HOME/.claude/plugins" "claude"
  collect_md "$HOME/.dsh/storages" "dsh"
else
  echo "    (skipping raw dump import; pass IMPORT_RAW=1 to import tool memories)"
fi

if command -v python3 >/dev/null 2>&1 && [ -f "$ENGINE_DIR/tools/distill.py" ]; then
  BRAIN_DATA_DIR="$DATA_DIR" python3 "$ENGINE_DIR/tools/distill.py" --out "$DATA_DIR/private/profile/corpus.txt" 2>/dev/null \
    && echo "    · updated local corpus -> $DATA_DIR/private/profile/corpus.txt"
fi
