#!/usr/bin/env python3
"""jev_eval.py — Live Jev vs. local top-k comparison using an evaluation suite JSON."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

from brain_paths import resolve_data_dir, resolve_engine_dir
import jev_recall as jr


ENGINE_ROOT = Path(resolve_engine_dir())
DATA_ROOT = Path(resolve_data_dir())
_PRIVATE_SUITE = DATA_ROOT / "private/evals/kb-retrieval-v1.json"
_DATA_SUITE = DATA_ROOT / "tools/evals/kb-retrieval-v1.json"
DEFAULT_SUITE = (
    _PRIVATE_SUITE if _PRIVATE_SUITE.exists()
    else _DATA_SUITE if _DATA_SUITE.exists()
    else (ENGINE_ROOT / "examples/eval-sample.json")
)
SCRIPT = Path(__file__).resolve().parent / "jev_recall.py"


def local_baseline(query, acceptable_files, candidates, topk):
    jr.ensure_fresh()
    index = jr.load_index()
    cands = jr.recall(query, index, candidates)
    rank = next((i for i, c in enumerate(cands, 1) if c["file"] in acceptable_files), None)
    return rank, sum(c["tokens"] for c in cands[:topk])


def run_query(query, topk, candidates):
    r = subprocess.run(
        [sys.executable, str(SCRIPT), "query", query, "--json",
         "--topk", str(topk), "--candidates", str(candidates)],
        capture_output=True, text=True, cwd=str(ENGINE_ROOT))
    if not r.stdout.strip():
        raise RuntimeError("query returned empty output: " + (r.stderr or "")[:300])
    return json.loads(r.stdout)


def pct(part, whole):
    return round((1 - part / whole) * 100, 1) if whole else 0.0


def main():
    ap = argparse.ArgumentParser(description="Compare live Jev screening against local top-k baseline")
    ap.add_argument("--suite", type=Path, default=DEFAULT_SUITE)
    ap.add_argument("--topk", type=int, default=5)
    ap.add_argument("--candidates", type=int, default=jr.TOP_CANDIDATES)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    suite = json.loads(args.suite.read_text(encoding="utf-8"))
    questions = suite["questions"]
    price = float(jr.load_cfg()["JEVC_LLM_PRICE"])
    rows = []
    used = hit1 = returned = loc_hit1 = loc_returned = 0
    lat = []
    all_tok = local_tok = kept_tok = 0
    jev_cost = 0.0
    for q in questions:
        query = q["query"]
        expect_files = {s["file"] for s in q["acceptable_sources"]}
        d = run_query(query, args.topk, args.candidates)
        jev = d.get("jev", {})
        cost = d.get("cost", {}) or {}
        files = [x["file"] for x in d.get("results", [])]
        rank = next((i + 1 for i, f in enumerate(files) if f in expect_files), None)
        lb, lt = local_baseline(query, expect_files, args.candidates, args.topk)
        used += 1 if jev.get("used") else 0
        hit1 += 1 if rank == 1 else 0
        returned += 1 if rank else 0
        loc_hit1 += 1 if lb == 1 else 0
        loc_returned += 1 if (lb and lb <= args.topk) else 0
        lat.append(jev.get("latency_ms") or 0)
        all_tok += cost.get("recall_tokens", 0)
        kept_tok += cost.get("kept_tokens", 0)
        local_tok += lt
        jev_cost += cost.get("jev_usd", 0.0)
        rows.append({"id": q["id"], "query": query, "expect": sorted(expect_files),
                     "used": bool(jev.get("used")), "rank": rank, "local_rank": lb, "topk": args.topk,
                     "latency_ms": jev.get("latency_ms"), "kept_tokens": cost.get("kept_tokens"),
                     "local_topk_tokens": lt, "all_tokens": cost.get("recall_tokens"),
                     "reason": jev.get("reason")})

    n = len(questions)
    llm_kept = kept_tok / 1e6 * price
    llm_local = local_tok / 1e6 * price
    llm_all = all_tok / 1e6 * price
    total = llm_kept + jev_cost
    summary = {"suite": str(args.suite), "n": n, "topk": args.topk, "used": used,
               "returned_hit": f"{returned}/{n}", "hit1": f"{hit1}/{n}",
               "local_returned_hit": f"{loc_returned}/{n}", "local_hit1": f"{loc_hit1}/{n}",
               "avg_jev_latency_ms": round(sum(lat) / max(used, 1)),
               "all_tokens": all_tok, "local_topk_tokens": local_tok, "kept_tokens": kept_tok,
               "cut_vs_all_pct": pct(kept_tok, all_tok),
               "cut_vs_local_pct": pct(kept_tok, local_tok),
               "llm_all_usd": round(llm_all, 6), "llm_local_usd": round(llm_local, 6),
               "llm_kept_usd": round(llm_kept, 6), "jev_usd": round(jev_cost, 6),
               "total_usd": round(total, 6),
               "saved_vs_all_pct": round((1 - total / llm_all) * 100, 1) if llm_all else 0.0,
               "saved_vs_local_pct": round((1 - total / llm_local) * 100, 1) if llm_local else 0.0}
    if args.json:
        print(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=1))
    else:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if (used == n and returned == n) else 1


if __name__ == "__main__":
    sys.exit(main())
