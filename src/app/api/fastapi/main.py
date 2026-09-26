"""Explicit API process entry point."""

import uvicorn

from app.api.fastapi.factory import create_app
from app.config.settings import Settings
from app.core.logging.setup import configure_logging


def main() -> None:
    """Run the development ASGI server using central configuration."""
    settings = Settings()
    configure_logging()
    uvicorn.run(
        create_app(settings),
        host=settings.api_host,
        port=settings.api_port,
        ws_max_size=settings.websocket_max_bytes,
        log_config=None,
    )


if __name__ == "__main__":
    main()
