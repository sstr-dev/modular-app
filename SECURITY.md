# Security policy

Thank you for helping keep Modular App and the installations running it safe.

## Reporting a vulnerability

Please **do not** open a public issue or discussion for security problems.

Report privately through GitHub's private vulnerability reporting on the GitHub
mirror of this repository:
[github.com/sstr-dev/modular-app → Security → Report a vulnerability](https://github.com/sstr-dev/modular-app/security/advisories/new).

The source lives on Forgejo at
[code.sstr.dev/sstr-dev/modular-app](https://code.sstr.dev/sstr-dev/modular-app);
the GitHub mirror takes no issues or pull requests, but it receives these
reports. Questions that are not security problems go to the
[sstr-dev community discussions](https://github.com/sstr-dev/community/discussions).

Please include:

- the version (shown in the footer of the web interface when logged in, or
  `GET /api/v1/utils/version`) or commit, and how you run it (container
  images, compose, from source)
- what an attacker can do, and under which conditions (e.g. logged in with
  which permissions, same network as an agent or device)
- steps or a proof of concept to reproduce it
- any idea for a fix, if you have one

## What to expect

Modular App is maintained in spare time, so this is best effort:

- an acknowledgement within about a week
- an assessment and, for confirmed issues, a fix or mitigation plan
- a published advisory with credit (unless you prefer to stay anonymous) once a
  fix is available

Please give a reasonable time to fix the problem before disclosing it publicly.

## Supported versions

Only the latest state of the `main` branch and the container images built from
it receive security fixes. Older versions are not patched; please update first
and check whether the problem still exists.

## Scope

In scope: the backend, the web interface, the LAN agent, the station firmware
(repository `modular-app-station`), and the container images built from this
repository.

Out of scope:

- vulnerabilities in third-party software Modular App uses or connects to
  (printers, Spoolman, FilaMan, Home Assistant, NetBox, Wazuh, Paperless-ngx,
  …); please report them upstream
- weaknesses of a deployment's own configuration, such as the API exposed to
  the internet without TLS, default or weak secrets (`SECRET_KEY`,
  `DB_ENC_KEY`), or integrations given more rights than documented
- findings that need administrator (superuser) access, unless they lead to
  more than an administrator can already do
