#!/usr/bin/env bash
# Idempotent installer for the second-brain public engine + personal data directory.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENGINE_DIR="${BRAIN_ENGINE_DIR:-$SCRIPT_DIR}"
BRAIN_ENV_DIR="$HOME/.config/brain"
BRAIN_ENV_FILE="$BRAIN_ENV_DIR/env"

if [ -f "$BRAIN_ENV_FILE" ]; then
  # shellcheck disable=SC1090
  . "$BRAIN_ENV_FILE" || true
fi

SKILLS_ONLY=0
ARG_DATA_DIR=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --skills-only)
      SKILLS_ONLY=1
      shift
      ;;
    --data-dir)
      if [ "$#" -lt 2 ]; then
        echo "Missing path for --data-dir" >&2
        exit 2
      fi
      ARG_DATA_DIR="$2"
      shift 2
      ;;
    -h|--help)
      echo "Usage: $0 [--data-dir <path>] [--skills-only]"
      exit 0
      ;;
    *)
      echo "Usage: $0 [--data-dir <path>] [--skills-only]" >&2
      exit 2
      ;;
  esac
done

DATA_DIR="${ARG_DATA_DIR:-${BRAIN_DATA_DIR:-$HOME/brain}}"
DATA_DIR="${DATA_DIR/#\~/$HOME}"
mkdir -p "$DATA_DIR"
DATA_DIR="$(cd "$DATA_DIR" && pwd)"

echo "==> engine: $ENGINE_DIR"
echo "==> data:   $DATA_DIR"

mkdir -p "$BRAIN_ENV_DIR"
cat > "$BRAIN_ENV_FILE" <<EOF
# Managed by second-brain install.sh
BRAIN_ENGINE_DIR="$ENGINE_DIR"
BRAIN_DATA_DIR="$DATA_DIR"
EOF
chmod 600 "$BRAIN_ENV_FILE"

if [ "$SKILLS_ONLY" = "0" ]; then
  mkdir -p "$DATA_DIR"/private/{about-me,profile,personal,evals}
  mkdir -p "$DATA_DIR"/kb/{_inbox,_meta,tech/knowledge-cards,career/working-rules,projects,life}
  mkdir -p "$DATA_DIR"/skills "$DATA_DIR"/deliverables "$DATA_DIR"/logs

  if [ ! -f "$DATA_DIR/.gitignore" ] && [ -f "$ENGINE_DIR/templates/data.gitignore" ]; then
    cp "$ENGINE_DIR/templates/data.gitignore" "$DATA_DIR/.gitignore"
    echo "    initialized .gitignore"
  fi
  if [ ! -f "$DATA_DIR/kb/_meta/index.md" ] && [ -f "$ENGINE_DIR/templates/kb/_meta/index.md" ]; then
    cp "$ENGINE_DIR/templates/kb/_meta/index.md" "$DATA_DIR/kb/_meta/index.md"
    echo "    initialized kb/_meta/index.md"
  fi
  if [ ! -f "$DATA_DIR/brain.config.json" ] && [ -f "$ENGINE_DIR/templates/brain.config.example.json" ]; then
    cp "$ENGINE_DIR/templates/brain.config.example.json" "$DATA_DIR/brain.config.json"
    echo "    initialized brain.config.json"
  fi
  if [ ! -f "$DATA_DIR/private/about-me/SKILL.md" ] && [ -f "$ENGINE_DIR/templates/private/about-me/SKILL.md" ]; then
    cp "$ENGINE_DIR/templates/private/about-me/SKILL.md" "$DATA_DIR/private/about-me/SKILL.md"
    echo "    initialized private/about-me/SKILL.md (template)"
  fi
  for gk in private/personal/.gitkeep private/profile/.gitkeep; do
    if [ ! -f "$DATA_DIR/$gk" ] && [ -f "$ENGINE_DIR/templates/$gk" ]; then
      cp "$ENGINE_DIR/templates/$gk" "$DATA_DIR/$gk"
    fi
  done

  if [ ! -d "$DATA_DIR/.git" ]; then
    git -C "$DATA_DIR" init -q
    echo "==> initialized git in $DATA_DIR"
  fi
  if [ -f "$DATA_DIR/.gitmodules" ]; then
    echo "==> initializing data repository submodules"
    git -C "$DATA_DIR" submodule update --init --recursive
  fi
fi

BRAIN_SKILL_MODE="${BRAIN_SKILL_MODE:-core}"
BRAIN_EXTRA_SKILLS="${BRAIN_EXTRA_SKILLS:-}"
if [ -f "$DATA_DIR/brain.config.json" ] && command -v python3 >/dev/null 2>&1; then
  _config_extra_links="$(python3 - "$DATA_DIR/brain.config.json" <<'PY' 2>/dev/null || true
import json
import sys

try:
    with open(sys.argv[1], encoding="utf-8") as fh:
        data = json.load(fh)
    links = data.get("skills", {}).get("extra_links", [])
    if isinstance(links, list):
        print(" ".join(str(x).strip() for x in links if isinstance(x, str) and x.strip()))
