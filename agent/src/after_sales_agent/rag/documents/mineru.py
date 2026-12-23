"""MinerU 精准解析。一次版本只签发一次任务，网络异常时仅续查同一批次。"""
import asyncio
from contextlib import closing
import io
import json
from pathlib import Path
import re
import sqlite3
import zipfile

import httpx

API = 'https://mineru.net/api/v4'
UPLOAD = {'mineru.oss-cn-shanghai.aliyuncs.com', 'mineru.oss-cn-hangzhou.aliyuncs.com'}
RESULT = {'cdn-mineru.openxlab.org.cn', 'cdn-mineru.minimaxi.com', 'cdn-mineru.mineru.net'}


def checked_url(value, hosts):
    url = httpx.URL(value)
    if url.scheme != 'https' or url.host not in hosts or url.port is not None or url.userinfo:
        raise ValueError('MINERU_ORIGIN')
    return url


def record(path, version, batch=None):
    """先占用版本，签发响应未知时禁止补发。只存批次号，不保存签名 URL。"""
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS batches(version TEXT PRIMARY KEY, batch TEXT)')
        if batch:
            db.execute('UPDATE batches SET batch=? WHERE version=? AND batch IS NULL', (batch, version))
            return
        if db.execute('INSERT OR IGNORE INTO batches VALUES(?,NULL)', (version,)).rowcount:
            return None
        existing = db.execute('SELECT batch FROM batches WHERE version=?', (version,)).fetchone()[0]
        if not existing:
            raise ValueError('MINERU_UNKNOWN')
        return existing


async def download(client, url):
    data = bytearray()
    async with client.stream('GET', checked_url(url, RESULT)) as response:
        response.raise_for_status()
        async for part in response.aiter_bytes(65536):
            data.extend(part)
            if len(data) > 32 * 1024**2:
                raise ValueError('MINERU_SIZE')
    return bytes(data)


async def fetch(client, token, version, raw, journal):
    if not token:
        raise ValueError('MINERU_DISABLED')
    headers = {'Authorization': 'Bearer ' + token}
    batch = await asyncio.to_thread(record, journal, version)
    if not batch:
        payload = {'model_version': 'pipeline', 'language': 'ch', 'enable_table': True,
                   'files': [{'name': 'document.pdf', 'data_id': version, 'is_ocr': False}]}
        response = await client.post(API + '/file-urls/batch', headers=headers, json=payload)
        response.raise_for_status()
        result = response.json()
        if result['code'] != 0:
            raise ValueError('MINERU_REJECTED')
        batch = result['data']['batch_id']
        if not re.fullmatch(r'[a-zA-Z0-9_-]{1,128}', batch):
            raise ValueError('MINERU_BATCH')
        await asyncio.to_thread(record, journal, version, batch)
        url, = result['data']['file_urls']
        response = await client.put(checked_url(url, UPLOAD), content=raw)
        response.raise_for_status()
    for _ in range(45):
        response = await client.get(API + '/extract-results/batch/' + batch, headers=headers)
        response.raise_for_status()
        result = response.json()
        if result['code'] != 0:
            raise ValueError('MINERU_STATUS')
        item, = result['data']['extract_result']
        if item.get('data_id') != version or item['state'] == 'failed':
            raise ValueError('MINERU_RESULT')
        if item['state'] == 'done':
            return await download(client, item['full_zip_url'])
        await asyncio.sleep(2)
    raise TimeoutError('MINERU_PENDING')


def read_items(raw):
    """只读内容列表，不解压到文件系统，不加载图片、链接或 HTML 资源。"""
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        files = archive.infolist()
        if len(files) > 2048:
            raise ValueError('MINERU_FILES')
        item, = [f for f in files if f.filename.endswith('_content_list.json') or f.filename == 'content_list.json']
        if item.file_size > 8 * 1024**2:
            raise ValueError('MINERU_SIZE')
        items = json.loads(archive.read(item))
        if not isinstance(items, list) or len(items) > 4000:
            raise ValueError('MINERU_CONTENT')
        return items


