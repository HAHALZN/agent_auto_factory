from __future__ import annotations

from typing import IO, Any

import boto3  # type: ignore[import-untyped]
from botocore.config import Config  # type: ignore[import-untyped]
from botocore.exceptions import ClientError  # type: ignore[import-untyped]

from agent_sdk.settings import Settings


class ArtifactObjectStore:
    def __init__(self, settings: Settings) -> None:
        self.bucket = settings.minio_bucket
        credentials = {
            "aws_access_key_id": settings.minio_access_key,
            "aws_secret_access_key": settings.minio_secret_key.get_secret_value(),
            "region_name": "us-east-1",
            "config": Config(signature_version="s3v4"),
        }
        self.client: Any = boto3.client(
            "s3",
            endpoint_url=settings.minio_endpoint,
            **credentials,
        )
        self.signing_client: Any = boto3.client(
            "s3",
            endpoint_url=settings.minio_public_endpoint,
            **credentials,
        )

    def ensure_bucket(self) -> None:
        try:
            self.client.head_bucket(Bucket=self.bucket)
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            if code not in {"404", "NoSuchBucket", "NotFound"}:
                raise
            self.client.create_bucket(Bucket=self.bucket)

    def upload(self, object_key: str, source: IO[bytes], *, content_type: str) -> None:
        self.ensure_bucket()
        source.seek(0)
        self.client.upload_fileobj(
            source,
            self.bucket,
            object_key,
            ExtraArgs={"ContentType": content_type},
        )

    def download(self, object_key: str) -> bytes:
        response = self.client.get_object(Bucket=self.bucket, Key=object_key)
        return bytes(response["Body"].read())

    def delete(self, object_key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=object_key)

    def presigned_download(self, object_key: str, *, expires_seconds: int = 300) -> str:
        return str(
            self.signing_client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket, "Key": object_key},
                ExpiresIn=expires_seconds,
            )
        )
