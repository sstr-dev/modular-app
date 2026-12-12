# Authentication Flow

[Documentation](../README.md) · [System overview](system-overview.md) · [Authentication and SSO](../guide/authentication.md)

Users sign in with email and password or through an OIDC provider. Both end in
the same revocable application session. Scripts use API keys with their user's
permissions; agents and devices have their own credentials.

```mermaid
sequenceDiagram
    participant B as Browser
    participant API as API process
    participant IdP as OIDC provider

    B->>API: GET /oidc/{slug}/start
    API-->>B: Redirect to provider (PKCE S256, state, nonce)
    B->>IdP: Sign in
    IdP-->>B: Redirect to /oidc/{slug}/callback with code
    B->>API: Callback (code, state)
    API->>IdP: Exchange code for tokens
    API->>API: Verify ID token (signature, nonce, at_hash),<br/>find user by issuer and subject, sync group roles
    API-->>B: Redirect with single-use code in the URL fragment (60 s)
    B->>API: POST /oidc/complete (code)
    API-->>B: Application session
```

## Overview

- **Password login** and **OIDC** both create a normal application session;
  tokens are signed with `SECRET_KEY` and can be revoked.
- **OIDC** uses Authorization Code with PKCE S256, browser-bound state and a
  nonce. Provider tokens are not stored, and bearer tokens never appear in
  redirect URLs.
- **Accounts** are matched by the stored issuer and subject, never by email
  alone. New users are created only when the provider allows it.
- **Group mappings** grant provider-owned roles on each login; manual roles stay.
  The superuser flag never comes from provider claims.

## Credentials

| Who | Credential | Lifetime |
| --- | --- | --- |
| User (browser) | Application session (JWT, PyJWT with fixed algorithms) | `ACCESS_TOKEN_EXPIRE_MINUTES`, sliding refresh while used, revocable |
| Script | API key | Until revoked; acts with its user's permissions |
| Agent | Credential from enrollment → bearer token | Token 15 minutes, credential until rotated |
| Device | Device token `dev.<id>.<secret>` | No expiry; rotate, disable or delete per device |

## Core Building Blocks

| Block | Where | Role |
| --- | --- | --- |
| Auth module | `app/modules/auth/` | Login, sessions, OIDC start, callback and completion |
| ID-token check | `oidc_login.check_at_hash` and JWKS via `jwt.PyJWK` | Signature, nonce and `at_hash` verification |
| Permissions | `app/modules/rbac/` (`require_permission`) | Roles, direct permissions, provider-owned grants |
| Encryption | `OIDC_ENC_KEY` | Stored provider client secrets |

## Related Documents

- [Authentication and SSO](../guide/authentication.md): login options, providers, group mappings
- [Printer agent pattern](printer-agent-pattern.md): agent credentials
- [Device station pattern](device-station-pattern.md): device tokens
