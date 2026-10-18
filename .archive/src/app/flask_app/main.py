"""Serve the independent Flask component through Uvicorn's WSGI adapter."""

import uvicorn
from a2wsgi import WSGIMiddleware

from app.config.settings import Settings
from app.core.logging.setup import configure_logging
from app.flask_app.factory import create_flask_app


def main() -> None:
    """Run the WSGI component without importing or starting the FastAPI application."""
    settings = Settings()
    configure_logging()
    uvicorn.run(
        WSGIMiddleware(create_flask_app(settings)),  # type: ignore[arg-type]
        host=settings.flask_host,
        port=settings.flask_port,
        log_config=None,
    )


if __name__ == "__main__":
    main()
