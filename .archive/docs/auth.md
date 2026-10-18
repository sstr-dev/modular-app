# Users, roles and authentication

Authentication is optional and disabled by default for existing local installations.
When enabled, HTTP endpoints, frontend pages, JSON-RPC and WebSocket events share the
same permission model. Roles are configurable permission groups; a user can have several
roles. There is no separate user-group hierarchy or tenant isolation.

## Enable locally

1. Apply migrations with `./scripts/migrate.sh`.
2. From the repository root, run `uv run --locked python scripts/create_admin.py` and enter
   the first administrator's username and password. Passwords require 12–128 characters.
   There is no default password. Bootstrap refuses to run once any user exists.
3. Set `AUTH_ENABLED=true` in `.env`. For local HTTP only, also set
   `AUTH_COOKIE_SECURE=false`; keep it `true` for HTTPS.
4. Restart with `./scripts/restart.sh`, then open `/login`.
5. Open **Users and roles** to create roles and assign users. **Account** manages your
   password, browser sessions and API keys.

Configuration changes require restart; user and role changes apply on the next request.
Existing WebSockets recheck credentials on incoming messages and before event delivery.
Disabling an account or changing its password revokes all its sessions and keys. A role
change updates effective rights without issuing new credentials.

## First administrator from environment

For unattended setup, set `AUTH_ENABLED=true`, `ADMIN_USERNAME`, and either
`ADMIN_PASSWORD` or `ADMIN_PASSWORD_FILE` before starting the API. Optionally set
`ADMIN_DISPLAY_NAME`. Apply migrations first; API startup never creates the schema.
There are no default credentials. Passwords must contain 12–128 characters; bootstrap
secrets are masked in settings representations and never logged by bootstrap.

The first API startup creates one administrator only when the user table is empty.
Parallel API instances serialize creation through the existing database control row.
Further starts preserve every existing user, password and role, even if the configured
username changes or the administrator is disabled. This is initial setup, not password
reset or account recovery. Remove the bootstrap environment values after provisioning.

`ADMIN_PASSWORD_FILE` reads a UTF-8 file, removing a single trailing line ending. Mount
the file read-only using a Docker secret or Kubernetes Secret volume and make it readable
by the API's runtime user (UID 10001 in the supplied image). Compose passes bootstrap
variables only to the API; it does not automatically mount a password file. Environment
values can also come from Kubernetes `secretKeyRef`. Do not put real passwords in source
control. Both password sources together, incomplete settings or invalid passwords fail
with a configuration error instead of falling back to a default.

For explicit provisioning, `uv run --locked python scripts/create_admin.py --env` uses the same
idempotent behavior, even before enabling auth. In an installed image, use
`python -m app.core.auth.bootstrap --env`. Without `--env`, the interactive command keeps
its existing behavior and rejects a database that already contains users.