except Exception:
    pass
PY
)"
  if [ -n "$_config_extra_links" ]; then
    BRAIN_EXTRA_SKILLS="${BRAIN_EXTRA_SKILLS:+$BRAIN_EXTRA_SKILLS }$_config_extra_links"
  fi
fi
if [ "$BRAIN_SKILL_MODE" != "core" ] && [ "$BRAIN_SKILL_MODE" != "all" ]; then
  echo "Invalid BRAIN_SKILL_MODE: $BRAIN_SKILL_MODE (expected core or all)" >&2
  exit 2
fi

should_link_skill() {
  if [ "$BRAIN_SKILL_MODE" = "all" ]; then
    return 0
  fi
  case "$1" in
    kb-recall|about-me|brain-curator) return 0 ;;
  esac
  case " ${BRAIN_EXTRA_SKILLS//,/ } " in
    *" $1 "*) return 0 ;;
    *) return 1 ;;
  esac
}

link_one_skill() {
  local skill_src="$1" dest="$2"
  local name target
  name="$(basename "$skill_src")"
  should_link_skill "$name" || return 0
  target="$dest/$name"
  if [ -L "$target" ]; then
    if [ "$(readlink "$target")" = "$skill_src" ]; then
      return 0
    fi
    case "$(readlink "$target")" in
      "$ENGINE_DIR"/skills/*|"$DATA_DIR"/skills/*|"$DATA_DIR"/private/*)
        ln -sfn "$skill_src" "$target"
        echo "    relinked $name -> $target ($skill_src)"
        return 0
        ;;
      *)
        echo "    ! $target links elsewhere, skip" >&2
        return 0
        ;;
    esac
  elif [ -e "$target" ]; then
    echo "    ! $target exists, skip (remove it to link)" >&2
    return 0
  fi
  ln -s "$skill_src" "$target"
  echo "    linked $name -> $target"
}

link_skills() {
  local dest="$1"
  mkdir -p "$dest"
  local target
  for target in "$dest"/*; do
    [ -L "$target" ] || continue
    case "$(readlink "$target")" in
      "$ENGINE_DIR"/skills/*|"$DATA_DIR"/skills/*|"$DATA_DIR"/private/*)
        if ! should_link_skill "$(basename "$target")"; then
          rm -f "$target"
          echo "    unlinked $(basename "$target") from $dest"
        fi
        ;;
    esac
  done

  # Personal private/about-me takes highest precedence, followed by DATA_DIR/skills/*.
  if [ -f "$DATA_DIR/private/about-me/SKILL.md" ]; then
    link_one_skill "$DATA_DIR/private/about-me" "$dest"
  fi
  for skill in "$DATA_DIR"/skills/*/; do
    [ -d "$skill" ] || continue
    [ -f "$skill/SKILL.md" ] || continue
    local sname
    sname="$(basename "$skill")"
    if [ "$sname" = "about-me" ] && [ -f "$DATA_DIR/private/about-me/SKILL.md" ]; then
      continue
    fi
    link_one_skill "${skill%/}" "$dest"
  done
  if [ -d "$DATA_DIR/skills/pm-skills" ]; then
    for skill in "$DATA_DIR"/skills/pm-skills/pm-*/skills/*/; do
      [ -f "$skill/SKILL.md" ] || continue
      link_one_skill "${skill%/}" "$dest"
    done
  fi

  for skill in "$ENGINE_DIR"/skills/*/; do
    [ -d "$skill" ] || continue
    local name
    name="$(basename "$skill")"
    if [ -f "$DATA_DIR/private/$name/SKILL.md" ] || [ -f "$DATA_DIR/skills/$name/SKILL.md" ]; then
      continue
    fi
    link_one_skill "${skill%/}" "$dest"
  done
}

install_codex_rule_routing() (
  local agents_file="$1/AGENTS.md"
  local marker="<!-- brain-working-rule-routing -->"
  if [ -f "$agents_file" ] && grep -Fqx "$marker" "$agents_file"; then
    return 0
  fi
  umask 077
  {
    if [ -s "$agents_file" ]; then
      printf '\n\n'
    fi
    cat <<'ROUTE'
<!-- brain-working-rule-routing -->
## Personal working rules

Before planning or acting on the owner's own work in an approved scenario listed in the `kb-recall` skill, use its Automatic working-rule lookup. Do this even when the request does not mention memory. Use only matching active rules and respect the current request and project instructions. Skip generic questions and edits outside approved scenarios.
<!-- /brain-working-rule-routing -->
ROUTE
  } >> "$agents_file"
)

