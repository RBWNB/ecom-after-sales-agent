"""Use the C101 hash-pinned local vocabulary; never download assets from tests."""
from pathlib import Path
import unittest
from unittest.mock import patch
from after_sales_agent.knowledge_encoding import load_local_encoding
from after_sales_agent.knowledge_split import split_snapshot, chunk_manifest


def snapshot(text, kind='paragraph'):
    return {'schema_version': 1, 'parser_version': 'parser-v1', 'blocks': [
        {'ordinal': 0, 'kind': kind, 'text': text, 'heading_path': ['商品 A17'], 'locator': {'paragraph': 1}}]}


class KnowledgeSplitTest(unittest.TestCase):
    """Verify actual tokenizer budgets and source identity using synthetic multilingual text."""

    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[2] / 'work/knowledge/tokenizers/cl100k_base.tiktoken'
        with patch('socket.create_connection', side_effect=AssertionError('network forbidden')):
            cls.encoding = load_local_encoding(path)

    def test_unicode_spans_token_ceiling_and_overlap_are_exact(self):
        text = '款号A17使用F03面料，成分80%，不可烘干。🧵\n' * 120
        rows = split_snapshot('v1', snapshot(text), self.encoding)
        children = [row for row in rows if row['parent_id']]
        self.assertGreater(len(children), 1)
        end = 0
        for row in children:
            start, finish = row['metadata']['start'], row['metadata']['end']
            self.assertEqual(row['text'], text[start:finish])
            self.assertLessEqual(len(self.encoding.encode_ordinary(row['text'])), 600)
            if end:
                self.assertLessEqual(start, end)
                self.assertLessEqual(len(self.encoding.encode_ordinary(text[start:end])), 50)
            end = finish
        self.assertEqual(end, len(text))
        self.assertEqual(chunk_manifest(rows), chunk_manifest(split_snapshot('v1', snapshot(text), self.encoding)))

    def test_short_table_rows_keep_header_unit_and_locator(self):
        source = snapshot('面料 | 含量(%)\n棉 | 80', 'table_row')
        rows = split_snapshot('v1', source, self.encoding)
        self.assertEqual(rows[1]['text'], source['blocks'][0]['text'])
        self.assertEqual(rows[1]['locator'], {'paragraph': 1})
        self.assertIn('含量(%)', rows[1]['text'])

    def test_distinct_parents_and_versions_never_merge(self):
        source = snapshot('A17 F03')
        source['blocks'].append({**source['blocks'][0], 'ordinal': 1, 'text': 'B18 F04'})
        rows = split_snapshot('v1', source, self.encoding)
        self.assertEqual(len(rows), 4)
        self.assertNotEqual(rows[1]['parent_id'], rows[3]['parent_id'])
        self.assertNotEqual(chunk_manifest(rows)['manifest_hash'], chunk_manifest(split_snapshot('v2', source, self.encoding))['manifest_hash'])

    def test_oversize_table_and_total_block_limit_fail_closed(self):
        with self.assertRaisesRegex(ValueError, 'TABLE_ROW_TOO_LARGE'):
            split_snapshot('v1', snapshot('面料含量单位' * 1000, 'table_row'), self.encoding)
        with self.assertRaisesRegex(ValueError, 'BLOCK_LIMIT'):
            split_snapshot('v1', snapshot('A17'), self.encoding, block_limit=1)
