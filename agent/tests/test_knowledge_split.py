"""C104 paragraph/2–3 sentence tests using the fixed local vocabulary, never downloading."""
from pathlib import Path
import unittest
from unittest.mock import patch
from after_sales_agent.rag.documents.encoding import load_local_encoding
from after_sales_agent.rag.documents.split import split_snapshot, chunk_manifest, sentence_spans


def snapshot(text, kind='paragraph'):
    return {'schema_version': 1, 'parser_version': 'parser-v1', 'blocks': [
        {'ordinal': 0, 'kind': kind, 'text': text, 'heading_path': ['商品A17'], 'locator': {'paragraph': 1}}]}


class KnowledgeSplitTest(unittest.TestCase):
    """Check actual offline token caps, sentence grouping, Unicode spans and table integrity."""
    @classmethod
    def setUpClass(cls):
        with patch('socket.create_connection', side_effect=AssertionError('network forbidden')):
            cls.encoding = load_local_encoding(Path(__file__).resolve().parents[2] / 'agent/runtime/dev/tokenizers/cl100k_base.tiktoken')

    def test_tail_groups_and_exact_contiguous_unicode_spans(self):
        for count, groups in [(1,[1]),(2,[2]),(3,[3]),(4,[2,2]),(5,[3,2]),(7,[3,2,2])]:
            text = ''.join(f'面料{i}🧵。 ' for i in range(count))
            rows = split_snapshot('v1', snapshot(text), self.encoding)
            children = rows[1:]
            self.assertEqual([len(sentence_spans(c['text'])) for c in children], groups)
            self.assertEqual(''.join(c['text'] for c in children), text)
            for row in children:
                self.assertEqual(row['text'], text[row['metadata']['start']:row['metadata']['end']])
                self.assertLessEqual(len(self.encoding.encode_ordinary(row['text'])),600)
            self.assertEqual(chunk_manifest(rows), chunk_manifest(split_snapshot('v1', snapshot(text), self.encoding)))

    def test_decimals_skus_urls_versions_and_english_boundaries(self):
        text='A17-X2 costs 3.50. Version v1.2 uses example.com/a. Next sentence! 第四句。'
        spans=sentence_spans(text)
        self.assertEqual(len(spans),4)
        self.assertEqual(''.join(text[a:b] for a,b in spans),text)
        self.assertEqual(len(sentence_spans('https://example.com/a.b?sku=A17 材料说明。')),1)

    def test_table_header_units_and_parent_version_isolation(self):
        source=snapshot('面料 | 含量(%)\n棉 | 80','table_row')
        rows=split_snapshot('v1',source,self.encoding)
        self.assertEqual(rows[1]['text'],source['blocks'][0]['text'])
        self.assertEqual(rows[1]['locator'],{'paragraph':1})
        source['blocks'].append({**source['blocks'][0],'ordinal':1,'text':'不同商品B18'})
        rows=split_snapshot('v1',source,self.encoding)
        self.assertNotEqual(rows[1]['parent_id'],rows[3]['parent_id'])
        self.assertNotEqual(chunk_manifest(rows),chunk_manifest(split_snapshot('v2',source,self.encoding)))

    def test_oversize_and_overlap_fail_closed(self):
        for kind in ('paragraph','table_row'):
            with self.assertRaises(ValueError): split_snapshot('v1',snapshot('面料单位'*1000,kind),self.encoding)
        with self.assertRaises(ValueError): split_snapshot('v1',snapshot('A17'),self.encoding,block_limit=1)
        with self.assertRaises(ValueError): split_snapshot('v1',snapshot('A17'),self.encoding,overlap=10)

    def test_lists_and_markdown_tables_keep_structure_without_sentence_regrouping(self):
        text='- A17 采用F03。不可烘干。\n- B18 采用F04。自然晾干。'
        rows=split_snapshot('v1',snapshot(text),self.encoding)
        self.assertEqual(len(rows),3)
        self.assertEqual(rows[1]['text'],'- A17 采用F03。不可烘干。\n')
        self.assertEqual(rows[2]['text'],'- B18 采用F04。自然晾干。')
        table='| 款号 | 长度(cm) |\n| --- | --- |\n| A17 | 72 |'
        self.assertEqual(split_snapshot('v1',snapshot(table),self.encoding)[1]['text'],table)
