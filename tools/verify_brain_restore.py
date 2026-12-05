#!/usr/bin/env python3
"""Create and verify a private, same-machine KB restore rehearsal."""

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib

from brain_paths import resolve_data_dir, resolve_engine_dir

SKILLS = ("about-me", "kb-recall", "brain-curator", "knowledge-capture")
STATES = ("curation-state.json", "periodic-review-state.json")
CARD_NAMES = ("第二大脑每日整理", "第二大脑每周精炼", "第二大脑每月精炼",
              "第二大脑每季度精炼", "第二大脑每年精炼")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def _stage_file(files, root, path):
    if path.is_file():
        files.append((path, path.relative_to(root)))


def selected_files(data_root, engine_root):
    items = []
    for area_name in ("kb", "private/personal"):
        scan_dir = data_root / area_name
        if scan_dir.is_dir():
            for directory, dirs, names in os.walk(scan_dir, followlinks=False):
                dirs[:] = sorted(d for d in dirs if d not in ("_inbox", "_raw")
                                 and not (Path(directory) / d).is_symlink()
                                 and not (Path(directory) == data_root / 'kb/_meta' and d == 'restore'))
                for name in sorted(names):
                    if name.endswith(".md"):
                        p = Path(directory) / name
                        items.append((p, p.relative_to(data_root)))

    for optional_name in ("brain.config.json", "README.md", "install.sh"):
        p = data_root / optional_name
        if p.is_file():
            items.append((p, Path(optional_name)))
        elif (engine_root / optional_name).is_file():
            items.append((engine_root / optional_name, Path(optional_name)))

    for p in sorted((engine_root / "tools").iterdir()):
        if p.suffix in (".py", ".sh") and p.name != "set_jev_key.sh":
            items.append((p, Path("tools") / p.name))

    for eval_dir in (data_root / "private/evals", data_root / "tools/evals", engine_root / "examples"):
        if eval_dir.is_dir():
            for p in sorted(eval_dir.glob("*.json")) + sorted(eval_dir.glob("*.md")):
                rel_base = data_root if eval_dir.is_relative_to(data_root) else engine_root
                items.append((p, p.relative_to(rel_base)))

    for skill in SKILLS:
        priv_skill = data_root / "private" / skill / "SKILL.md"
        data_skill = data_root / "skills" / skill / "SKILL.md"
        engine_skill = engine_root / "skills" / skill / "SKILL.md"
        src = priv_skill if priv_skill.is_file() else data_skill if data_skill.is_file() else engine_skill
        if src.is_file():
            rel = src.relative_to(data_root) if src.is_relative_to(data_root) else Path("skills") / skill / "SKILL.md"
            items.append((src, rel))

    for name in STATES:
        p = data_root / ".brain-cache" / name
        if p.is_file():
            items.append((p, Path(".brain-cache") / name))

    dedup = {}
    for src, rel in items:
        dedup.setdefault(rel, src)
    return [(dedup[rel], rel) for rel in sorted(dedup)]


def app_inventory(directory):
    cards = []
    if not directory.is_dir():
        return cards
    for path in sorted(directory.glob("*/automation.toml")):
        if path.is_symlink() or path.parent.is_symlink():
            continue
        data = tomllib.loads(path.read_text())
        if data.get("name") in CARD_NAMES:
            cards.append({key: data.get(key) for key in ("name", "status", "rrule")})
    return cards


def excluded_markdown(root):
    paths = []
    for area in ('kb/_inbox', 'kb/_raw'):
        target = root / area
        if not target.is_dir():
            continue
        for directory, dirs, names in os.walk(target, followlinks=False):
            dirs[:] = [d for d in dirs if not (Path(directory) / d).is_symlink()]
            paths.extend(str((Path(directory) / name).relative_to(root))
                         for name in names if name.endswith('.md'))
    return sorted(paths)


OFFLINE_RUNNER = r'''
import json, os, pathlib, runpy, sys, sysconfig
root = pathlib.Path(sys.argv[1]).resolve()
suite = sys.argv[2]
os.environ['BRAIN_DATA_DIR'] = str(root)
os.environ['BRAIN_ROOT'] = str(root)
os.environ['BRAIN_ENGINE_DIR'] = str(root)
os.environ['HOME'] = str(root / '.restore-home')
sys.path.insert(0, str(root / 'tools'))
runtime = [pathlib.Path(p).resolve() for p in (sys.base_prefix, sysconfig.get_path('stdlib'),
           '/usr/share/zoneinfo', '/var/db/timezone/zoneinfo')]
opened, blocked = set(), []
def audit(event, args):
    if event.startswith('socket.') or event in ('subprocess.Popen', 'os.system'):
        blocked.append({'event': event})
        raise RuntimeError('Network and subprocess use forbidden during offline restore verification')
    if event != 'open' or not isinstance(args[0], (str, bytes, os.PathLike)):
        return
    path = pathlib.Path(os.fsdecode(args[0])).resolve()
    mode, flags = args[1:3]
    write = (isinstance(mode, str) and any(x in mode for x in 'wax+')) or (isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC))
    permitted = path.is_relative_to(root) or (not write and any(path.is_relative_to(p) for p in runtime))
    if not permitted:
        blocked.append({'event': event, 'path': str(path), 'write': bool(write)})
        raise RuntimeError('Read/write outside isolated restore or Python runtime: ' + str(path))
    opened.add(str(path))
sys.addaudithook(audit)
import jev_recall
assert pathlib.Path(jev_recall.BRAIN).resolve() == root, 'Retriever ignored BRAIN_DATA_DIR'
assert pathlib.Path(jev_recall.INDEX_PATH).resolve().is_relative_to(root)
output = root / '.brain-cache/restore-evaluation.json'
sys.argv = ['evaluate_kb_retrieval.py', '--mode', 'local', '--suite', suite, '--output', str(output)]
exit_code = 0
try:
    runpy.run_path(str(root / 'tools/evaluate_kb_retrieval.py'), run_name='__main__')
except SystemExit as exc:
    exit_code = exc.code or 0
finally:
    (root / '.brain-cache/restore-access.json').write_text(json.dumps({
        'root': str(root), 'retrieval_module': str(jev_recall.__file__),
        'index_path': str(jev_recall.INDEX_PATH), 'opened_files': sorted(opened),
        'blocked_events': blocked, 'network_allowed': False}, indent=2))
raise SystemExit(exit_code)
'''


