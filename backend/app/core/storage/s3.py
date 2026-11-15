"""S3-compatible blob store (AWS S3, MinIO, Garage, Hetzner, ...).

boto3 is synchronous; calls run in worker threads. Downloads still go through
the backend (agents in the LAN may not reach the bucket).
"""

import asyncio
from collections.abc import AsyncIterator, Iterator
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.core.storage.base import (
    CHUNK,
    NAMESPACE,
    BlobMissingError,
    BlobStore,
    StorageSettings,
    is_blob_key,
)

if TYPE_CHECKING:
    from types_boto3_s3 import S3Client

MISSING = {"404", "NoSuchKey", "NotFound"}


def _missing(exc: ClientError) -> bool:
    return str(exc.response.get("Error", {}).get("Code")) in MISSING


class S3Store(BlobStore):
    def __init__(
        self, client: S3Client, bucket: str, prefix: str = "", endpoint: str = ""
    ):
        self.client = client
        self.bucket = bucket
        self.prefix = prefix
        self.endpoint = endpoint

    @classmethod
    def from_settings(cls, settings: StorageSettings) -> S3Store:
        assert settings.S3_BUCKET  # checked by StorageSettings
        secret = settings.S3_SECRET_ACCESS_KEY
        client = boto3.client(
            "s3",
            endpoint_url=settings.S3_ENDPOINT_URL,
            region_name=settings.S3_REGION,
            aws_access_key_id=settings.S3_ACCESS_KEY_ID,
            aws_secret_access_key=secret.get_secret_value() if secret else None,
            config=Config(
                connect_timeout=settings.S3_TIMEOUT_SECONDS,
                read_timeout=settings.S3_TIMEOUT_SECONDS,
                retries={"max_attempts": 3, "mode": "standard"},
                s3={"addressing_style": settings.S3_ADDRESSING_STYLE},
            ),
        )
        return cls(
            client,
            settings.S3_BUCKET,
            settings.S3_PREFIX,
            settings.S3_ENDPOINT_URL or "",
        )

    def _key(self, key: str) -> str:
        return self.prefix + key

    async def modified_at(self, key: str) -> datetime | None:
        try:
            response = await asyncio.to_thread(
                self.client.head_object, Bucket=self.bucket, Key=self._key(key)
            )
        except ClientError as exc:
            if _missing(exc):
                return None
            raise
        return response.get("LastModified")

    async def exists(self, key: str) -> bool:
        try:
            await asyncio.to_thread(
                self.client.head_object, Bucket=self.bucket, Key=self._key(key)
            )
        except ClientError as exc:
            if _missing(exc):
                return False
            raise
        return True

    async def write(self, key: str, path: Path) -> None:
        # Multipart for large files; the staged file is left to the caller.
        await asyncio.to_thread(
            self.client.upload_file, str(path), self.bucket, self._key(key)
        )

    async def read(self, key: str) -> AsyncIterator[bytes]:
        try:
            response = await asyncio.to_thread(
                self.client.get_object, Bucket=self.bucket, Key=self._key(key)
            )
        except ClientError as exc:
            if _missing(exc):
                raise BlobMissingError(key) from None
            raise
        body = response["Body"]
        try:
            while chunk := await asyncio.to_thread(body.read, CHUNK):
                yield chunk
        finally:
            body.close()

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(
            self.client.delete_object, Bucket=self.bucket, Key=self._key(key)
        )

    def _pages(self, prefix: str, **extra: Any) -> Iterator[Any]:
        paginator = self.client.get_paginator("list_objects_v2")
        return iter(paginator.paginate(Bucket=self.bucket, Prefix=prefix, **extra))

    async def blobs(self, namespace: str) -> AsyncIterator[tuple[str, int]]:
        if not NAMESPACE.match(namespace):
            return
        pages = self._pages(self._key(f"{namespace}/"))
        while (page := await asyncio.to_thread(next, pages, None)) is not None:
            for item in page.get("Contents", []):
                key = item["Key"].removeprefix(self.prefix)
                if is_blob_key(key):
                    yield key, item.get("Size", 0)

    async def namespaces(self) -> list[str]:
        pages = self._pages(self.prefix, Delimiter="/")
        found: list[str] = []
        while (page := await asyncio.to_thread(next, pages, None)) is not None:
            for item in page.get("CommonPrefixes", []):
                name = item["Prefix"].removeprefix(self.prefix).rstrip("/")
                if NAMESPACE.match(name):
                    found.append(name)
        return sorted(found)

    def describe(self) -> str:
        where = f"s3://{self.bucket}/{self.prefix}"
        return f"{where} ({self.endpoint})" if self.endpoint else where

    async def check(self) -> None:
        await asyncio.to_thread(self.client.head_bucket, Bucket=self.bucket)
