from typing import Any

import httpx2

from app.modules.jobs.registry import Handler, JobContext, RetryableJobError, register
from app.modules.jobs.schemas import WebhookConfig


async def deliver(payload: dict[str, Any], context: JobContext) -> None:
    config = WebhookConfig.model_validate(payload["config"])
    try:
        async with httpx2.AsyncClient(
            timeout=15, follow_redirects=False, trust_env=False
        ) as client:
            async with client.stream(
                "POST",
                str(config.url),
                json=payload.get("data", {}),
                headers={"Idempotency-Key": context.id},
            ) as response:
                if response.status_code == 429 or response.status_code >= 500:
                    raise RetryableJobError()
                if not 200 <= response.status_code < 300:
                    raise ValueError("Webhook rejected")
    except httpx2.TransportError as exc:
        raise RetryableJobError() from exc


register("webhook", Handler(deliver, WebhookConfig))
