from datetime import UTC, datetime, timedelta

import pytest

from app.modules.audit.models import AuditLog

pytestmark = pytest.mark.anyio
URL = "/api/v1/logs/"


async def test_logs_require_permission(client, normal_user_token_headers):
    assert (await client.get(URL)).status_code == 401
    assert (await client.get(URL, headers=normal_user_token_headers)).status_code == 403


@pytest.mark.parametrize(
    "date_bound",
    ["2025-01-01T00:00:00Z", "2025-01-01T02:00:00+02:00", "2025-01-01T00:00:00"],
)
async def test_logs_filters_and_pagination(
    client, db, superuser_token_headers, date_bound
):
    start = datetime(2025, 1, 1, tzinfo=UTC)
    for i in range(3):
        db.add(
            AuditLog(
                username="audit-test",
                action="test-action",
                severity="WARNING",
                message=f"entry-{i}",
                timestamp=start + timedelta(days=i),
            )
        )
    db.add(
        AuditLog(
            username="audit-test", action="other", severity="INFO", timestamp=start
        )
    )
    await db.commit()
    params = {
        "search": "audit-test",
        "action": "test-action",
        "severity": "WARNING",
        "skip": 1,
        "limit": 1,
    }
    response = await client.get(URL, headers=superuser_token_headers, params=params)
    assert response.status_code == 200
    assert response.json()["count"] == 3
    assert [row["message"] for row in response.json()["data"]] == ["entry-1"]
    params.update(skip=0, from_date=date_bound, to_date=date_bound)
    response = await client.get(URL, headers=superuser_token_headers, params=params)
    assert response.json()["count"] == 1
    assert response.json()["data"][0]["message"] == "entry-0"
    assert (
        await client.get(URL, headers=superuser_token_headers, params={"limit": 0})
    ).status_code == 422
