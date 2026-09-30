"""Shared permission decisions with fresh roles and revocable server-side tokens."""

import asyncio
import hashlib
import hmac
import re
import secrets
import time
from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import AuthControl, Credential, Role, User, UserRole
from app.core.database.session import Database

DEFAULT_ROLES = {
    "guest": ("Guests", []),
    "api": ("API users", []),
    "user": (
        "Users",
        [
            "module:notes:read",
            "module:notes:write",
            "module:tasks:read",
            "module:tasks:write",
            "module:webapps:read",
            "workers:read",
        ],
    ),
    "admin": ("Administrators", ["*"]),
}


async def seed_roles(session: AsyncSession) -> None:
    for key, (name, permissions) in DEFAULT_ROLES.items():
        if await session.get(Role, key) is None:
            session.add(Role(key=key, name=name, permissions=list(permissions)))


class AuthError(Exception):
    def __init__(self, status: int, message: str) -> None:
        self.status, self.message = status, message
        super().__init__(message)


@dataclass(frozen=True)
class Principal:
    user_id: str
    username: str
    display_name: str
    roles: tuple[str, ...]
    permissions: frozenset[str]
    credential_id: str
    kind: str

    def allows(self, permission: str) -> bool:
        if self.kind == "guest":
            return permission.endswith(":read") and permission in self.permissions
        return "*" in self.permissions or permission in self.permissions

    def require(self, permission: str) -> None:
        if not self.allows(permission):
            raise AuthError(403, "Permission denied")


def password_hash(password: str, salt: str | None = None) -> str:
    if not 12 <= len(password) <= 128:
        raise AuthError(422, "Password must contain 12 to 128 characters")
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(
        password.encode(), salt=bytes.fromhex(salt), n=2**17, r=8, p=1, maxmem=256 * 1024 * 1024
    ).hex()
    return f"scrypt${salt}${digest}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, salt, _ = encoded.split("$")
        return algorithm == "scrypt" and hmac.compare_digest(password_hash(password, salt), encoded)
    except ValueError, AuthError:
        return False


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def lock_control(session: AsyncSession) -> None:
    # A write serializes role/user mutations in PostgreSQL and SQLite, including bootstrap.
    result = await session.execute(
        update(AuthControl).where(AuthControl.id == 1).values(version=AuthControl.version + 1)
    )
    if result.rowcount != 1:  # type: ignore[attr-defined]
        raise AuthError(503, "Run database migrations before configuring authentication")


