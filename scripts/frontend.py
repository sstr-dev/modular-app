"""Download a pinned official Tailwind CLI, verify its digest, then build local CSS."""

import argparse
import hashlib
import json
import platform
import subprocess
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    """Use the standalone CLI so frontend builds need neither npm nor a CDN."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Rebuild CSS automatically when frontend sources change",
    )
    args = parser.parse_args()
    system = {"Linux": "linux", "Darwin": "macos"}.get(platform.system())
    machine = {"x86_64": "x64", "AMD64": "x64", "aarch64": "arm64", "arm64": "arm64"}.get(
        platform.machine()
    )
    name = f"tailwindcss-{system}-{machine}"
    lock = json.loads((ROOT / "scripts/tailwind-lock.json").read_text())
    if name not in lock["assets"]:
        raise SystemExit("Supported frontend build hosts: Linux/macOS x64/arm64")
    asset = lock["assets"][name]
    executable = ROOT / ".tools" / f"{name}-{lock['version']}"
    executable.parent.mkdir(exist_ok=True)
    if not executable.exists():
        with urllib.request.urlopen(asset["url"], timeout=60) as response:
            binary = response.read()
        if hashlib.sha256(binary).hexdigest() != asset["sha256"]:
            raise SystemExit("Tailwind download checksum mismatch")
        executable.write_bytes(binary)
        executable.chmod(0o755)
    if hashlib.sha256(executable.read_bytes()).hexdigest() != asset["sha256"]:
        raise SystemExit("Cached Tailwind checksum mismatch")
    (ROOT / "src/app/frontend/static/css").mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            str(executable),
            "-i",
            "src/app/frontend/input.css",
            "-o",
            "src/app/frontend/static/css/app.css",
            "--minify",
            *(["--watch"] if args.watch else []),
        ],
        cwd=ROOT,
        check=True,
    )


if __name__ == "__main__":
    main()
