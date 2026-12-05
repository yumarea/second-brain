"""Checks against misleading retrieval scores and accidental offline network use."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import evaluate_kb_retrieval as evaluation


class RetrievalEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.question = {'id': 'current', 'category': 'project-current', 'query': 'CAD current',
                         'acceptable_sources': [{'file': 'projects/cad.md', 'heading_pattern': '^Current status$'}],
                         'evidence_patterns': ['candidate', 'Complete=false']}

    def test_old_section_in_right_document_does_not_pass(self):
        result = evaluation.assess(self.question, [{'file': 'projects/cad.md', 'heading': '2025 historical status', 'text': 'candidate Complete=false'}], 5)
        self.assertFalse(result['source_hit'])
        self.assertFalse(result['all_evidence_anchors_found'])

    def test_matching_words_in_wrong_source_do_not_pass(self):
        result = evaluation.assess(self.question, [{'file': 'projects/other.md', 'heading': 'Current status', 'text': 'candidate Complete=false'}], 5)
        self.assertFalse(result['source_hit'])

    def test_evidence_can_span_qualified_chunks_but_not_lower_ranks(self):
        chunks = [{'file': 'projects/cad.md', 'heading': 'Current status', 'text': 'candidate'},
                  {'file': 'projects/cad.md', 'heading': 'Current status', 'text': 'Complete=false'}]
        self.assertFalse(evaluation.assess(self.question, chunks, 1)['all_evidence_anchors_found'])
        self.assertTrue(evaluation.assess(self.question, chunks, 2)['all_evidence_anchors_found'])

    def test_duplicate_question_ids_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / 'suite.json'
            p.write_text(json.dumps({'schema_version': 1, 'questions': [self.question, self.question]}))
            with self.assertRaises(ValueError):
                evaluation.load_suite(p)

    def test_offline_mode_does_not_load_credentials_or_call_provider(self):
        index = [{'file': 'projects/cad.md', 'heading': 'Current status', 'text': 'CAD current candidate Complete=false'}]
        with patch.object(evaluation.jev_recall, 'load_cfg', side_effect=AssertionError('credentials read')), patch.object(evaluation.jev_recall, 'jev_decide', side_effect=AssertionError('provider called')):
            result = evaluation.evaluate({'questions': [self.question]}, index, 'local', 5)
        self.assertEqual(result['jev_used_count'], 0)
        self.assertIsNone(result['answer_accuracy'])


if __name__ == '__main__':
    unittest.main()
