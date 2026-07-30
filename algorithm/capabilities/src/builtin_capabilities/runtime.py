from __future__ import annotations

import asyncio
import hashlib
import io
import json
import mimetypes
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import Any, Protocol
from uuid import uuid4

from agent_contracts.base import JsonObject
from agent_contracts.common import AlgorithmArtifactRef


class WorkspaceArtifactStore(Protocol):
    workspace_id: str
    run_id: str

    async def read_bytes(self, logical_path: str) -> bytes: ...

    async def write_bytes(
        self,
        logical_path: str,
        value: bytes,
        *,
        content_type: str = "application/octet-stream",
    ) -> AlgorithmArtifactRef: ...

    async def read_json(self, logical_path: str) -> object: ...

    async def write_json(self, logical_path: str, value: object) -> AlgorithmArtifactRef: ...

    async def write_jsonl(
        self,
        logical_path: str,
        values: list[object],
    ) -> AlgorithmArtifactRef: ...

    async def publish(
        self,
        logical_path: str,
        *,
        filename: str | None = None,
        content_type: str | None = None,
    ) -> AlgorithmArtifactRef: ...


@dataclass(frozen=True)
class CapabilityExecutionContext:
    workspace_id: str
    run_id: str
    invocation_id: str
    artifact_workspace: WorkspaceArtifactStore
    model_gateway: Any | None = None
    resolved_secrets: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class CapabilityExecutionResult:
    output: JsonObject
    artifacts: list[AlgorithmArtifactRef] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)


class MemoryWorkspaceArtifactStore:
    def __init__(self, workspace_id: str, run_id: str) -> None:
        self.workspace_id = _safe_segment(workspace_id, "workspace_id")
        self.run_id = _safe_segment(run_id, "run_id")
        self._objects: dict[str, tuple[bytes, str]] = {}

    @property
    def prefix(self) -> str:
        return f"workspaces/{self.workspace_id}/runs/{self.run_id}/paper"

    async def read_bytes(self, logical_path: str) -> bytes:
        key = self._key(logical_path)
        try:
            return self._objects[key][0]
        except KeyError as exc:
            raise FileNotFoundError(logical_path) from exc

    async def write_bytes(
        self,
        logical_path: str,
        value: bytes,
        *,
        content_type: str = "application/octet-stream",
    ) -> AlgorithmArtifactRef:
        key = self._key(logical_path)
        self._objects[key] = (bytes(value), content_type)
        return _artifact_ref(key, value, content_type=content_type)

    async def read_json(self, logical_path: str) -> object:
        return json.loads((await self.read_bytes(logical_path)).decode("utf-8"))

    async def write_json(self, logical_path: str, value: object) -> AlgorithmArtifactRef:
        return await self.write_bytes(
            logical_path,
            _json_bytes(value),
            content_type="application/json",
        )

    async def write_jsonl(
        self,
        logical_path: str,
        values: list[object],
    ) -> AlgorithmArtifactRef:
        payload = b"".join(_json_bytes(value).rstrip(b"\n") + b"\n" for value in values)
        return await self.write_bytes(
            logical_path,
            payload,
            content_type="application/x-ndjson",
        )

    async def publish(
        self,
        logical_path: str,
        *,
        filename: str | None = None,
        content_type: str | None = None,
    ) -> AlgorithmArtifactRef:
        key = self._key(logical_path)
        try:
            value, stored_content_type = self._objects[key]
        except KeyError as exc:
            raise FileNotFoundError(logical_path) from exc
        return _artifact_ref(
            key,
            value,
            filename=filename,
            content_type=content_type or stored_content_type,
        )

    def _key(self, logical_path: str) -> str:
        return f"{self.prefix}/{_safe_logical_path(logical_path)}"


