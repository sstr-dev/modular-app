"""Host inventory of Wazuh agents from the indexer: lists (packages, ports,
processes, …) and vulnerabilities. Mixed into the client (`api.Wazuh`)."""

from datetime import datetime
from typing import Any

from app.core.exceptions import DomainError
from app.integrations.contracts import (
    InventoryColumn,
    InventoryRows,
    Vulnerabilities,
    Vulnerability,
    VulnerabilitySummary,
)

VULNERABILITIES = "wazuh-states-vulnerabilities-*"
SEVERITIES = {"critical", "high", "medium", "low"}


def dig(value: Any, *keys: str) -> Any:
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return value


class List:
    def __init__(
        self,
        label: str,
        search: str,
        columns: list[tuple[str, str, str]],
        sort: str | None = None,
    ):
        self.label = label
        #: Field the text search and (by default) the order use.
        self.search = search
        self.sort = sort or search
        #: Column key, label and field path.
        self.columns = columns


# Index `wazuh-states-inventory-<key>-*` per list.
LISTS: dict[str, List] = {
    "packages": List("Packages", "package.name", [
        ("name", "Name", "package.name"),
        ("version", "Version", "package.version"),
        ("vendor", "Vendor", "package.vendor"),
        ("type", "Type", "package.type"),
        ("architecture", "Architecture", "package.architecture"),
        ("installed", "Installed", "package.installed"),
    ]),
    "ports": List("Open ports", "process.name", [
        ("transport", "Protocol", "network.transport"),
        ("local_ip", "Local address", "source.ip"),
        ("local_port", "Port", "source.port"),
        ("remote_ip", "Remote address", "destination.ip"),
        ("remote_port", "Remote port", "destination.port"),
        ("state", "State", "interface.state"),
        ("process", "Process", "process.name"),
        ("pid", "PID", "process.pid"),
    ], sort="source.port"),
    "processes": List("Processes", "process.name", [
        ("name", "Name", "process.name"),
        ("pid", "PID", "process.pid"),
        ("parent", "Parent PID", "process.parent.pid"),
        ("command", "Command", "process.command_line"),
        ("user", "User", "user.name"),
        ("start", "Started", "process.start"),
    ]),
    "services": List("Services", "service.name", [
        ("name", "Name", "service.name"),
        ("id", "ID", "service.id"),
        ("state", "State", "service.state"),
        ("start_type", "Start", "service.start_type"),
        ("type", "Type", "service.type"),
    ]),
    "interfaces": List("Interfaces", "interface.name", [
        ("name", "Name", "interface.name"),
        ("alias", "Alias", "interface.alias"),
        ("type", "Type", "interface.type"),
        ("state", "State", "interface.state"),
        ("mac", "MAC", "host.mac"),
        ("mtu", "MTU", "interface.mtu"),
    ]),
    "networks": List("Addresses", "interface.name", [
        ("interface", "Interface", "interface.name"),
        ("ip", "Address", "network.ip"),
        ("netmask", "Netmask", "network.netmask"),
        ("type", "Type", "network.type"),
    ]),
    "users": List("Users", "user.name", [
        ("name", "Name", "user.name"),
        ("full_name", "Full name", "user.full_name"),
        ("type", "Type", "user.type"),
        ("groups", "Groups", "user.groups"),
        ("shell", "Shell", "user.shell"),
    ]),
    "hotfixes": List("Hotfixes", "package.hotfix.name", [
        ("name", "Hotfix", "package.hotfix.name"),
    ]),
    "browser-extensions": List("Browser extensions", "package.name", [
        ("browser", "Browser", "browser.name"),
        ("name", "Name", "package.name"),
        ("version", "Version", "package.version"),
        ("enabled", "Enabled", "package.enabled"),
    ]),
}  # fmt: skip


def _value(source: Any, path: str) -> str | int | float | bool | None:
    value = dig(source, *path.split("."))
    if isinstance(value, list):
        return ", ".join(str(item) for item in value) or None
    if isinstance(value, str | int | float | bool):
        return value
    return None


def _contains(field: str, text: str) -> dict[str, Any]:
    escaped = "".join(f"\\{char}" if char in "*?\\" else char for char in text)
    return {"wildcard": {field: {"value": f"*{escaped}*", "case_insensitive": True}}}


