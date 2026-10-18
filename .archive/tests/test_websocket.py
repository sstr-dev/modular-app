"""Exercise the shared client/agent envelope and controlled invalid-input handling."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect


def test_handshake_ping_and_validation_keep_connection_usable(client: TestClient) -> None:
    request_id = str(uuid4())
    with client.websocket_connect("/ws") as websocket:
        websocket.send_json({"version": 1, "type": "hello", "agent_name": "test-agent"})
        assert websocket.receive_json()["type"] == "welcome"
        websocket.send_text("not json")
        assert websocket.receive_json()["type"] == "error"
        websocket.send_json({"type": "event"})
        assert websocket.receive_json()["type"] == "error"
        websocket.send_json({"type": "ping", "request_id": request_id})
        response = websocket.receive_json()
        assert response["type"] == "pong"
        assert response["request_id"] == request_id


def test_oversized_frame_is_closed(client: TestClient) -> None:
    with client.websocket_connect("/ws") as websocket:
        websocket.send_text("x" * 16385)
        with pytest.raises(WebSocketDisconnect) as error:
            websocket.receive_text()
        assert error.value.code == 1009


def test_binary_frame_is_closed_without_crashing_api(client: TestClient) -> None:
    with client.websocket_connect("/ws") as websocket:
        websocket.send_bytes(b"unsupported")
        with pytest.raises(WebSocketDisconnect) as error:
            websocket.receive_text()
        assert error.value.code == 1003
    assert client.get("/health").status_code == 200


def test_typed_event_reaches_connected_peer(client: TestClient) -> None:
    from app.core.events.bus import TaskChanged
    from app.modules.tasks.domain import TaskStatus

    task_id = uuid4()
    with client.websocket_connect("/ws") as websocket:
        websocket.send_json({"type": "hello"})
        assert websocket.receive_json()["type"] == "welcome"
        client.portal.call(
            client.app.state.container.events.publish,
            TaskChanged(task_id=task_id, status=TaskStatus.SUCCESS),
        )
        response = websocket.receive_json()
        assert response["type"] == "event"
        assert response["event"]["task_id"] == str(task_id)
        assert response["event"]["status"] == "SUCCESS"
