"""Paperless-ngx REST client (documents: search, details, thumbnail, file)."""

from datetime import date
from typing import Any

from sqlmodel.ext.asyncio.session import AsyncSession

from app.integrations.base import Binary, IntegrationError, request_bytes, request_json
from app.integrations.contracts import DocumentRecord, DocumentStore
from app.integrations.paperless.settings import PaperlessConfig, paperless_config

LABEL = "Paperless"
THUMBNAIL_MAX_BYTES = 2 * 1024 * 1024


def _date(value: Any) -> date | None:
    """`created` is a date (newer versions) or a timestamp (older ones)."""
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


class Paperless:
    def __init__(self, url: str, web_base: str, token: str, timeout: float):
        self.base = url
        self.web_base = web_base
        self.headers = {"Authorization": f"Token {token}", "Accept": "application/json"}
        self.timeout = timeout

    async def get(self, path: str, **params: Any) -> Any:
        return await request_json(
            LABEL,
            "GET",
            self.base + path,
            timeout=self.timeout,
            headers=self.headers,
            params=params or None,
        )

    def _record(self, item: Any) -> DocumentRecord:
        if not isinstance(item, dict) or not isinstance(item.get("id"), int):
            raise IntegrationError(f"{LABEL} returned an unexpected document")
        document_id = item["id"]
        return DocumentRecord(
            id=document_id,
            title=str(item.get("title") or f"Document {document_id}")[:255],
            created=_date(item.get("created")),
            filename=item.get("original_file_name") or None,
            url=f"{self.web_base}/documents/{document_id}/details",
        )

    async def count(self) -> int:
        data = await self.get("/api/documents/", page_size=1)
        return int((data or {}).get("count") or 0)

    async def search(self, text: str | None, limit: int) -> list[DocumentRecord]:
        params: dict[str, Any] = {"page_size": limit}
        if text and text.strip():
            params["query"] = text.strip()
        else:
            params["ordering"] = "-created"
        data = await self.get("/api/documents/", **params)
        results = (data or {}).get("results") if isinstance(data, dict) else None
        return [self._record(item) for item in (results or [])[:limit]]

    async def document(self, document_id: int) -> DocumentRecord:
        return self._record(await self.get(f"/api/documents/{document_id}/"))

    async def thumbnail(self, document_id: int) -> Binary:
        return await request_bytes(
            LABEL,
            f"{self.base}/api/documents/{document_id}/thumb/",
            timeout=self.timeout,
            max_bytes=THUMBNAIL_MAX_BYTES,
            headers=self.headers,
        )

    async def download(self, document_id: int, max_bytes: int) -> Binary:
        """The archived PDF (or the original if there is none)."""
        return await request_bytes(
            LABEL,
            f"{self.base}/api/documents/{document_id}/download/",
            timeout=self.timeout,
            max_bytes=max_bytes,
            headers=self.headers,
        )


def _conforms(paperless: Paperless) -> DocumentStore:
    """mypy checks here that the client fulfils its contract."""
    return paperless


def client_for(config: PaperlessConfig) -> Paperless | None:
    if not config.url or not config.token:
        return None
    return Paperless(
        config.url,
        config.web_base,
        config.token.get_secret_value(),
        config.timeout_seconds,
    )


async def client(session: AsyncSession | None = None) -> Paperless | None:
    """The configured client, or None when Paperless is not set up."""
    return client_for(await paperless_config(session))
