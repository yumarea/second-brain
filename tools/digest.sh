#!/usr/bin/env bash
# Daily mechanical summary of committed KB changes and inbox backlog -> kb/_meta/digest.md
set -uo pipefail
[ -f "$HOME/.config/brain/env" ] && . "$HOME/.config/brain/env"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_DIR="${BRAIN_DATA_DIR:-${BRAIN:-$HOME/brain}}"
mkdir -p "$DATA_DIR/kb/_meta" "$DATA_DIR/logs"
cd "$DATA_DIR"

TODAY="$(date +%F)"
YESTERDAY="$(date -v-1d +%F 2>/dev/null || date -d yesterday +%F 2>/dev/null || echo "$TODAY")"
WEEKDAY="$(date +%u)"

CHANGES="$(git log --since="$YESTERDAY 00:00" --until="$TODAY 00:00" --pretty=format:"%h %s" -- kb/ 2>/dev/null | head -20)"
INBOX_N="$(ls kb/_inbox/*.md 2>/dev/null | wc -l | tr -d ' ')"
INBOX_LIST="$(ls kb/_inbox/*.md 2>/dev/null | xargs -n1 basename 2>/dev/null | head -15)"

cat > kb/_meta/digest.md <<EOF
---
tags: [digest, auto]
date: $TODAY
---

# 📋 每日回顾 $TODAY

## 昨日知识变更
$(if [ -n "$CHANGES" ]; then echo "$CHANGES"; else echo "（无）"; fi)

## Inbox 待分类（$INBOX_N 条）
$(if [ "$INBOX_N" -gt 0 ]; then echo "$INBOX_LIST"; echo ""
echo "→ 下次会话请 AI 按 knowledge-capture 规则把 inbox 内容分类归位"; else echo "（无积压）"; fi)

## 项目状态
（kb/projects/ 下的状态由 AI 在对话后更新；此处由 AI 补充要点）
EOF

echo "[$(date '+%F %T')] digest written ($INBOX_N inbox items)" >> logs/digest.log

if [ "${WEEKDAY:-0}" = "1" ] && [ -f "$SCRIPT_DIR/weekly.sh" ]; then
  bash "$SCRIPT_DIR/weekly.sh"
fi
