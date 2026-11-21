"""Agent version reported in the hello message."""

import pytest


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({"agent_version": "1.2.3"}, "1.2.3"),
        ({"agent_version": "main-abc1234"}, "main-abc1234"),
        ({"agent_version": "0.3.0.dev12+g1a2b"}, "0.3.0.dev12+g1a2b"),
        ({}, None),
        ({"agent_version": 3}, None),
        ({"agent_version": "x" * 65}, None),
        ({"agent_version": "1.0 <script>"}, None),
    ],
)
def test_reported_version(payload, expected):
    from app.modules.agents.service import reported_version

    assert reported_version(payload) == expected
