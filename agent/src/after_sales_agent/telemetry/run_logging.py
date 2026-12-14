"""Send safe run metadata to Java without changing a workflow's business result."""

import logging

import httpx

from after_sales_agent.service_auth import java_client

LOGGER = logging.getLogger(__name__)


async def report_run(java_api, run_id, metadata):
    """Bound reporting time so a telemetry failure cannot hold a workflow indefinitely."""
    async with java_client(base_url=java_api, timeout=1) as client:
        try:
            result = await client.post(f"/internal/telemetry/agent-runs/{run_id}", json=metadata)
            result.raise_for_status()
        except httpx.HTTPError as error:
            LOGGER.warning("运行日志未送达 (%s): %s", run_id, type(error).__name__)
