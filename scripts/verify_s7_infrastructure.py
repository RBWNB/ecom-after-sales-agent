"""Verify standalone S7 data services using isolated ports and synthetic records."""

import argparse
import asyncio
from contextlib import closing
import os
from pathlib import Path
import socket
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4

from after_sales_agent.rag.faq.contracts import FAQContractError, IndexConfig
from after_sales_agent.faq_index import check_managed_index, rebuild_managed_index
from after_sales_agent.rag.faq.sync import FaqIndexSynchronizer
from after_sales_agent.rag import ChromaFAQRetriever
from s7 import Infrastructure, require_local_docker
from test_faq_index_sync import FakeAuthority, FakeEmbedder, make_source, request_for


async def verify(source, restored, mysql_port, chroma_port, redis_port=16379):
    source.up(mysql_port, chroma_port, redis_port)
    assert set(source.compose("config", "--services", capture=True).splitlines()) == {"mysql", "chroma", "redis"}
    assert source.sql("SELECT VERSION()") == "8.4.13"
    with socket.create_connection(("127.0.0.1", mysql_port), timeout=3) as connection:
        assert connection.recv(1024)[4] == 10  # MySQL protocol version
    source.sql("CREATE TABLE fixture (name VARCHAR(40) PRIMARY KEY); INSERT INTO fixture VALUES ('s7-fake')")
    with closing(sqlite3.connect(source.checkpoint)) as database:
        database.execute("CREATE TABLE app_sessions (id TEXT PRIMARY KEY)")
        database.execute("INSERT INTO app_sessions VALUES ('s7-fake')")
        database.commit()
    with TemporaryDirectory() as temporary:
        directory = Path(temporary)
        local = directory / "unused-local-index"
        config = IndexConfig("fake-embedding", 4, "s7_infra_fixture")
        item = make_source(config)
        authority = FakeAuthority([item])
        embedder = FakeEmbedder()
        worker = FaqIndexSynchronizer(local, authority, embedder, config=config, enabled=True,
                                      chroma_url=source.chroma_url)
        await worker.sync(request_for(item))
        authority.sources[item["faq_id"]]["sync_state"] = "READY"
        source.compose("restart", "chroma")
        source.wait_for_chroma()
        retriever = ChromaFAQRetriever(local, embedder, authority=authority, config=config, chroma_url=source.chroma_url)
        assert len(await retriever.search("会真实退款吗？")) == 1
        staging = IndexConfig("fake-embedding", 4, "s7_infra_staging")
        report = await rebuild_managed_index(directory / "manifest", staging, authority, embedder,
                                             chroma_url=source.chroma_url)
        assert report["count"] == 1 and (directory / "manifest/rebuild-manifest.json").is_file()
        try:
            await rebuild_managed_index(directory / "other-manifest", staging, authority, embedder,
                                        chroma_url=source.chroma_url)
        except FAQContractError as error:
            assert error.code == "FAQ_REBUILD_TARGET_NOT_ISOLATED"
        else:
            raise AssertionError("An existing collection was accepted for rebuild")

        backup = source.directory / "snapshot"
        source.backup(backup)
        restored.restore(backup, mysql_port + 1, chroma_port + 1, redis_port + 1)
        assert restored.sql("SELECT name FROM fixture") == "s7-fake"
        with closing(sqlite3.connect(restored.checkpoint)) as database:
            assert database.execute("SELECT id FROM app_sessions").fetchone() == ("s7-fake",)
        checked = await check_managed_index(local, config, authority, chroma_url=restored.chroma_url)
        assert checked["count"] == 1

        authority.delete(item["faq_id"])
        assert await retriever.search("会真实退款吗？") == []
        await worker.sync(request_for(authority.sources[item["faq_id"]]))
        checked = await check_managed_index(local, config, authority, chroma_url=source.chroma_url)
        assert checked["count"] == 0 and not local.exists()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mysql-port", type=int, default=13309, help="uses this port and the following port")
    parser.add_argument("--chroma-port", type=int, default=18001, help="uses this port and the following port")
    parser.add_argument("--redis-port", type=int, default=16379, help="uses this cache port and the following port")
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("Run S7 infrastructure verification without Python -O")
    os.umask(0o077)
    os.environ.pop("DASHSCOPE_API_KEY", None)
    require_local_docker()
    run = uuid4().hex[:10]
    source, restored = [Infrastructure(f"{label}-{run}") for label in ("infra-check", "infra-restore")]
    try:
        asyncio.run(verify(source, restored, args.mysql_port, args.chroma_port, args.redis_port))
        print(f"{run}: MySQL and Chroma HTTP, restart, FAQ source guards and independent restore passed")
    finally:
        for stack in (restored, source):
            if stack.directory.exists():
                stack.compose("down")


if __name__ == "__main__":
    main()
