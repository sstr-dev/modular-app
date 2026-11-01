import asyncio
import logging

from app.core.config import get_database_settings
from app.core.database import database_scope
from app.core.logging import setup_logging
from app.modules.auth.bootstrap import initialize_oidc
from app.modules.auth.config import OIDCBootstrapSettings
from app.modules.users.bootstrap import initialize_user
from app.modules.users.config import get_bootstrap_settings

logger = logging.getLogger(__name__)


async def init() -> None:
    settings = get_bootstrap_settings()
    async with database_scope(get_database_settings()) as session_factory:
        async with session_factory() as session:
            await initialize_user(session, settings)
            await initialize_oidc(session, OIDCBootstrapSettings())


async def main() -> None:
    setup_logging()
    logger.info("Creating initial data")
    await init()
    logger.info("Initial data initialized")


if __name__ == "__main__":
    asyncio.run(main())
