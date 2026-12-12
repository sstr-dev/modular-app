# Wazuh

[Documentation](../../README.md) · [Integrations](README.md) · [Assets](../../guide/assets.md)

Link assets to Wazuh agents and show their software inventory and vulnerabilities.

Connection: **App settings → Wazuh** (or `WAZUH_*`) with the server API
(agents) and the indexer (inventory and vulnerabilities, kept there since
Wazuh 4.8/4.13). **Test** logs in to the API and reports the version and the
number of visible agents, and with an indexer how many inventory and
vulnerability entries the indexer user may read.

Wazuh agents are an inventory source like NetBox devices:

- **Assets → From inventory** (or *From Wazuh* when it is the only source):
  choose agents and an asset type each (suggested from the groups and the
  operating system: hypervisors → server, clients and Windows →
  workstation). Name, host name and board serial number are taken over; the
  operating system and the hardware (CPU, memory) go into the notes.
- **Dependencies → Linked objects → Link from Wazuh** on an asset links one
  agent, e.g. the second system of a dual-boot machine. Agents whose serial
  number already belongs to an asset are marked *same serial* in the list:
  link them instead of creating a second asset.
- The link shows groups, operating system, host name, serial number, agent
  version, status (e.g. *disconnected*) and the last contact, and opens the
  agent in the Wazuh dashboard when **Dashboard URL** is set.

Host name, serial number and hardware come from the indexer inventory; without
an indexer from the API syscollector (only when one agent is read, and only
with `syscollector:read`). Missing rights leave these facts out instead of
failing.

**Software & security** (asset tab, shown when a Wazuh agent is linked; with
two agents, e.g. a dual boot, choose the host) reads live from the indexer:

- **Vulnerabilities**, most severe first, with CVE (opens the advisory), CVSS
  score, affected package and version, and the condition (e.g. *Package less
  than …*). Filter by severity, search by CVE or package.
- **Inventory**: packages, open ports, processes, services, interfaces,
  addresses, users, hotfixes and browser extensions; search by name. Up to
  200 rows are shown; search to narrow down.

The asset list gets a **Vulnerabilities** column (critical and high per
asset, both systems of a dual boot added up) once an asset has a linked
agent. Nothing of this is stored here; without an indexer these views stay
empty.

## Filling in empty fields and syncing

Linking an object from NetBox or Wazuh fills in what the asset lacks: serial
number, host name, asset tag (if no other asset has it), model or
manufacturer, location (matching site / rack), and the asset type's custom
fields whose key names a spec:

| Field key | NetBox | Wazuh |
| --- | --- | --- |
| `cpu` | — | CPU model |
| `cpu_cores` | — | CPU threads |
| `vcpu` | VM vCPUs | — |
| `ram_gb` | VM memory | memory, rounded up to a multiple of 4 GB from 8 GB on (the system reports a little less than installed) |
| `disk_gb` | VM disk | — |
| `os` | platform | operating system and version; *Proxmox VE (Debian …)* when the `pve-manager` package is installed |

Text fields take the value as is, number fields numbers, select fields the
option the value names (e.g. *Debian GNU/Linux 13* → *Debian*; *Other* is
never chosen). Fields that have a value are never changed; the history notes
what was filled in.

- **Fill in empty fields** in a link's menu does it for one asset.
- **Assets → Sync** does it for all linked assets (all inventories or one):
  a check lists what would be filled in and which links failed (e.g. a
  deleted NetBox device), **Fill in** applies it.

Use read-only users, not `wazuh` or `wazuh-wui`:

- **Server API** (*Server management → Security*): a role with the actions
  `agent:read` and (optional, fallback) `syscollector:read` on
  `agent:id:*` and `agent:group:*`, `group:read` on `group:id:*` and
  `manager:read` on `*:*:*`. Limit `agent:group:` to restrict which agents
  the app sees.
- **Indexer** (*Indexer management → Security*): a role with the cluster
  permission `cluster_composite_ops_ro` and the index permission `read` on
  `wazuh-states-inventory-*` and `wazuh-states-vulnerabilities-*`; an
  internal user mapped to it. Users and roles created in the dashboard are
  lost when `securityadmin.sh` later applies the YAML files (e.g. the
  password tool); add them there too or create them again.

A missing permission shows in the test as *denied access (missing
permission)* with the reason Wazuh gave (e.g. the indexer action it lacks);
*rejected the credentials* means a wrong user or password.

For a self-signed certificate set **CA file** to the Wazuh root CA (a PEM
file mounted into the backend container); turning **Check certificates**
off is the last resort.

