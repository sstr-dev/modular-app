"""HTTP responses serving stored blobs."""

from urllib.parse import quote

from fastapi.responses import FileResponse, StreamingResponse
from starlette.responses import Response

from app.core.storage.base import BlobMissingError, get_store


async def blob_response(key: str, filename: str, media_type: str) -> Response:
    """Attachment download; files on local storage are served directly."""
    store = get_store()
    path = store.local_path(key)
    if path is not None:
        if not path.is_file():
            raise BlobMissingError(key)
        return FileResponse(
            path,
            media_type=media_type,
            filename=filename,
            content_disposition_type="attachment",
        )
    if not await store.exists(key):
        raise BlobMissingError(key)
    return StreamingResponse(
        store.read(key),
        media_type=media_type,
        headers={
            "Content-Disposition": f"attachment; filename*=utf-8''{quote(filename)}"
        },
    )