def _when(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def _summary(buckets: Any) -> VulnerabilitySummary:
    summary = VulnerabilitySummary()
    for bucket in buckets or []:
        key = str(bucket.get("key") or "").lower()
        count = int(bucket.get("doc_count") or 0)
        field = key if key in SEVERITIES else "other"
        setattr(summary, field, getattr(summary, field) + count)
    return summary


def _total(body: Any) -> int:
    total = dig(body, "hits", "total")
    value = total.get("value") if isinstance(total, dict) else total
    return int(value) if isinstance(value, int) else 0


class WazuhInventory:
    """Needs `search_index` from the client."""

    inventory_lists = {key: item.label for key, item in LISTS.items()}

    async def search_index(self, pattern: str, query: dict[str, Any]) -> Any:
        raise NotImplementedError

    @staticmethod
    def _agent(object_type: str, external_id: str) -> dict[str, Any]:
        if object_type != "agent" or not external_id.isdigit():
            raise DomainError(status_code=404, detail="Not a Wazuh agent")
        return {"term": {"agent.id": external_id}}

    async def inventory_list(
        self,
        object_type: str,
        external_id: str,
        kind: str,
        text: str | None,
        limit: int,
    ) -> InventoryRows:
        spec = LISTS.get(kind)
        if spec is None:
            raise DomainError(status_code=404, detail=f"Unknown inventory list {kind}")
        filters = [self._agent(object_type, external_id)]
        if text and text.strip():
            filters.append(_contains(spec.search, text.strip()))
        body = await self.search_index(
            f"wazuh-states-inventory-{kind}-*",
            {
                "size": limit,
                "track_total_hits": True,
                "query": {"bool": {"filter": filters}},
                "sort": [{spec.sort: {"order": "asc", "unmapped_type": "keyword"}}],
            },
        )
        rows = [
            {key: _value(hit.get("_source"), path) for key, _, path in spec.columns}
            for hit in dig(body, "hits", "hits") or []
            if isinstance(hit, dict)
        ]
        return InventoryRows(
            columns=[
                InventoryColumn(key=key, label=label) for key, label, _ in spec.columns
            ],
            rows=rows,
            total=_total(body),
        )

    async def vulnerabilities(
        self,
        object_type: str,
        external_id: str,
        severity: str | None,
        text: str | None,
        limit: int,
    ) -> Vulnerabilities:
        """Most severe first; the summary counts all of the agent's, the
        items follow the severity and text filters."""
        narrow: list[dict[str, Any]] = []
        if severity:
            narrow.append(
                {"term": {"vulnerability.severity": severity.capitalize()}}
                if severity.lower() in SEVERITIES
                else {
                    "bool": {
                        "must_not": [
                            {
                                "terms": {
                                    "vulnerability.severity": [
                                        item.capitalize() for item in SEVERITIES
                                    ]
                                }
                            }
                        ]
                    }
                }  # fmt: skip
            )
        if text and text.strip():
            narrow.append({"bool": {"should": [
                _contains("vulnerability.id", text.strip()),
                _contains("package.name", text.strip()),
            ], "minimum_should_match": 1}})  # fmt: skip
        body = await self.search_index(
            VULNERABILITIES,
            {
                "size": limit,
                "track_total_hits": True,
                "query": self._agent(object_type, external_id),
                "post_filter": {"bool": {"filter": narrow}},
                "aggs": {"severity": {"terms": {"field": "vulnerability.severity"}}},
                "sort": [
                    {"vulnerability.score.base": {"order": "desc", "missing": "_last"}},
                    {"vulnerability.id": {"order": "desc"}},
                ],
            },
        )
        items = []
        for hit in dig(body, "hits", "hits") or []:
            source = hit.get("_source") if isinstance(hit, dict) else None
            found = dig(source, "vulnerability") or {}
            if not found.get("id"):
                continue
            score = dig(found, "score", "base")
            items.append(
                Vulnerability(
                    id=str(found["id"]),
                    severity=found.get("severity")
                    if str(found.get("severity") or "").lower() in SEVERITIES
                    else None,
                    score=float(score)
                    if isinstance(score, int | float) and score >= 0
                    else None,
                    package=dig(source, "package", "name"),
                    version=dig(source, "package", "version"),
                    condition=dig(found, "scanner", "condition"),
                    description=found.get("description") or None,
                    url=found.get("reference") or dig(found, "scanner", "reference"),
                    published_at=_when(found.get("published_at")),
                    detected_at=_when(found.get("detected_at")),
                )
            )
        return Vulnerabilities(
            summary=_summary(dig(body, "aggregations", "severity", "buckets")),
            items=items,
            total=_total(body),
        )

    async def vulnerability_summaries(
        self, object_type: str, external_ids: list[str]
    ) -> dict[str, VulnerabilitySummary]:
        ids = [item for item in external_ids if item.isdigit()]
        if object_type != "agent" or not ids:
            return {}
        body = await self.search_index(
            VULNERABILITIES,
            {
                "size": 0,
                "query": {"terms": {"agent.id": ids}},
                "aggs": {
                    "agents": {
                        "terms": {"field": "agent.id", "size": len(ids)},
                        "aggs": {
                            "severity": {"terms": {"field": "vulnerability.severity"}}
                        },
                    }
                },
            },
        )
        return {
            str(bucket.get("key")): _summary(dig(bucket, "severity", "buckets"))
            for bucket in dig(body, "aggregations", "agents", "buckets") or []
        }
