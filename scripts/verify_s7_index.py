"""Create an isolated synthetic Chroma fixture for the S7 restore rehearsal."""

import asyncio
import json
import os
from pathlib import Path

from after_sales_agent.rag.faq.contracts import IndexConfig, JavaFAQAuthority
from after_sales_agent.faq_index import rebuild_managed_index


class FixtureEmbedder:
    """Supply deterministic test vectors only, without making external requests."""

    def __init__(self, dimension):
        self.vector = [1.0, *([0.0] * (dimension - 1))]

    async def embed_documents(self, documents):
        return [self.vector for _ in documents]


async def main():
    active = IndexConfig.from_env()
    config = IndexConfig(active.model, active.dimension, "s7_restore_fixture")
    target = Path(os.environ["FAQ_CHROMA_PATH"]) / "s7-acceptance"
    result = await rebuild_managed_index(target, config, JavaFAQAuthority(), FixtureEmbedder(config.dimension))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    asyncio.run(main())
