#!/usr/bin/env python3
"""jev_recall.py — 第二大脑检索：本地召回 → Jev 粗筛 → top-k，自动降级。

设计目标：用户不敲命令。Agent 提问时自行调用 `query`，脚本自行决定用不用 Jev。

三段流水线：
  1) Local BM25-style ranking with document titles/aliases → up to 40 candidates
  2) Optional Jev relevance screening → probabilities are not answer accuracy
  3) 只把过阈值的 top-k 交给大模型精读

自动降级（"Jev 不好用就直接大模型"）：
  - 网络失败 / schema 不认 / 超时 >8s / 返回退化 → 本次标记 degraded，输出本地
    top-k 原文，由调用方（大模型）自己筛。
  - 连续 3 次失败 → 写熔断，24h 内不再尝试 Jev（`probe` 可提前解除）。
  - 状态存 kb/_meta/jev_health.json，可复盘。

配置（优先级：环境变量 > 配置文件 > 默认）：
  JEVC_API_KEY    Jev API key
  JEVC_BASE_URL   默认 https://api.typesafe.ai/v1
  JEVC_LLM_PRICE  对比用的大模型输入单价 $/M tok，默认 2.5
  配置文件：~/.config/jev/env（KEY=VALUE 每行一条）
  Keep credentials outside ~/brain. Automatic Git commit/push is disabled by default;
  sync.sh only enables it when BRAIN_AUTO_SYNC_PUSH=1 is explicitly supplied.
  install.sh 会建好该文件（chmod 600）并往 ~/.zshenv 加一行加载器。

用法：
  python3 tools/jev_recall.py build [--if-changed] [--force]   # 建/更新索引
  python3 tools/jev_recall.py query "问题" [--json] [--emit text]
  python3 tools/jev_recall.py rules "工作场景" [--topk 3]  # Local approved working rules
  BRAIN_ROOT=/path/to/restored-brain python3 tools/jev_recall.py build  # isolated restore
  python3 tools/jev_recall.py probe                            # 体检：Jev 到底好不好用
  python3 tools/jev_recall.py triage 新笔记.md                  # 入库前判断
  python3 tools/jev_recall.py status                           # 索引 + Jev 健康状态
"""
import argparse, csv, glob, hashlib, json, math, os, re, sys, time, urllib.error, urllib.request
from collections import Counter

try:
    from brain_paths import resolve_data_dir as _shared_resolve_data_dir
except ImportError:
    _shared_resolve_data_dir = None

HOME = os.path.expanduser("~")


def _resolve_brain_root():
    if _shared_resolve_data_dir is not None:
        return _shared_resolve_data_dir()
    for var in ("BRAIN_DATA_DIR", "BRAIN_ROOT"):
        val = os.environ.get(var)
        if val:
            return os.path.realpath(os.path.expanduser(val))
    return os.path.realpath(os.path.expanduser(os.path.join(HOME, "brain")))


BRAIN = _resolve_brain_root()
KB_DIR = os.path.join(BRAIN, "kb")
META_DIR = os.path.join(KB_DIR, "_meta")
INDEX_PATH = os.path.join(META_DIR, "jev_chunks.json")
INDEX_META = os.path.join(META_DIR, "jev_index_meta.json")
HEALTH_PATH = os.path.join(META_DIR, "jev_health.json")
CONFIG_PATH = os.path.join(BRAIN, "brain.config.json")
WORKING_RULES_DIR = "career/working-rules"
ENV_FILE = os.path.join(HOME, ".config", "jev", "env")

CATEGORIES = ["tech", "projects", "career", "life"]
INDEX_VERSION = 4
CHUNK_SIZE = 1200
EXCERPT = 300
THRESHOLD = 0.7
TOP_CANDIDATES = 40
TOPK = 5
JEV_PRICE_PER_M = 0.042
JEV_TIMEOUT = 8
BREAKER_THRESHOLD = 3
BREAKER_HOURS = 24
VALID_TIERS = ("primary", "private", "low_priority", "archive")

DEFAULT_RETRIEVAL_CONFIG = {
    "archive_paths": [],
    "low_priority_paths": ["tech/daily-briefs/", "content/"],
    "exclude_archive_from_default": True,
    "exclude_low_priority_from_default": False,
    "exclude_private_from_default": False,
    "allow_private_to_remote_reranker": False,
    "archive_weight": 0.30,
    "low_priority_weight": 0.45,
}


def _norm_prefix(path_str):
    p = str(path_str).replace("\\", "/").lstrip("/")
    while p.startswith("./"):
        p = p[2:]
    return p


def _matches_prefix(rel_posix, prefix):
    if not prefix:
        return False
    if prefix.endswith("/"):
        return rel_posix.startswith(prefix)
    return rel_posix == prefix or rel_posix.startswith(prefix + "/")


