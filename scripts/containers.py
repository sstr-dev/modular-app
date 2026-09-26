"""Forward container CLI arguments using application command configuration."""

import subprocess
import sys
from pathlib import Path

from app.config.settings import Settings


def main() -> None:
    """Preserve argument boundaries; never execute configuration through a shell."""
    if len(sys.argv) < 2 or sys.argv[1] not in {"container", "compose"}:
        raise SystemExit("Usage: containers.py container|compose [arguments...]")
    settings = Settings()
    command = settings.compose_command if sys.argv[1] == "compose" else settings.container_command
    result = subprocess.run(
        [*command, *sys.argv[2:]],
        cwd=Path(__file__).resolve().parents[1],
        check=False,
    )
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
