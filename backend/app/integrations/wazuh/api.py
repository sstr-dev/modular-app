"""Wazuh clients: server API (agents; token per client) and indexer
(inventory and vulnerability states). Read-only.

Agents are the inventory source: name, address, operating system, groups
and status from the API; host name, serial number, CPU and memory from the
indexer inventory, or from the API syscollector when no indexer is set.
"""

import base64
import math
from datetime import datetime
from typing import Any

from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.exceptions import DomainError
from app.integrations.base import IntegrationError, Verify, request_json, tls_verify
from app.integrations.contracts import HostInventory, InventoryRecord, InventorySource
from app.integrations.wazuh.inventory import VULNERABILITIES, WazuhInventory, dig
from app.integrations.wazuh.settings import WazuhConfig, wazuh_config

LABEL = "Wazuh"
INDEXER_LABEL = "Wazuh indexer"
INVENTORY = "wazuh-states-inventory-*"

HARDWARE = "wazuh-states-inventory-hardware-*"
PACKAGES = "wazuh-states-inventory-packages-*"
SYSTEM = "wazuh-states-inventory-system-*"
# Agent statuses that count as not in operation.
INACTIVE = {"never_connected", "pending"}
# Placeholder serial numbers of boards without one.
NO_SERIAL = {
    "", "0", "none", "default", "default string", "to be filled by o.e.m.",
    "system serial number", "not specified", "n/a", "123456789",
}  # fmt: skip
AGENT_FIELDS = "id,name,ip,status,group,version,os.name,os.version,lastKeepAlive"


def _basic(user: str, password: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


def _data(body: Any) -> dict[str, Any]:
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, dict):
        raise IntegrationError(f"{LABEL} returned an unexpected answer")
    return data


def _when(value: Any) -> datetime | None:
    """Last contact; the manager reports 9999-12-31 (always connected)."""
    try:
        when = datetime.fromisoformat(str(value)) if value else None
    except ValueError:
        return None
    return when if when and when.year < 9999 else None


def _memory_gb(total: Any) -> int | None:
    """Installed memory in GB: the system reports a little less than is
    installed (126 for 128), so from 8 GB on up to a multiple of 4."""
    if not isinstance(total, int | float) or total <= 0:
        return None
    gb = total / 1024**3
    return math.ceil(gb / 4) * 4 if gb >= 8 else max(1, math.ceil(gb))


def _memory(total: Any) -> str | None:
    gb = _memory_gb(total)
    return f"{gb} GB" if gb else None


class Host(dict[str, Any]):
    """Host facts of an agent: hostname, serial, cpu, cores, memory."""


