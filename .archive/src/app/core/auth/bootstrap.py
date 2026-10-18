#!/usr/bin/env python3
"""Create the first administrator after migrations, without default credentials."""

import argparse
import asyncio
import getpass

from pydantic import ValidationError

from app.api.fastapi.auth import LoginInput
from app.config.settings import Settings
from app.core.auth.service import AuthError, AuthService
from app.core.database.session import Database


def read_password(settings: Settings) -> str:
    if settings.admin_password is not None:
        return settings.admin_password.get_secret_value()
    try:
        if settings.admin_password_file is None:
            raise AuthError(422, "Admin bootstrap credentials are not configured")
        with settings.admin_password_file.open(encoding="utf-8") as source:
            password = source.read(131).removesuffix("\n").removesuffix("\r")
    except OSError, UnicodeError:
        raise AuthError(422, "Cannot read ADMIN_PASSWORD_FILE") from None
    if not 12 <= len(password) <= 128:
        raise AuthError(422, "Admin password must contain 12 to 128 characters")
    return password


async def bootstrap_from_env(database: Database, settings: Settings) -> bool:
    if settings.admin_username is None:
        return False
    # Do not read retained secret files or reset passwords on established installations.
    from sqlalchemy import select

    from app.core.auth.models import User

    async with database.transaction() as session:
        if await session.scalar(select(User.id).limit(1)):
            return False
    password = await asyncio.to_thread(read_password, settings)
    return await AuthService(database).bootstrap(
        settings.admin_username, password, settings.admin_display_name, if_empty=True
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", action="store_true", help="Use configured bootstrap credentials")
    args = parser.parse_args()
    if args.env:
        asyncio.run(create_from_env())
        return
    username = input("Administrator username: ").strip().lower()
    password = getpass.getpass("Password (12-128 characters): ")
    if password != getpass.getpass("Confirm password: "):
        raise SystemExit("Passwords do not match")
    try:
        data = LoginInput(username=username, password=password)
    except ValidationError:
        raise SystemExit(
            "Use a username containing letters, digits, _, ., @ or - "
            "and a 12-128 character password"
        ) from None
    asyncio.run(create(data))


async def create_from_env() -> None:
    settings = Settings()
    if settings.admin_username is None:
        raise SystemExit("Configure ADMIN_USERNAME and a password source first")
    database = Database(settings.database_url)
    try:
        created = await bootstrap_from_env(database, settings)
    except AuthError as error:
        raise SystemExit(error.message) from error
    finally:
        await database.close()
    print("Administrator created." if created else "Existing users preserved; bootstrap skipped.")


async def create(data: LoginInput) -> None:
    database = Database(Settings().database_url)
    try:
        await AuthService(database).bootstrap(data.username, data.password)
    except AuthError as error:
        raise SystemExit(error.message) from error
    finally:
        await database.close()
    print("Administrator created. Enable AUTH_ENABLED and restart the application.")


if __name__ == "__main__":
    main()