def run(data_root, engine_root, destination, automation_dir, suite_rel):
    data_root = data_root.resolve()
    engine_root = engine_root.resolve()
    destination = destination.resolve()
    if destination.is_relative_to(data_root) or destination.is_relative_to(engine_root):
        raise ValueError("Private destination must be separate from source trees")
    destination.mkdir(parents=True, exist_ok=False, mode=0o700)
    os.chmod(destination, 0o700)
    snapshot, restored = destination / "snapshot", destination / "restored"
    items = selected_files(data_root, engine_root)
    manifest = []
    for source, relative in items:
        entry = {'path': str(relative), 'bytes': source.stat().st_size, 'sha256': sha(source)}
        target = snapshot / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        if sha(source) != entry['sha256'] or sha(target) != entry['sha256']:
            raise RuntimeError(f"Source changed during snapshot: {relative}")
        manifest.append(entry)
    cards = app_inventory(automation_dir)
    excluded_paths = excluded_markdown(data_root)
    write_json(destination / 'excluded-markdown.json', excluded_paths)
    write_json(destination / "automation-inventory.json", {'cards': cards})
    write_json(destination / "manifest.json", manifest)
    shutil.copytree(snapshot, restored)
    if any(sha(restored / item['path']) != item['sha256'] for item in manifest):
        raise RuntimeError("Snapshot-to-restore hash mismatch")
    environment = {key: value for key, value in os.environ.items()
                   if key in ("PATH", "LANG", "LC_ALL", "TZ", "SYSTEMROOT")}
    environment.update(HOME=str(restored / '.restore-home'),
                       BRAIN_DATA_DIR=str(restored), BRAIN_ROOT=str(restored),
                       BRAIN_ENGINE_DIR=str(restored), PYTHONDONTWRITEBYTECODE='1')
    (restored / '.restore-home').mkdir()
    suite_path = restored / suite_rel
    completed = subprocess.run([sys.executable, '-I', '-B', '-c', OFFLINE_RUNNER, str(restored), str(suite_path)],
                               cwd=restored, env=environment, capture_output=True, text=True, timeout=120)
    (destination / "offline-run.log").write_text(completed.stdout + completed.stderr)
    if completed.returncode:
        raise RuntimeError(f"Offline evaluation failed ({completed.returncode}); see {destination / 'offline-run.log'}")
    evaluation = json.loads((restored / '.brain-cache/restore-evaluation.json').read_text())
    access = json.loads((restored / '.brain-cache/restore-access.json').read_text())
    result = {
        'schema_version': 1, 'verified_at': dt.datetime.now(dt.timezone.utc).isoformat(),
        'data_root': str(data_root), 'engine_root': str(engine_root),
        'private_run_root': str(destination), 'file_count': len(manifest),
        'excluded_raw_or_inbox_markdown_count': len(excluded_paths),
        'automation_card_inventory_count': len(cards),
        'blocked_events': access['blocked_events'],
        'offline_evaluation': {key: evaluation[key] for key in (
            'questions', 'source_hits', 'all_evidence_anchor_hits', 'indexed_documents',
            'indexed_chunks', 'jev_used_count', 'target_met', 'answer_accuracy')},
        'manifest_sha256': sha(destination / 'manifest.json'),
    }
    write_json(destination / "result.json", result)
    return result


def main():
    data_root = Path(resolve_data_dir())
    default_suite_rel = (
        'private/evals/kb-retrieval-v1.json'
        if (data_root / 'private/evals/kb-retrieval-v1.json').exists()
        else 'tools/evals/kb-retrieval-v1.json'
    )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=data_root)
    parser.add_argument('--engine', type=Path, default=Path(resolve_engine_dir()))
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument('--suite-rel', default=default_suite_rel)
    parser.add_argument('--automation-dir', type=Path, default=Path.home() / '.codex/automations')
    args = parser.parse_args()
    print(json.dumps(run(args.source, args.engine, args.destination, args.automation_dir, args.suite_rel), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
