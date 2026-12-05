"""Local-only document parsing worker; stdin bytes, bounded JSON stdout, no model access."""
from __future__ import annotations

import io
import json
import re
import resource
import sys
import unicodedata
import xml.etree.ElementTree as ET
import zipfile

PARSER_VERSION = "parser-v1"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class ParseRejected(ValueError):
    """Stable rejection code; never include document contents or local paths."""


def parse_document(data: bytes, fmt: str, limits: dict) -> dict:
    """Extract immutable structural blocks with original page/paragraph/table locators."""
    if not data or len(data) > limits["file_bytes"]:
        raise ParseRejected("FILE_SIZE")
    blocks, chars, headings = [], 0, []

    def add(text, kind, locator):
        nonlocal chars
        text = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n")).strip()
        if not text:
            return
        if "\x00" in text or any(ord(c) < 32 and c not in "\n\t" for c in text):
            raise ParseRejected("TEXT_CONTROL")
        if any(len(heading) > 1000 for heading in headings):
            raise ParseRejected("HEADING_LIMIT")
        chars += len(text)
        if chars > limits["characters"] or len(blocks) >= limits["blocks"]:
            raise ParseRejected("TEXT_LIMIT")
        blocks.append(dict(ordinal=len(blocks), kind=kind, heading_path=list(headings), text=text, locator=locator))

    if fmt in ("txt", "md"):
        try:
            text = data.decode("utf-8-sig")
        except UnicodeError:
            raise ParseRejected("UTF8_REQUIRED") from None
        for number, paragraph in enumerate(re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n")), 1):
            for part in re.split(r"(?m)(?=^#{1,6} )", paragraph) if fmt == "md" else [paragraph]:
                match = re.match(r"^(#{1,6}) ([^\n]+)(?:\n|$)", part)
                if match:
                    level = len(match[1])
                    headings[:] = headings[:level - 1] + [match[2].strip()]
                add(part, "paragraph", {"paragraph": number})
    elif fmt == "docx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                infos = archive.infolist()
                if (len(infos) > limits["zip_entries"] or len({x.filename for x in infos}) != len(infos)
                        or sum(x.file_size for x in infos) > limits["zip_bytes"]):
                    raise ParseRejected("ZIP_LIMIT")
                for item in infos:
                    if (item.file_size > limits["zip_entry_bytes"] or item.flag_bits & 1
                            or item.file_size > max(1, item.compress_size) * limits["zip_ratio"]):
                        raise ParseRejected("ZIP_LIMIT")
                    if re.search(r"vbaproject|\.bin$", item.filename, re.I):
                        raise ParseRejected("DOCX_MACRO")
                raw = archive.read("word/document.xml")
                if re.search(br"<!\s*(?:DOCTYPE|ENTITY)", raw, re.I):
                    raise ParseRejected("XML_DTD")
                root = ET.fromstring(raw)
                body = root.find(W + "body")
                if body is None:
                    raise ParseRejected("DOCX_BODY")
                for index, element in enumerate(body, 1):
                    if element.tag == W + "p":
                        style = element.find(f"{W}pPr/{W}pStyle")
                        text = "".join(x.text or "" for x in element.iter(W + "t"))
                        if style is not None and re.fullmatch(r"Heading[1-6]", style.get(W + "val", ""), re.I):
                            level = int(style.get(W + "val")[-1])
                            headings[:] = headings[:level - 1] + [text.strip()]
                        add(text, "paragraph", {"paragraph": index})
                    elif element.tag == W + "tbl":
                        rows = [["".join(n.text or "" for n in cell.iter(W + "t"))
                                 for cell in row.findall(W + "tc")] for row in element.findall(W + "tr")]
                        if not rows or any(len(row) != len(rows[0]) for row in rows):
                            raise ParseRejected("DOCX_TABLE_STRUCTURE")
                        # Merged tables need layout interpretation; fail closed rather than invent a grid.
                        if element.find(f".//{W}vMerge") is not None or element.find(f".//{W}gridSpan") is not None:
                            raise ParseRejected("DOCX_TABLE_STRUCTURE")
                        header = " | ".join(rows[0])
                        add(header, "table_header", {"table": index, "row": 1})
                        for number, row in enumerate(rows[1:], 2):
                            add(header + "\n" + " | ".join(row), "table_row", {"table": index, "row": number})
        except (zipfile.BadZipFile, KeyError, ET.ParseError):
            raise ParseRejected("DOCX_INVALID") from None
    elif fmt == "pdf":
        from pypdf import PdfReader
        if not data.startswith(b"%PDF-"):
            raise ParseRejected("PDF_INVALID")
        try:
            reader = PdfReader(io.BytesIO(data), strict=True)
            if reader.is_encrypted:
                raise ParseRejected("PDF_ENCRYPTED")
            if len(reader.pages) > limits["pages"]:
                raise ParseRejected("PDF_PAGE_LIMIT")
            for page_number, page in enumerate(reader.pages, 1):
                text = page.extract_text(extraction_mode="layout")
                if not text or not text.strip():
                    raise ParseRejected("PDF_TEXT_REQUIRED")
                for paragraph, value in enumerate(re.split(r"\n\s*\n", text), 1):
                    add(value, "paragraph", {"page": page_number, "paragraph": paragraph})
        except ParseRejected:
            raise
        except Exception:
            raise ParseRejected("PDF_INVALID") from None
    else:
        raise ParseRejected("FORMAT_UNSUPPORTED")
    if not blocks:
        raise ParseRejected("TEXT_REQUIRED")
    return dict(schema_version=1, parser_version=PARSER_VERSION, blocks=blocks)


def main():
    """Set child-only OS resource limits before processing untrusted file bytes."""
    try:
        limits = json.loads(sys.argv[2])
        resource.setrlimit(resource.RLIMIT_AS, (limits["memory_bytes"], limits["memory_bytes"]))
        resource.setrlimit(resource.RLIMIT_CPU, (limits["cpu_seconds"], limits["cpu_seconds"]))
        result = parse_document(sys.stdin.buffer.read(limits["file_bytes"] + 1), sys.argv[1], limits)
        output = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
        if len(output.encode("utf-8")) > 8 * 1024 * 1024:
            raise ParseRejected("SNAPSHOT_SIZE")
        sys.stdout.write(output)
    except ParseRejected as error:
        sys.stdout.write(json.dumps({"error": str(error)}))
    except BaseException:
        sys.stdout.write('{"error":"PARSE_REJECTED"}')


if __name__ == "__main__":
    main()
