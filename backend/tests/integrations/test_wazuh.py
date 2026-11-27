import json
import ssl

import httpx2 as httpx
import pytest
from pydantic import SecretStr

from app.core.exceptions import DomainError
from app.integrations.base import IntegrationError, error_reason, tls_verify
from app.integrations.wazuh import client
from app.integrations.wazuh.config import get_settings
from app.integrations.wazuh.settings import WazuhConfig, _check
from tests.integrations.fakes import mock_http

pytestmark = pytest.mark.anyio

API = "https://wazuh:55000"
INDEXER = "https://indexer:9200"


def configure(monkeypatch, indexer=True):
    settings = get_settings()
    values = {
        "WAZUH_URL": API, "WAZUH_USER": "asset-app",
        "WAZUH_PASSWORD": SecretStr("api-secret"),
        "WAZUH_INDEXER_URL": INDEXER if indexer else None,
        "WAZUH_INDEXER_USER": "asset-app" if indexer else None,
        "WAZUH_INDEXER_PASSWORD": SecretStr("idx-secret") if indexer else None,
        "WAZUH_CA_FILE": None, "WAZUH_VERIFY_TLS": True,
    }  # fmt: skip
    for name, value in values.items():
        monkeypatch.setattr(settings, name, value)


AGENTS = [
    {"id": "000", "name": "wazuh", "ip": "127.0.0.1", "status": "active",
     "version": "Wazuh v4.14.11", "os": {"name": "Debian GNU/Linux", "version": "13"},
     "lastKeepAlive": "9999-12-31T23:59:59+00:00"},
    {"id": "001", "name": "pc-office", "ip": "any", "status": "disconnected",
     "group": ["windows-clients"], "version": "Wazuh v4.14.3",
     "os": {"name": "Microsoft Windows 11 Pro", "version": "10.0.26200"},
     "lastKeepAlive": "2026-06-07T10:55:54+00:00"},
    {"id": "003", "name": "hv-01", "ip": "192.0.2.5", "status": "active",
     "group": ["hypervisors"], "version": "Wazuh v4.14.3",
     "os": {"name": "Debian GNU/Linux", "version": "13"},
     "lastKeepAlive": "2026-11-27T20:00:00+00:00"},
]  # fmt: skip
HARDWARE = {
    "001": {"serial_number": "SN-OFFICE", "memory": {"total": 68719476736},
            "cpu": {"name": "Ryzen 9", "cores": 24}},
    "003": {"serial_number": "Default string", "cpu": {"name": "Ryzen 7"}},
}  # fmt: skip
SYSTEM = {"001": {"hostname": "OFFICE-PC"}, "003": {"hostname": "hv-01"}}
SYSCOLLECTOR = {
    "hardware": {"board_serial": "SN-API", "cpu": {"name": "Xeon", "cores": 8},
                 "ram": {"total": 16777216}},
    "os": {"hostname": "api-host"},
}  # fmt: skip


VULNS = [
    {"agent": {"id": "003"}, "package": {"name": "openssl", "version": "3.0.1"},
     "vulnerability": {"id": "CVE-2026-1", "severity": "Critical",
                       "score": {"base": 9.8}, "reference": "https://cve/1",
                       "scanner": {"condition": "Package less than 3.0.2"},
                       "detected_at": "2026-11-27T19:32:46.045Z"}},
    {"agent": {"id": "003"}, "package": {"name": "curl", "version": "8.0"},
     "vulnerability": {"id": "CVE-2026-2", "severity": "-",
                       "score": {"base": -1}}},
    {"agent": {"id": "001"}, "package": {"name": "edge", "version": "1"},
     "vulnerability": {"id": "CVE-2026-3", "severity": "High",
                       "score": {"base": 7.5}}},
]  # fmt: skip
PACKAGES = [
    {"agent": {"id": "003"}, "package": {"name": name, "version": "1.0",
                                         "type": "deb"}}
    for name in ("libssl3", "openssl", "pve-manager")
]  # fmt: skip


