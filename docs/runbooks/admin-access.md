# Recover Administrator Access

[Runbooks](README.md) · [Authentication and SSO](../guide/authentication.md) · [Installation](../operations/operations.md#initial-installation)

Use the first option that applies. The bootstrap command never changes
existing accounts, so it can safely create an additional superuser.

```mermaid
flowchart TB
    lost["No administrator can sign in"]
    other{"Another superuser<br/>can sign in?"}
    reset["They set a new password<br/>under Admin → Users"]
    mail{"Password login and<br/>SMTP configured?"}
    recover["Password recovery email<br/>from the login page"]
    sso{"Account linked to<br/>a working OIDC provider?"}
    oidc["Sign in with SSO"]
    bootstrap["Create a new superuser<br/>with app.initial_data"]

    lost --> other
    other -->|"yes"| reset
    other -->|"no"| mail
    mail -->|"yes"| recover
    mail -->|"no"| sso
    sso -->|"yes"| oidc
    sso -->|"no"| bootstrap
```

## Create a New Superuser

`python -m app.initial_data` creates `FIRST_SUPERUSER` only when no account
with that email exists.

1. Set `FIRST_SUPERUSER` to a new address and `FIRST_SUPERUSER_PASSWORD` (or
   `FIRST_SUPERUSER_PASSWORD_FILE`) to a password of 8–128 characters for this
   command only.
2. From `backend/`: `uv run --locked python -m app.initial_data`
   (containers: the `migrate` role runs it too).
3. Sign in with the new account, reset the original administrator's password
   under **Admin → Users**, then deactivate or delete the temporary account.
4. Restore the previous `FIRST_SUPERUSER` settings.

## Verify

- The original administrator signs in.
- **Logs** show the user changes in the audit trail.