This adapts the [FilaMan env-bootstrap concept](https://github.com/Fire-Devils/filaman-system/blob/main/backend/app/core/seeds/__init__.py)
to the existing username/role/session model. No signing or CSRF secret is required for
our opaque database-backed sessions and per-session CSRF tokens; there is no copied default
secret, JWT stack or alternate password implementation.

## Manage users and roles

Create a role by choosing a stable key, a display name and allowed actions. Assign one
or more roles when creating or editing a user; permissions from those roles are combined.
A user without roles can manage their own account but cannot access module data.

Migrations `0014_default_roles` and `0016_api_role` create these roles without changing existing roles or memberships:

| Role | Default access |
| --- | --- |
| `guest` | Visitors without credentials; no data access until read permissions are assigned |
| `user` | Read/write Notes and Tasks; read Web apps and Workers |
| `api` | Technical accounts; no permissions until explicitly assigned |
| `admin` | All permissions |

New users receive `user` when roles are omitted; an explicit empty list grants no module rights.
The editor preselects `user`. `guest` cannot be assigned to accounts. Its configurable
read permissions apply to anonymous HTTP, RPC and task-event consumers when auth is enabled.
Guests cannot manage accounts, create keys or write data. Invalid/expired credentials are
rejected, never downgraded to guest. Signed-in users do not inherit guest permissions.
Default roles cannot be deleted. Guest, User and API permissions and names remain editable.
Migration `0016_api_role` adds `api` without changing an existing role of the same name.
The migration preserves configured roles, including on downgrade; it creates no accounts.

The built-in **Administrators** role has all permissions, including permissions introduced
by new modules. Its key is `admin`; it cannot be edited or deleted. At least one active
administrator must remain. Custom roles can be deleted after unassigning their users.
Disable an account to remove access while preserving its identity. The UI does not
permanently delete users. Resetting a password also clears the account's login lockout.

| Permission | Grants |
| --- | --- |
| `module:<name>:read` | Module GET endpoints, frontend pages and module assets |
| `module:<name>:write` | Module POST/PUT/PATCH/DELETE endpoints |
| `workers:read` | Worker list and details |
| `navigation:manage` | Menu configuration and its application catalog operations |
| `datastore:manage` | Raw access to every DataStore namespace |
| `auth:manage` | User/role administration, API docs and otherwise undeclared routes/mounts |

**`auth:manage` is administrator-equivalent:** it can assign the Administrators role.
Generic DataStore access can change Notes and navigation records without going through
module APIs; grant it only to trusted administrators. Module permissions apply to all
records in that module, not only a user's own records. A write permission does not imply
read access; select both when users need to view and change data.

The menu hides built-in pages a user cannot access. Direct requests are checked as well.
Module forms may still show editing controls to read-only users; writes return HTTP 403.
Task live events require `module:tasks:read`. Reconnecting clients still refresh over HTTP;
this feature does not replace the existing Valkey/WebSocket event transport.

## Interactive API documentation

With authentication enabled, `/docs`, `/redoc` and `/openapi.json` require
`auth:manage`. Sign in at `/login` before opening Swagger UI at `/docs`.
Swagger uses your session cookie and automatically supplies the CSRF token for
writes. This also works when the frontend is disabled, after establishing a
session through `POST /api/v1/auth/login` with the matching `Origin` header.

To test an API key, select **Authorize → BearerAuth** and enter the token alone.
The key's scopes and current role permissions apply. Account endpoints under
`/api/v1/auth/` require a session; clear BearerAuth before using them.
SessionAuth describes the automatically sent HttpOnly cookie; do not paste a
cookie into Authorize. ReDoc documents these methods but has no interactive
request console. OIDC sign-in is not implemented.

## Sessions and API keys

Browser login creates an opaque, HttpOnly, SameSite=Strict cookie. The database contains
only a token hash and a fixed expiry, not the token itself. Logout revokes that session.
The Account page can revoke individual sessions and API keys. Password changes require
the current password and sign the user out everywhere.

Create API keys on the Account page, selecting a name, expiry (1–365 days) and explicit
permissions. Copy the token immediately: it is shown once. Send it in the HTTP or
WebSocket `Authorization: Bearer <token>` header; URL query tokens are not accepted.
Effective key permissions are the intersection of its selected scopes and its owner's
current permissions. Keys cannot access `/api/v1/auth/` or mint more credentials.

For the supplied agent, configure `AGENT_API_KEY` with a key containing
`module:tasks:read`. `AGENT_NAME` remains descriptive metadata, not an identity.
A token with no valid account, a revoked token or an expired token is rejected.

## Configuration and deployment

| Setting | Default | Purpose |
| --- | --- | --- |
| `AUTH_ENABLED` | `false` | Enable application authentication and authorization |
| `AUTH_COOKIE_SECURE` | `true` | Restrict session cookies to HTTPS |
| `AUTH_SESSION_SECONDS` | `28800` | Fixed browser session lifetime; 300–2592000 seconds |
| `AUTH_LOGIN_MAX_ATTEMPTS` | `5` | Failed attempts before locking an account; 1–100 |
| `AUTH_LOGIN_LOCKOUT_SECONDS` | `900` | Account lockout duration; 1–86400 seconds |
| `ADMIN_USERNAME` | unset | Initial administrator login; normalized to lowercase |
| `ADMIN_DISPLAY_NAME` | username | Initial administrator display name |
| `ADMIN_PASSWORD` | unset | Initial password, stored as a masked secret setting |
| `ADMIN_PASSWORD_FILE` | unset | Mounted password file; alternative to `ADMIN_PASSWORD` |
| `AUTH_ORIGIN` | unset | Public origin, including port, for browser write/WebSocket checks |
| `AGENT_API_KEY` | unset | Bearer key for the example agent only |

Cookie-authenticated writes and login require an exact matching `Origin` header. Browser
WebSockets require it too; non-browser agents can use bearer authentication without an
Origin. Without `AUTH_ORIGIN`, the expected origin comes from the request scheme and Host.
For proxies, set `AUTH_ORIGIN` explicitly to the browser-facing origin, including any port;
the provided Nginx configuration can rewrite Host and sees its own connection scheme.
With auth enabled, HTTP responses use `Cache-Control: no-store`,
`X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin` and
`X-Frame-Options: SAMEORIGIN`. The last header allows the existing embedded pages on the
same origin. TLS remains a deployment/proxy responsibility; secure cookies are never
automatically relaxed based on an incoming header.

Compose forwards the auth settings to application services and the agent key to the agent.
Build the updated images and run migrations before creating the first administrator in
the container database. The installed bootstrap command is
`python -m app.core.auth.bootstrap`; run it interactively in the API container with
`./scripts/compose.sh -f compose.app.yml exec api python -m app.core.auth.bootstrap`.
Set the auth environment values and recreate services. For Kubernetes, use the same
configuration and execute bootstrap once against the shared, migrated database; provide
agent keys through Secrets.

With auth enabled, standalone Flask rejects requests other than `/health`. To use Flask,
mount it through FastAPI with `MOUNT_FLASK=true` and route `/legacy/` to that API while
preserving the prefix. Mounted Flask requires `auth:manage`. The provided container
frontend normally proxies `/legacy/` directly to standalone Flask, so that path remains
unavailable until its proxy configuration is changed. Do not expose a separate
unauthenticated Flask deployment alongside an authenticated API.

## Extend from modules

The module registry assigns `module:<name>:read` to read routes and
`module:<name>:write` to write routes. A route can declare its own stable permission
using `openapi_extra={"x-permission": "reports:export"}`. The resulting catalog appears
in role and key selectors. New rights are not automatically granted to custom roles.
Undeclared core routes and mounts require `auth:manage`.

HTTP middleware and JSON-RPC use the same route permission. Discovery only lists RPC
methods permitted for the caller. Services can accept the shared
`app.core.auth.service.Principal` and call `principal.require(permission)` for additional
business checks. HTTP adapters get it from `request.scope["principal"]`; standard RPC
handlers get it from `websocket.scope["principal"]`. Auth-disabled installations have no
principal. Internal worker/service calls do not automatically authenticate; pass caller
context explicitly when an operation needs user-specific decisions.

The built-in `/ws` and `/websocket` endpoints authenticate before accepting a connection.
Custom module WebSocket endpoints require `auth:manage` at the handshake by default;
custom message protocols must enforce their own per-message business permissions.

## Storage and verification

Migration `0013_auth` adds dedicated users, roles, role memberships, credentials and a
control row used to serialize administrative changes and persistent login lockouts.
Passwords use stdlib scrypt (N=131072, r=8, p=1) with a random salt, following the
[OWASP password-storage guidance](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html).
By default, five failed attempts lock an account for 15 minutes; both values are configurable. Login verification runs off the
async event loop; credentials and permissions are checked against SQL without an auth cache.

Run `pytest tests/test_auth.py tests/test_migrations.py` for transport authorization,
role changes, token expiry/revocation and migration parity. `node tests/browser_auth.cjs`
checks the UI in Chromium against temporary data. Authentication is implemented
locally; OIDC/SSO and a frontend event dispatcher are not part of this feature.


## Multiple pods and CSRF

All API pods must use the same PostgreSQL database and the same public `AUTH_ORIGIN`,
with `AUTH_ENABLED=true` and `AUTH_COOKIE_SECURE=true` behind HTTPS. The load balancer
must preserve the browser Origin header. Sessions, revocation and CSRF tokens are shared
through SQL; no sticky sessions or global signing/CSRF secret are needed. Run migrations
once before rolling out the API. Per-pod SQLite databases cannot share authentication.

Migration `0015_session_csrf` adds a random token per browser session. Existing sessions
receive a token lazily and atomically. A browser fetches it using authenticated
GET `/api/v1/auth/csrf`, then supplies `X-CSRF-Token` on every cookie-authenticated write,
in addition to a matching Origin. Missing, wrong and other-session tokens return 403.
Revoking a session invalidates its token. Responses are not cached.

The shared frontend loads `csrf.js` before page scripts and adds the header to same-origin
fetch writes. External module templates extending `index.html` inherit it. Custom clients,
native HTML forms and standalone frontends must explicitly obtain and submit the token.
It is not sent to foreign origins. Bearer-authenticated API clients are exempt; login
uses the existing strict Origin check because it precedes session creation. WebSocket
handshakes continue to require the matching Origin for browser sessions.


## Custom role permissions and API users

Assign the `api` role to technical users, then choose the actions that role needs. It
starts empty and does not imply administrator rights or bypass authentication. This role
is a permission group, not a special login method; it does not by itself disable browser
sign-in. Create scoped keys through the account page for automation.

In the role editor, add custom permission keys one per line. Keys have colon-separated
lowercase components, start each component with a letter, and may include digits, dots,
underscores and hyphens; maximum length is 128 characters. Wildcards are reserved for
the administrator role. Guest permissions remain read-only (`:read`). The same keys can
be submitted in the role API's `permissions` array. They are stored on roles, never as
individual user grants, and become selectable in role and API-key forms.

Declaring a key alone does not protect an operation. Module routes must declare the
matching `x-permission`, or services must call `principal.require` with that key.
Existing built-in route requirements are unchanged. API keys remain limited by both
their scopes and the owner's current role grants; removing a grant takes effect on the
next request. No restart is needed for role edits.
