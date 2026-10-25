# Historical script helpers

Archived from `scripts/` on 2026-10-25. These files depend on the previous
application layout and are retained as reference, not executable setup instructions.

- `dev.py`: replaced by the current process manager and existing shell entrypoints.
- `frontend.py`, `tailwind-lock.json`: standalone CSS build replaced by Bun/Vite.
- `smoke.py`: previous task/WebSocket integration checks.
- `create_admin.py`: replaced by `python -m app.initial_data` from `backend/`.

See [current operations](../../../docs/operations.md).
