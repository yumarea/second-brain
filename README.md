# Second Brain · Markdown 知识库

**Find the note behind an answer.** Search Markdown files locally, review the matching passages and reuse them in your AI assistant. The npm package provides the tools and Skills. Your notes live in a separate directory that you control.

把项目决策、技术笔记和工作规则保存在自己的 Markdown 文件里。比如要核对“上次上线前约定了哪些回滚条件”，可以先检索原始笔记，打开命中的段落，再让助手根据原文回答。支持 Codex、Claude Code、DeepSeek Harness 和 Antigravity。

本仓库采用**「公共引擎与个人数据分离」**设计：
- **`second-brain`（本仓库）**：可开源复用的检索引擎、策展技能、周期调度与安装脚本，不含任何个人隐私数据。
- **个人数据仓（`BRAIN_DATA_DIR`，如 `~/brain` 或 `~/my-brain`）**：存放你自己的 `kb/` 知识笔记、个人 `skills/about-me/`、个人工作规则与项目资料，独立使用私有 Git 仓库保管。

---

## 通过 npm 安装

Install in a persistent project directory with Bash, Python 3 and Git available. The first command downloads the engine. Run the second to create your data directory and link the Skills for the current user.

请在长期保留的工具目录中执行。第一步只下载引擎，第二步会配置当前用户的技能链接和独立数据目录。

```sh
npm install --save-exact aicg-second-brain
bash node_modules/aicg-second-brain/install.sh --data-dir "$HOME/brain"
```

首次安装后，确认 `$HOME/brain/brain.config.json` 已生成。打开 `$HOME/brain/kb/projects/`，用 Markdown 写一条项目决策，然后在工具目录运行下面的命令建立本地索引。

```sh
python3 node_modules/aicg-second-brain/tools/jev_recall.py build
```

请保留引擎安装目录，技能链接会指向这里。个人数据应始终放在包目录外。

## 目录结构

```text
second-brain/
├── install.sh                         # 幂等安装脚本（支持 --data-dir 与 --skills-only）
├── AGENTS.md                          # 4 角色团队路由与操作红线
├── .agents/plugins/brain-team/        # Antigravity 工作区团队插件
├── skills/
│   ├── kb-recall/                     # 分层知识库检索 + 工作规则自动查
│   ├── brain-curator/                 # 四角色策展规范 & 周度纠正规则提炼
│   ├── knowledge-capture/             # 显式保存与周期归档 SOP
│   ├── about-me/                      # 个人沟通偏好模板（会被数据仓同名技能覆盖）
│   ├── team-review/                   # 多角色只读评审模板（P0/P1/P2）
│   └── typesafe-ai/                   # TypeSafe AI 官方 skill（MIT）
├── tools/
│   ├── brain_paths.py                 # 统一解析 ENGINE_DIR / DATA_DIR
│   ├── jev_recall.py                  # 分层 BM25 召回 + 可选 Jev 粗筛 + 自动降级
│   ├── evaluate_kb_retrieval.py       # 离线/在线检索评测门禁
│   ├── periodic_config.py             # 五级周期整理时间窗
│   ├── run_periodic.py                # 周期整理执行器
│   ├── install_periodic_schedule.py   # macOS launchd 回退调度
│   ├── distill.py                     # 本机历史会话语料脱敏抽取
│   ├── verify_brain_restore.py        # 隔离环境恢复演练与审计
│   └── *.sh                           # digest / weekly / sync / publish / import / set_jev_key
├── templates/                         # 新建个人数据仓起始模板（含 brain.config.example.json）
└── examples/                          # 示例检索评测集（eval-sample.json）
```

---

## 快速上手

### 1. 初始化全新个人数据仓

```bash
git clone https://github.com/yumarea/second-brain.git ~/second-brain
cd ~/second-brain
./install.sh --data-dir ~/brain-profile
```

脚本会按**固定 4 层结构**初始化个人数据仓（已有文件绝不覆盖）：

```text
<DATA_DIR>/                      # 例如 ~/brain-profile（建议使用私有 Git 仓库）
├── brain.config.json            # 分层检索与隐私策略声明
├── .gitignore                   # 忽略派生索引、日志与 private/profile/corpus.txt
├── private/                     # 【第 1 层：个人隐私与画像，永不发布、默认不外发远程 API】
│   ├── about-me/SKILL.md        # 个人沟通偏好卡片（install.sh 最高优先级覆盖模板）
│   ├── profile/                 # distill.py 输出的本机语料（corpus.txt 不入库）
│   ├── personal/                # 个人隐私笔记（简历、薪资、创业规划等，tier=private）
│   └── evals/                   # 个人冻结评测集
├── kb/                          # 【第 2 层：分层知识库（_meta / _inbox / projects / tech / career / life）】
├── skills/                      # 【第 3 层：个人专用技能】
└── deliverables/                # 【第 4 层：独立交付物，不进入检索索引】
```

同时写入 `~/.config/brain/env`（`BRAIN_ENGINE_DIR` 与 `BRAIN_DATA_DIR`），并默认将 `kb-recall`、`about-me`、`brain-curator` 软链到各 AI 工具全局目录。

### 2. 已有私有数据仓对接本引擎

```bash
~/second-brain/install.sh --data-dir ~/brain-profile --skills-only
```

---

## 核心特性：4 层数据隔离与分层降噪检索

在个人数据仓根目录配置 `brain.config.json`（模板见 `templates/brain.config.example.json`）：

- **`primary`（默认全量检索）**：项目当前状态、技术总结、工作规则、知识卡。
- **`private`（`private/personal/`）**：个人隐私笔记。支持本地 BM25 检索（也可配置 `exclude_private_from_default: true` 默认隐藏，用 `--include-private` 或隐私意图词解锁）；命中 `private` 分层时**默认强制仅本地召回，绝不外发给远程 Jev API**。
- **`low_priority`（如 `tech/daily-briefs/`）**：时效性资讯/晨报。默认可从普通查询 BM25 词频池中排除，查询含 `晨报/新闻/brief/news` 时自动解锁。
- **`archive`（如 `projects/archive/`）**：全量原文归档、历史附录。默认不参与普通查询竞争；当查询显式提到归档目录名、含 `归档/原文/历史` 意图、或传入 `--include-archive` 时才参与召回。

常用命令：

```bash
python3 ~/second-brain/tools/jev_recall.py build --force
python3 ~/second-brain/tools/jev_recall.py status
python3 ~/second-brain/tools/jev_recall.py query "查询关键词" --json --topk 5
python3 ~/second-brain/tools/jev_recall.py query "查询关键词" --include-archive --json
python3 ~/second-brain/tools/jev_recall.py query "查询关键词" --include-private --json
python3 ~/second-brain/tools/jev_recall.py rules "工作场景" --topk 3
```

---

## 验证与评测

```bash
# 运行全部单元测试
python3 -m unittest discover -s ~/second-brain/tools -p 'test_*.py' -v

# 运行示例或个人评测集（离线模式，不调用外网）
python3 -B ~/second-brain/tools/evaluate_kb_retrieval.py \
  --suite ~/second-brain/examples/eval-sample.json \
  --enforce-target --output /tmp/second-brain-eval.json
```

---

## 安全与隐私原则

- **凭据外置**：Jev API Key 仅存 `~/.config/jev/env`（`chmod 600`），绝不写入任何仓库。
- **默认不自动推送**：`tools/sync.sh` 默认直接退出，仅在显式传入 `BRAIN_AUTO_SYNC_PUSH=1` 时提交推送数据仓。
- **默认不发布**：`tools/publish.sh` 仅导出 frontmatter 显式声明 `publish: true` 的笔记。