def _agent_filter(query):
    """Agent ids a fake indexer query asks for (term or terms)."""
    found = json.dumps(query["query"])
    return [
        agent["id"] for agent in AGENTS + [{"id": "003"}] if f'"{agent["id"]}"' in found
    ]


def _buckets(items):
    counts = {}
    for item in items:
        key = item["vulnerability"]["severity"]
        counts[key] = counts.get(key, 0) + 1
    return [{"key": key, "doc_count": count} for key, count in counts.items()]


def vulnerability_answer(query):
    ids = set(_agent_filter(query))
    items = [item for item in VULNS if item["agent"]["id"] in ids]
    if "agents" in query.get("aggs", {}):
        return {"hits": {"hits": [], "total": {"value": len(items)}},
                "aggregations": {"agents": {"buckets": [
                    {"key": agent_id, "doc_count": 1, "severity": {"buckets": _buckets(
                        [item for item in items if item["agent"]["id"] == agent_id])}}
                    for agent_id in sorted({item["agent"]["id"] for item in items})
                ]}}}  # fmt: skip
    narrow = json.dumps(query.get("post_filter", {}))
    shown = [item for item in items
             if ('"Critical"' not in narrow or item["vulnerability"]["severity"] == "Critical")
             and ("ssl" not in narrow or "ssl" in item["package"]["name"])]  # fmt: skip
    return {"hits": {"hits": [{"_source": item} for item in shown[: query["size"]]],
                     "total": {"value": len(shown)}},
            "aggregations": {"severity": {"buckets": _buckets(items)}}}  # fmt: skip


def package_answer(query):
    text = json.dumps(query["query"]).lower()
    rows = [item for item in PACKAGES if item["agent"]["id"] in _agent_filter(query)
            and ("*ssl*" not in text or "ssl" in item["package"]["name"])
            and ("pve-manager" not in text or item["package"]["name"] == "pve-manager")]  # fmt: skip
    return {"hits": {"hits": [{"_source": item} for item in rows[: query["size"]]],
                     "total": {"value": len(rows)}}}  # fmt: skip


def wazuh_api(seen, indexer_status=200):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        seen.append((request.method, url.split("?")[0],
                     request.headers.get("authorization", "")[:6]))  # fmt: skip
        if url.startswith(API):
            path = request.url.path
            if path == "/security/user/authenticate":
                if request.headers.get("authorization", "").startswith("Basic "):
                    return httpx.Response(200, json={"data": {"token": "jwt"}})
                return httpx.Response(401)
            if request.headers.get("authorization") != "Bearer jwt":
                return httpx.Response(401)
            if path == "/":
                return httpx.Response(200, json={"data": {"api_version": "4.14.10"}})
            if path == "/agents":
                wanted = request.url.params.get("agents_list")
                text = request.url.params.get("search")
                items = [
                    agent for agent in AGENTS
                    if (not wanted or agent["id"] == wanted)
                    and (not text or text in agent["name"])
                ]  # fmt: skip
                total = 6 if request.url.params.get("limit") == "1" else len(items)
                return httpx.Response(
                    200,
                    json={
                        "data": {"affected_items": items, "total_affected_items": total}
                    },
                )
            if path.startswith("/syscollector/"):
                kind = path.rsplit("/", 1)[1]
                return httpx.Response(200, json={"data": {"affected_items": [
                    SYSCOLLECTOR[kind]]}})  # fmt: skip
            return httpx.Response(404)
        if indexer_status != 200:
            reason = "no permissions for [indices:data/read/search] and User [name=ro]"
            return httpx.Response(
                indexer_status,
                json={"error": {"root_cause": [], "reason": reason}, "status": 403},
            )
        if url.split("?")[0].endswith("/_search"):
            query = json.loads(request.content)
            seen.append(("SEARCH", url.split("?")[0], query))
            if "vulnerabilities" in url:
                return httpx.Response(200, json=vulnerability_answer(query))
            if "inventory-packages" in url:
                return httpx.Response(200, json=package_answer(query))
            wanted = query["query"]["terms"]["agent.id"]
            facts = HARDWARE if "hardware" in url else SYSTEM
            hits = [
                {"_source": {"agent": {"id": agent_id}, "host": facts[agent_id]}}
                for agent_id in wanted
                if agent_id in facts
            ]
            return httpx.Response(200, json={"hits": {"hits": hits}})
        count = 120 if "inventory" in url else 7
        return httpx.Response(200, json={"count": count})

    return handler


