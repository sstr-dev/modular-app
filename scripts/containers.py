"""Container tooling and selected Compose services, independent of API settings."""

import os
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Annotated

from pydantic import Field, StringConstraints, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]
ServiceName = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")]


class ContainerSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )
    CONTAINER_COMMAND: tuple[str, ...] = Field(default=("docker",), min_length=1)
    COMPOSE_COMMAND: tuple[str, ...] = Field(
        default=("docker", "compose"), min_length=1
    )
    CONTAINER_SERVICES: tuple[ServiceName, ...] = ("valkey",)
    COMPOSE_PROFILES: str = ""

    @field_validator("CONTAINER_COMMAND", "COMPOSE_COMMAND")
    @classmethod
    def validate_command(cls, command: tuple[str, ...]) -> tuple[str, ...]:
        if any(not part.strip() or "\0" in part for part in command):
            raise ValueError(
                "Command entries must be nonempty strings without NUL bytes"
            )
        return command


def main() -> None:
    """Preserve argument boundaries and never evaluate commands through a shell."""
    modes = {"container", "compose", "start", "stop", "restart", "status"}
    if len(sys.argv) < 2 or sys.argv[1] not in modes:
        raise SystemExit(
            "Usage: containers.py container|compose [args...] or start|stop|restart|status [--dry-run]"
        )
    mode, arguments = sys.argv[1], sys.argv[2:]
    try:
        settings = ContainerSettings()
        print(settings)
    except ValidationError as exc:
        fields = ", ".join(".".join(map(str, error["loc"])) for error in exc.errors())
        raise SystemExit(f"Invalid container configuration: {fields}") from None
    if mode in {"container", "compose"}:
        base = (
            settings.COMPOSE_COMMAND
            if mode == "compose"
            else settings.CONTAINER_COMMAND
        )
        command = [*base, *arguments]
        dry_run = False
    else:
        if arguments not in ([], ["--dry-run"]):
            raise SystemExit(
                "Select services using CONTAINER_SERVICES; only --dry-run is accepted"
            )
        dry_run = bool(arguments)
        if not settings.CONTAINER_SERVICES:
            print("No container services selected; nothing to do.")
            return
        action = {
            "start": ["up", "-d", "--no-deps"],
            "stop": ["stop"],
            "restart": ["restart", "--no-deps"],
            "status": ["ps"],
        }[mode]
        command = [*settings.COMPOSE_COMMAND, *action, *settings.CONTAINER_SERVICES]
    environment = os.environ.copy()
    if mode != "container":
        environment["COMPOSE_PROFILES"] = settings.COMPOSE_PROFILES
    if dry_run:
        print(shlex.join([f"COMPOSE_PROFILES={settings.COMPOSE_PROFILES}", *command]))
        return
    try:
        result = subprocess.run(command, cwd=ROOT, env=environment, check=False)
    except FileNotFoundError:
        raise SystemExit(f"Container command not found: {command[0]}") from None
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
