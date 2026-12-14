"""Negative offline tokenizer checks; no vocabulary downloads or fake token counts."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from after_sales_agent.rag.documents.encoding import load_local_encoding


class KnowledgeEncodingTest(unittest.TestCase):
    """Missing or altered assets must fail before any network-capable encoding factory runs."""

    def test_missing_asset_does_not_call_factory_or_network(self):
        with tempfile.TemporaryDirectory() as directory, patch('tiktoken.get_encoding', side_effect=AssertionError('factory forbidden')), patch('socket.create_connection', side_effect=AssertionError('network forbidden')):
            with self.assertRaisesRegex(ValueError, 'UNAVAILABLE'):
                load_local_encoding(Path(directory) / 'missing.tiktoken')

    def test_changed_asset_and_symlink_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'table.tiktoken'
            path.write_bytes(b'YQ== 0\n')
            with self.assertRaisesRegex(ValueError, 'HASH_MISMATCH'): load_local_encoding(path)
            link = Path(directory) / 'link.tiktoken'
            link.symlink_to(path)
            with self.assertRaisesRegex(ValueError, 'UNAVAILABLE'): load_local_encoding(link)
