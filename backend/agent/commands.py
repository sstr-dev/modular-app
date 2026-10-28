"""Bounded command tasks and RAM results, independent of socket sessions."""

import asyncio
import hashlib
import json
import logging
import uuid
from datetime import UTC, datetime

from agent.models import AgentMessage, CommandStatus
from agent.module_manager import ModuleManager
from agent.modules import Payload

logger = logging.getLogger("agent.commands")


class CommandProcessor:
    def __init__(
        self,
        modules: ModuleManager,
        *,
        concurrency: int = 4,
        max_message_bytes: int = 4 * 1024 * 1024,
    ):
        self.modules = modules
        self.max_message_bytes = max_message_bytes
        self.results: dict[str, dict] = {}
        self.running: dict[str, asyncio.Task] = {}
        self.slots = asyncio.Semaphore(concurrency)

    def submit(self, message: dict) -> None:
        command_id = str(uuid.UUID(message["id"]))
        signature = hashlib.sha256(
            json.dumps(
                {key: message.get(key) for key in ("topic", "device_id", "payload")},
                sort_keys=True,
            ).encode()
        ).hexdigest()
        existing = self.results.get(command_id)
        if existing:
            if existing["signature"] != signature:
                raise ValueError("Command ID was reused")
            if command_id not in self.running:
                existing["pending"] = True
            return
        if (
            sum(entry["pending"] for entry in self.results.values()) + len(self.running)
            >= 100
        ):
            raise ValueError("Unacknowledged result buffer full")
        if len(self.results) >= 1000:
            removable = next(
                (
                    key
                    for key, entry in self.results.items()
                    if not entry["pending"] and key not in self.running
                ),
                None,
            )
            if removable is None:
                raise ValueError("Command result buffer full")
            del self.results[removable]
        # Reserve the ID before scheduling; reconnects never execute it twice.
        self.results[command_id] = {
            "signature": signature,
            "pending": False,
            "response": None,
        }
        self.running[command_id] = asyncio.create_task(
            self._run(command_id, message), name=f"agent-command-{command_id}"
        )

    async def _run(self, command_id: str, message: dict) -> None:
        state: CommandStatus = "unknown"
        payload: Payload = {"error": "Execution interrupted; verify state"}
        try:
            deadline = datetime.fromisoformat(message["expires_at"]).replace(tzinfo=UTC)
            remaining = (deadline - datetime.now(UTC)).total_seconds()
            if remaining <= 0:
                state = "failed"
                payload = {"error": "Command expired"}
            else:
                async with asyncio.timeout(remaining):
                    async with self.slots:
                        state, payload = await self.execute(message)
        except TimeoutError:
            payload = {"error": "Execution deadline reached; verify state"}
        except asyncio.CancelledError:
            payload = {"error": "Execution cancelled; verify state"}
        except Exception as exc:
            logger.warning("Command failed (%s)", type(exc).__name__)
            payload = {"error": "Module could not confirm execution"}
        finally:
            response = {
                "version": 1,
                "id": uuid.uuid4(),
                "type": "command.result",
                "command_id": uuid.UUID(command_id),
                "status": state,
                "payload": payload,
            }
            try:
                result = AgentMessage.model_validate(
                    response, context={"max_message_bytes": self.max_message_bytes}
                )
            except ValueError:
                response.update(
                    status="unknown",
                    payload={
                        "error": "Invalid or oversized module result; verify state"
                    },
                )
                result = AgentMessage.model_validate(response)
            self.results[command_id].update(
                pending=True, response=result.model_dump(mode="json", exclude_none=True)
            )
            self.running.pop(command_id, None)

    async def wait_idle(self) -> None:
        while self.running:
            # A disconnected config handler must not cancel running commands.
            await asyncio.shield(asyncio.gather(*tuple(self.running.values())))

    async def close(self) -> None:
        tasks = tuple(self.running.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def execute(self, message: dict) -> tuple[CommandStatus, Payload]:
        if not self.modules.configured:
            return "failed", {"error": "Configuration not applied"}
        identity = uuid.UUID(message["device_id"]) if message.get("device_id") else None
        instance = next(
            (
                item
                for item in self.modules.configuration.module_instances()
                if item.id == identity
            ),
            None,
        )
        if identity and instance is None:
            return "failed", {"error": "Module instance not assigned"}
        allowed = (
            instance.allowed_actions
            if instance
            else self.modules.configuration.allowed_actions
        )
        module = self.modules.instances.get(identity)
        if message["topic"] not in allowed or module is None:
            return "failed", {"error": "Action not allowed"}
        return "succeeded", await module.execute(
            message["topic"], message.get("payload", {})
        )
