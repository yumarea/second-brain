#!/usr/bin/env python3
"""Run one local brain curation cycle through Codex CLI."""

import argparse
import datetime as dt
import fcntl
import os
from pathlib import Path
import shutil
import subprocess
import sys

from brain_paths import resolve_data_dir, resolve_engine_dir
from periodic_config import MODES, ZONE, period_bounds


ENGINE_ROOT = Path(resolve_engine_dir())
ROOT = Path(resolve_data_dir())


def _skill_path(name: str) -> Path:
    data_skill = ROOT / "skills" / name / "SKILL.md"
    if data_skill.exists():
        return data_skill
    return ENGINE_ROOT / "skills" / name / "SKILL.md"


def period(mode: str, now: dt.datetime) -> str:
    start, end = period_bounds(mode, now)
    return (
        f"Refine the complete {mode} period from {start.isoformat()} (inclusive) "
        f"to {end.isoformat()} (exclusive), Asia/Shanghai."
    )


def prompt(mode: str, now: dt.datetime) -> str:
    capture_skill = _skill_path("knowledge-capture")
    curator_skill = _skill_path("brain-curator")
    weekly_step = ""
    if mode == "weekly":
        weekly_step = (
            f"Apply the 'Weekly candidates from user corrections' section of {curator_skill}. "
            "Write the '纠正提炼的候选规则' section in the same weekly review under kb/_meta/reviews/, "
            "and report candidate count and evidence coverage in the Chinese summary, including when none qualify. "
            "Keep all pending candidates out of active rules.\n"
        )
    return f"""Curate the second brain data repository at {ROOT} (engine at {ENGINE_ROOT}) at {now.astimezone(ZONE).isoformat()} Asia/Shanghai.
Read the repository instructions, {capture_skill}, and {curator_skill} first.
Only use approved local AI session logs (such as Codex and DeepSeek Harness). Respect any excluded directories or tools configured in brain.config.json.
{period(mode, now)}
For daily work, read complete new session logs and verify consequential results against project artifacts. Harness files may be versioned session.v4.jsonl.zstd. Use .brain-cache/curation-state.json for source watermarks and idempotency. Update useful kb notes and kb/_meta/index.md.
For weekly, monthly, quarterly, and yearly work, refine verified material from the completed period into kb/_meta/reviews/, update the index, and check .brain-cache/periodic-review-state.json before writing. Compare source fingerprints for the period: leave unchanged outputs alone on an identical rerun; when evidence changed, update the same period file and state entry in place. Propose skills only when repeated cross-task value, trigger, steps, boundaries, and verification evidence are clear.
{weekly_step}Distinguish plans from verified results and mark uncertainty. Deduplicate and redact secrets. Respect each source repository's confidentiality rules. Do not commit, push, publish, or message others.
Always print a Chinese summary to stdout after the run, including when there is no substantive change. Cover the completed period's verified work by project, new or updated knowledge and its file, current progress and next steps, pending and deferred sources with reasons, risks and evidence gaps, unimplemented user ideas, actual scan scope and counts, and files changed. Distinguish verified completion, ongoing work, plans, and owner decisions awaiting confirmation. When nothing changed, state the checked scope, unchanged conclusion, remaining work, and risks.
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=MODES)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    now = dt.datetime.now(ZONE)
    if args.dry_run:
        print(prompt(args.mode, now))
        return 0

    codex = os.environ.get("BRAIN_CODEX_CLI") or shutil.which("codex")
    if not codex:
        print("Codex CLI is unavailable; install and sign in to Codex first.", file=sys.stderr)
        return 2

    cache = ROOT / ".brain-cache"
    cache.mkdir(parents=True, exist_ok=True)
    with (cache / "periodic.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        log_dir = ROOT / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        with (log_dir / f"periodic-{args.mode}.log").open("a") as log:
            log.write(f"\n[{dt.datetime.now(ZONE).isoformat()}] start {args.mode}\n")
            log.flush()
            result = subprocess.run(
                [codex, "exec", "-C", str(ROOT), "-s", "workspace-write", "--approve-for-me", "--ephemeral", "-"],
                input=prompt(args.mode, now),
                text=True,
                stdout=log,
                stderr=subprocess.STDOUT,
                check=False,
            )
            log.write(f"[{dt.datetime.now(ZONE).isoformat()}] exit {result.returncode}\n")
            return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
