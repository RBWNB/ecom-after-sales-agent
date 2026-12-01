"""Explicit, idempotent initialization of the six frozen demonstration sources.

This only writes authoritative source records through Java. It never rebuilds
an index or reads credentials. A separately enabled worker may index them.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import uuid

import httpx

from after_sales_agent.faq_index import read_approved_demo_faqs
from after_sales_agent.service_auth import java_client


async def seed(java_url: str) -> list[dict]:
    results = []
    async with java_client(base_url=java_url.rstrip("/"), timeout=10) as client:
        for faq in read_approved_demo_faqs():
            metadata = faq["metadata"]
            request = {"faq_id": faq["id"],
                "request_id": str(uuid.uuid5(uuid.NAMESPACE_URL, "after-sales-seed:" + faq["id"])),
                "title": metadata["title"], "category": metadata["category"],
                "questions": metadata["questions"], "answer": metadata["source_text"],
                "tags": metadata["tags"], "source_name": metadata["source_name"],
                "source_location": metadata["source_location"], "version": metadata["version"],
                "confirmed": True}
            response = await client.post("/internal/faqs/seed", json=request)
            response.raise_for_status()
            body = response.json()
            results.append({"faq_id": body["faq_id"], "deleted": body["deleted"],
                            "sync_state": body["sync_state"]})
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize six fixed demo FAQ sources through Java; no model calls")
    parser.add_argument("--java-url", default=os.getenv("JAVA_BUSINESS_API", "http://127.0.0.1:8080"))
    parser.add_argument("--confirm-demo-seed", action="store_true", required=True,
                        help="Explicitly acknowledge source writes to the selected demo service")
    options = parser.parse_args()
    try:
        result = asyncio.run(seed(options.java_url))
    except (httpx.HTTPError, ValueError, KeyError):
        raise SystemExit("FAQ source initialization did not finish; inspect service status and retry the same fixed seed")
    print(json.dumps({"synthetic": True, "source_only": True, "items": result}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