async def test_connection_test(monkeypatch):
    configure(monkeypatch)
    seen = []
    mock_http(monkeypatch, wazuh_api(seen))
    wazuh = await client()
    assert await wazuh.check() == (
        "Connected to Wazuh 4.14.10 (6 agents); indexer: 120 inventory and "
        "7 vulnerability entries"
    )
    # One login per client, then the token
    assert [call for call in seen if call[1].endswith("/authenticate")] == [
        ("POST", f"{API}/security/user/authenticate", "Basic ")
    ]
    assert ("GET", f"{INDEXER}/wazuh-states-vulnerabilities-*/_count", "Basic ") in seen


async def test_without_indexer_and_denied(monkeypatch):
    configure(monkeypatch, indexer=False)
    mock_http(monkeypatch, wazuh_api([]))
    message = await (await client()).check()
    assert message.endswith("no indexer set (inventory and vulnerabilities)")

    configure(monkeypatch)
    mock_http(monkeypatch, wazuh_api([], indexer_status=403))
    with pytest.raises(IntegrationError) as refused:
        await (await client()).check()
    assert refused.value.detail == (
        "Wazuh indexer denied access (missing permission): no permissions for "
        "[indices:data/read/search] and User [name=ro]"
    )


async def test_settings_rules_and_tls(tmp_path):
    with pytest.raises(ValueError, match="user and a password"):
        _check(WazuhConfig(url=API))
    with pytest.raises(ValueError, match="API URL too"):
        _check(WazuhConfig(indexer_url=INDEXER, indexer_user="u",
                           indexer_password=SecretStr("p")))  # fmt: skip
    assert tls_verify(False, None, "Wazuh") is False
    assert tls_verify(True, None, "Wazuh") is True
    with pytest.raises(IntegrationError, match="CA file .* cannot be read"):
        tls_verify(True, str(tmp_path / "missing.pem"), "Wazuh")


async def test_certificate_error_message(monkeypatch):
    configure(monkeypatch)

    def handler(_request):
        raise httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] self-signed")

    mock_http(monkeypatch, handler)
    with pytest.raises(IntegrationError, match="certificate check failed"):
        await (await client()).check()
    assert isinstance(ssl.create_default_context(), ssl.SSLContext)


def test_error_reason_formats():
    assert error_reason(b'{"title": "Permission Denied", "detail": "agent:read"}') == (
        "agent:read"
    )
    assert error_reason(b'{"error": "Unauthorized"}') == "Unauthorized"
    assert error_reason(b"<html>forbidden</html>") is None
    assert len(error_reason(b'{"detail": "' + b"x" * 500 + b'"}')) == 300


