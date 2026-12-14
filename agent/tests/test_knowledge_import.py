"""Offline parser fixtures; no model, embedding, external files or network are used."""
import asyncio
import io
import json
import unittest
import zipfile
from unittest.mock import AsyncMock, patch

from after_sales_agent.rag.documents.ingestion import DocumentParser
from after_sales_agent.knowledge_parser_worker import parse_document, ParseRejected


def docx(xml, **kwargs):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w', **kwargs) as archive:
        archive.writestr('word/document.xml', xml)
    return stream.getvalue()


def text_pdf(text='A17 fabric F03', pages=1):
    from pypdf import PdfWriter
    from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
    writer = PdfWriter()
    for _ in range(pages):
        page = writer.add_blank_page(width=300, height=200)
        font = DictionaryObject({NameObject('/Type'): NameObject('/Font'), NameObject('/Subtype'): NameObject('/Type1'), NameObject('/BaseFont'): NameObject('/Helvetica')})
        page[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'): DictionaryObject({NameObject('/F1'): writer._add_object(font)})})
        stream = DecodedStreamObject()
        stream.set_data(f'BT /F1 12 Tf 10 100 Td ({text}) Tj ET'.encode())
        page[NameObject('/Contents')] = writer._add_object(stream)
    result = io.BytesIO(); writer.write(result); return result.getvalue()


class KnowledgeParsingTest(unittest.IsolatedAsyncioTestCase):
    """Exercise real local parsers and OS-bounded child lifecycle using synthetic documents."""

    def setUp(self):
        self.parser = DocumentParser()
        self.limits = self.parser.limits

    async def test_txt_and_markdown_normalization_and_headings(self):
        result = await self.parser.parse('# A17\r\n\r\n面料 F03'.encode(), 'md')
        self.assertEqual(result['blocks'][1]['heading_path'], ['A17'])
        self.assertEqual(result['blocks'][1]['text'], '面料 F03')
        txt = await self.parser.parse('成分：棉 80%\n\n不可烘干'.encode(), 'txt')
        self.assertEqual(len(txt['blocks']), 2)

    async def test_docx_table_header_unit_and_location(self):
        xml = '''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>成分</w:t></w:r></w:p><w:tbl><w:tr><w:tc><w:p><w:r><w:t>面料</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>含量(%)</w:t></w:r></w:p></w:tc></w:tr><w:tr><w:tc><w:p><w:r><w:t>棉</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>80</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>'''
        result = await self.parser.parse(docx(xml), 'docx')
        row = result['blocks'][-1]
        self.assertIn('含量(%)', row['text']); self.assertIn('80', row['text'])
        self.assertEqual(row['locator'], {'table': 2, 'row': 2})

    async def test_pdf_text_pages_and_scanned_rejection(self):
        result = await self.parser.parse(text_pdf(), 'pdf')
        self.assertIn('A17', result['blocks'][0]['text'])
        self.assertEqual(result['blocks'][0]['locator']['page'], 1)
        from pypdf import PdfWriter
        writer = PdfWriter(); writer.add_blank_page(100, 100)
        stream = io.BytesIO(); writer.write(stream)
        with self.assertRaises(ValueError): await self.parser.parse(stream.getvalue(), 'pdf')

    def test_limits_invalid_utf8_and_controls(self):
        for data, fmt in [(b'\xff', 'txt'), (b'\0bad', 'txt'), (b'%PDF-wrong', 'pdf'), (b'PKwrong', 'docx'), (b'abc', 'exe')]:
            with self.subTest(fmt=fmt), self.assertRaises((ValueError, ParseRejected)):
                parse_document(data, fmt, self.limits)
        for limits in [dict(self.limits, characters=2), dict(self.limits, blocks=1), dict(self.limits, file_bytes=2)]:
            with self.assertRaises(ParseRejected): parse_document(b'abc\n\ndef', 'txt', limits)

    def test_zip_expansion_entries_dtd_and_merged_table_rejected(self):
        bad = [docx('<!DOCTYPE x [<!ENTITY a "secret">]><x/>'),
               docx('x' * 100000, compression=zipfile.ZIP_DEFLATED),
               docx('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:tbl><w:tr><w:tc><w:tcPr><w:gridSpan w:val="2"/></w:tcPr></w:tc></w:tr></w:tbl></w:body></w:document>')]
        for item in bad:
            with self.assertRaises(ParseRejected): parse_document(item, 'docx', self.limits)
        with self.assertRaises(ParseRejected): parse_document(docx('<x/>'), 'docx', dict(self.limits, zip_entries=0))

    async def test_child_timeout_cancellation_and_credential_allowlist(self):
        process = AsyncMock(returncode=None)
        process.communicate.side_effect = asyncio.CancelledError
        process.kill = lambda: None
        with patch('asyncio.create_subprocess_exec', return_value=process) as create:
            with self.assertRaises(asyncio.CancelledError): await self.parser.parse(b'ok', 'txt')
        self.assertEqual(set(create.call_args.kwargs['env']), {'PATH', 'HOME'})
        self.assertGreaterEqual(process.wait.await_count, 1)
        command = create.call_args_list[0].args
        self.assertIn("--network=none", command)
        self.assertIn("--read-only", command)
        self.assertIn("--memory=536870912", command)
        self.assertEqual(create.call_args_list[-1].args[1:3], ("rm", "-f"))
        # Waiting for a saturated slot also obeys the same wall deadline.
        parser = DocumentParser(timeout=.01, concurrency=1)
        await parser.slots.acquire()
        with self.assertRaises(TimeoutError): await parser.parse(b'ok', 'txt')

    def test_non_secret_configuration_can_only_lower_safety_limits(self):
        values = {"KNOWLEDGE_PARSE_FILE_BYTES": "100", "KNOWLEDGE_PARSE_CONCURRENCY": "1"}
        with patch("after_sales_agent.rag.documents.ingestion.os.getenv", side_effect=lambda name, default=None: values.get(name, default)):
            parser = DocumentParser.from_environment()
            self.assertEqual(parser.limits["file_bytes"], 100)
        values["KNOWLEDGE_PARSE_FILE_BYTES"] = "999999999"
        with patch("after_sales_agent.rag.documents.ingestion.os.getenv", side_effect=lambda name, default=None: values.get(name, default)):
            with self.assertRaises(ValueError): DocumentParser.from_environment()

    def test_pdf_page_limit(self):
        with self.assertRaises(ParseRejected): parse_document(text_pdf(pages=2), 'pdf', dict(self.limits, pages=1))


if __name__ == '__main__':
    unittest.main()
