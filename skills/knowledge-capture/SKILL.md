---
name: knowledge-capture
description: Capture high-value knowledge in the owner's kb directory when explicitly requested or during scheduled brain curation. Do not trigger on ordinary conversations.
---

# Knowledge Capture

The user's knowledge base lives at `${BRAIN_DATA_DIR:-~/brain}/kb`. Run this workflow only for an explicit
capture request or a scheduled curation task. A normal project conversation does
not trigger a write. If the user requests a read-only review, do not modify the KB.

## What to capture after the workflow is triggered

Select durable, reusable information from the requested or scheduled scope:

- **解决方案**：解决了某个问题，且方法可复用（排障过程、命令、代码模式、配置技巧）
- **决策**：用户拍板的方案选择、技术选型、取舍理由
- **事实**：关于用户项目、行业、工具的确切信息（架构、端口、依赖、账号约定）
- **偏好**：用户表达的做事/审美/沟通偏好（可提炼为规则）
- **项目进展**：项目关键里程碑、踩过的坑、验收标准
- **引用来源**：用户给过的链接、文档、竞品，值得留存

## 不要归档

- 纯闲聊、一次性寒暄
- 显而易见、无复用价值的对话
- 已经在知识库里且无新增信息的内容（先 grep 查重）
- 敏感信息（密码、API Key、token）——**绝不写入知识库**

## 归档流程

1. **查重**：`grep` 现有 `kb/` 中相关内容，避免重复笔记
2. **分类**：按下列规则选目录，拿不准的放 `_inbox/`
3. **写笔记**：按「笔记格式」新建 markdown 文件
4. **更新索引**：在 `kb/_meta/index.md` 追加一行条目
5. **Keep changes local**: do not commit or push unless the user explicitly requests it. Report the files changed.

## 分类规则

| 目录 | 内容 |
|---|---|
| `kb/tech/` | 技术知识：工具、命令、架构、代码模式、排障 |
| `kb/career/working-rules/` | 经审批的工作规则卡片 |
| `private/personal/` | 个人隐私信息（简历、薪资、个人规划），绝不对外发布 |
| `kb/projects/<project>.md` | 项目专属知识（每个项目一个核心笔记） |
| `kb/life/` | 生活 / 兴趣 / 健康 |
| `kb/_inbox/` | 拿不准分类的，先放这，绝不丢 |

## 笔记格式

文件名：kebab-case、能描述主题（如 `service-retry-pattern.md`）。

```markdown
---
tags: [分类, 关键词, ...]
date: YYYY-MM-DD
source: 对话 / 链接 / 项目
---

# 标题

## TL;DR
一两句结论，先给人看重点

## 详情
主体内容，按需分小节

## 相关
- 关联笔记、链接
```

## Project status sync

During an explicit capture or scheduled curation, update the project's existing
`## Current status` entry in place when evidence changes. Include the current
conclusion, confirmed decisions, open questions, next steps, and dated evidence.
If the note still uses `## 状态`, update that entry rather than adding a second
current summary; a later explicit restructuring can adopt `## Current status`.

Keep historical records under dated headings, and mark replaced conclusions as
historical. Preserve the original `date`; use `updated` for note edits and state
the scope of any status-review date. Reviewing a note or a source report does not
mean the project was retested or accepted. Retain the source links necessary to
check consequential conclusions. When adding index links, resolve paths relative
to `kb/_meta/index.md` and verify that the target exists.

## Source ledger maintenance

For historical or scheduled source curation, retain the original ledger key and
record the actual `resolved_path`, source-version fingerprint and review scope.
Before calling a source missing, check its archived `.jsonl.zst` counterpart and
thread metadata. A moved/compressed file is not a new conversation. Match scans
against both original and resolved paths; do not deduplicate distinct continuation
segments merely because they share a session ID.

`processed` means the recorded version's available business narrative was reviewed
and material claims checked against relevant artifacts, or explicitly classified
as no new knowledge. It does not claim hidden reasoning or every tool-output byte
was reviewed. Keep unread or changing material pending, with a readable checkpoint.
For excluded tools, credentials and private working records, retain `deferred`
with a closed scope disposition, `actionable: false` and `needs_user_input: false`
when no information is needed; report these separately from actionable backlog.
Revisit closed entries only if their source version, scope or governing policy changes.
Check the latest ledger before writing and merge per source so concurrent scheduled
work is preserved. Backlog reviews use `lastBacklogReview`; they do not replace the
scheduled `lastRun` or establish a global success watermark.

## Inbox cleanup

During scheduled curation or an explicit inbox-cleanup request:
按分类规则归位 → 更新 `index.md` → 删除 inbox 中的原文件（避免积压）。

## 原则

- **Scoped**: capture only within the explicit request or scheduled curation period.
- **Local first**: keep new knowledge in the working tree until the user explicitly requests a commit or push.
- **克制**：只存有复用价值的内容，宁少勿滥
- **就地取材**：用你自己已有的 read/write/grep/glob 能力，不依赖任何服务
- **索引始终新鲜**：归档后立刻更新 `_meta/index.md`，方便检索
