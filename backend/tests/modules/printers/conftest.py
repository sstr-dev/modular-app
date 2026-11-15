"""Fake Spoolman/FilaMan servers shared by inventory and profile tests."""

import pytest

from app.core.exceptions import DomainError
from app.modules.printers.config import get_settings
from app.modules.printers.inventory import base, filaman, spoolman
from tests.modules.printers.inventory_data import (
    FILAMAN_FILAMENT,
    FILAMAN_SPOOL,
    FILAMENTS,
    SPOOLS,
)


class FakeServer:
    def __init__(self, routes: dict, label: str):
        self.routes = routes
        self.label = label
        self.calls = []
        self.fail = False
        # Failure after sending (timeout): the request may have arrived.
        self.timeout = False

    async def __call__(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        if self.fail:
            raise base.InventoryError(
                f"{self.label} is unreachable (ConnectError)", may_have_arrived=False
            )
        if self.timeout and method in ("PUT", "POST"):
            raise base.InventoryError(f"{self.label} is unreachable (ReadTimeout)")
        if (method, path) not in self.routes:
            raise DomainError(status_code=404, detail=f"Not found in {self.label}")
        return self.routes[(method, path)]

    def writes(self):
        return [call for call in self.calls if call[0] in ("PUT", "POST")]


@pytest.fixture
def settings(monkeypatch):
    current = get_settings()
    for name in ("SPOOLMAN_URL", "FILAMAN_URL", "FILAMAN_API_KEY", "SPOOL_INVENTORY"):
        monkeypatch.setattr(current, name, None)
    return current


@pytest.fixture
def fake(monkeypatch, settings):
    monkeypatch.setattr(settings, "SPOOLMAN_URL", "http://spoolman:7912")
    server = FakeServer(
        {
            ("GET", "/info"): {"version": "0.22.1"},
            ("GET", "/spool"): [SPOOLS[7], {"no": "id"}],
            ("GET", "/spool/7"): SPOOLS[7],
            ("GET", "/spool/8"): SPOOLS[8],
            ("GET", "/filament"): FILAMENTS,
            ("PUT", "/spool/7/use"): SPOOLS[7],
            ("PUT", "/spool/8/use"): SPOOLS[8],
        },
        "Spoolman",
    )
    monkeypatch.setattr(spoolman, "request", server)
    return server


@pytest.fixture
def fake_filaman(monkeypatch, settings):
    monkeypatch.setattr(settings, "FILAMAN_URL", "http://filaman:8000")
    page = {"page": 1, "page_size": 200, "total": 1}
    server = FakeServer(
        {
            ("GET", "/spools"): {**page, "items": [FILAMAN_SPOOL]},
            ("GET", "/spools/21"): FILAMAN_SPOOL,
            ("GET", "/locations"): {**page, "items": [{"id": 2, "name": "Dry box"}]},
            ("GET", "/filaments"): {**page, "items": [FILAMAN_FILAMENT]},
            ("POST", "/spools/21/consumptions"): {"id": 1},
        },
        "FilaMan",
    )
    monkeypatch.setattr(filaman, "request", server)
    return server
