import asyncio
import logging

from app.core.db import async_session, engine, init_db

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def init() -> None:
    async with async_session() as session:
        await init_db(session)


async def main() -> None:
    try:
        logger.info("Creating initial data")
        await init()
        logger.info("Initial data created")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
