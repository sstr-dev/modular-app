"""Check relative links (files and #anchors) in the repository's Markdown files.

Usage: python3 scripts/check-doc-links.py   (exit code 1 on broken links)
"""

import re
import subprocess
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LINK = re.compile(r"\]\(([^)\s]+)\)")
HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$", re.M)
FENCE = re.compile(r"^```.*?^```", re.M | re.S)


def slug(text: str) -> str:
    """GitHub/Forgejo-style heading anchor."""
    text = re.sub(r"[`*_]|\[([^\]]*)\]\([^)]*\)", r"\1", text).strip().lower()
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def anchors(path: Path) -> set[str]:
    seen: dict[str, int] = {}
    result = set()
    for heading in HEADING.findall(FENCE.sub("", path.read_text(encoding="utf-8"))):
        base = slug(heading)
        count = seen.get(base, 0)
        seen[base] = count + 1
        result.add(base if count == 0 else f"{base}-{count}")
    return result


SKIP_DIRS = {".git", ".local", "node_modules", ".venv", "build", "dist"}


def markdown_files() -> list[str]:
    """Tracked and untracked (not ignored) Markdown files; without git (CI
    containers may reject the checkout owner) walk the tree instead.

    Runs on the system Python of CI images (3.13): keep it to one exception
    type per `except`, 3.14's unparenthesized lists do not parse there.
    """
    try:
        listing = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "*.md"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        listing = None
    if listing is not None and listing.returncode == 0:
        return listing.stdout.split()
    return sorted(
        str(path.relative_to(ROOT))
        for path in ROOT.rglob("*.md")
        if not SKIP_DIRS.intersection(path.relative_to(ROOT).parts)
    )


def main() -> int:
    files = markdown_files()
    broken = 0
    for name in files:
        path = ROOT / name
        if not path.is_file():
            continue
        text = FENCE.sub("", path.read_text(encoding="utf-8"))
        for target in LINK.findall(text):
            if re.match(r"^[a-z][a-z0-9+.-]*:|^/", target):
                continue
            file_part, _, anchor = target.partition("#")
            dest = (path.parent / file_part).resolve() if file_part else path
            if not dest.exists():
                print(f"{name}: missing {target}")
                broken += 1
            elif anchor and dest.suffix == ".md" and anchor not in anchors(dest):
                print(f"{name}: no anchor {target}")
                broken += 1
    print(f"{len(files)} files checked, {broken} broken links")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