class LocalWorkspaceArtifactStore:
    def __init__(self, root: Path, workspace_id: str, run_id: str) -> None:
        self.workspace_id = _safe_segment(workspace_id, "workspace_id")
        self.run_id = _safe_segment(run_id, "run_id")
        self.root = root.resolve()
        self._content_types: dict[str, str] = {}

    @property
    def prefix(self) -> str:
        return f"workspaces/{self.workspace_id}/runs/{self.run_id}/paper"

    async def read_bytes(self, logical_path: str) -> bytes:
        return await asyncio.to_thread(self._path(logical_path).read_bytes)

    async def write_bytes(
        self,
        logical_path: str,
        value: bytes,
        *,
        content_type: str = "application/octet-stream",
    ) -> AlgorithmArtifactRef:
        path = self._path(logical_path)
        await asyncio.to_thread(path.parent.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(path.write_bytes, value)
        key = self._key(logical_path)
        self._content_types[key] = content_type
        return _artifact_ref(key, value, content_type=content_type)

    async def read_json(self, logical_path: str) -> object:
        return json.loads((await self.read_bytes(logical_path)).decode("utf-8"))

    async def write_json(self, logical_path: str, value: object) -> AlgorithmArtifactRef:
        return await self.write_bytes(
            logical_path,
            _json_bytes(value),
            content_type="application/json",
        )

    async def write_jsonl(
        self,
        logical_path: str,
        values: list[object],
    ) -> AlgorithmArtifactRef:
        payload = b"".join(_json_bytes(value).rstrip(b"\n") + b"\n" for value in values)
        return await self.write_bytes(
            logical_path,
            payload,
            content_type="application/x-ndjson",
        )

    async def publish(
        self,
        logical_path: str,
        *,
        filename: str | None = None,
        content_type: str | None = None,
    ) -> AlgorithmArtifactRef:
        value = await self.read_bytes(logical_path)
        key = self._key(logical_path)
        guessed = mimetypes.guess_type(filename or logical_path)[0]
        return _artifact_ref(
            key,
            value,
            filename=filename,
            content_type=content_type or self._content_types.get(key) or guessed,
        )

    def _key(self, logical_path: str) -> str:
        return f"{self.prefix}/{_safe_logical_path(logical_path)}"

    def _path(self, logical_path: str) -> Path:
        relative = Path(self._key(logical_path))
        candidate = (self.root / relative).resolve()
        if self.root not in candidate.parents:
            raise ValueError("artifact path escapes the configured workspace")
        return candidate


class TemporaryWorkspaceArtifactStore(LocalWorkspaceArtifactStore):
    def __init__(self, workspace_id: str, run_id: str) -> None:
        self._temporary_directory = TemporaryDirectory(prefix="agent-paper-")
        super().__init__(Path(self._temporary_directory.name), workspace_id, run_id)

    def close(self) -> None:
        self._temporary_directory.cleanup()


class S3WorkspaceArtifactStore:
    def __init__(
        self,
        *,
        client: Any,
        bucket: str,
        workspace_id: str,
        run_id: str,
    ) -> None:
        self.client = client
        self.bucket = bucket
        self.workspace_id = _safe_segment(workspace_id, "workspace_id")
        self.run_id = _safe_segment(run_id, "run_id")
        self._content_types: dict[str, str] = {}

    @property
    def prefix(self) -> str:
        return f"workspaces/{self.workspace_id}/runs/{self.run_id}/paper"

    async def read_bytes(self, logical_path: str) -> bytes:
        response = await asyncio.to_thread(
            self.client.get_object,
            Bucket=self.bucket,
            Key=self._key(logical_path),
        )
        return await asyncio.to_thread(response["Body"].read)

    async def write_bytes(
        self,
        logical_path: str,
        value: bytes,
        *,
        content_type: str = "application/octet-stream",
    ) -> AlgorithmArtifactRef:
        key = self._key(logical_path)
        await asyncio.to_thread(
            self.client.upload_fileobj,
            io.BytesIO(value),
            self.bucket,
            key,
            ExtraArgs={"ContentType": content_type},
        )
        self._content_types[key] = content_type
        return _artifact_ref(key, value, content_type=content_type)

    async def read_json(self, logical_path: str) -> object:
        return json.loads((await self.read_bytes(logical_path)).decode("utf-8"))

    async def write_json(self, logical_path: str, value: object) -> AlgorithmArtifactRef:
        return await self.write_bytes(
            logical_path,
            _json_bytes(value),
            content_type="application/json",
        )

    async def write_jsonl(
        self,
        logical_path: str,
        values: list[object],
    ) -> AlgorithmArtifactRef:
        payload = b"".join(_json_bytes(value).rstrip(b"\n") + b"\n" for value in values)
        return await self.write_bytes(
            logical_path,
            payload,
            content_type="application/x-ndjson",
        )

    async def publish(
        self,
        logical_path: str,
        *,
        filename: str | None = None,
        content_type: str | None = None,
    ) -> AlgorithmArtifactRef:
        value = await self.read_bytes(logical_path)
        key = self._key(logical_path)
        return _artifact_ref(
            key,
            value,
            filename=filename,
            content_type=content_type or self._content_types.get(key),
        )

    def _key(self, logical_path: str) -> str:
        return f"{self.prefix}/{_safe_logical_path(logical_path)}"


def _safe_logical_path(value: str) -> str:
    path = PurePosixPath(value)
    if not value or path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise ValueError("artifact paths must be non-empty relative paths without traversal")
    return path.as_posix()


def _safe_segment(value: str, name: str) -> str:
    if not value or "/" in value or "\\" in value or value in {".", ".."}:
        raise ValueError(f"{name} is not safe for use in an artifact prefix")
    return value


def _json_bytes(value: object) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        + b"\n"
    )


def _artifact_ref(
    key: str,
    value: bytes,
    *,
    filename: str | None = None,
    content_type: str | None = None,
) -> AlgorithmArtifactRef:
    return AlgorithmArtifactRef(
        artifact_id=str(uuid4()),
        filename=filename or PurePosixPath(key).name,
        content_type=content_type or "application/octet-stream",
        size_bytes=len(value),
        sha256=hashlib.sha256(value).hexdigest(),
        internal_object_key=key,
    )
