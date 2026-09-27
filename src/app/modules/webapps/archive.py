"""Bounded archive extraction with no traversal, symlinks or executable installers."""

import shutil
import stat
import zipfile
from pathlib import Path, PurePosixPath

from app.modules.webapps.catalog import Installation

MAX_ZIP_BYTES = 100 * 1024 * 1024
MAX_EXTRACTED_BYTES = 512 * 1024 * 1024
MAX_FILES = 10000


def extract(archive: Path, target: Path, install: Installation) -> Path:
    """Validate all member names before writing and cap actual extracted bytes."""
    if archive.stat().st_size > MAX_ZIP_BYTES:
        raise ValueError("ZIP exceeds 100 MiB")
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as bundle:
        members = bundle.infolist()
        if (
            len(members) > MAX_FILES
            or sum(item.file_size for item in members) > MAX_EXTRACTED_BYTES
        ):
            raise ValueError("ZIP exceeds 10,000 entries or 512 MiB extracted")
        names: set[str] = set()
        for member in members:
            path = PurePosixPath(member.filename)
            mode = member.external_attr >> 16
            if (
                path.is_absolute()
                or ".." in path.parts
                or "\\" in member.filename
                or ":" in member.filename
                or stat.S_ISLNK(mode)
                or (stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR))
                or str(path) in names
                or member.flag_bits & 1
            ):
                raise ValueError("ZIP contains unsafe, duplicate or encrypted entries")
            names.add(str(path))
        written = 0
        for member in members:
            destination = target / member.filename
            if member.is_dir():
                destination.mkdir(parents=True, exist_ok=True)
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(member) as source, destination.open("xb") as output:
                while chunk := source.read(1024 * 1024):
                    written += len(chunk)
                    if written > MAX_EXTRACTED_BYTES:
                        raise ValueError("Extracted data exceeds 512 MiB")
                    output.write(chunk)
    source = target / install.strip_dir
    if not (source / "index.html").is_file():
        candidates = (
            sorted(source.glob(install.entry))
            if install.entry
            else sorted(source.rglob("index.html"))
        )
        candidates = [path for path in candidates if path.is_file()]
        if len(candidates) != 1:
            raise ValueError("ZIP needs one index.html or an unambiguous entry pattern")
        source = candidates[0].parent
        if candidates[0].name != "index.html":
            shutil.copyfile(candidates[0], source / "index.html")
    return source
