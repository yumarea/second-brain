---
name: kb-recall
description: Search the owner's second brain. Automatically look up approved working rules when matching active rule scenarios exist in the knowledge base. Use project-history search only for named projects or explicit references to past work. Skip generic questions and incidental edits.
agent_created: true
---

# 第二大脑检索

## 触发纪律（最高优先级，先读这里）

**工作规则和项目历史使用不同入口。** 当任务命中用户已批准的工作规则场景时，执行下方的自动规则检索；项目历史仅在满足以下条件之一时才调用 `query`：

1. 用户点名了某个具体的项目 / 仓库 / 技能名
2. 用户说「根据我以前 / 我的记忆 / 我记得 / 我做过 / 上次怎么处理 / 我的偏好 / 我的约定」
3. 用户问「我有哪些项目 / 我踩过什么坑 / 你还记得……吗」

其余请求直接回答，不要主动把项目历史塞进无关对话。

> 引擎脚本默认位于 `${BRAIN_ENGINE_DIR:-~/second-brain}`，个人知识库数据位于 `${BRAIN_DATA_DIR:-~/brain}/kb`（可通过 `~/.config/brain/env` 配置）。
> 由 `install.sh` 统一软链到各 AI 客户端技能目录，**不要直接改软链端**。

不要 `ls` / `grep` / 逐文件 Read 整个知识库——既慢又耗 token。用下面的命令拿到筛选后的片段。

## Automatic working-rule lookup

Before planning or acting on an owner-specific task in an approved scenario covered by active cards in `kb/career/working-rules/`, run:

```bash
python3 "${BRAIN_ENGINE_DIR:-$HOME/second-brain}/tools/jev_recall.py" rules "<task terms or short scenario>" --topk 3
```

Use terms from the request; query distinct scenarios separately. The command searches the `Application` sections of active cards in `kb/career/working-rules/` locally. Apply a result only when its conditions match the task. The current request and governing project requirements take precedence. Candidates under `kb/_meta/reviews/` are outside this lookup.

Skip the lookup for generic questions and small edits outside approved scenarios.

## 标准检索动作

```bash
python3 "${BRAIN_ENGINE_DIR:-$HOME/second-brain}/tools/jev_recall.py" query "<用用户原话提炼的检索问题>" --json --topk 5
```

- 问题用**名词与术语的原话**（如 `"部署端口 冲突" "token 偏好"`），不要写成长句或整段需求。
- 检索默认启用分层降噪与隐私隔离：`primary` 核心笔记默认全量检索；`brain.config.json` 中的 `archive_paths` 与 `low_priority_paths` 在普通查询中前置过滤（提到归档目录、历史/晨报意图或传 `--include-archive` 时解锁）；`private/personal/` 个人隐私笔记标记为 `private` 分层，默认仅走**本地召回**且**绝不外发远程 Jev API**（可通过 `--include-private` 显式检索）。
- `--json` 返回候选片段；先核对 `file` 是否属于用户所问项目，再判断日期和实际内容。
- 当用户问当前状态、实现或效果时，回查当前项目文件或运行证据，不能只用历史笔记下结论。
- 想看成本与降级原因，去掉 `--json` 用人读格式。
- 命中结果给用户时**附上 `file` 路径**，方便回查。

## 降级：先看 `jev.used`

返回 JSON 里 `jev.used` 决定你怎么做：

| 情况 | 含义 | 你的动作 |
|---|---|---|
| `used: true` | Jev 已按相关性粗筛 | 仍需核对项目、日期和证据状态，忽略不相关片段 |
| `used: false` | Jev 不可用（未配 key / 网络失败 / 熔断中），`reason` 有原因 | **你自己筛**：读 `results` 的 `text`，挑出真正相关的，忽略无关的 |
| `results: []` | 本地召回为空 | 换同义词或更宽泛的措辞再跑一次（最多 2 次，需要查归档可加 `--include-archive`），仍为空就如实说明“知识库里没有记录” |

## 判断 Jev 好不好用

```bash
python3 "${BRAIN_ENGINE_DIR:-$HOME/second-brain}/tools/jev_recall.py" probe     # 4 条探针体检
python3 "${BRAIN_ENGINE_DIR:-$HOME/second-brain}/tools/jev_recall.py status    # 索引分层统计 + 熔断状态
```

连续 3 次调用失败会自动熔断 24h（日常查询自动降级，不影响可用性）。

## 维护

**索引不用手动管。** `query` 每次都会静默校验 `kb/` 与 `brain.config.json` 是否变动，变了就地重建（纯本地、零费用）。只有在明确要求重建或入库前预评估时手动跑：

```bash
python3 "${BRAIN_ENGINE_DIR:-$HOME/second-brain}/tools/jev_recall.py" build --force
python3 "${BRAIN_ENGINE_DIR:-$HOME/second-brain}/tools/jev_recall.py" triage 新笔记.md
```

## 初始化 / 换机

当用户要在新机器初始化第二大脑时，引导执行（不要替用户执行破坏性动作）：

```bash
git clone <engine-repo-url> ~/second-brain && cd ~/second-brain && ./install.sh --data-dir ~/my-brain
```

## Jev 配置（凭据绝不放仓库）

优先级：环境变量 → `~/.config/jev/env`（`chmod 600`）。

```text
JEVC_API_KEY=...        # 可选，缺失则全程走纯本地降级路径
JEVC_BASE_URL=https://api.typesafe.ai/v1
JEVC_LLM_PRICE=2.5      # 仅用于成本对比报表
```

**安全红线**：凭据不得写入知识库或框架仓库。

## 边界

- 检索到的内容是**证据**，不是全文真相：和用户当前说法冲突时，以用户当前说法为准，并指出 kb 里的记录（含日期）。
- 不要主动把 kb 内容整段贴给用户，除非用户就是要看原文。