def clean(items, limits):
    """保留页和块定位，图像只保留原文图注，复杂表格拒绝猜测列关系。"""
    import unicodedata
    from html.parser import HTMLParser

    class Grid(HTMLParser):
        """只读取简单 HTML 网格中的单元格文本，不执行或加载任何资源。"""
        def __init__(self):
            super().__init__()
            self.rows = []
            self.cell = None

        def handle_starttag(self, tag, attrs):
            if tag == 'tr':
                self.rows.append([])
            elif tag in ('td', 'th'):
                if self.cell is not None or not self.rows or any(
                        k in ('rowspan', 'colspan') and v != '1' for k, v in attrs):
                    raise ValueError('MINERU_TABLE')
                self.cell = []
            elif tag == 'br' and self.cell is not None:
                self.cell.append(' ')
            elif tag not in ('table', 'thead', 'tbody', 'tfoot', 'b', 'i', 'strong', 'span'):
                raise ValueError('MINERU_TABLE')

        def handle_data(self, data):
            if self.cell is not None:
                self.cell.append(data)

        def handle_endtag(self, tag):
            if tag in ('td', 'th'):
                if self.cell is None:
                    raise ValueError('MINERU_TABLE')
                self.rows[-1].append(''.join(self.cell).strip())
                self.cell = None

    blocks, headings, pictures = [], [], []
    pages = set()
    size = 0
    table = 0

    def add(text, locator, kind='paragraph'):
        nonlocal size
        text = unicodedata.normalize('NFC', text.replace('\r', '').strip())
        if not text:
            return
        size += len(text)
        if size > limits['characters'] or len(blocks) >= limits['blocks']:
            raise ValueError('MINERU_LIMIT')
        blocks.append(dict(ordinal=len(blocks), text=text, locator=locator, kind=kind,
                           heading_path=headings.copy()))

    for i, item in enumerate(items, 1):
        page = item['page_idx'] + 1
        if not 1 <= page <= limits['pages']:
            raise ValueError('MINERU_PAGES')
        pages.add(page)
        locator = dict(page=page, paragraph=i)
        kind = item['type']
        if kind in ('header', 'footer', 'page_number'):
            continue
        if kind == 'table':
            table += 1
            grid = Grid()
            grid.feed(item['table_body'])
            grid.close()
            rows = grid.rows
            if (grid.cell is not None or len(rows) < 2 or not all(rows[0])
                    or any(len(row) != len(rows[0]) or not row for row in rows)):
                raise ValueError('MINERU_TABLE')
            for caption in item.get('table_caption', []):
                add(caption, locator)
            header = ' | '.join(rows[0])
            for number, row in enumerate(rows[1:], 2):
                add(header + '\n' + ' | '.join(row), dict(page=page, table=table, row=number), 'table_row')
            for note in item.get('table_footnote', []):
                add(note, locator)
        elif kind == 'image':
            pictures.append(page)
            for caption in item.get('image_caption', []) + item.get('image_footnote', []):
                add(caption, locator)
        elif kind == 'list':
            for line in item['list_items']:
                add(line, locator)
        elif kind in ('text', 'equation', 'code', 'aside_text', 'page_footnote'):
            text = item['text']
            if item.get('text_level'):
                headings[:] = headings[:min(6, max(1, item['text_level']))-1] + [text.strip()]
            add(text, locator)
        else:
            raise ValueError('MINERU_UNSUPPORTED')
    if not blocks or {b['locator']['page'] for b in blocks} != set(range(1, max(pages)+1)):
        raise ValueError('MINERU_TEXT_REQUIRED')
    return dict(schema_version=1, parser_version='parser-v1', blocks=blocks), sorted(set(pictures))


async def parse_pdf(version, raw, limits, root: Path, token):
    root.mkdir(mode=0o700, exist_ok=True, parents=True)
    async with asyncio.timeout(115), httpx.AsyncClient(timeout=25, trust_env=False) as client:
        archive = await fetch(client, token, version, raw, root/'mineru-batches.sqlite')
        return await asyncio.to_thread(lambda: clean(read_items(archive), limits))
