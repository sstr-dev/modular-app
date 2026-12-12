"""Discover trusted Python plugins and publish bounded ZIP uploads atomically."""

import hashlib
import importlib.util
import inspect
import io
import logging
import shutil
import stat
import sys
import tempfile
import uuid
import zipfile
from pathlib import Path, PurePosixPath

from fastapi import APIRouter
from pydantic import BaseModel

from app.core.exceptions import DomainError
from app.modules.plugins.base import Plugin
from app.modules.plugins.schemas import PluginManifest

logger = logging.getLogger(__name__)
MAX_ARCHIVE_BYTES = 20 * 1024 * 1024
MAX_EXTRACTED_BYTES = 100 * 1024 * 1024
MAX_FILES = 1000


def discover(
    root: Path,
) -> tuple[dict[str, tuple[str, Path, PluginManifest]], dict[str, str]]:
    result: dict[str, tuple[str, Path, PluginManifest]] = {}
    errors: dict[str, str] = {}
    if not root.is_dir():
        return result, errors
    for folder in sorted(root.iterdir()):
        if folder.name.startswith(".") or not folder.is_dir() or folder.is_symlink():
            continue
        try:
            manifest = PluginManifest.model_validate_json(
                (folder / "plugin.json").read_bytes()
            )
            if folder.name != manifest.id or not (folder / "__init__.py").is_file():
                raise ValueError(
                    "Directory must match plugin ID and contain __init__.py"
                )
            digest = hashlib.sha256()
            for path in sorted(folder.rglob("*")):
                if "__pycache__" in path.parts or path.suffix == ".pyc":
                    continue
                if path.is_symlink():
                    raise ValueError("Symlinks are not supported")
                if path.is_file():
                    digest.update(str(path.relative_to(folder)).encode())
                    digest.update(path.read_bytes())
            result[manifest.id] = (digest.hexdigest(), folder, manifest)
        except Exception:
            logger.exception("Cannot discover plugin directory %s", folder.name)
            errors[folder.name] = "Invalid plugin package. Check backend logs."
    return result, errors


def load(folder: Path, manifest: PluginManifest, fingerprint: str) -> type[Plugin]:
    for cache in folder.rglob("__pycache__"):
        if cache.is_dir() and not cache.is_symlink():
            shutil.rmtree(cache, ignore_errors=True)
    name = f"_user_plugin_{manifest.id.replace('-', '_')}_{fingerprint}"
    # A private package namespace permits relative imports without sys.path mutation.
    spec = importlib.util.spec_from_file_location(
        name, folder / "__init__.py", submodule_search_locations=[str(folder)]
    )
    if spec is None or spec.loader is None:
        raise ValueError("Cannot load plugin package")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        # Compile source directly: folder updates must not reuse stale bytecode.
        exec(
            compile(
                (folder / "__init__.py").read_bytes(),
                str(folder / "__init__.py"),
                "exec",
            ),
            module.__dict__,
        )
        definition = module.Plugin
        if not isinstance(definition, type) or not issubclass(definition, Plugin):
            raise ValueError("Package must export a Plugin subclass")
        if inspect.isabstract(definition) or not all(
            inspect.iscoroutinefunction(getattr(definition, hook))
            for hook in ("start", "stop")
        ):
            raise ValueError("Plugin must implement async start and stop")
        for router in (definition.router,):
            if router is not None and not isinstance(router, APIRouter):
                raise ValueError("Plugin router must be an APIRouter")
        if not isinstance(definition.config_model, type) or not issubclass(
            definition.config_model, BaseModel
        ):
            raise ValueError("Plugin configuration must be a Pydantic model")
        definition.config_model.model_json_schema()
        if definition.manifest != manifest:
            raise ValueError("Plugin manifest must match plugin.json")
        return definition
    except BaseException:
        for key in list(sys.modules):
            if key == name or key.startswith(name + "."):
                del sys.modules[key]
        raise


def install(
    root: Path,
    archive: bytes,
    reserved: set[str],
    expected: tuple[str, str] | None = None,
) -> str:
    """Unpack, validate and publish a plugin ZIP; returns the plugin id.

    `expected` (id, version): the manifest must name exactly this plugin, e.g.
    for a package listed in the catalog.
    """
    if len(archive) > MAX_ARCHIVE_BYTES:
        raise DomainError(status_code=413, detail="Plugin ZIP exceeds 20 MiB")
    root.mkdir(parents=True, exist_ok=True)
    try:
        with (
            zipfile.ZipFile(io.BytesIO(archive)) as zip_file,
            tempfile.TemporaryDirectory(prefix=".install-", dir=root) as temporary,
        ):
            entries = zip_file.infolist()
            if (
                len(entries) > MAX_FILES
                or sum(item.file_size for item in entries) > MAX_EXTRACTED_BYTES
            ):
                raise ValueError("Archive exceeds extraction limits")
            seen = set()
            for item in entries:
                path = PurePosixPath(item.filename)
                mode = item.external_attr >> 16
                if (
                    path.is_absolute()
                    or ".." in path.parts
                    or "\\" in item.filename
                    or not path.parts
                    or path.parts[0].startswith(".")
                    or stat.S_ISLNK(mode)
                    or (stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR))
                    or path in seen
                ):
                    raise ValueError("Unsafe or duplicate archive entry")
                seen.add(path)
                if "__pycache__" in path.parts or path.suffix == ".pyc":
                    raise ValueError("Upload source files, not bytecode")
                target = Path(temporary).joinpath(*path.parts)
                if item.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with (
                        zip_file.open(item) as source,
                        target.open("wb") as destination,
                    ):
                        shutil.copyfileobj(source, destination)
            folder = Path(temporary)
            if not (folder / "plugin.json").is_file():
                children = list(folder.iterdir())
                if len(children) != 1 or not children[0].is_dir():
                    raise ValueError("ZIP must contain one plugin package")
                folder = children[0]
            manifest = PluginManifest.model_validate_json(
                (folder / "plugin.json").read_bytes()
            )
            if not (folder / "__init__.py").is_file():
                raise ValueError("Missing __init__.py")
            if expected and (manifest.id, manifest.version) != expected:
                raise ValueError("Package does not match the catalog entry")
            if manifest.id in reserved or (root / manifest.id).exists():
                raise DomainError(status_code=409, detail="Plugin already installed")
            # Validate the entry point before publishing a package to other workers.
            try:
                definition = load(folder, manifest, uuid.uuid4().hex)
                unload(definition)
            except Exception as exc:
                raise ValueError("Plugin entry point cannot be imported") from exc
            # rename is atomic; a concurrent installation cannot replace a nonempty package.
            try:
                folder.rename(root / manifest.id)
            except OSError as exc:
                if (root / manifest.id).exists():
                    raise DomainError(
                        status_code=409, detail="Plugin already installed"
                    ) from exc
                raise
            return manifest.id
    except (
        ValueError,
        OSError,
        zipfile.BadZipFile,
        RuntimeError,
        KeyError,
    ) as exc:
        raise DomainError(
            status_code=422, detail="Invalid plugin ZIP or manifest"
        ) from exc


def unload(definition: type[Plugin]) -> None:
    name = definition.__module__.split(".")[0]
    if name.startswith("_user_plugin_"):
        for key in list(sys.modules):
            if key == name or key.startswith(name + "."):
                sys.modules.pop(key, None)
