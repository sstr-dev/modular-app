"""Exercise liveness, frontend delivery and WSGI integration."""

from fastapi.testclient import TestClient


def test_health_and_status_are_available(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/api/v1/status").json()["modules"] == ["tasks", "webapps", "notes"]
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").status_code == 200


def test_flask_component_is_mounted(client: TestClient) -> None:
    assert client.get("/legacy/health").json() == {"status": "ok", "component": "flask"}


def test_frontend_uses_local_assets(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "/static/css/app.css" in response.text
    assert client.get("/static/css/app.css").status_code == 200
    assert client.get("/static/js/app.js").status_code == 200


def test_separated_api_does_not_serve_frontend_or_mount_flask() -> None:
    from app.api.fastapi.factory import create_app
    from app.config.settings import Settings

    settings = Settings(
        _env_file=None, events_enabled=False, serve_frontend=False, mount_flask=False
    )
    with TestClient(create_app(settings)) as separated:
        assert separated.get("/health").status_code == 200
        assert separated.get("/").status_code == 404
        assert separated.get("/static/css/app.css").status_code == 404
        assert separated.get("/legacy/health").status_code == 404