echo "==> linking skills to AI tools"
case "$(uname -s)" in
  Darwin|Linux)
    codex_config_dir="${CODEX_HOME:-$HOME/.codex}"
    link_skills "$codex_config_dir/skills" || true
    install_codex_rule_routing "$codex_config_dir"
    link_skills "$HOME/.claude/skills" || true
    link_skills "$HOME/.dsh/skills" || true
    if [ -d "$HOME/.gemini/config" ]; then
      link_skills "$HOME/.gemini/config/skills" || true
    fi
    ;;
  *) echo "    (non-macOS/Linux: link skills/* manually to your AI client skill directory)" ;;
esac

if [ "$SKILLS_ONLY" = "1" ]; then
  echo "==> skill links updated. Start a new AI chat to load the new catalog."
  exit 0
fi

ENV_DIR="$HOME/.config/jev"
ENV_FILE="$ENV_DIR/env"
mkdir -p "$ENV_DIR"
if [ ! -f "$ENV_FILE" ]; then
  cat > "$ENV_FILE" <<'ENVEOF'
# Jev (TypeSafe AI) credentials — keep outside all git repositories
JEVC_API_KEY=
JEVC_BASE_URL=https://api.typesafe.ai/v1
JEVC_LLM_PRICE=2.5
ENVEOF
  chmod 600 "$ENV_FILE"
  echo "==> created $ENV_FILE"
else
  chmod 600 "$ENV_FILE"
  echo "==> $ENV_FILE exists, kept"
fi

if grep -q '^JEVC_API_KEY=..*' "$ENV_FILE" 2>/dev/null; then
  echo "==> Jev configured: kb-recall will use Jev screening"
elif [ ! -t 0 ]; then
  echo "==> Jev not configured: kb-recall falls back to local retrieval"
  echo "    To configure later: bash \"$ENGINE_DIR/tools/set_jev_key.sh\""
else
  printf "==> Enable Jev (TypeSafe) relevance screening? [y/N] "
  read -r _brain_jev || _brain_jev=""
  echo "    Configure API key via: bash \"$ENGINE_DIR/tools/set_jev_key.sh\""
  case "$_brain_jev" in
    [Yy]*) echo "    Run the command above to store your key securely in $ENV_FILE." ;;
    *)     echo "    Skipped Jev; pure local retrieval remains active." ;;
  esac
fi

ZSHENV="$HOME/.zshenv"
MARK="# brain: load agent credentials"
if ! grep -qF "$MARK" "$ZSHENV" 2>/dev/null; then
  {
    echo ""
    echo "$MARK"
    echo "[ -f \"$BRAIN_ENV_FILE\" ] && set -a && . \"$BRAIN_ENV_FILE\" && set +a"
    echo "[ -f \"$ENV_FILE\" ] && set -a && . \"$ENV_FILE\" && set +a"
  } >> "$ZSHENV"
  echo "==> added environment loader to $ZSHENV"
fi

PREFIX="${BRAIN_LAUNCHD_PREFIX:-com.local.second-brain}"
if [ "$(uname -s)" = "Darwin" ]; then
  PLIST2="$HOME/Library/LaunchAgents/${PREFIX}-daily.plist"
  mkdir -p "$HOME/Library/LaunchAgents" "$DATA_DIR/logs"
  cat > "$PLIST2" <<EOF2
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>${PREFIX}-daily</string>
    <key>ProgramArguments</key>
    <array>
        <string>/bin/bash</string>
        <string>$ENGINE_DIR/tools/digest.sh</string>
    </array>
    <key>StartCalendarInterval</key>
    <dict>
        <key>Hour</key><integer>9</integer>
        <key>Minute</key><integer>0</integer>
    </dict>
    <key>EnvironmentVariables</key>
    <dict>
        <key>BRAIN_ENGINE_DIR</key><string>$ENGINE_DIR</string>
        <key>BRAIN_DATA_DIR</key><string>$DATA_DIR</string>
        <key>PATH</key><string>/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
    </dict>
    <key>StandardOutPath</key><string>$DATA_DIR/logs/digest.log</string>
    <key>StandardErrorPath</key><string>$DATA_DIR/logs/digest.err.log</string>
</dict>
</plist>
EOF2
  launchctl bootout "gui/$(id -u)" "$PLIST2" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$PLIST2" 2>/dev/null || launchctl load -w "$PLIST2" 2>/dev/null || true
  echo "    launchd loaded: ${PREFIX}-daily"
fi

if [ "${SKIP_IMPORT:-0}" != "1" ]; then
  echo "==> running local corpus distiller / optional importer"
  BRAIN_ENGINE_DIR="$ENGINE_DIR" BRAIN_DATA_DIR="$DATA_DIR" bash "$ENGINE_DIR/tools/import.sh" || echo "    (import skipped)"
fi

if [ "$(uname -s)" = "Darwin" ] && [ -f "$ENGINE_DIR/tools/install_periodic_schedule.py" ]; then
  BRAIN_ENGINE_DIR="$ENGINE_DIR" BRAIN_DATA_DIR="$DATA_DIR" python3 "$ENGINE_DIR/tools/install_periodic_schedule.py" || echo "    (periodic schedule needs Codex CLI setup)"
fi

echo "==> done. Restart your AI session to load the updated skills."
