#!/usr/bin/env python3
"""distill.py — 从历史会话抽取「用户的原始语料」，供 AI 蒸馏人格画像。"""
import argparse, glob, json, os, re, shutil, subprocess, sys
from collections import Counter

from brain_paths import resolve_data_dir

NOISE_PATTERNS = [
    r"^<",
    r"^Current runtime context",
    r"^Background subagent",
    r"^Its closing message",
    r"^background job .* finished|^background job .* started",
    r"^\w+@\w+.*[%$#] ",
    r"^# AGENTS\.md instructions",
    r"^You are ",
    r"^\[System", r"^\[system",
    r"^PLEASE IMPLEMENT",
    r"^The user is (asking|working)",
    r"^\s*$",
]

def is_noise(text: str) -> bool:
    return any(re.search(p, text) for p in NOISE_PATTERNS)

MASK = "<REDACTED>"
URL_CRED_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.\-]*://)([^\s:/@]{1,64}):[^\s/@]{1,256}@")
SECRET_WORD = (r"pass(?:word|wd)?|pwd|secret|token|api[_-]?key|access[_-]?key"
               r"|client[_-]?secret|private[_-]?key|credentials?")
SECRET_KEY_NAME = rf"[A-Za-z0-9_.\-]*(?:{SECRET_WORD})[A-Za-z0-9_.\-]*"
SECRET_KV_RE = re.compile(
    rf"(?i)({SECRET_KEY_NAME})"
    r"(\s*(?:[:=]{1,2}|=>)\s*)"
    r"(['\"]?)([^\s'\"`,;)\]}]{4,})\3"
)
TOKEN_RES = [
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"\bglpat-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
]
MASK_GLUED_RE = re.compile(re.escape(MASK) + r"(?=[)\]}，。、])")

def redact(text: str):
    n = 0
    text, k = URL_CRED_RE.subn(r"\1\2@", text)
    n += k
    text, k = SECRET_KV_RE.subn(lambda m: f"{m.group(1)}{m.group(2)}{MASK}", text)
    n += k
    for rx in TOKEN_RES:
        text, k = rx.subn(MASK, text)
        n += k
    text = MASK_GLUED_RE.sub(MASK + " ", text)
    return text, n

SECRET_WORD_RE = re.compile(rf"(?i)(?:{SECRET_WORD})|私钥|口令|密钥|密码")
HIGH_ENTROPY_RE = re.compile(r"[A-Za-z0-9+/_\-]{28,}")

def still_risky(text: str) -> bool:
    if MASK in text:
        text = text.replace(MASK, "")
    if not SECRET_WORD_RE.search(text):
        return False
    for tok in HIGH_ENTROPY_RE.findall(text):
        if re.search(r"\d", tok) and re.search(r"[A-Za-z]", tok):
            return True
    return False

def extract_codex(path):
    out = []
    try:
        for line in open(path, encoding="utf-8", errors="replace"):
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("type") == "response_item":
                p = d.get("payload", {})
                if p.get("type") == "message" and p.get("role") == "user":
                    for c in p.get("content", []) or []:
                        t = (c.get("text") or "").strip()
                        if t and not is_noise(t):
                            out.append(t)
    except Exception:
        pass
    return out

def extract_dsh(path):
    out = []
    try:
        if shutil.which("zstd"):
            raw = subprocess.run(["zstd", "-dc", path], capture_output=True).stdout
        else:
            import zstandard
            dctx = zstandard.ZstdDecompressor()
            with open(path, "rb") as f:
                raw = dctx.decompress(f.read())
        for line in raw.decode("utf-8", "replace").splitlines():
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("type") == "user/message":
                for c in d.get("data", {}).get("content", []) or []:
                    t = (c.get("text") or "").strip()
                    if t and not is_noise(t):
                        out.append(t)
    except Exception:
        pass
    return out

def extract_claude_projects(path):
    out = []
    try:
        for line in open(path, encoding="utf-8", errors="replace"):
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("type") == "user" and isinstance(d.get("message"), dict):
                m = d["message"]
                if m.get("role") == "user":
                    content = m.get("content", "")
                    if isinstance(content, list):
                        content = "\n".join(
                            c.get("text", "") for c in content
                            if isinstance(c, dict) and c.get("type") == "text")
                    t = str(content).strip()
                    if t and not is_noise(t):
                        out.append(t)
    except Exception:
        pass
    return out

def sanitize(lines):
    clean, n_redacted, n_dropped = [], 0, 0
    for t in lines:
        line, k = redact(t.replace("\n", " ").strip())
        n_redacted += k
        if still_risky(line):
            n_dropped += 1
        elif line:
            clean.append(line)
    return clean, n_redacted, n_dropped

def main():
    default_out = os.path.join(resolve_data_dir(), "private", "profile", "corpus.txt")
    ap = argparse.ArgumentParser(description="从历史会话抽取用户语料")
    ap.add_argument("--out", default=default_out)
    ap.add_argument("--max-lines", type=int, default=0, help="0=不限")
    args = ap.parse_args()

    home = os.path.expanduser("~")
    sources = []
    for pat in [f"{home}/.codex/sessions/**/*.jsonl",
                f"{home}/.codex/archived_sessions/*.jsonl"]:
        sources += glob.glob(pat, recursive=True)
    dsh_files = glob.glob(f"{home}/.dsh/sessions/*/*/session*.jsonl.zstd")
    by_session = {}
    for path in dsh_files:
        key = os.path.dirname(path)
        version = re.search(r"session\.v(\d+)\.jsonl\.zstd$", path)
        rank = int(version.group(1)) if version else 0
        if key not in by_session or rank > by_session[key][0]:
            by_session[key] = (rank, path)
    sources += [entry[1] for entry in by_session.values()]
    sources += glob.glob(f"{home}/.claude/projects/**/*.jsonl", recursive=True)

    corpus, src_counter = [], Counter()
    for path in sources:
        if path.endswith(".zstd"):
            lines = extract_dsh(path)
            src = "dsh"
        elif ".claude/" in path:
            lines = extract_claude_projects(path)
            src = "claude"
        else:
            lines = extract_codex(path)
            src = "codex"
        src_counter[src] += len(lines)
        corpus.extend(lines)

    seen, uniq = set(), []
    for t in corpus:
        k = t[:120]
        if k in seen:
            continue
        seen.add(k)
        uniq.append(t)
    if args.max_lines:
        uniq = uniq[: args.max_lines]

    clean, n_redacted, n_dropped = sanitize(uniq)

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write("# user corpus — 由 distill.py 生成\n")
        f.write(f"# sources: {dict(src_counter)}\n")
        f.write(f"# total {len(clean)} unique lines"
                f"（脱敏 {n_redacted} 处，丢弃高风险 {n_dropped} 行）\n\n")
        for line in clean:
            f.write(line + "\n")

    print(f"提取 {len(clean)} 条去重语料 -> {args.out}")
    print(f"脱敏 {n_redacted} 处，丢弃高风险 {n_dropped} 行")
    print("来源分布:", dict(src_counter))

if __name__ == "__main__":
    main()
