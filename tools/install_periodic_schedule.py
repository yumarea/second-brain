#!/usr/bin/env python3
"""Install portable macOS schedules when Codex app automations are absent."""

import argparse
import datetime as dt
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import re

from brain_paths import resolve_data_dir, resolve_engine_dir
from periodic_config import NAMES, TIMES, ZONE


ENGINE_ROOT = Path(resolve_engine_dir())
DATA_ROOT = Path(resolve_data_dir())
DEFAULT_LABEL_PREFIX = os.environ.get("BRAIN_LAUNCHD_PREFIX", "com.local.second-brain")


def app_automations() -> set[str]:
    base = Path.home() / ".codex" / "automations"
    found = set()
    for path in base.glob("*/automation.toml"):
        raw = path.read_text(encoding="utf-8", errors="replace")
        name = re.search(r'^name = "([^"]+)"', raw, re.M)
        status = re.search(r'^status = "([^"]+)"', raw, re.M)
        if name and status and status.group(1) == "ACTIVE":
            found.add(name.group(1))
    return found


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="show what would be installed")
    args = parser.parse_args()
    if sys.platform != "darwin":
        print("Portable scheduler installation currently supports macOS; use Codex app automations on this host.")
        return 0 if args.check else 2
    active = app_automations()
    agent_dir = Path.home() / "Library" / "LaunchAgents"
    missing = set(NAMES.values()) - active
    local_offset = dt.datetime.now().astimezone().utcoffset()
    shanghai_offset = dt.datetime.now(ZONE).utcoffset()
    if missing and local_offset != shanghai_offset:
        print("Set this Mac's time zone to Asia/Shanghai before installing local schedules.", file=sys.stderr)
        return 2

    codex = shutil.which("codex")
    if not codex:
        bundled = Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex")
        codex = str(bundled) if bundled.is_file() else None
    if missing and not codex:
        print("Codex CLI is unavailable. Install and sign in to Codex before enabling schedules.", file=sys.stderr)
        return 2

    for mode, name in NAMES.items():
        label = f"{DEFAULT_LABEL_PREFIX}-periodic-{mode}"
        path = agent_dir / f"{label}.plist"
        if name in active:
            print(f"{mode}: active Codex app automation; local fallback skipped")
            if path.exists() and not args.check:
                subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}", str(path)], check=False, capture_output=True)
                path.unlink()
            continue
        print(f"{mode}: install local Codex CLI schedule")
        if args.check:
            continue
        agent_dir.mkdir(parents=True, exist_ok=True)
        (DATA_ROOT / "logs").mkdir(parents=True, exist_ok=True)
        job = {
            "Label": label,
            "ProgramArguments": [sys.executable, str(ENGINE_ROOT / "tools" / "run_periodic.py"), mode],
            "StartCalendarInterval": TIMES[mode],
            "RunAtLoad": True,
            "EnvironmentVariables": {
                "BRAIN_CODEX_CLI": codex,
                "BRAIN_ENGINE_DIR": str(ENGINE_ROOT),
                "BRAIN_DATA_DIR": str(DATA_ROOT),
                "PATH": "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
            },
            "StandardOutPath": str(DATA_ROOT / "logs" / f"periodic-{mode}.stdout.log"),
            "StandardErrorPath": str(DATA_ROOT / "logs" / f"periodic-{mode}.stderr.log"),
        }
        with path.open("wb") as stream:
            plistlib.dump(job, stream)
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}", str(path)], check=False, capture_output=True)
        result = subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(path)], check=False, capture_output=True, text=True)
        if result.returncode:
            print(f"Failed to enable {mode}: {result.stderr.strip()}", file=sys.stderr)
            return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
