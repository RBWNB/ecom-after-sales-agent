"""Offline lexical construction checks; synthetic text, no embedding or model capability claims."""
import hashlib
import unittest
from after_sales_agent.rag.documents.lexical import lexical_tokens, build_lexical_index


def chunk(identifier, text):
    return {'chunk_id': identifier, 'text': text, 'text_hash': hashlib.sha256(text.encode()).hexdigest()}


class KnowledgeLexicalTest(unittest.TestCase):
    """Check deterministic BM25 construction and references without any retrieval integration."""

    def test_chinese_bigrams_complete_identifiers_and_numeric_units(self):
        tokens = lexical_tokens('A17-X2 面料 F03，棉含量80%，长 72 cm，满72小时')
        for term in ['a17-x2', 'f03', '面料', '含量', '80%', '72cm', '72小时']:
            self.assertIn(term, tokens)
        self.assertNotIn('a17', tokens)

    def test_manifest_is_deterministic_and_has_no_source_body(self):
        blocks = [chunk('B', 'F03 不可烘干'), chunk('A', 'A17 F03 面料')]
        left = build_lexical_index(blocks)
        self.assertEqual(left, build_lexical_index(list(reversed(blocks))))
        self.assertEqual(left['document_count'], 2)
        self.assertEqual(left['postings']['f03'], {'A': 1, 'B': 1})
        self.assertEqual(left['parameters'], {'k1': 1.5, 'b': .75})
        self.assertGreater(left['idf']['面料'], left['idf']['f03'])
        self.assertTrue(all('text' not in item for item in left['sources']))

    def test_duplicate_and_changed_body_fail_closed(self):
        block = chunk('A', 'A17')
        with self.assertRaises(ValueError): build_lexical_index([block, block])
        with self.assertRaises(ValueError): build_lexical_index([{**block, 'text': 'changed'}])

    def test_empty_collection_has_finite_statistics(self):
        index = build_lexical_index([])
        self.assertEqual(index['average_length'], 0)
        self.assertEqual(index['postings'], {})
        self.assertEqual(index['document_count'], 0)
