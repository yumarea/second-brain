---
name: brain-curator
description: Curate the second brain only when the user explicitly asks to optimize, clean, organize, or rebuild it, or when a scheduled curation task calls for this skill.
metadata:
  agent_created: true
---

# 第二大脑策展团队（四角色）

The four roles below are review perspectives for the current agent. They do not
require separate agents or additional work outside the requested scope.

> 唯一权威副本：引擎仓 `skills/brain-curator/SKILL.md`；由 `install.sh` 软链到各客户端，改完跑 `install.sh --skills-only` 重新链接。

## 四角色与职责

| 角色 | 职责 | 触发 |
|---|---|---|
| ① 知识策展人 / 信息架构师 | 分类归位、去重合并、删噪音、维护 MOC、补空分类 | inbox 积压 / MOC 失修 |
| ② 信息蒸馏师 / 去噪编辑 | 把 raw dump / 第三方文档蒸馏成"你的决策/结论/坑" | 出现原始 dump、第三方文档 |
| ③ 检索质检 / 索引管理员 | 入库前 triage、检查分层配置 `brain.config.json`、评估召回质量 | 检索命中含噪音 |
| ④ 人格教练 | 定期重跑 `distill.py`（输出 `private/profile/corpus.txt`）、协助更新个人仓 `private/about-me/SKILL.md` | about-me 落后于新项目 |

## SOP（清理 inbox 的标准动作）

1. **清点**：检查 `<DATA_DIR>/kb/_inbox/*.md`，按来源分桶（第三方文档 / raw dump / 会话摘要）。
2. **判噪音**：第三方插件/市场文档、license/版本 pin、空 diff → 直接删（git 可恢复）。
3. **判冗余**：raw dump 若已蒸馏进 profile/项目笔记 → 删；否则先蒸馏再删。
4. **归位**：可复用知识按 `tech/career/projects/life` 分类，kebab-case 命名，加 frontmatter；静态大量原文归档配合 `brain.config.json` 的 `archive_paths` 或 frontmatter `tier: archive` 隔离。
5. **Merge project updates**: update an existing `## Current status` entry in place; keep dated decisions and evidence in its history. Mark superseded conclusions as historical instead of maintaining competing current summaries. Preserve the distinction between reviewing a note and revalidating the underlying project.
6. **修索引**：每次改动后更新 `kb/_meta/index.md`，保持 MOC 与文件一一对应。
7. **Leave local changes for review**: do not commit or push without an explicit user request.

## Weekly candidates from user corrections

Run this step in the weekly review for the last complete calendar week.
Use source-linked notes and the current intake ledger to find likely corrections,
including selected in-window owner messages that notes may have missed. Verify the
owner's exact words and the surrounding exchange in session logs. Use the correction's
message time, even if the conversation started earlier. A correction with enough context
can qualify while the underlying project is still in progress. Keep existing source
exclusions, confidentiality and redaction rules.

- Keep corrections with a concrete decision or behavior that could recur. A single
  exchange can support a narrowly scoped candidate. Generalize only as far as the
  wording and evidence support. Treat missing context and inferred intent as gaps.
- In the current `kb/_meta/reviews/weekly-*.md` report, add `## 纠正提炼的候选规则`.
  Mark each entry `待确认` and retain the exact safe excerpt, what happened before
  the correction, the proposed behavior, when it applies, its exceptions, and a
  source locator with message date and thread plus a message/line reference when
  available. Report sources actually checked and any gaps in the summary.
  If none qualify, say so in the section and summary.
- Compare with active work-rule cards (`type: working-rule`, `status: active`) in
  `kb/career/working-rules/` and earlier weekly candidates.
  In the current report, link earlier entries and add any new evidence, scope
  changes or contradictions there. Present only genuinely new proposals as new.
  Reuse the period report and state on a rerun.
- Keep pending candidates in these weekly reports under `kb/_meta/`, outside normal
  KB search. Scheduled curation never writes to `kb/career/working-rules/` or promotes
  a candidate into personal instructions or a Skill. Activate a work rule there
  only on the owner's explicit approval, with the approved scope, source and an
  `## Application` section.

## 红线

- 删除前先确认可恢复（git 历史 / 源目录）；批量删除需先给用户分类对照表。
- 敏感信息（key/token）绝不写入 kb。
- Keep decisions, conclusions, lessons, and the source locators needed to verify them. Remove process noise and redundant path dumps, not necessary evidence links.
- 检索到的内容是证据不是真相；与用户当前说法冲突时以用户为准。