def _active_config_path():
    if os.path.basename(os.path.normpath(KB_DIR)) == "kb":
        candidate = os.path.join(os.path.dirname(os.path.normpath(KB_DIR)), "brain.config.json")
        if os.path.exists(candidate):
            return candidate
    return CONFIG_PATH


def _active_private_personal_dir():
    if os.path.basename(os.path.normpath(KB_DIR)) == "kb":
        return os.path.join(os.path.dirname(os.path.normpath(KB_DIR)), "private", "personal")
    return os.path.join(BRAIN, "private", "personal")


def load_retrieval_config(config_path=None):
    cfg = dict(DEFAULT_RETRIEVAL_CONFIG)
    cfg["archive_paths"] = list(DEFAULT_RETRIEVAL_CONFIG["archive_paths"])
    cfg["low_priority_paths"] = list(DEFAULT_RETRIEVAL_CONFIG["low_priority_paths"])
    path = config_path or _active_config_path()
    if path and os.path.exists(path):
        try:
            raw = _read_json(path)
            ret = raw.get("retrieval", {}) if isinstance(raw, dict) else {}
            if isinstance(ret, dict):
                for key in ("archive_paths", "low_priority_paths"):
                    if isinstance(ret.get(key), list):
                        cfg[key] = [_norm_prefix(x) for x in ret[key] if str(x).strip()]
                for key in (
                    "exclude_archive_from_default",
                    "exclude_low_priority_from_default",
                    "exclude_private_from_default",
                    "allow_private_to_remote_reranker",
                ):
                    if isinstance(ret.get(key), bool):
                        cfg[key] = ret[key]
                for key in ("archive_weight", "low_priority_weight"):
                    val = ret.get(key)
                    if isinstance(val, (int, float)) and not isinstance(val, bool) and val >= 0:
                        cfg[key] = float(val)
        except Exception:
            pass
    return cfg

# ---------------- 配置 ----------------

def load_cfg():
    cfg = {}
    if os.path.exists(ENV_FILE):
        for line in open(ENV_FILE, encoding="utf-8", errors="replace"):
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip().strip("'\"")
    for k in ("JEVC_API_KEY", "JEVC_BASE_URL", "JEVC_LLM_PRICE"):
        if os.environ.get(k):
            cfg[k] = os.environ[k]
    cfg.setdefault("JEVC_BASE_URL", "https://api.typesafe.ai/v1")
    cfg.setdefault("JEVC_LLM_PRICE", "2.5")
    return cfg

# ---------------- 分词 / 估算 ----------------

QUERY_STOPWORDS = {"什么", "怎么", "哪些", "是不是", "应该", "是否", "现在", "目前", "我的", "我们", "可以", "已经", "还是", "里面", "这个", "那个", "时候", "怎样", "一下", "不能", "能不能", "为什么", "the", "is", "are", "to", "of", "and", "for"}


def tokenize(text):
    """Tokenize Latin identifiers and contiguous CJK spans without joining gaps."""
    text = text.lower()
    toks = re.findall(r"[a-z0-9][a-z0-9_\-]{1,}", text)
    for word in list(toks):
        if "-" in word or "_" in word:
            toks.extend(part for part in re.split(r"[-_]", word) if len(part) > 1)
    for span in re.findall(r"[\u4e00-\u9fff]+", text):
        if len(span) == 1:
            toks.append(span)
        else:
            toks.extend(span[i:i + 2] for i in range(len(span) - 1))
    return toks

def est_tokens(text):
    return len(re.findall(r"[A-Za-z0-9]+", text)) + math.ceil(
        len(re.findall(r"[\u4e00-\u9fff]", text)) * 0.7)

# ---------------- 索引 ----------------

def _frontmatter(raw):
    """Read the flat fields used by this KB without adding a YAML dependency."""
    match = re.match(r"\A---\s*\n(.*?)\n---\s*\n", raw, re.S)
    if not match:
        return {}, raw
    fields = {}
    for line in match.group(1).splitlines():
        field = re.match(r"^([a-z_]+):\s*(.*)$", line)
        if field:
            key, value = field.groups()
            if key in ("aliases", "tags") and value.startswith("[") and value.endswith("]"):
                fields[key] = [x.strip().strip("\"'") for x in next(csv.reader([value[1:-1]])) if x.strip()]
            elif key in ("type", "status", "tier", "date", "updated", "status_reviewed_at", "status_verified_at", "source_reviewed_at"):
                fields[key] = value.strip("\"'")
    return fields, raw[match.end():]


def _classify_tier(rel, metadata, retrieval_cfg):
    explicit = metadata.get("tier")
    if explicit in VALID_TIERS:
        return explicit
    rel_posix = rel.replace(os.sep, "/")
    if rel_posix.startswith("private/personal/") or rel_posix == "private/personal":
        return "private"
    for prefix in retrieval_cfg.get("archive_paths", ()):
        if _matches_prefix(rel_posix, prefix):
            return "archive"
    for prefix in retrieval_cfg.get("low_priority_paths", ()):
        if _matches_prefix(rel_posix, prefix):
            return "low_priority"
    return "primary"


