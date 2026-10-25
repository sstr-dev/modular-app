import importlib.util
import os
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import JSON, Column, Integer, MetaData, Table, null, select

ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.parametrize("action", ["start", "stop", "restart", "status", "logs"])
def test_shell_wrappers_preserve_arguments_and_working_directory(tmp_path, action):
    binary = tmp_path / "python3"
    binary.write_text('#!/bin/sh\nprintf "%s\\n" "$PWD" "$@"\n')
    binary.chmod(0o755)
    result = subprocess.run(
        ["bash", str(ROOT / f"scripts/{action}.sh"), "beat", "--timeout", "12"],
        cwd=tmp_path,
        env={**os.environ, "PATH": f"{tmp_path}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.splitlines() == [
        str(ROOT),
        str(ROOT / "scripts/processes.py"),
        action,
        "beat",
        "--timeout",
        "12",
    ]


def test_migration_wrapper_uses_backend(tmp_path):
    binary = tmp_path / "uv"
    binary.write_text('#!/bin/sh\nprintf "%s\\n" "$PWD" "$@"\n')
    binary.chmod(0o755)
    result = subprocess.run(
        ["bash", str(ROOT / "scripts/migrate.sh")],
        cwd=tmp_path,
        env={**os.environ, "PATH": f"{tmp_path}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.splitlines() == [
        str(ROOT / "backend"),
        "run",
        "--locked",
        "alembic",
        "upgrade",
        "head",
    ]


def test_build_local_and_explicit_compose(tmp_path):
    def run(*args):
        return subprocess.run(
            ["bash", str(ROOT / "scripts/build.sh"), *args],
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )

    result = run("--dry-run")
    assert result.returncode == 0
    assert "bun run --filter frontend build" in result.stdout
    assert run("api", "--dry-run").returncode == 2
    assert run("--no-cache", "--dry-run").returncode == 2
    compose = tmp_path / "application compose.yml"
    compose.write_text("services: {}\n")
    result = run("--compose-file", str(compose), "api", "worker", "--pull", "--dry-run")
    assert result.returncode == 0
    assert "build --pull api worker" in result.stdout
    assert (
        run("--compose-file", str(compose), "all", "api", "--dry-run").returncode == 2
    )
    assert (
        run("--compose-file", str(tmp_path / "missing.yml"), "--dry-run").returncode
        == 2
    )


@pytest.fixture
def transfer_module():
    spec = importlib.util.spec_from_file_location(
        "database_transfer_script", ROOT / "scripts/transfer_database.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_transfer_uses_current_models_and_drivers(transfer_module):
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from app.core.models import mapper_registry

    first = transfer_module.registered_metadata()
    assert {"jobs", "job_schedules", "user", "plugin"} <= set(first.tables)
    Table("test_only", first, Column("id", Integer, primary_key=True))
    assert "test_only" not in mapper_registry.metadata.tables
    assert "test_only" not in transfer_module.registered_metadata().tables
    assert transfer_module.normalize_url(
        "postgresql://user:password@localhost/db"
    ).startswith("postgresql+psycopg://")
    assert str(ROOT / "backend" / "data/test.db") in transfer_module.normalize_url(
        "sqlite:///data/test.db"
    )
    with pytest.raises(ValueError, match="valid PostgreSQL"):
        transfer_module.normalize_url("sqlite:///:memory:")
    assert ScriptDirectory.from_config(
        Config(str(ROOT / "backend/alembic.ini"))
    ).get_heads()


@pytest.mark.anyio
async def test_transfer_copy_preserves_json_and_sql_null(tmp_path, transfer_module):
    metadata = MetaData()
    table = Table(
        "sample",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("value", JSON),
    )
    source = transfer_module.database_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'source.db'}"
    )
    target = transfer_module.database_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'target.db'}"
    )
    try:
        async with source.begin() as connection:
            await connection.run_sync(metadata.create_all)
            await connection.execute(
                table.insert(),
                [{"id": 1, "value": {"items": [1, None]}}, {"id": 2, "value": None}],
            )
            await connection.execute(table.insert().values(id=3, value=null()))
        async with source.connect() as reader, target.begin() as writer:
            await writer.run_sync(metadata.create_all)
            assert await transfer_module.copy_tables(reader, writer, metadata, 1) == {
                "sample": 3
            }
            rows = (
                await writer.execute(
                    select(table.c.id, table.c.value, table.c.value.is_(None)).order_by(
                        table.c.id
                    )
                )
            ).all()
            assert rows == [
                (1, {"items": [1, None]}, False),
                (2, None, False),
                (3, None, True),
            ]
    finally:
        await source.dispose()
        await target.dispose()


def test_bootstrap_preserves_environment_and_uses_current_commands(tmp_path):
    import shutil

    (tmp_path / "scripts").mkdir()
    (tmp_path / "backend").mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ["common.sh", "bootstrap.sh"]:
        shutil.copyfile(ROOT / "scripts" / name, tmp_path / "scripts" / name)
    env_path = tmp_path / ".env"
    env_path.write_text("existing configuration\n")
    for name in ["uv", "bun"]:
        executable = bin_dir / name
        executable.write_text(f'#!/bin/sh\nprintf "%s\\n" "{name}:$PWD:$*"\n')
        executable.chmod(0o755)
    result = subprocess.run(
        ["bash", str(tmp_path / "scripts/bootstrap.sh")],
        env={**os.environ, "PATH": f"{bin_dir}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=True,
    )
    assert env_path.read_text() == "existing configuration\n"
    assert f"uv:{tmp_path / 'backend'}:sync --locked" in result.stdout
    assert (
        f"uv:{tmp_path / 'backend'}:run --locked alembic upgrade head" in result.stdout
    )
    assert (
        f"uv:{tmp_path / 'backend'}:run --locked python -m app.initial_data"
        in result.stdout
    )
    assert f"bun:{tmp_path}:install --frozen-lockfile" in result.stdout
    assert f"bun:{tmp_path}:run --filter frontend build" in result.stdout
    env_path.unlink()
    (tmp_path / ".env.example").write_text("template\n")
    result = subprocess.run(
        ["bash", str(tmp_path / "scripts/bootstrap.sh")],
        env={**os.environ, "PATH": f"{bin_dir}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert env_path.read_text() == "template\n"
    assert result.stdout == ""
