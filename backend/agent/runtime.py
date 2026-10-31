"""Agent composition, enrollment and reconnect lifecycle; started by agent.main."""

import asyncio
import hashlib
import logging
import random
import time
import uuid

import httpx2 as httpx
from pydantic import ValidationError
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, WebSocketException

from agent.commands import CommandProcessor
from agent.config import AgentSettings, read_document, save_credential
from agent.database import Cache
from agent.module_manager import ModuleManager
from agent.modules import (
    ModuleDefinition,
)
from agent.schemas import AgentConfiguration
from agent.transport import AgentTransport

logger = logging.getLogger("agent.runtime")


def connection_failure(exc: BaseException) -> str:
    """Report nested failure types and protocol codes, never exception text."""
    pending = [exc]
    summaries = []
    while pending and len(summaries) < 8:
        error = pending.pop()
        if isinstance(error, BaseExceptionGroup):
            pending.extend(reversed(error.exceptions[:8]))
            continue
        summary = type(error).__name__
        if isinstance(error, ConnectionClosed):
            received = error.rcvd.code if error.rcvd else None
            sent = error.sent.code if error.sent else None
            summary += f" received_close={received} sent_close={sent}"
        if summary not in summaries:
            summaries.append(summary)
    return "; ".join(summaries)


class AgentRuntime:
    def __init__(
        self,
        settings: AgentSettings,
        cache: Cache,
        modules: dict[str, ModuleDefinition] | None = None,
    ):
        self.settings, self.cache = settings, cache
        self.modules = ModuleManager(
            cache,
            modules,
            transfer_directory=settings.transfer_directory,
            transfer_chunk_bytes=settings.transfer_chunk_bytes,
        )
        self.commands = CommandProcessor(
            self.modules,
            concurrency=settings.command_concurrency,
            max_message_bytes=settings.max_message_bytes,
        )

    async def credentials(self, client: httpx.AsyncClient) -> dict:
        settings = self.settings
        if settings.enrollment_token is not None:
            if settings.agent_id is None:
                raise ValueError("Enrollment requires AGENT_ID")
            response = await client.post(
                settings.backend_url + "/enroll",
                json={
                    "agent_id": str(settings.agent_id),
                    "enrollment_token": settings.enrollment_token.get_secret_value(),
                },
            )
            response.raise_for_status()
            credential = {**response.json(), "backend_url": settings.backend_url}
            await asyncio.to_thread(
                save_credential, settings.credential_file, credential
            )
            settings.enrollment_token = None
        else:
            credential = await asyncio.to_thread(
                read_document, settings.credential_file
            )
        if credential.get("backend_url") != settings.backend_url:
            raise ValueError("Credential belongs to a different backend")
        if settings.agent_id and str(settings.agent_id) != credential.get("agent_id"):
            raise ValueError("Credential belongs to a different agent")
        return {
            "agent_id": str(uuid.UUID(credential["agent_id"])),
            "credential": credential["credential"],
        }

    async def run(self) -> None:
        try:
            await self.connect_loop()
        finally:
            await self.commands.close()
            await self.modules.close()

    async def connect_loop(self) -> None:
        async with httpx.AsyncClient(
            timeout=15, trust_env=False, follow_redirects=False
        ) as client:
            credential = await self.credentials(client)
            self.modules.scope = hashlib.sha256(
                (self.settings.backend_url + ":" + credential["agent_id"]).encode()
            ).hexdigest()
            self.config_cache = self.cache.namespace(self.modules.scope + ":config")
            cached = await self.config_cache.get("applied")
            if cached is not None:
                try:
                    self.modules.configuration = AgentConfiguration.model_validate(
                        cached.get("configuration")
                        if isinstance(cached, dict)
                        else None
                    )
                except ValidationError:
                    await self.config_cache.delete("applied")
                    logger.warning("Discarded invalid cached configuration")
            delay = 1.0
            while True:
                started = time.monotonic()
                try:
                    response = await client.post(
                        self.settings.backend_url + "/token", json=credential
                    )
                    response.raise_for_status()
                    token = response.json()["access_token"]
                    url = (
                        self.settings.backend_url.replace(
                            "https://", "wss://", 1
                        ).replace("http://", "ws://", 1)
                        + "/ws"
                    )
                    async with connect(
                        url,
                        additional_headers={"Authorization": f"Bearer {token}"},
                        max_size=self.settings.max_message_bytes,
                        max_queue=16,
                        open_timeout=10,
                        close_timeout=5,
                        ping_interval=20,
                        ping_timeout=20,
                        proxy=None,
                    ) as socket:
                        logger.info("Agent connected")
                        async with asyncio.timeout(840):
                            await AgentTransport(
                                socket,
                                self.modules,
                                self.commands,
                                self.config_cache,
                                self.settings,
                            ).run()
                except (
                    httpx.HTTPError,
                    WebSocketException,
                    OSError,
                    TimeoutError,
                    ValueError,
                    ExceptionGroup,
                ) as exc:
                    # Never log exception text: connection errors may contain authentication headers.
                    logger.warning(
                        "Connection ended (%s); reconnecting", connection_failure(exc)
                    )
                delay = 1.0 if time.monotonic() - started > 60 else min(delay * 2, 60)
                await asyncio.sleep(delay + random.uniform(0, 1))