class Wazuh(WazuhInventory):
    object_types = {"agent": "Agent"}

    def __init__(
        self,
        url: str,
        user: str,
        password: str,
        *,
        indexer: tuple[str, str, str] | None,
        dashboard_url: str | None,
        verify_tls: bool,
        ca_file: str | None,
        timeout: float,
    ):
        self.base = url
        self.auth = _basic(user, password)
        self.indexer = indexer
        self.dashboard_url = dashboard_url
        self._tls = (verify_tls, ca_file)
        self._verify: Verify | None = None
        self.timeout = timeout
        self._token: str | None = None

    @property
    def verify(self) -> Verify:
        """Certificate check, built on first use (a missing CA file fails the
        request, not the check whether Wazuh is configured)."""
        if self._verify is None:
            self._verify = tls_verify(*self._tls, LABEL)
        return self._verify

    async def _login(self) -> str:
        """JWT of the API user (valid 15 minutes by default); one per client."""
        if self._token is None:
            body = await request_json(
                LABEL,
                "POST",
                f"{self.base}/security/user/authenticate",
                timeout=self.timeout,
                headers={"Authorization": self.auth},
                verify=self.verify,
            )
            token = _data(body).get("token")
            if not isinstance(token, str) or not token:
                raise IntegrationError(f"{LABEL} returned no token")
            self._token = token
        return self._token

    async def api(self, path: str, **params: Any) -> dict[str, Any]:
        token = await self._login()
        body = await request_json(
            LABEL,
            "GET",
            self.base + path,
            timeout=self.timeout,
            headers={"Authorization": f"Bearer {token}"},
            verify=self.verify,
            params=params or None,
        )
        return _data(body)

    async def version(self) -> str | None:
        version = (await self.api("/")).get("api_version")
        return str(version) if version else None

    async def agent_count(self) -> int:
        """Agents the API user may see (the manager itself is agent 000)."""
        data = await self.api("/agents", limit=1, select="id")
        total = data.get("total_affected_items")
        return int(total) if isinstance(total, int) else 0

    async def indexer_count(self, pattern: str) -> int:
        """Documents in an index pattern (0 when no index exists yet)."""
        if self.indexer is None:
            raise IntegrationError(f"{INDEXER_LABEL} is not configured")
        url, user, password = self.indexer
        body = await request_json(
            INDEXER_LABEL,
            "GET",
            f"{url}/{pattern}/_count",
            timeout=self.timeout,
            headers={"Authorization": _basic(user, password)},
            verify=self.verify,
            params={"allow_no_indices": "true", "ignore_unavailable": "true"},
        )
        count = body.get("count") if isinstance(body, dict) else None
        if not isinstance(count, int):
            raise IntegrationError(f"{INDEXER_LABEL} returned an unexpected answer")
        return count

    def _web(self, agent_id: str) -> str | None:
        if not self.dashboard_url:
            return None
        return (
            f"{self.dashboard_url}/app/endpoints-summary#/agents"
            f"?tab=welcome&agent={agent_id}"
        )

    async def search_index(self, pattern: str, query: dict[str, Any]) -> Any:
        """An indexer `_search` (no index yet: no hits)."""
        if self.indexer is None:
            raise DomainError(
                status_code=409, detail=f"{INDEXER_LABEL} is not configured"
            )
        url, user, password = self.indexer
        return await request_json(
            INDEXER_LABEL,
            "POST",
            f"{url}/{pattern}/_search",
            timeout=self.timeout,
            headers={"Authorization": _basic(user, password)},
            verify=self.verify,
            params={"allow_no_indices": "true", "ignore_unavailable": "true"},
            json=query,
        )

    async def _indexer_hosts(self, ids: list[str]) -> dict[str, Host]:
        """Host facts from the indexer inventory (hardware and system)."""
        hosts: dict[str, Host] = {}
        for pattern in (HARDWARE, SYSTEM):
            body = await self.search_index(
                pattern,
                {
                    "size": len(ids),
                    "query": {"terms": {"agent.id": ids}},
                    "_source": ["agent.id", "host"],
                },
            )
            for hit in dig(body, "hits", "hits") or []:
                source = hit.get("_source") if isinstance(hit, dict) else None
                agent_id = dig(source, "agent", "id")
                if not isinstance(agent_id, str):
                    continue
                host = hosts.setdefault(agent_id, Host())
                facts = dig(source, "host") or {}
                host.update(
                    (key, value)
                    for key, value in (
                        ("hostname", facts.get("hostname")),
                        ("serial", facts.get("serial_number")),
                        ("cpu", dig(facts, "cpu", "name")),
                        ("cores", dig(facts, "cpu", "cores")),
                        ("memory", dig(facts, "memory", "total")),
                    )
                    if value
                )
        # A Proxmox VE host is Debian with the Proxmox packages; containers
        # on it share its "-pve" kernel, so the kernel does not tell.
        body = await self.search_index(
            PACKAGES,
            {
                "size": len(ids),
                "query": {"bool": {"filter": [
                    {"terms": {"agent.id": ids}},
                    {"term": {"package.name": "pve-manager"}},
                ]}},
                "_source": ["agent.id"],
            },
        )  # fmt: skip
        for hit in dig(body, "hits", "hits") or []:
            agent_id = dig(hit, "_source", "agent", "id")
            if isinstance(agent_id, str):
                hosts.setdefault(agent_id, Host())["proxmox"] = True
        return hosts

    async def _api_host(self, agent_id: str) -> Host:
        """Host facts from the API syscollector (needs syscollector:read)."""
        host = Host()
        hardware = (await self.api(f"/syscollector/{agent_id}/hardware")).get(
            "affected_items"
        ) or [{}]
        system = (await self.api(f"/syscollector/{agent_id}/os")).get(
            "affected_items"
        ) or [{}]
        memory = dig(hardware[0], "ram", "total")
        host.update(
            (key, value)
            for key, value in (
                ("hostname", dig(system[0], "hostname")),
                ("serial", dig(hardware[0], "board_serial")),
                ("cpu", dig(hardware[0], "cpu", "name")),
                ("cores", dig(hardware[0], "cpu", "cores")),
                # syscollector reports KiB
                ("memory", memory * 1024 if isinstance(memory, int) else None),
            )
            if value
        )
        return host

    async def _hosts(self, ids: list[str]) -> dict[str, Host]:
        """Host facts; missing rights or data leave them out."""
        try:
            if self.indexer is not None:
                return await self._indexer_hosts(ids)
            if len(ids) == 1:
                return {ids[0]: await self._api_host(ids[0])}
        except DomainError:
            pass
        return {}

    def _record(self, item: Any, host: Host | None) -> InventoryRecord:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            raise IntegrationError(f"{LABEL} returned an unexpected agent")
        host = host or Host()
        os: dict[str, Any] = item["os"] if isinstance(item.get("os"), dict) else {}
        platform = " ".join(
            str(part) for part in (os.get("name"), os.get("version")) if part
        )
        groups = [str(group) for group in item.get("group") or []]
        status = str(item.get("status") or "") or None
        serial = str(host.get("serial") or "").strip()
        cpu = host.get("cpu")
        cores = host.get("cores")
        memory = _memory(host.get("memory"))
        hardware = ", ".join(
            filter(
                None,
                (
                    f"{cpu} ({cores} cores)" if cpu and cores else cpu,
                    f"{memory} RAM" if memory else None,
                ),
            )
        )
        address = item.get("ip")
        hostname = host.get("hostname")
        ram = host.get("memory")
        specs: dict[str, str | int | float | None] = {
            "cpu": str(cpu) if cpu else None,
            "cpu_cores": cores if isinstance(cores, int) else None,
            "ram_gb": _memory_gb(ram),
            "os": f"Proxmox VE ({platform})"
            if platform and host.get("proxmox")
            else platform or None,
        }
        return InventoryRecord(
            object_type="agent",
            external_id=item["id"],
            name=str(item.get("name") or item["id"]),
            detail=", ".join(groups) or None,
            serial=serial if serial.lower() not in NO_SERIAL else None,
            status=status,
            active=status not in INACTIVE,
            address=str(address) if address and address != "any" else None,
            url=self._web(item["id"]),
            platform=platform or None,
            description=hardware or None,
            hostname=str(hostname) if hostname else None,
            version=str(item.get("version") or "").removeprefix("Wazuh ") or None,
            last_seen_at=_when(item.get("lastKeepAlive")),
            specs={key: value for key, value in specs.items() if value is not None},
        )

    def _check_type(self, object_type: str) -> None:
        if object_type not in self.object_types:
            raise DomainError(
                status_code=422, detail=f"Unknown Wazuh object type {object_type}"
            )

    async def search(
        self, object_type: str, text: str | None, limit: int
    ) -> list[InventoryRecord]:
        self._check_type(object_type)
        params: dict[str, Any] = {
            "limit": limit, "sort": "+name", "select": AGENT_FIELDS,
        }  # fmt: skip
        if text and text.strip():
            params["search"] = text.strip()
        items = (await self.api("/agents", **params)).get("affected_items") or []
        ids = [item["id"] for item in items if isinstance(item, dict) and "id" in item]
        hosts = await self._hosts(ids) if ids else {}
        return [self._record(item, hosts.get(item.get("id"))) for item in items[:limit]]

    async def get(self, object_type: str, external_id: str) -> InventoryRecord:
        self._check_type(object_type)
        if not external_id.isdigit():
            raise DomainError(status_code=404, detail=f"Not found in {LABEL}")
        items = (
            await self.api("/agents", agents_list=external_id, select=AGENT_FIELDS)
        ).get("affected_items") or []
        if not items:
            raise DomainError(status_code=404, detail=f"Not found in {LABEL}")
        hosts = await self._hosts([external_id])
        return self._record(items[0], hosts.get(external_id))

    async def check(self) -> str:
        """Connection test: API login, version and visible agents; with an
        indexer also the inventory and vulnerability documents it may read."""
        version = await self.version()
        agents = await self.agent_count()
        message = (
            f"Connected to Wazuh {version or ''}".rstrip()
            + f" ({agents} agent{'' if agents == 1 else 's'})"
        )
        if self.indexer is None:
            return message + "; no indexer set (inventory and vulnerabilities)"
        inventory = await self.indexer_count(INVENTORY)
        vulnerabilities = await self.indexer_count(VULNERABILITIES)
        return (
            f"{message}; indexer: {inventory} inventory and "
            f"{vulnerabilities} vulnerability entries"
        )


def _conforms(wazuh: Wazuh) -> tuple[InventorySource, HostInventory]:
    """mypy checks here that the client fulfils its contracts."""
    return wazuh, wazuh


def client_for(config: WazuhConfig) -> Wazuh | None:
    if not config.url or not config.user or not config.password:
        return None
    indexer = (
        (
            config.indexer_url,
            config.indexer_user,
            config.indexer_password.get_secret_value(),
        )
        if config.indexer_url and config.indexer_user and config.indexer_password
        else None
    )
    return Wazuh(
        config.url,
        config.user,
        config.password.get_secret_value(),
        indexer=indexer,
        dashboard_url=config.dashboard_url,
        verify_tls=config.verify_tls,
        ca_file=config.ca_file,
        timeout=config.timeout_seconds,
    )


async def client(session: AsyncSession | None = None) -> Wazuh | None:
    """The configured client, or None when Wazuh is not set up."""
    return client_for(await wazuh_config(session))
