# Settings Pattern

[Documentation](../README.md) · [System overview](system-overview.md) · [Settings reference](../reference/settings.md)

Settings come from the process environment, the root `.env` and, for
UI-editable sections, the database. Each module owns its settings; there is no
global settings object.

```mermaid
flowchart TB
    field["Effective value of one field"]
    env{"Environment variable set<br/>and different from the default?"}
    stored{"Value stored in<br/>module_settings?"}
    envValue["Environment value<br/>(shown locked in the UI)"]
    storedValue["Stored value<br/>(secrets decrypted with DB_ENC_KEY)"]
    default["Model default"]

    field --> env
    env -->|"yes"| envValue
    env -->|"no"| stored
    stored -->|"yes"| storedValue
    stored -->|"no"| default
```

## Overview

- **Env-only settings** (database, Redis, storage, workers) live in each
  module's `config.py` as `ModuleSettings` with a cached getter. Process
  variables win over `.env`; empty values are ignored. Changes need a restart.
- **UI-editable settings** are registered as a `Section` and shown on the
  **App settings** page. Resolution per field: environment (if it differs from
  the default), stored value, model default.
- **Secrets** (`SecretStr`) are write-only through the API and stored as Fernet
  tokens with `DB_ENC_KEY`; without the key they can only be set in the
  environment.
- **Caching:** the saving process sees a change at once, other processes within
  about 10 seconds.

## Core Building Blocks

| Block | Where | Role |
| --- | --- | --- |
| Module settings | `app/modules/<module>/config.py`, `app.core.config.ModuleSettings` | Environment-backed settings per module |
| Sections | [`app_settings/sections.py`](../../backend/app/modules/app_settings/sections.py) | Registry, resolution, encryption, validation (`check`), connection test (`test`) |
| Settings page | `frontend/src/components/Settings/ModuleSettings.tsx` | Renders any registered section; no per-module forms |
| Storage | table `module_settings` | One row per section, secrets encrypted |
| Encryption | `app.core.encryption` | Fernet with `DB_ENC_KEY` (settings) and `OIDC_ENC_KEY` (OIDC secrets) |

## Related Documents

- [Settings reference](../reference/settings.md): every variable, defaults and effects
- [Plugins and modules](../development/plugins.md): adding a module with settings
- [Installation and operations](../operations/operations.md): where to put `.env`
