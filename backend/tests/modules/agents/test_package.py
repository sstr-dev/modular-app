"""The pip package of the agent stays in sync with the agent image."""

import tomllib
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[3]


def test_package_dependencies_match_agent_group():
    package = tomllib.loads((BACKEND / "agent" / "pyproject.toml").read_text())
    backend = tomllib.loads((BACKEND / "pyproject.toml").read_text())
    assert sorted(package["project"]["dependencies"]) == sorted(
        backend["dependency-groups"]["agent"]
    )
    assert package["project"]["scripts"]["modular-app-agent"] == "agent.main:cli"


def test_package_license_matches_repository():
    assert (BACKEND / "agent" / "LICENSE").read_text() == (
        BACKEND.parent / "LICENSE"
    ).read_text()
