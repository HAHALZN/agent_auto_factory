from __future__ import annotations

import io
import os
from uuid import uuid4

import pytest
from agent_sdk.artifacts import ArtifactObjectStore
from agent_sdk.settings import Settings

MINIO_ENDPOINT = os.environ.get("TEST_MINIO_ENDPOINT")
MINIO_SECRET = os.environ.get("TEST_MINIO_SECRET")

pytestmark = pytest.mark.skipif(
    not MINIO_ENDPOINT or not MINIO_SECRET,
    reason="a real MinIO integration endpoint is required",
)


@pytest.mark.integration
def test_artifact_round_trip_and_presigned_download() -> None:
    assert MINIO_ENDPOINT is not None
    assert MINIO_SECRET is not None
    settings = Settings(
        _env_file=None,
        minio_endpoint=MINIO_ENDPOINT,
        minio_public_endpoint="http://localhost:19000",
        minio_access_key="agent-factory",
        minio_secret_key=MINIO_SECRET,
        minio_bucket="agent-factory-integration",
    )
    store = ArtifactObjectStore(settings)
    object_key = f"integration/{uuid4()}"
    content = "患者病历仅用于受控 Artifact 测试。".encode()
    store.upload(object_key, io.BytesIO(content), content_type="text/plain")
    try:
        assert store.download(object_key) == content
        url = store.presigned_download(object_key, expires_seconds=60)
        assert "localhost:19000" in url
        assert "X-Amz-Signature=" in url
    finally:
        store.delete(object_key)
