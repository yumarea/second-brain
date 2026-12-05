#!/usr/bin/env python3
"""Measure frozen KB source retrieval; never equate source hits with answer accuracy."""

import argparse
import contextlib
import datetime as dt
import hashlib
import io
import json
from pathlib import Path
import re
import time
from zoneinfo import ZoneInfo

from brain_paths import resolve_data_dir, resolve_engine_dir
import jev_recall

ENGINE_ROOT = Path(resolve_engine_dir())
DATA_ROOT = Path(resolve_data_dir())
_PRIVATE_SUITE = DATA_ROOT / 'private/evals/kb-retrieval-v1.json'
_DATA_SUITE = DATA_ROOT / 'tools/evals/kb-retrieval-v1.json'
DEFAULT_SUITE = (
    _PRIVATE_SUITE if _PRIVATE_SUITE.exists()
    else _DATA_SUITE if _DATA_SUITE.exists()
    else (ENGINE_ROOT / 'examples/eval-sample.json')
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load_suite(path):
    suite = json.loads(path.read_text())
    if suite.get('schema_version') != 1 or not suite.get('questions'):
        raise ValueError('Expected a nonempty version-1 question suite')
    ids = set()
    for question in suite['questions']:
        if not question.get('id') or question['id'] in ids:
            raise ValueError('Question IDs must be nonempty and unique')
        ids.add(question['id'])
        if not question.get('query') or not question.get('acceptable_sources'):
            raise ValueError('Each question needs a query and acceptable sources')
        for source in question['acceptable_sources']:
            rel = Path(source['file'])
            if rel.is_absolute() or '..' in rel.parts or rel.parts[0] == '_meta':
                raise ValueError('Gold sources must be indexed KB-relative paths')
            re.compile(source['heading_pattern'])
        for pattern in question.get('evidence_patterns', []):
            re.compile(pattern)
    return suite


def source_matches(chunk, source):
    return chunk['file'] == source['file'] and re.search(source['heading_pattern'], chunk['heading']) is not None


def assess(question, results, topk):
    selected = results[:topk]
    qualified = [(rank, chunk) for rank, chunk in enumerate(selected, 1)
                 if any(source_matches(chunk, source) for source in question['acceptable_sources'])]
    evidence = '\n'.join(chunk.get('text', '') for _, chunk in qualified)
    patterns = question.get('evidence_patterns', [])
    covered = [pattern for pattern in patterns if re.search(pattern, evidence, re.I)]
    return {
        'source_hit': bool(qualified),
        'first_source_rank': qualified[0][0] if qualified else None,
        'evidence_anchors_found': covered,
        'evidence_anchors_missing': [pattern for pattern in patterns if pattern not in covered],
        'all_evidence_anchors_found': bool(qualified) and bool(patterns) and len(covered) == len(patterns),
    }


def run_local(question, index, topk):
    return jev_recall.recall(question['query'], index, topk)


def run_live(question, topk):
    output = io.StringIO()
    args = argparse.Namespace(query=question['query'], candidates=jev_recall.TOP_CANDIDATES,
                              topk=topk, threshold=jev_recall.THRESHOLD, mock=False, json=True,
                              include_archive=False)
    with contextlib.redirect_stdout(output):
        jev_recall.cmd_query(args)
    result = json.loads(output.getvalue())
    return result['results'], result['jev']


def evaluate(suite, index, mode, topk):
    rows = []
    for question in suite['questions']:
        started = time.perf_counter()
        candidates = run_local(question, index, max(topk, jev_recall.TOP_CANDIDATES))
        if mode == 'local':
            results = candidates[:topk]
            provider = {'used': False, 'reason': 'offline local recall; Jev not called'}
        else:
            results, provider = run_live(question, topk)
        row = {'id': question['id'], 'category': question.get('category', 'general'), 'query': question['query'],
               **assess(question, results, topk),
               'candidate_source_hit': assess(question, candidates, len(candidates))['source_hit'],
               'candidate_first_source_rank': assess(question, candidates, len(candidates))['first_source_rank'],
               'latency_ms': round((time.perf_counter() - started) * 1000, 2),
               'provider': provider,
               'results': [{'file': c['file'], 'heading': c['heading'],
                            'text_sha256': digest(c.get('text', '').encode())} for c in results[:topk]]}
        rows.append(row)
    source_hits = sum(row['source_hit'] for row in rows)
    return {'topk': topk, 'questions': len(rows), 'source_hits': source_hits,
            'source_hit_rate': source_hits / len(rows),
            'mean_reciprocal_rank': sum(1 / row['first_source_rank'] if row['first_source_rank'] else 0 for row in rows) / len(rows),
            'all_evidence_anchor_hits': sum(row['all_evidence_anchors_found'] for row in rows),
            'candidate_source_hits': sum(row['candidate_source_hit'] for row in rows),
            'jev_used_count': sum(row['provider'].get('used', False) for row in rows),
            'answer_accuracy': None, 'rows': rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--suite', type=Path, default=DEFAULT_SUITE)
    parser.add_argument('--mode', choices=('local', 'live'), default='local', help='live uses the configured Jev service and updates its normal health record')
    parser.add_argument('--index', type=Path, help='frozen index snapshot; local mode only')
    parser.add_argument('--output', type=Path, required=True, help='JSON report outside the searchable KB content')
    parser.add_argument('--topk', type=int, default=5)
    parser.add_argument('--enforce-target', action='store_true', help='exit 1 if the suite source-hit target is not met')
    args = parser.parse_args()
    if args.topk < 1 or (args.mode == 'live' and args.index):
        parser.error('topk must be positive; live mode cannot use a frozen index')
    output = args.output.resolve()
    kb = Path(jev_recall.KB_DIR).resolve()
    if output.is_relative_to(kb) and not output.is_relative_to(kb / '_meta'):
        parser.error('Write reports outside indexed content to avoid evaluation leakage')
    suite = load_suite(args.suite)
    if args.index:
        index_bytes = args.index.read_bytes()
    else:
        with contextlib.redirect_stdout(io.StringIO()):
            jev_recall.ensure_fresh()
        index_bytes = Path(jev_recall.INDEX_PATH).read_bytes()
    index = json.loads(index_bytes)
    if not isinstance(index, list) or any(not all(k in c for k in ('file', 'heading', 'text')) for c in index):
        raise ValueError('Invalid index snapshot')
    result = evaluate(suite, index, args.mode, args.topk)
    final_index_bytes = Path(jev_recall.INDEX_PATH).read_bytes() if args.mode == 'live' else index_bytes
    corpus_changed = digest(final_index_bytes) != digest(index_bytes)
    target = suite['target_source_hits_at_5']
    target_met = result['source_hits'] >= target if args.topk == 5 else None
    result.update(schema_version=1, suite_id=suite['id'], mode=args.mode,
                  measured_at=dt.datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
                  suite_sha256=digest(args.suite.read_bytes()),
                  evaluator_code_sha256=digest(Path(__file__).read_bytes()),
                  retrieval_code_sha256=digest(Path(jev_recall.__file__).read_bytes()),
                  index_sha256=digest(index_bytes), indexed_documents=len({c['file'] for c in index}),
                  index_sha256_after=digest(final_index_bytes), corpus_changed_during_run=corpus_changed,
                  indexed_chunks=len(index), target_source_hits_at_5=target, target_met=target_met,
                  boundary='Source/heading hits and lexical evidence anchors only; metadata-only source hits are possible. No answer generation or correctness validation. Local excludes Jev; live records actual Jev/fallback outcomes.')
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({k: result[k] for k in ('mode', 'questions', 'source_hits', 'all_evidence_anchor_hits', 'jev_used_count', 'target_met')}, ensure_ascii=False))
    if corpus_changed:
        return 2
    return 1 if args.enforce_target and target_met is not True else 0


if __name__ == '__main__':
    raise SystemExit(main())