def chunk_file(path, retrieval_cfg=None, rel_override=None):
    try:
        with open(path, encoding="utf-8", errors="replace") as stream:
            raw = stream.read()
    except OSError:
        return []
    cfg = retrieval_cfg or load_retrieval_config()
    rel = rel_override or os.path.relpath(path, KB_DIR)
    metadata, body = _frontmatter(raw)
    tier = _classify_tier(rel, metadata, cfg)
    parts, heading, buf = [], "(前言)", []
    title, fence = "", None
    current = historical = False

    def flush():
        if buf:
            parts.append((heading, "\n".join(buf), current, historical))

    for line in body.splitlines():
        marker = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            buf.append(line)
            continue
        match = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line) if fence is None else None
        if match:
            flush()
            level, heading = len(match.group(1)), match.group(2)
            if level == 1 and not title:
                title = heading
            if level <= 2:
                current = bool(re.match(r"current\b|当前|现状", heading, re.I))
                historical = bool(re.search(r"historical|^20\d{2}[-年]|历史", heading, re.I))
            buf = []
        else:
            buf.append(line)
    flush()
    out = []
    for heading, text, current, historical in parts:
        text = text.strip()
        if len(text) < 40:
            continue
        while text:
            if len(text) > CHUNK_SIZE:
                cut = text.rfind("\n\n", CHUNK_SIZE // 2, CHUNK_SIZE)
                cut = cut if cut > 0 else CHUNK_SIZE
            else:
                cut = len(text)
            piece, text = text[:cut], text[cut:].strip()
            out.append({"file": rel, "heading": heading, "text": piece,
                        "tokens": est_tokens(piece), "title": title, **metadata,
                        "tier": tier, "current": current, "historical": historical})
    return out

def scan_kb():
    """返回 {relpath: (mtime, size)}，跳过 _meta；同时纳入 private/personal/。"""
    files = {}
    for root, _d, fns in os.walk(KB_DIR):
        if os.sep + "_meta" in root:
            continue
        for fn in fns:
            if fn.endswith(".md"):
                p = os.path.join(root, fn)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                files[os.path.relpath(p, KB_DIR)] = (int(st.st_mtime), st.st_size)
    priv_dir = _active_private_personal_dir()
    if priv_dir and os.path.isdir(priv_dir):
        for root, _d, fns in os.walk(priv_dir):
            for fn in fns:
                if fn.endswith(".md"):
                    p = os.path.join(root, fn)
                    try:
                        st = os.stat(p)
                    except OSError:
                        continue
                    sub_rel = os.path.relpath(p, priv_dir)
                    files[os.path.join("private", "personal", sub_rel)] = (int(st.st_mtime), st.st_size)
    return files

def kb_signature(files, config_path=None):
    h = hashlib.sha256()
    for rel in sorted(files):
        h.update(f"{rel}:{files[rel][0]}:{files[rel][1]}\n".encode())
    cfg_path = config_path or _active_config_path()
    if cfg_path and os.path.exists(cfg_path):
        try:
            with open(cfg_path, "rb") as stream:
                h.update(b"cfg:")
                h.update(stream.read())
        except OSError:
            pass
    return h.hexdigest()[:16]

def _read_json(path):
    with open(path, encoding="utf-8") as stream:
        return json.load(stream)

def cmd_build(args):
    files = scan_kb()
    sig = kb_signature(files)
    prev = {}
    if os.path.exists(INDEX_META):
        try:
            prev = _read_json(INDEX_META)
        except Exception:
            prev = {}
    if not args.force and os.path.exists(INDEX_PATH) and prev.get("signature") == sig and prev.get("index_version") == INDEX_VERSION:
        print(f"索引已是最新（{prev.get('chunks', '?')} chunk，kb 无变动，签名 {sig}）")
        return
    retrieval_cfg = load_retrieval_config()
    priv_dir = _active_private_personal_dir()
    chunks = []
    for rel in sorted(files):
        rel_posix = rel.replace(os.sep, "/")
        if rel_posix.startswith("private/personal/"):
            full_path = os.path.join(priv_dir, rel_posix[len("private/personal/"):])
            chunks += chunk_file(full_path, retrieval_cfg=retrieval_cfg, rel_override=rel_posix)
        else:
            chunks += chunk_file(os.path.join(KB_DIR, rel), retrieval_cfg=retrieval_cfg)
    index = chunks
    tier_counts = Counter(c.get("tier", "primary") for c in index)
    os.makedirs(META_DIR, exist_ok=True)
    with open(INDEX_PATH, "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False)
    # 文件级 diff：给每日任务报告"哪几篇变了"
    old_map = prev.get("file_map", {})
    added = [r for r in files if r not in old_map]
    changed = [r for r in files if r in old_map and old_map[r] != list(files[r])]
    removed = [r for r in old_map if r not in files]
    with open(INDEX_META, "w", encoding="utf-8") as stream:
        json.dump({"index_version": INDEX_VERSION, "signature": sig, "built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
               "files": len(files), "chunks": len(index),
               "tokens": sum(c["tokens"] for c in index),
               "tiers": dict(tier_counts),
               "file_map": {r: list(v) for r, v in files.items()}},
                  stream, ensure_ascii=False, indent=1)
    print(f"索引重建：{len(files)} 篇 → {len(index)} chunk"
          f"（约 {sum(c['tokens'] for c in index)} token，签名 {sig}）")
    print(f"分层：primary {tier_counts.get('primary', 0)} / "
          f"private {tier_counts.get('private', 0)} / "
          f"low_priority {tier_counts.get('low_priority', 0)} / "
          f"archive {tier_counts.get('archive', 0)}")
    if old_map or added or removed:
        print(f"变动：新增 {len(added)} 篇 / 改动 {len(changed)} 篇 / 删除 {len(removed)} 篇")
        for label, lst in (("新增", added), ("改动", changed), ("删除", removed)):
            for r in lst[:10]:
                print(f"  {label} {r}")
            if len(lst) > 10:
                print(f"  …{label}还有 {len(lst) - 10} 篇")

def load_index():
    if not os.path.exists(INDEX_PATH):
        cmd_build(argparse.Namespace(force=True, if_changed=False))
    return _read_json(INDEX_PATH)

def ensure_fresh():
    """查询前静默校验：kb 有变动就地重建索引（本地、零成本、毫秒级）。
    这样即便定时任务没跑，检索也不会用陈旧索引。提示走 stderr，不污染 --json。"""
    files = scan_kb()
    sig = kb_signature(files)
    prev = {}
    if os.path.exists(INDEX_META):
        try:
            prev = _read_json(INDEX_META)
        except Exception:
            prev = {}
    if prev.get("signature") == sig and prev.get("index_version") == INDEX_VERSION and os.path.exists(INDEX_PATH):
        return False
    cmd_build(argparse.Namespace(force=True, if_changed=True))
    print("[索引] kb 有变动，已自动重建（本地操作，无费用）", file=sys.stderr)
    return True

# ---------------- 本地召回 ----------------

def _explicitly_mentions_path(query, rel, archive_paths):
    q_lower = query.lower()
    rel_posix = rel.replace(os.sep, "/")
    for prefix in archive_paths:
        if not _matches_prefix(rel_posix, prefix):
            continue
        clean = prefix.strip("/")
        if not clean:
            continue
        if clean.lower() in q_lower:
            return True
        leaf = clean.split("/")[-1]
        if len(leaf) >= 3 and leaf.lower() in q_lower:
            return True
    return False


def recall(query, index, n=TOP_CANDIDATES, include_archive=False, include_private=False, retrieval_cfg=None):
    """BM25-style body ranking with layered private/archive/news filtering and status intent."""
    qs = set(tokenize(query)) - QUERY_STOPWORDS
    if not qs or not index or n <= 0:
        return []
    cfg = retrieval_cfg or load_retrieval_config()
    current_intent = bool(re.search(r"现在|目前|最新|当前|现状|刚验证|上线|\bcurrent\b|\blatest\b", query, re.I))
    archive_intent = bool(re.search(r"历史|原文|归档|当时|\bhistor|\barchive", query, re.I))
    news_intent = bool(re.search(r"晨报|新闻|日报|简报|\bnews\b|\bbrief", query, re.I))
    private_intent = bool(re.search(r"简历|薪资|副业|创业|个人|隐私|\bprivate\b|\bpersonal\b", query, re.I))
    archive_paths = cfg.get("archive_paths", ())
    exclude_archive = cfg.get("exclude_archive_from_default", True)
    exclude_low_prio = cfg.get("exclude_low_priority_from_default", False)
    exclude_private = cfg.get("exclude_private_from_default", False)
    active_index = []
    for chunk in index:
        tier = chunk.get("tier") or _classify_tier(chunk.get("file", ""), chunk, cfg)
        if tier == "archive":
            if (
                include_archive
                or not exclude_archive
                or archive_intent
                or _explicitly_mentions_path(query, chunk.get("file", ""), archive_paths)
            ):
                active_index.append(chunk)
        elif tier == "low_priority":
            if include_archive or not exclude_low_prio or news_intent or archive_intent:
                active_index.append(chunk)
        elif tier == "private":
            if include_private or not exclude_private or private_intent:
                active_index.append(chunk)
        else:
            active_index.append(chunk)
    if not active_index:
        active_index = index

    bodies = [Counter(tokenize(c["text"])) for c in active_index]
    contexts = [set(tokenize(" ".join((c["file"], c["heading"], c.get("title", ""),
                    " ".join(c.get("aliases", [])), " ".join(c.get("tags", [])))))) for c in active_index]
    lengths = [sum(tf.values()) for tf in bodies]
    average = max(1, sum(lengths) / len(lengths))
    df = Counter(t for tf, context in zip(bodies, contexts) for t in set(tf) | context)
    total = len(active_index)
    weights = {t: math.log(1 + (total - df[t] + 0.5) / (df[t] + 0.5)) for t in qs}
    scores = []
    for i, (chunk, tf, context) in enumerate(zip(active_index, bodies, contexts)):
        normalizer = 1.2 * (0.25 + 0.75 * lengths[i] / average)
        body_score = sum(weights[t] * tf[t] * 2.2 / (tf[t] + normalizer) for t in qs if t in tf)
        context_score = sum(weights[t] for t in qs & context)
        score = body_score + 2.2 * context_score
        if not score:
            continue
        tier = chunk.get("tier") or _classify_tier(chunk.get("file", ""), chunk, cfg)
        if chunk.get("type") == "knowledge-card":
            score *= 1.15
        if current_intent and chunk.get("current"):
            score *= 1.6
        if current_intent and chunk.get("historical"):
            score *= 0.6
        if tier == "archive" and not (
            include_archive or archive_intent or _explicitly_mentions_path(query, chunk.get("file", ""), archive_paths)
        ):
            score *= cfg.get("archive_weight", 0.30)
        elif tier == "low_priority" and not (include_archive or news_intent or archive_intent):
            score *= cfg.get("low_priority_weight", 0.45)
        scores.append((score, i))
    scores.sort(key=lambda item: (-item[0], item[1]))
    return [active_index[i] for _, i in scores[:n]]

def cmd_rules(args):
    """Rank approved working rules locally without touching the general index."""
    rules_dir = os.path.join(KB_DIR, WORKING_RULES_DIR)
    index = [
        chunk
        for path in sorted(glob.glob(os.path.join(rules_dir, "*.md")))
        for chunk in chunk_file(path)
        if chunk.get("type") == "working-rule"
        and chunk.get("status") == "active"
        and chunk["heading"] == "Application"
    ]
    results = [
        {key: chunk[key] for key in ("file", "heading", "text")}
        for chunk in recall(args.query, index, args.topk)
    ]
    print(json.dumps({"results": results}, ensure_ascii=False, indent=2))

# ---------------- 健康状态 / 熔断 ----------------

def load_health():
    if os.path.exists(HEALTH_PATH):
        try:
            return json.load(open(HEALTH_PATH, encoding="utf-8"))
        except Exception:
            pass
    return {"consecutive_failures": 0, "disabled_until": None,
            "last_error": None, "last_ok": None, "history": []}

def save_health(h):
    os.makedirs(META_DIR, exist_ok=True)
    h["history"] = h.get("history", [])[-20:]
    json.dump(h, open(HEALTH_PATH, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

def breaker_active(h):
    until = h.get("disabled_until")
    return bool(until) and time.time() < until

def note_ok(h, latency_ms, model=None):
    h["consecutive_failures"] = 0
    h["disabled_until"] = None
    h["last_ok"] = time.strftime("%Y-%m-%d %H:%M:%S")
    h["history"].append({"t": h["last_ok"], "ok": True,
                         "latency_ms": latency_ms, "model": model})
    save_health(h)

def note_fail(h, err):
    h["consecutive_failures"] = h.get("consecutive_failures", 0) + 1
    h["last_error"] = str(err)[:300]
    if h["consecutive_failures"] >= BREAKER_THRESHOLD:
        h["disabled_until"] = time.time() + BREAKER_HOURS * 3600
    h["history"].append({"t": time.strftime("%Y-%m-%d %H:%M:%S"),
                         "ok": False, "error": str(err)[:200],
                         "failures": h["consecutive_failures"]})
    save_health(h)

# ---------------- Jev 调用 ----------------

def _jev_request(state, questions, api_key, base_url, timeout=JEV_TIMEOUT):
    payload = json.dumps({"model": "jev-latest", "state": state,
                          "questions": questions}).encode()
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/systemone", data=payload, method="POST",
        headers={"Authorization": f"Bearer {api_key}",
                 "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())

def _parse_answers(resp):
    """从 TypeSafe 的 answers map 里抽出 [{id, p}]；抽不出就抛错触发降级。

    官方形态：{"answers": {"<qid>": {"type": "choice", "choice": "relevant",
               "confidence": 0.91, "probabilities": {"relevant": 0.95, ...}}}}
    粗筛语义取 probabilities["relevant"]；noul 取 noul 值；再退回 confidence。
    """
    raw = resp.get("answers", resp) if isinstance(resp, dict) else resp
    if isinstance(raw, dict):
        items = list(raw.items())
    elif isinstance(raw, list):
        items = [(a.get("id"), a) for a in raw if isinstance(a, dict)]
    else:
        items = []
    out = []
    for qid, a in items:
        if not isinstance(a, dict):
            continue
        probs = a.get("probabilities") if isinstance(a.get("probabilities"), dict) else {}
        p = probs.get("relevant")
        if p is None:
            p = a.get("noul", a.get("confidence", a.get("p", a.get("probability"))))
        if p is None:
            continue
        try:
            cid = int(qid)
        except (TypeError, ValueError):
            continue
        out.append({"id": cid, "p": float(p)})
    if not out:
        raise ValueError(f"无法解析 Jev 返回：{str(resp)[:200]}")
    return out

def _degenerate(ans):
    """所有答案概率几乎相同 → 判定为退化，不值得信。"""
    if len(ans) < 4:
        return False
    ps = sorted(a["p"] for a in ans)
    return (ps[-1] - ps[0]) < 0.05

def _mock_scores(query, chunks):
    q = set(tokenize(query))
    out = []
    for c in chunks:
        toks = set(tokenize(c["text"][:EXCERPT * 2]))
        inter = len(q & toks)
        p = min(0.95, 0.5 + inter / (1 + len(q)) * 0.9) if inter else (
            0.05 + len(q & set(tokenize(c["heading"]))) * 0.3)
        out.append({"id": c["cid"], "p": min(p, 0.95)})
    return out

def jev_decide(query, chunks, cfg, mock=False, health=None):
    """返回 (answers, meta)。任何异常都不抛出，改为标记降级。"""
    meta = {"used": False, "reason": None, "input_tokens": 0,
            "questions": 0, "latency_ms": 0, "cost_usd": 0.0}
    for i, c in enumerate(chunks):
        c["cid"] = i
    if not chunks:
        meta["reason"] = "本地召回为空"
        return None, meta
    if mock:
        meta.update(used=False, reason="mock 模式（离线启发式）")
        return _mock_scores(query, chunks), meta
    api_key = cfg.get("JEVC_API_KEY")
    if not api_key:
        meta["reason"] = "未配置 JEVC_API_KEY"
        return None, meta
    if health is not None and breaker_active(health):
        left = (health["disabled_until"] - time.time()) / 3600
        meta["reason"] = f"熔断中（{left:.1f}h 后重试；连续失败 {health.get('consecutive_failures')} 次）"
        return None, meta
    questions = {
        str(c["cid"]): {
            "type": "choice",
            "instructions": (f"来源：{c['file']}；标题：{c.get('title', '')}；章节：{c['heading']}；当前状态节：{c.get('current', False)}\n资料片段：\n{c['text'][:EXCERPT]}\n\n"
                             f"上面的资料片段与查询「{query}」是否相关？"),
            "criteria": {
                "relevant": "片段包含与查询相关的事实、决策、偏好或项目细节，能帮助回答查询",
                "irrelevant": "片段与查询主题无关，或只是字面重合",
            },
        } for c in chunks
    }
    t0 = time.time()
    try:
        resp = _jev_request(query, questions, api_key, cfg["JEVC_BASE_URL"])
        latency = int((time.time() - t0) * 1000)
        ans = _parse_answers(resp)
        if _degenerate(ans):
            raise ValueError("Jev 返回概率分布退化（全部近似相同），判定不可信")
        meta.update(used=True, latency_ms=latency, questions=len(questions))
        meta["input_tokens"] = est_tokens(json.dumps(questions, ensure_ascii=False)) + est_tokens(query)
        meta["cost_usd"] = meta["input_tokens"] / 1e6 * JEV_PRICE_PER_M
        if health is not None:
            note_ok(health, latency, resp.get("model") if isinstance(resp, dict) else None)
        return ans, meta
    except Exception as e:
        latency = int((time.time() - t0) * 1000)
        meta.update(used=False, reason=f"{type(e).__name__}: {e}",
                    latency_ms=latency)
        if health is not None:
            note_fail(health, e)
        return None, meta

# ---------------- query ----------------

def cmd_query(args):
    cfg = load_cfg()
    health = load_health()
    ensure_fresh()
    index = load_index()
    cands = recall(args.query, index, args.candidates,
                   include_archive=getattr(args, "include_archive", False),
                   include_private=getattr(args, "include_private", False))
    if not cands:
        result = {"query": args.query, "jev": {"used": False, "reason": "本地召回为空"},
                  "candidates": 0, "results": []}
    else:
        retrieval_cfg = load_retrieval_config()
        has_private = any(c.get("tier") == "private" for c in cands)
        if has_private and not retrieval_cfg.get("allow_private_to_remote_reranker", False):
            answers = None
            meta = {"used": False,
                    "reason": "命中 private 分层内容，按隐私策略仅本地召回（不外发远程 API）",
                    "input_tokens": 0, "questions": 0, "latency_ms": 0, "cost_usd": 0.0}
        else:
            answers, meta = jev_decide(args.query, cands, cfg, mock=args.mock,
                                       health=health)
        if answers is None:
            kept = cands[:args.topk]
            p_by_id = {}
        else:
            p_by_id = {a["id"]: a["p"] for a in answers}
            kept = [c for c in cands if p_by_id.get(c["cid"], 0) >= args.threshold]
            kept.sort(key=lambda c: -p_by_id[c["cid"]])
            kept = kept[:args.topk]
            if not kept:
                kept = cands[:args.topk]
                meta["note"] = "无 chunk 过阈值，回退本地 top-k（由大模型自行判断）"
        result = {
            "query": args.query,
            "jev": meta,
            "candidates": len(cands),
            "results": [{"file": c["file"], "heading": c["heading"],
                         "p": round(p_by_id.get(c.get("cid"), 0), 3),
                         "tokens": c["tokens"], "text": c["text"]} for c in kept],
        }
        cand_tok = sum(c["tokens"] for c in cands)
        kept_tok = sum(c["tokens"] for c in kept)
        llm_price = float(cfg["JEVC_LLM_PRICE"])
        result["cost"] = {
            "jev_usd": round(meta["cost_usd"], 6),
            "kept_tokens": kept_tok, "recall_tokens": cand_tok,
            "naive_llm_usd": round(cand_tok / 1e6 * llm_price, 6),
            "actual_llm_usd": round(kept_tok / 1e6 * llm_price, 6),
            "saved_pct": round((1 - (kept_tok / 1e6 * llm_price + meta["cost_usd"])
                                / max(cand_tok / 1e6 * llm_price, 1e-9)) * 100),
        }

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return
    j = result["jev"]
    print(f"\n=== {args.query}")
    if j.get("used"):
        print(f"Jev 粗筛：{j['questions']} 题 / {j['input_tokens']} tok / "
              f"{j['latency_ms']}ms / ${j['cost_usd']:.5f}")
    else:
        print(f"[降级] 未使用 Jev：{j.get('reason')}")
        print("→ 已回退本地召回 top-k，请由大模型自行判断相关性")
    if result.get("note") or j.get("note"):
        print(f"注：{result.get('note') or j.get('note')}")
    for r in result["results"]:
        print(f"\n--- {r['file']}  #{r['heading']}  (p={r['p']}, {r['tokens']} tok)")
        print(r["text"][:600] + ("…" if len(r["text"]) > 600 else ""))
    if result.get("cost"):
        c = result["cost"]
        print(f"\n=== 成本：实际 ${c['actual_llm_usd']:.5f} + Jev ${c['jev_usd']:.5f}"
              f" vs 不筛 ${c['naive_llm_usd']:.5f}（省 {c['saved_pct']}%）"
              f"，上下文 {c['recall_tokens']} → {c['kept_tokens']} tok")

# ---------------- probe：体检 Jev 好不好用 ----------------

FALLBACK_PROBE_QUERIES = [
    "working rules",
    "knowledge base",
    "retrieval fallback",
    "preferences",
]


def _build_probe_queries(index):
    probes = []
    seen_files = set()
    for chunk in index:
        if chunk.get("tier", "primary") != "primary":
            continue
        rel = chunk.get("file", "")
        if not rel or rel in seen_files:
            continue
        seen_files.add(rel)
        label = (chunk.get("aliases") or [None])[0] or chunk.get("title") or os.path.splitext(os.path.basename(rel))[0]
        if label and len(label.strip()) >= 2:
            probes.append(label.strip())
        if len(probes) >= 4:
            break
    for q in FALLBACK_PROBE_QUERIES:
        if len(probes) >= 4:
            break
        if q not in probes:
            probes.append(q)
    return probes


def cmd_probe(args):
    cfg = load_cfg()
    health = load_health()
    if not cfg.get("JEVC_API_KEY"):
        print("未配置 JEVC_API_KEY（环境变量或 ~/.config/jev/env），"
              "现在只能走降级路径。")
        return
    health["disabled_until"] = None
    ensure_fresh()
    index = load_index()
    probe_queries = _build_probe_queries(index)
    rows, ok = [], 0
    for q in probe_queries:
        cands = recall(q, index, args.candidates)
        ans, meta = jev_decide(q, cands, cfg, health=health)
        hit = bool(ans) and max((a["p"] for a in ans), default=0) >= args.threshold
        ok += 1 if (meta["used"] and hit) else 0
        top = None
        if ans:
            best = max(ans, key=lambda a: a["p"])
            top = next((c for c in cands if c["cid"] == best["id"]), None)
        rows.append({"query": q, "used": meta["used"], "reason": meta.get("reason"),
                     "latency_ms": meta.get("latency_ms"),
                     "top_p": round(max((a["p"] for a in ans), default=0), 3) if ans else None,
                     "top_file": top["file"] if top else None})
        print(json.dumps(rows[-1], ensure_ascii=False))
    verdict = ("好用" if ok == len(probe_queries) else
               "部分可用" if ok else "不好用")
    print(f"\n体检结论：{verdict}（{ok}/{len(probe_queries)} 题成功命中）")
    print(f"健康状态：{HEALTH_PATH}")
    print("判定规则：探针全部失败或熔断生效 → 日常查询自动降级为大模型直读。")

# ---------------- status / triage ----------------

def cmd_status(_):
    idx = json.load(open(INDEX_META, encoding="utf-8")) if os.path.exists(INDEX_META) else {}
    h = load_health()
    cfg = load_cfg()
    print(f"索引：{idx.get('chunks', '未建')} chunk / {idx.get('files', '?')} 篇 / "
          f"{idx.get('tokens', '?')} tok / 建于 {idx.get('built_at', '?')}")
    if isinstance(idx.get("tiers"), dict):
        tiers = idx["tiers"]
        print(f"分层：primary {tiers.get('primary', 0)} / "
              f"private {tiers.get('private', 0)} / "
              f"low_priority {tiers.get('low_priority', 0)} / "
              f"archive {tiers.get('archive', 0)}")
    print(f"索引签名：{idx.get('signature', '?')}")
    print(f"Jev：{'已配置 key' if cfg.get('JEVC_API_KEY') else '未配置 key'}，"
          f"base={cfg['JEVC_BASE_URL']}")
    if breaker_active(h):
        print(f"  熔断中，{(h['disabled_until'] - time.time()) / 3600:.1f}h 后重试"
              f"（连续失败 {h['consecutive_failures']} 次）")
    else:
        print(f"  可用，连续失败 {h.get('consecutive_failures', 0)} 次，"
              f"最近成功 {h.get('last_ok') or '无记录'}")

def cmd_triage(args):
    cfg = load_cfg()
    text = open(args.file, encoding="utf-8", errors="replace").read()
    if args.mock or not cfg.get("JEVC_API_KEY") or breaker_active(load_health()):
        toks = set(tokenize(text))
        best = max(CATEGORIES, key=lambda c: len(toks & set(tokenize(c))))
        print(f"[降级] 词面建议归档 kb/{best}/；接上 Jev 后判断更准。")
        return
    questions = {
        "keep": {"type": "noul",
                 "instructions": "这段笔记对长期知识库有留存价值（非草稿、非临时、非重复）。"},
        "cat": {"type": "choice",
                "instructions": "该笔记最适合归入哪个目录？",
                "criteria": {
                    "tech": "技术知识：工具、配置、排障、方案",
                    "projects": "具体项目的事实、状态与细节",
                    "career": "职业、创业、商务与薪资",
                    "life": "生活、学习与个人事务",
                }},
    }
    h = load_health()
    try:
        resp = _jev_request(text[:2000], questions, cfg["JEVC_API_KEY"],
                            cfg["JEVC_BASE_URL"])
        note_ok(h, 0)
        print(json.dumps(resp, ensure_ascii=False, indent=1)[:900])
    except Exception as e:
        note_fail(h, e)
        print(f"[降级] Jev 调用失败（{type(e).__name__}），改用词面判断。")

def main():
    ap = argparse.ArgumentParser(description="第二大脑检索（Jev 粗筛 + 自动降级）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    bp = sub.add_parser("build")
    bp.add_argument("--if-changed", action="store_true", help="无变动时直接跳过")
    bp.add_argument("--force", action="store_true")
    qp = sub.add_parser("query")
    qp.add_argument("query")
    qp.add_argument("--topk", type=int, default=TOPK)
    qp.add_argument("--candidates", type=int, default=TOP_CANDIDATES)
    qp.add_argument("--threshold", type=float, default=THRESHOLD)
    qp.add_argument("--mock", action="store_true")
    qp.add_argument("--json", action="store_true")
    qp.add_argument("--include-archive", action="store_true", help="Include archive and low_priority tiers")
    qp.add_argument("--include-private", action="store_true", help="Include private/personal tier")
    rp = sub.add_parser("rules", help="Find approved working rules locally")
    rp.add_argument("query")
    rp.add_argument("--topk", type=int, default=3)
    pp = sub.add_parser("probe")
    pp.add_argument("--candidates", type=int, default=TOP_CANDIDATES)
    pp.add_argument("--threshold", type=float, default=THRESHOLD)
    tp = sub.add_parser("triage")
    tp.add_argument("file")
    tp.add_argument("--mock", action="store_true")
    sub.add_parser("status")
    args = ap.parse_args()
    {"build": cmd_build, "query": cmd_query, "rules": cmd_rules, "probe": cmd_probe,
     "triage": cmd_triage, "status": cmd_status}[args.cmd](args)

if __name__ == "__main__":
    main()
