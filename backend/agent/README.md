# modular-app-agent

LAN agent of the modular-app print farm manager. It connects printers
(Moonraker/Klipper, OctoPrint, PrusaLink) and PC/SC NFC readers in the local
network to the server over an outbound WebSocket.

```sh
pip install --index-url https://<forgejo-host>/api/packages/<owner>/pypi/simple/ \
    --extra-index-url https://pypi.org/simple/ modular-app-agent
AGENT_ENROLLMENT_FILE=agent-enrollment.json modular-app-agent
```

Settings are environment variables (`AGENT_*`, see `.env.example` in the source
repository); relative paths such as `.agent/credentials.json` resolve against the
working directory. Setup, systemd example and protocol: `docs/guide/agents.md` in the
repository. License: MIT.