async def test_agents_as_inventory(monkeypatch):
    configure(monkeypatch)
    monkeypatch.setattr(get_settings(), "WAZUH_DASHBOARD_URL", "https://dash")
    seen = []
    mock_http(monkeypatch, wazuh_api(seen))
    wazuh = await client()
    found = await wazuh.search("agent", None, 50)
    assert [item.name for item in found] == ["wazuh", "pc-office", "hv-01"]
    office = found[1]
    assert office.model_dump(include={
        "detail", "serial", "status", "active", "address", "platform",
        "description", "hostname", "version", "url",
    }) == {
        "detail": "windows-clients", "serial": "SN-OFFICE",
        "status": "disconnected", "active": True, "address": None,
        "platform": "Microsoft Windows 11 Pro 10.0.26200",
        "description": "Ryzen 9 (24 cores), 64 GB RAM",
        "hostname": "OFFICE-PC", "version": "v4.14.3",
        "url": "https://dash/app/endpoints-summary#/agents?tab=welcome&agent=001",
    }  # fmt: skip
    # Placeholder serial; the manager's keep-alive
    assert (found[2].serial, found[2].hostname) == (None, "hv-01")
    assert found[0].last_seen_at is None and office.last_seen_at.year == 2026
    # One indexer query per index (hardware, system, Proxmox package) for all
    assert sum(1 for call in seen if call[0] == "SEARCH") == 3
    assert office.specs == {"cpu": "Ryzen 9", "cpu_cores": 24, "ram_gb": 64,
                            "os": "Microsoft Windows 11 Pro 10.0.26200"}  # fmt: skip
    assert found[2].specs["os"] == "Proxmox VE (Debian GNU/Linux 13)"
    assert found[0].specs == {"os": "Debian GNU/Linux 13"}

    assert [item.name for item in await wazuh.search("agent", "hv", 50)] == ["hv-01"]
    assert (await wazuh.get("agent", "003")).address == "192.0.2.5"
    for missing in ("042", "abc"):
        with pytest.raises(DomainError) as gone:
            await wazuh.get("agent", missing)
        assert gone.value.status_code == 404

    # Without an indexer: host facts from the API syscollector (one agent)
    configure(monkeypatch, indexer=False)
    wazuh = await client()
    single = await wazuh.get("agent", "001")
    assert (single.serial, single.hostname, single.description) == (
        "SN-API", "api-host", "Xeon (8 cores), 16 GB RAM",
    )  # fmt: skip
    assert all(item.serial is None for item in await wazuh.search("agent", None, 50))


async def test_inventory_without_host_rights(monkeypatch):
    configure(monkeypatch)
    mock_http(monkeypatch, wazuh_api([], indexer_status=403))
    found = await (await client()).search("agent", None, 50)
    assert [item.serial for item in found] == [None, None, None]


async def test_host_inventory(monkeypatch):
    configure(monkeypatch)
    seen = []
    mock_http(monkeypatch, wazuh_api(seen))
    wazuh = await client()
    assert wazuh.inventory_lists["packages"] == "Packages"
    rows = await wazuh.inventory_list("agent", "003", "packages", "SSL", 10)
    assert (rows.total, [row["name"] for row in rows.rows]) == (
        2,
        ["libssl3", "openssl"],
    )
    assert [column.key for column in rows.columns][:2] == ["name", "version"]
    query = seen[-1][2]
    assert query["query"]["bool"]["filter"][1] == {
        "wildcard": {"package.name": {"value": "*SSL*", "case_insensitive": True}}
    }
    with pytest.raises(DomainError):
        await wazuh.inventory_list("agent", "003", "kernel-modules", None, 10)
    with pytest.raises(DomainError):
        await wazuh.inventory_list("device", "003", "packages", None, 10)

    found = await wazuh.vulnerabilities("agent", "003", None, None, 10)
    assert (found.summary.critical, found.summary.other, found.summary.total) == (
        1,
        1,
        2,
    )
    first, second = found.items
    assert (first.id, first.severity, first.score, first.package, first.condition) == (
        "CVE-2026-1", "Critical", 9.8, "openssl", "Package less than 3.0.2",
    )  # fmt: skip
    assert (second.severity, second.score) == (None, None)  # "-" and -1
    critical = await wazuh.vulnerabilities("agent", "003", "critical", "ssl", 10)
    assert ([item.id for item in critical.items], critical.summary.total) == (
        ["CVE-2026-1"], 2,
    )  # fmt: skip

    summaries = await wazuh.vulnerability_summaries("agent", ["001", "003", "x"])
    assert {key: value.total for key, value in summaries.items()} == {
        "001": 1,
        "003": 2,
    }
    assert await wazuh.vulnerability_summaries("agent", []) == {}