class AuthService:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def guest(self) -> Principal | None:
        async with self.database.transaction() as session:
            role = await session.get(Role, "guest")
            permissions = (
                frozenset(p for p in role.permissions if p.endswith(":read"))
                if role
                else frozenset()
            )
            if role is None or not permissions:
                return None
            return Principal("", "guest", role.name, ("guest",), permissions, "", "guest")

    async def authenticate(self, token: str, kind: str) -> Principal | None:
        if not token or len(token) > 256:
            return None
        async with self.database.transaction() as session:
            credential = await session.scalar(
                select(Credential).where(
                    Credential.token_hash == token_hash(token),
                    Credential.kind == kind,
                    Credential.expires_at > int(time.time()),
                )
            )
            if credential is None:
                return None
            user = await session.get(User, credential.user_id)
            if user is None or not user.active:
                return None
            roles = list(
                (
                    await session.scalars(
                        select(Role)
                        .join(UserRole, UserRole.role_key == Role.key)
                        .where(UserRole.user_id == user.id)
                    )
                ).all()
            )
            permissions = {p for role in roles for p in role.permissions}
            if kind == "key":
                permissions = (
                    set(credential.scopes)
                    if "*" in permissions
                    else (permissions & set(credential.scopes))
                )
            return Principal(
                user.id,
                user.username,
                user.display_name,
                tuple(role.key for role in roles),
                frozenset(permissions),
                credential.id,
                credential.kind,
            )

    async def login(
        self,
        username: str,
        password: str,
        ttl: int,
        *,
        max_attempts: int = 5,
        lockout_seconds: int = 900,
    ) -> str:
        # Serialize attempts per account and persist lockouts across processes/restarts.
        async with self.database.transaction() as session:
            await lock_control(session)
            user = await session.scalar(select(User).where(User.username == username))
            encoded = user.password_hash if user else "scrypt$" + "00" * 16 + "$" + "00" * 64
            valid = await asyncio.to_thread(verify_password, password, encoded)
            now = int(time.time())
            if user is not None and user.locked_until > now:
                error = AuthError(429, "Login temporarily unavailable; try again later")
            elif user is None or not user.active or not valid:
                if user is not None:
                    user.failed_attempts += 1
                    if user.failed_attempts >= max_attempts:
                        user.failed_attempts = 0
                        user.locked_until = now + lockout_seconds
                error = AuthError(401, "Invalid credentials")
            else:
                user.failed_attempts, user.locked_until = 0, 0
                token = secrets.token_urlsafe(32)
                # Remove expired credentials for this account, without keeping login secrets.
                await session.execute(
                    delete(Credential).where(
                        Credential.user_id == user.id, Credential.expires_at <= now
                    )
                )
                session.add(
                    Credential(
                        id=str(uuid4()),
                        user_id=user.id,
                        kind="session",
                        name="Browser session",
                        csrf_token=secrets.token_urlsafe(32),
                        token_hash=token_hash(token),
                        scopes=[],
                        expires_at=now + ttl,
                    )
                )
                return token
        raise error  # Outside transaction: failed-attempt counters must commit.

    async def bootstrap(
        self,
        username: str,
        password: str,
        display_name: str | None = None,
        *,
        if_empty: bool = False,
    ) -> bool:
        async with self.database.transaction() as session:
            await lock_control(session)
            if await session.scalar(select(User.id).limit(1)):
                if if_empty:
                    return False
                raise AuthError(409, "Users already exist; use the administration page")
            encoded = await asyncio.to_thread(password_hash, password)
            await seed_roles(session)
            await session.flush()
            user = User(
                id=str(uuid4()),
                username=username,
                display_name=display_name or username,
                password_hash=encoded,
            )
            session.add(user)
            await session.flush()
            session.add(UserRole(user_id=user.id, role_key="admin"))
        return True

    async def save_user(
        self,
        user_id: str | None,
        username: str,
        display_name: str,
        active: bool,
        roles: list[str],
        password: str | None,
    ) -> str:
        encoded = await asyncio.to_thread(password_hash, password) if password else None
        async with self.database.transaction() as session:
            await lock_control(session)
            available = set((await session.scalars(select(Role.key))).all())
            if "guest" in roles:
                raise AuthError(422, "Guest is reserved for visitors without authentication")
            if not set(roles) <= available:
                raise AuthError(422, "Unknown role")
            duplicate = await session.scalar(select(User).where(User.username == username))
            if duplicate is not None and duplicate.id != user_id:
                raise AuthError(409, "Username already exists")
            user = await session.get(User, user_id) if user_id else None
            if user_id and user is None:
                raise AuthError(404, "User not found")
            if user is None:
                if encoded is None:
                    raise AuthError(422, "Password is required for a new user")
                user = User(
                    id=str(uuid4()),
                    username=username,
                    display_name=display_name,
                    active=active,
                    password_hash=encoded,
                )
                session.add(user)
                await session.flush()
            else:
                admins = set(
                    (
                        await session.scalars(
                            select(User.id)
                            .join(UserRole)
                            .where(UserRole.role_key == "admin", User.active.is_(True))
                        )
                    ).all()
                )
                if user.id in admins and len(admins) == 1 and (not active or "admin" not in roles):
                    raise AuthError(409, "Keep at least one active administrator")
                user.username, user.display_name, user.active = username, display_name, active
                if encoded:
                    user.password_hash = encoded
                    user.failed_attempts, user.locked_until = 0, 0
                if encoded or not active:
                    await session.execute(delete(Credential).where(Credential.user_id == user.id))
                await session.execute(delete(UserRole).where(UserRole.user_id == user.id))
            session.add_all(UserRole(user_id=user.id, role_key=role) for role in set(roles))
            return user.id

    async def save_role(
        self, key: str, name: str, permissions: list[str], catalog: set[str]
    ) -> None:
        if key == "guest" and any(not permission.endswith(":read") for permission in permissions):
            raise AuthError(422, "Guest permissions must be read-only")
        if key == "admin" or any(
            permission == "*"
            or (
                permission not in catalog
                and (
                    len(permission) > 128
                    or not re.fullmatch(r"[a-z][a-z0-9_.-]*(?::[a-z][a-z0-9_.-]*)+", permission)
                )
            )
            for permission in permissions
        ):
            raise AuthError(422, "Reserved role or invalid permission key")
        async with self.database.transaction() as session:
            await lock_control(session)
            role = await session.get(Role, key)
            if role is None:
                session.add(Role(key=key, name=name, permissions=sorted(set(permissions))))
            else:
                role.name, role.permissions = name, sorted(set(permissions))

    async def delete_role(self, key: str) -> None:
        if key in DEFAULT_ROLES:
            raise AuthError(409, "Default roles cannot be removed")
        async with self.database.transaction() as session:
            await lock_control(session)
            if await session.scalar(
                select(UserRole.user_id).where(UserRole.role_key == key).limit(1)
            ):
                raise AuthError(409, "Remove this role from its users first")
            role = await session.get(Role, key)
            if role is None:
                raise AuthError(404, "Role not found")
            await session.delete(role)

    async def permission_catalog(self, registered: set[str]) -> set[str]:
        async with self.database.transaction() as session:
            grants = await session.scalars(select(Role.permissions))
            return registered | {key for rights in grants for key in rights if key != "*"}

    async def issue_key(
        self, principal: Principal, name: str, scopes: list[str], ttl: int, catalog: set[str]
    ) -> str:
        if not scopes or not set(scopes) <= catalog or not all(principal.allows(p) for p in scopes):
            raise AuthError(403, "Select permissions held by your account")
        token = secrets.token_urlsafe(32)
        async with self.database.transaction() as session:
            session.add(
                Credential(
                    id=str(uuid4()),
                    user_id=principal.user_id,
                    kind="key",
                    name=name,
                    token_hash=token_hash(token),
                    scopes=sorted(set(scopes)),
                    expires_at=int(time.time()) + ttl,
                )
            )
        return token

    async def revoke(self, principal: Principal, credential_id: str) -> None:
        async with self.database.transaction() as session:
            credential = await session.get(Credential, credential_id)
            if credential is None or credential.user_id != principal.user_id:
                raise AuthError(404, "Credential not found")
            await session.delete(credential)

    async def change_password(self, principal: Principal, current: str, password: str) -> None:
        encoded = await asyncio.to_thread(password_hash, password)
        async with self.database.transaction() as session:
            await lock_control(session)
            user = await session.get(User, principal.user_id)
            if user is None or not await asyncio.to_thread(
                verify_password, current, user.password_hash
            ):
                raise AuthError(403, "Current password is incorrect")
            user.password_hash = encoded
            await session.execute(delete(Credential).where(Credential.user_id == user.id))

    async def csrf_token(self, principal: Principal) -> str:
        if principal.kind != "session":
            raise AuthError(403, "Browser session required")
        async with self.database.transaction() as session:
            # Upgrade existing sessions atomically; concurrent pods keep the same token.
            await session.execute(
                update(Credential)
                .where(
                    Credential.id == principal.credential_id,
                    Credential.csrf_token.is_(None),
                )
                .values(csrf_token=secrets.token_urlsafe(32))
            )
            credential = await session.get(Credential, principal.credential_id)
            if credential is None or credential.expires_at <= int(time.time()):
                raise AuthError(401, "Authentication required")
            assert credential.csrf_token is not None
            return credential.csrf_token

    async def check_csrf(self, principal: Principal, supplied: str) -> None:
        async with self.database.transaction() as session:
            credential = await session.get(Credential, principal.credential_id)
            if (
                credential is None
                or credential.expires_at <= int(time.time())
                or not credential.csrf_token
                or len(supplied) > 128
                or not hmac.compare_digest(credential.csrf_token.encode(), supplied.encode())
            ):
                raise AuthError(403, "Invalid or missing CSRF token")
