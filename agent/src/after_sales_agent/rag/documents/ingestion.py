"""Authenticated parsing and opt-in metadata suggestions before human confirmation."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path
import shutil
import uuid

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from after_sales_agent.service_auth import java_client, internal_token


class ParseRequest(BaseModel):
    """Java issues a bounded source identity; callers cannot select a URL or filesystem path."""
    model_config = ConfigDict(extra="forbid")
    version_id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    file_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class DocumentParser:
    """Bound child concurrency, wall time, output and memory; cancellation always reaps the child."""

    def __init__(self, *, timeout=20, concurrency=2, limits=None, image=None):
        self.image = image or os.getenv("KNOWLEDGE_PARSER_IMAGE", "after-sales-knowledge-parser:parser-v1")
        self.timeout = timeout
        self.slots = asyncio.Semaphore(concurrency)
        self.limits = limits or dict(file_bytes=10 * 1024 * 1024, pages=200, characters=500000,
            blocks=1000, zip_entries=2000, zip_bytes=50 * 1024 * 1024,
            zip_entry_bytes=10 * 1024 * 1024, zip_ratio=100, memory_bytes=512 * 1024 * 1024, cpu_seconds=15)

    @classmethod
    def from_environment(cls):
        """Read only non-secret parser settings; initial safety ceilings can be lowered explicitly."""
        instance = cls()
        for key, default in instance.limits.items():
            value = int(os.getenv("KNOWLEDGE_PARSE_" + key.upper(), str(default)))
            if value < 1 or value > default:
                raise ValueError("PARSER_LIMIT_CONFIGURATION")
            instance.limits[key] = value
        timeout = int(os.getenv("KNOWLEDGE_PARSE_TIMEOUT_SECONDS", "20"))
        concurrency = int(os.getenv("KNOWLEDGE_PARSE_CONCURRENCY", "2"))
        if not 1 <= timeout <= 20 or not 1 <= concurrency <= 2:
            raise ValueError("PARSER_LIMIT_CONFIGURATION")
        instance.timeout = timeout
        instance.slots = asyncio.Semaphore(concurrency)
        return instance

    async def parse(self, data: bytes, fmt: str) -> dict:
        if not data or len(data) > self.limits["file_bytes"]:
            raise ValueError("FILE_SIZE")
        # Only a safe allowlist reaches the child, including no API or service credentials.
        child_env = {"PATH": os.defpath, "HOME": str(Path.home())}
        docker = shutil.which("docker")
        if docker is None:
            raise ValueError("PARSER_RUNTIME_UNAVAILABLE")
        name = "knowledge-parse-" + uuid.uuid4().hex
        async with asyncio.timeout(self.timeout):
            async with self.slots:
                process = await asyncio.create_subprocess_exec(docker, "run", "--rm", "--pull=never",
                    "--name", name, "--network=none", "--read-only", "--cap-drop=ALL",
                    "--security-opt=no-new-privileges", "--user=65534:65534", "--pids-limit=32",
                    "--cpus=1", f"--memory={self.limits['memory_bytes']}",
                    f"--memory-swap={self.limits['memory_bytes']}", "-i", self.image,
                    fmt, json.dumps(self.limits),
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL, env=child_env)
                try:
                    output, _ = await process.communicate(data)
                finally:
                    if process.returncode is None:
                        process.kill()
                    await process.wait()
                    # Killing the CLI alone does not terminate the container. Cleanup names only our UUID.
                    async def cleanup():
                        child = await asyncio.create_subprocess_exec(docker, "rm", "-f", name,
                            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL, env=child_env)
                        try:
                            await asyncio.wait_for(child.wait(), 5)
                        except TimeoutError:
                            child.kill()
                            await child.wait()
                    await asyncio.shield(cleanup())
                if process.returncode or len(output) > 8 * 1024 * 1024:
                    raise ValueError("PARSE_REJECTED")
                result = json.loads(output)
                if "error" in result:
                    raise ValueError(result["error"])
                return result


router = APIRouter()
parser = DocumentParser.from_environment()


@router.post("/internal/admin/knowledge/parse")
async def parse_source(request: ParseRequest):
    if os.getenv("KNOWLEDGE_ENABLED", "false") != "true" or internal_token() is None:
        raise HTTPException(404, "KNOWLEDGE_DISABLED")
    base = os.getenv("JAVA_BUSINESS_API", "http://127.0.0.1:8080")
    async with java_client(base_url=base, timeout=10) as client:
        source = await client.get(f"/internal/knowledge/versions/{request.version_id}/source")
        source.raise_for_status()
        source = source.json()
        if source["file_hash"] != request.file_hash or source["deleted"]:
            raise HTTPException(409, "KNOWLEDGE_CONFLICT")
        data = bytearray()
        async with client.stream("GET", f"/internal/knowledge/versions/{request.version_id}/file") as response:
            response.raise_for_status()
            async for part in response.aiter_bytes():
                data.extend(part)
                if len(data) > parser.limits["file_bytes"]:
                    raise HTTPException(422, "FILE_SIZE")
    if hashlib.sha256(data).hexdigest() != request.file_hash:
        raise HTTPException(409, "FILE_HASH_MISMATCH")
    try:
        meta = source.get("metadata", {})
        if not meta.get("draft"):
            return await parser.parse(bytes(data), source["file_format"])
        if source.get("state") != "PARSING":
            raise HTTPException(409, "STALE_PARSE")
        pictures = []
        if meta.get("mineru"):
            from .mineru import parse_pdf
            if source["file_format"] != "pdf" or not os.getenv("MINERU_TOKEN"):
                raise HTTPException(424, "MINERU_DISABLED")
            try:
                async with parser.slots:
                    snapshot, pictures = await parse_pdf(request.version_id, bytes(data), parser.limits,
                                                         Path(os.environ["KNOWLEDGE_INDEX_PATH"]), os.environ["MINERU_TOKEN"])
            except Exception:
                raise HTTPException(422, "MINERU_FAILED") from None
        else:
            snapshot = await parser.parse(bytes(data), source["file_format"])
        suggestions = []
        if meta.get("assist"):
            from .prefill import suggest
            # Recheck the version after potentially slow cloud polling before another disclosure.
            async with java_client(base_url=base, timeout=10) as client:
                current = await client.get(f"/internal/knowledge/versions/{request.version_id}/source")
                current.raise_for_status()
                latest = current.json()
            if (latest["deleted"] or latest["state"] != "PARSING" or latest["file_hash"] != request.file_hash
                    or not latest["metadata"].get("assist")):
                raise HTTPException(409, "STALE_PARSE")
            suggestions = await suggest(snapshot, request.version_id)
        return {"snapshot": snapshot, "suggestions": suggestions, "image_pages": pictures}
    except TimeoutError:
        raise HTTPException(422, "PARSE_TIMEOUT") from None
    except (ValueError, OSError):
        raise HTTPException(422, "PARSE_REJECTED") from None
