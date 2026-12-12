# Authentication and SSO

[Documentation](../README.md) · [User guide](user-guide.md) · [Settings](../reference/settings.md)

## Login options

Users sign in with email and password, or with an OIDC provider (SSO).
**App settings → General** (superusers) switches self-registration and password
login on or off and sets the public URL. Tokens are signed with `SECRET_KEY`
and last `ACCESS_TOKEN_EXPIRE_MINUTES` (default 8 days); API keys
(**Settings → API keys**) act with their user's permissions. The first
superuser is created by `python -m app.initial_data` (see
[Installation](../operations/operations.md#initial-installation)).

## OIDC login

Configure a provider under **OIDC / SSO**: enable it, set its slug, issuer, client
ID and (for confidential clients) secret. Set `OIDC_ENC_KEY` before storing a
secret. Register the displayed callback URL with the provider. An optional
Discovery URL overrides the standard issuer discovery document.

The backend exposes `/api/v1/oidc/{slug}/start` and
`/api/v1/oidc/{slug}/callback`; `/api/v1/oidc/public-info` supplies the login
buttons and their start URLs. Login uses Authorization Code + PKCE S256,
browser-bound state, nonce and signed ID-token verification (RSA/ECDSA).
Providers may use `client_secret_basic`, `client_secret_post` or public-client
`none` token authentication. No provider tokens are persisted.

Set **App settings → Public URL** to the externally accessible application URL.
The frontend and `/api` must be reachable through that origin. For Vite development,
set it to the frontend URL (for example `http://127.0.0.1:5173`); Vite proxies
`/api` to `VITE_API_URL`, falling back to `http://127.0.0.1:8000`.

A verified provider email can provision a new passwordless user when the
provider's **Automatically create users** option is enabled. This is independent
of local password registration. Existing accounts are recognized by their
stored `(issuer, subject)` identity; matching emails alone never link accounts.
Existing users manage their identities under **User settings → OIDC accounts**.
Adding a link requires both a live local browser session and provider authentication;
the original session must confirm the verified callback within 60 seconds. Provider
identities already owned by another user cannot be reassigned. Linking does not
require matching email addresses or automatic user creation.

Unlinking requires another usable login method and revokes sessions created through
the removed identity. It also clears that issuer's provider-owned role grants; manual
roles remain unchanged. Removing the identity used by the current session signs the
user out. Inactive users and service accounts cannot use this flow.

Group mappings synchronize provider-owned role grants on login, without changing
manual role assignments. Missing groups remove that provider's grants. Disabled
providers no longer contribute those permissions. The application superuser flag
is never derived from provider claims.

The callback redirects with a browser-bound, single-use code in the URL fragment
(valid for 60 seconds). The frontend clears the fragment and exchanges the code
via `POST /api/v1/oidc/complete` for a normal revocable application session.
Bearer tokens never appear in redirect URLs. A failed/expired exchange requires
a new login. Apply the migration before using the new flow.

## Seeding the provider from the environment

`OIDC_*` variables (`OIDC_ENABLED`, `OIDC_SLUG`, `OIDC_ISSUER_URL`,
`OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`, `OIDC_DISCOVERY_URL`, `OIDC_SCOPES`,
`OIDC_BUTTON_TEXT`, `OIDC_AUTO_CREATE_USERS`, `OIDC_GROUPS_CLAIM`,
`OIDC_GROUP_ROLE_MAPPING` as JSON `{"group":["role-key"]}`) are read by
`python -m app.initial_data` and create the provider **once**, when none is
stored yet. Later changes are made under **OIDC / SSO**;
the variables never overwrite them. See `.env.example` for examples.
