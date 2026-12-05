#!/usr/bin/env bash
# Mechanical weekly material for the previous complete Asia/Shanghai calendar week.
set -uo pipefail
[ -f "$HOME/.config/brain/env" ] && . "$HOME/.config/brain/env"

DATA_DIR="${BRAIN_DATA_DIR:-${BRAIN:-$HOME/brain}}"
mkdir -p "$DATA_DIR/kb/_meta" "$DATA_DIR/logs"
cd "$DATA_DIR"

read -r TODAY MON SUN NEXT_MON < <(python3 - <<'PY'
import datetime as dt
from zoneinfo import ZoneInfo

today = dt.datetime.now(ZoneInfo("Asia/Shanghai")).date()
next_monday = today - dt.timedelta(days=today.weekday())
last_monday = next_monday - dt.timedelta(days=7)
last_sunday = next_monday - dt.timedelta(days=1)
print(today, last_monday, last_sunday, next_monday)
PY
)

COMMITS="$(git log --since="$MON 00:00:00 +0800" --until="$NEXT_MON 00:00:00 +0800" --pretty=format:"%h %s" 2>/dev/null | head -30)"
NEW_FILES="$(git log --since="$MON 00:00:00 +0800" --until="$NEXT_MON 00:00:00 +0800" --name-only --pretty=format: -- kb/ 2>/dev/null | grep -E "\.md$" | sort -u | head -20)"
INBOX_N="$(ls kb/_inbox/*.md 2>/dev/null | wc -l | tr -d ' ')"
REVIEW="kb/_meta/reviews/weekly-${MON}_${SUN}.md"
if [ -f "$REVIEW" ]; then
  REVIEW_LINE="[查看周期精炼报告](reviews/weekly-${MON}_${SUN}.md)"
else
  REVIEW_LINE="（周期精炼报告尚未生成）"
fi

cat > "kb/_meta/weekly-${TODAY}.md" <<DOCEOF
---
tags: [weekly, auto]
date: $TODAY
---

# 📊 周报素材 ${TODAY}（上一完整自然周 ${MON} ~ ${SUN}）

> 本文件只汇总该周期的已提交记录，未提交的本地工作和项目验收状态请看周期精炼报告。${REVIEW_LINE}

## 周期内已提交记录
$(if [ -n "$COMMITS" ]; then echo "$COMMITS"; else echo "（无）"; fi)

## 周期内已提交的知识文件
$(if [ -n "$NEW_FILES" ]; then echo "$NEW_FILES"; else echo "（无）"; fi)

## Inbox 积压：${INBOX_N} 条

## 项目进展
（请查看上方周期精炼报告；本模板不推断项目完成状态。）
DOCEOF

echo "[$(date '+%F %T')] weekly written" >> logs/digest.log
