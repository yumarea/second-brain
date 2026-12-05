"""Behavior checks for context-aware recall and isolated index rebuilding."""
import argparse
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import jev_recall as recall


class RecallContextTests(unittest.TestCase):
    def test_metadata_reaches_body_chunks_and_fenced_headings_are_not_sections(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / 'note.md'
            p.write_text('---\naliases: [订单服务, order-service]\ntype: knowledge-card\n---\n# Order architecture\n\n## Current status\n' + 'Current documented decision. ' * 6 + '\n```python\n# A comment, not a section\nprint("example")\n```\n\n## Historical record\n' + 'Old state was recorded in an earlier revision. ' * 3)
            with patch.object(recall, 'KB_DIR', directory):
                chunks = recall.chunk_file(p)
        self.assertEqual({c['heading'] for c in chunks}, {'Current status', 'Historical record'})
        self.assertTrue(all('订单服务' in c['aliases'] for c in chunks))
        self.assertTrue(chunks[0]['current'])
        self.assertTrue(chunks[-1]['historical'])
        self.assertIn('# A comment', chunks[0]['text'])
        self.assertFalse(any('aliases:' in c['text'] for c in chunks))

    def test_chinese_alias_finds_an_english_body(self):
        index = [dict(file='projects/orders.md', heading='Current status', text='The order domain owns its records.', title='Order service', aliases=['订单服务'], current=True),
                 dict(file='projects/other.md', heading='Notes', text='Unrelated history about old services.', title='Other notes')]
        self.assertEqual(recall.recall('订单服务现在的情况', index, 1)[0]['file'], 'projects/orders.md')

    def test_current_intent_prefers_current_over_same_words_in_history(self):
        base = dict(file='projects/orders.md', text='Order service deployment requires verification.', title='Order service', aliases=['订单服务'])
        index = [dict(base, heading='Historical record', historical=True), dict(base, heading='Current status', current=True)]
        self.assertEqual(recall.recall('订单服务 current deployment', index, 1)[0]['heading'], 'Current status')
        self.assertEqual(recall.recall('订单服务 Historical record', index, 1)[0]['heading'], 'Historical record')

    def test_cjk_does_not_bridge_latin_or_punctuation(self):
        tokens = recall.tokenize('合同 OCR 页码，来源')
        self.assertIn('合同', tokens)
        self.assertIn('页码', tokens)
        self.assertNotIn('同页', tokens)
        self.assertNotIn('码来', tokens)

    def test_identifier_parts_and_topk_prefix_remain_consistent(self):
        self.assertIn('service', recall.tokenize('order-service'))
        index = [dict(file=f'notes/{i}.md', heading='Order', text=('order service ' * (i + 1))) for i in range(8)]
        self.assertEqual(recall.recall('order service', index, 3), recall.recall('order service', index, 8)[:3])

    def test_working_rules_only_return_approved_application_sections(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rules = root / recall.WORKING_RULES_DIR
            reviews = root / '_meta' / 'reviews'
            rules.mkdir(parents=True)
            reviews.mkdir(parents=True)
            for path, status in (
                (rules / 'approved.md', 'active'),
                (rules / 'draft.md', 'candidate'),
                (reviews / 'weekly.md', 'active'),
            ):
                path.write_text(
                    f'---\ntype: working-rule\nstatus: {status}\n'
                    'aliases: [讲稿备注]\n---\n# Speaker notes\n\n## Application\n\n'
                    'Compare the existing notes against the slide content before editing.\n\n'
                    '## Context and source\n\nThe context should stay out of the lookup output.\n',
                    encoding='utf-8',
                )
            output = io.StringIO()
            with patch.object(recall, 'KB_DIR', str(root)), contextlib.redirect_stdout(output):
                recall.cmd_rules(argparse.Namespace(query='讲稿备注', topk=3))

        results = json.loads(output.getvalue())['results']
        self.assertEqual([row['file'] for row in results], ['career/working-rules/approved.md'])
        self.assertEqual(results[0]['heading'], 'Application')
        self.assertNotIn('stay out', results[0]['text'])

    def test_old_schema_is_rebuilt_even_when_file_signature_is_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root / 'note.md').write_text('# Note\n' + 'Some enduring information. ' * 5)
            meta = root / '_meta'; meta.mkdir()
            index_path = meta / 'index.json'; index_meta = meta / 'meta.json'
            with patch.multiple(recall, KB_DIR=str(root), META_DIR=str(meta), INDEX_PATH=str(index_path), INDEX_META=str(index_meta)):
                index_path.write_text('[]')
                index_meta.write_text(json.dumps({'signature': recall.kb_signature(recall.scan_kb()), 'index_version': 1}))
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    self.assertTrue(recall.ensure_fresh())
                self.assertEqual(json.loads(index_meta.read_text())['index_version'], recall.INDEX_VERSION)
                self.assertTrue(json.loads(index_path.read_text()))
                self.assertFalse(recall.ensure_fresh())

    def test_reranker_receives_source_context_without_real_network(self):
        chunks = [dict(file='projects/orders.md', heading='Current status', title='Order service', current=True, text='Current source evidence. ' * 8)]
        captured = {}
        def provider(state, questions, key, base):
            captured.update(questions)
            return {}
        with patch.object(recall, '_jev_request', side_effect=provider), patch.object(recall, '_parse_answers', return_value=[{'id': 0, 'p': 0.9}]):
            _, meta = recall.jev_decide('order service', chunks, {'JEVC_API_KEY': 'test-not-a-real-key', 'JEVC_BASE_URL': 'https://example.invalid'})
        self.assertTrue(meta['used'])
        self.assertIn('projects/orders.md', captured['0']['instructions'])
        self.assertIn('Current status', captured['0']['instructions'])
        self.assertIn('Order service', captured['0']['instructions'])

    def test_archive_and_low_priority_excluded_from_default_bm25_pool(self):
        cfg = {
            'archive_paths': ['projects/legacy-dump/'],
            'low_priority_paths': ['tech/daily-briefs/'],
            'exclude_archive_from_default': True,
            'exclude_low_priority_from_default': True,
            'archive_weight': 0.3,
            'low_priority_weight': 0.45,
        }
        index = [
            dict(file='projects/legacy-dump/rule1.md', heading='Rule', tier='archive', text='workflow gate validation check ' * 4),
            dict(file='tech/daily-briefs/2026-11-26.md', heading='Brief', tier='low_priority', text='workflow gate validation check ' * 4),
            dict(file='projects/legacy-dump.md', heading='Current status', tier='primary', text='workflow gate validation summary', current=True),
        ]
        hits = recall.recall('workflow gate validation', index, 5, retrieval_cfg=cfg)
        self.assertEqual([h['file'] for h in hits], ['projects/legacy-dump.md'])

    def test_explicit_archive_mention_and_flag_unlock_archive_chunks(self):
        cfg = {
            'archive_paths': ['projects/legacy-dump/'],
            'low_priority_paths': ['tech/daily-briefs/'],
            'exclude_archive_from_default': True,
            'exclude_low_priority_from_default': True,
            'archive_weight': 0.3,
            'low_priority_weight': 0.45,
        }
        index = [
            dict(file='projects/legacy-dump/spec.md', heading='Spec', tier='archive', text='detailed legacy specification rules'),
            dict(file='tech/notes.md', heading='Notes', tier='primary', text='unrelated note content'),
        ]
        self.assertEqual(recall.recall('specification rules', index, 5, retrieval_cfg=cfg), [])
        by_mention = recall.recall('legacy-dump specification rules', index, 5, retrieval_cfg=cfg)
        self.assertEqual([h['file'] for h in by_mention], ['projects/legacy-dump/spec.md'])
        by_flag = recall.recall('specification rules', index, 5, include_archive=True, retrieval_cfg=cfg)
        self.assertEqual([h['file'] for h in by_flag], ['projects/legacy-dump/spec.md'])

    def test_news_intent_unlocks_low_priority_daily_briefs(self):
        cfg = {
            'archive_paths': [],
            'low_priority_paths': ['tech/daily-briefs/'],
            'exclude_archive_from_default': True,
            'exclude_low_priority_from_default': True,
            'archive_weight': 0.3,
            'low_priority_weight': 0.45,
        }
        index = [
            dict(file='tech/daily-briefs/2026-11-26.md', heading='News', tier='low_priority', text='structured decision API release'),
            dict(file='tech/architecture.md', heading='Notes', tier='primary', text='unrelated architecture note'),
        ]
        self.assertEqual(recall.recall('structured decision API', index, 5, retrieval_cfg=cfg), [])
        news_hits = recall.recall('科技晨报 structured decision API', index, 5, retrieval_cfg=cfg)
        self.assertEqual([h['file'] for h in news_hits], ['tech/daily-briefs/2026-11-26.md'])

    def test_config_change_invalidates_index_signature(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            kb = root / 'kb'
            kb.mkdir()
            (kb / 'note.md').write_text('# Note\n' + 'Some enduring information. ' * 5)
            cfg_path = root / 'brain.config.json'
            cfg_path.write_text('{"schema_version": 1, "retrieval": {"archive_paths": []}}')
            with patch.object(recall, 'KB_DIR', str(kb)), patch.object(recall, 'CONFIG_PATH', str(cfg_path)):
                files = recall.scan_kb()
                sig1 = recall.kb_signature(files)
                cfg_path.write_text('{"schema_version": 1, "retrieval": {"archive_paths": ["projects/"]}}')
                sig2 = recall.kb_signature(files)
            self.assertNotEqual(sig1, sig2)

    def test_private_personal_dir_indexed_as_private_tier(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            kb = root / 'kb'
            priv = root / 'private' / 'personal'
            meta = kb / '_meta'
            kb.mkdir(parents=True)
            priv.mkdir(parents=True)
            meta.mkdir(parents=True)
            (kb / 'tech.md').write_text('# Tech Note\n' + 'System architecture decision notes. ' * 3)
            (priv / 'salary.md').write_text('# Compensation\n' + 'Private salary expectation and negotiation notes. ' * 3)
            with patch.multiple(
                recall,
                BRAIN=str(root),
                KB_DIR=str(kb),
                META_DIR=str(meta),
                INDEX_PATH=str(meta / 'jev_chunks.json'),
                INDEX_META=str(meta / 'jev_index_meta.json'),
                HEALTH_PATH=str(meta / 'jev_health.json'),
                CONFIG_PATH=str(root / 'brain.config.json'),
            ):
                with contextlib.redirect_stdout(io.StringIO()):
                    recall.cmd_build(argparse.Namespace(force=True, if_changed=False))
                index = recall.load_index()
                tiers = {c['file']: c['tier'] for c in index}
                self.assertEqual(tiers.get('tech.md'), 'primary')
                self.assertEqual(tiers.get('private/personal/salary.md'), 'private')

    def test_private_chunks_never_sent_to_remote_jev_by_default(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            kb = root / 'kb'
            priv = root / 'private' / 'personal'
            meta = kb / '_meta'
            kb.mkdir(parents=True)
            priv.mkdir(parents=True)
            meta.mkdir(parents=True)
            (priv / 'salary.md').write_text('# Compensation\n' + 'Private salary expectation and negotiation notes. ' * 3)
            output = io.StringIO()
            with patch.multiple(
                recall,
                BRAIN=str(root),
                KB_DIR=str(kb),
                META_DIR=str(meta),
                INDEX_PATH=str(meta / 'jev_chunks.json'),
                INDEX_META=str(meta / 'jev_index_meta.json'),
                HEALTH_PATH=str(meta / 'jev_health.json'),
                CONFIG_PATH=str(root / 'brain.config.json'),
            ), patch.object(recall, 'load_cfg', return_value={'JEVC_API_KEY': 'test-not-a-real-key', 'JEVC_BASE_URL': 'https://example.invalid', 'JEVC_LLM_PRICE': '2.5'}), patch.object(recall, 'jev_decide', side_effect=AssertionError('private chunk leaked to jev_decide')):
                with contextlib.redirect_stdout(io.StringIO()):
                    recall.cmd_build(argparse.Namespace(force=True, if_changed=False))
                with contextlib.redirect_stdout(output):
                    recall.cmd_query(argparse.Namespace(query='salary expectation', candidates=40, topk=5, threshold=0.7, mock=False, json=True, include_archive=False, include_private=True))
            payload = json.loads(output.getvalue())
            self.assertFalse(payload['jev']['used'])
            self.assertIn('private', payload['jev']['reason'])
            self.assertEqual([r['file'] for r in payload['results']], ['private/personal/salary.md'])

    def test_exclude_private_from_default_unlocked_by_intent_or_flag(self):
        cfg = {
            'archive_paths': [],
            'low_priority_paths': [],
            'exclude_archive_from_default': True,
            'exclude_low_priority_from_default': True,
            'exclude_private_from_default': True,
            'allow_private_to_remote_reranker': False,
            'archive_weight': 0.3,
            'low_priority_weight': 0.45,
        }
        index = [
            dict(file='private/personal/resume.md', heading='Summary', tier='private', text='backend platform roadmap details'),
            dict(file='tech/notes.md', heading='Notes', tier='primary', text='unrelated note content'),
        ]
        self.assertEqual(recall.recall('backend platform roadmap', index, 5, retrieval_cfg=cfg), [])
        by_intent = recall.recall('个人简历 backend platform roadmap', index, 5, retrieval_cfg=cfg)
        self.assertEqual([h['file'] for h in by_intent], ['private/personal/resume.md'])
        by_flag = recall.recall('backend platform roadmap', index, 5, include_private=True, retrieval_cfg=cfg)
        self.assertEqual([h['file'] for h in by_flag], ['private/personal/resume.md'])

    def test_bool_rejected_as_retrieval_weight(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg_path = Path(directory) / 'brain.config.json'
            cfg_path.write_text('{"schema_version": 1, "retrieval": {"archive_weight": true, "low_priority_weight": false}}')
            cfg = recall.load_retrieval_config(config_path=str(cfg_path))
            self.assertEqual(cfg['archive_weight'], 0.30)
            self.assertEqual(cfg['low_priority_weight'], 0.45)


if __name__ == '__main__':
    unittest.main()
