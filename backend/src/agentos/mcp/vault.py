"""Encrypted secret storage and MCP server config persistence.

Secrets are encrypted with Fernet (AES-128-CBC + HMAC). The key comes from `VAULT_KEY`; in
dev a key file `.vault.key` is generated on first use (gitignored). Secret values are never
returned by any API: configs reference them as `${secret:NAME}` and they are resolved only
at connect time inside the process.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet
from sqlalchemy import JSON, String, Text, select
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from agentos.events.store import Base, EventStore

_REF = re.compile(r"\$\{secret:([A-Za-z0-9_]{1,64})\}")


class SecretRow(Base):
    __tablename__ = "secrets"
    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    ciphertext: Mapped[str] = mapped_column(Text)


class McpServerRow(Base):
    __tablename__ = "mcp_servers"
    name: Mapped[str] = mapped_column(String(24), primary_key=True)
    transport: Mapped[str] = mapped_column(String(8))  # stdio | http
    command: Mapped[str | None] = mapped_column(String(512), nullable=True)
    args: Mapped[list[str]] = mapped_column(JSON, default=list)
    url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    env: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)  # values may hold refs


def load_key(path: Path = Path(".vault.key")) -> bytes:
    if key := os.environ.get("VAULT_KEY"):
        return key.encode()
    if path.exists():
        return path.read_bytes().strip()
    key = Fernet.generate_key()
    path.write_bytes(key)
    return key


class Vault:
    def __init__(self, store: EventStore, key: bytes | None = None) -> None:
        self._session = async_sessionmaker(store.engine, expire_on_commit=False)
        self._fernet = Fernet(key or load_key())

    async def set(self, name: str, value: str) -> None:
        token = self._fernet.encrypt(value.encode()).decode()
        async with self._session.begin() as s:
            row = await s.get(SecretRow, name)
            if row:
                row.ciphertext = token
            else:
                s.add(SecretRow(name=name, ciphertext=token))

    async def get(self, name: str) -> str | None:
        async with self._session() as s:
            row = await s.get(SecretRow, name)
        return self._fernet.decrypt(row.ciphertext.encode()).decode() if row else None

    async def delete(self, name: str) -> bool:
        async with self._session.begin() as s:
            row = await s.get(SecretRow, name)
            if row:
                await s.delete(row)
            return row is not None

    async def names(self) -> list[str]:
        async with self._session() as s:
            return sorted(await s.scalars(select(SecretRow.name)))

    async def resolve(self, value: str) -> str:
        """Replace `${secret:NAME}` references; unknown names raise (fail closed)."""
        out, last = [], 0
        for m in _REF.finditer(value):
            secret = await self.get(m.group(1))
            if secret is None:
                raise KeyError(f"unknown secret: {m.group(1)}")
            out += [value[last : m.start()], secret]
            last = m.end()
        return "".join(out) + value[last:]


class McpServerConfigs:
    def __init__(self, store: EventStore) -> None:
        self._session = async_sessionmaker(store.engine, expire_on_commit=False)

    async def save(self, row: McpServerRow) -> None:
        async with self._session.begin() as s:
            await s.merge(row)

    async def delete(self, name: str) -> None:
        async with self._session.begin() as s:
            if row := await s.get(McpServerRow, name):
                await s.delete(row)

    async def all(self) -> list[McpServerRow]:
        async with self._session() as s:
            return list(await s.scalars(select(McpServerRow).order_by(McpServerRow.name)))


async def build_target(row: McpServerRow, vault: Vault) -> Any:
    """Turn a stored config into an MCP client target, resolving secret references."""
    from mcp import StdioServerParameters

    if row.transport == "stdio":
        env = {k: await vault.resolve(v) for k, v in (row.env or {}).items()}
        return StdioServerParameters(command=row.command or "", args=list(row.args or []), env=env or None)
    if row.transport == "http" and row.url:
        return row.url
    raise ValueError(f"invalid server config: {row.name}")
