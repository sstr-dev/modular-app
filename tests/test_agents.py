"""Reconnect waits must remain bounded and cancellable without real network traffic."""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from app.agents.example import ExampleAgent
from app.config.settings import Settings


async def test_agent_reconnect_backoff_is_bounded_and_cancellation_propagates() -> None:
    sleep = AsyncMock(side_effect=[None, None, None, asyncio.CancelledError])
    settings = Settings(_env_file=None, agent_backoff_max=2)
    with (
        patch("app.agents.example.connect", side_effect=OSError("unavailable")),
        patch("app.agents.example.asyncio.sleep", sleep),
        patch("app.agents.example.random.uniform", return_value=0),
        pytest.raises(asyncio.CancelledError),
    ):
        await ExampleAgent(settings).run()
    assert [call.args[0] for call in sleep.await_args_list] == [1, 2, 2, 2]
