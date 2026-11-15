"""Register the printer module's content references for storage maintenance."""

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.storage.integrity import REFERENCES
from app.modules.printers.models import PrintFile, PrintMedia


async def print_file_references(session: AsyncSession) -> set[str]:
    return set((await session.exec(select(PrintFile.sha256).distinct())).all())


async def print_media_references(session: AsyncSession) -> set[str]:
    return set((await session.exec(select(PrintMedia.sha256).distinct())).all())


REFERENCES.update(
    {"print-files": print_file_references, "print-media": print_media_references}
)
