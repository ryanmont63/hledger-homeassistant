"""Client for hledger-web's JSON API (started with --serve-api)."""

from __future__ import annotations

import asyncio
import json

import aiohttp

from .const import REQUEST_TIMEOUT


class HledgerError(Exception):
    """Base error talking to hledger-web."""


class CannotConnect(HledgerError):
    """The server could not be reached or timed out."""


class NotHledgerWeb(HledgerError):
    """Something answered, but not like hledger-web's JSON API."""


def normalize_url(url: str) -> str:
    url = url.strip()
    if "://" not in url:
        url = "http://" + url
    return url.rstrip("/")


class HledgerWebClient:
    def __init__(
        self,
        session: aiohttp.ClientSession,
        url: str,
        username: str | None = None,
        password: str | None = None,
        verify_ssl: bool = True,
    ) -> None:
        self._session = session
        self._url = normalize_url(url)
        self._headers = (
            {"Authorization": aiohttp.encode_basic_auth(username, password or "")} if username else {}
        )
        self._ssl = None if verify_ssl else False
        self._timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT)

    async def _request(
        self, method: str, path: str, data: bytes | None = None, headers: dict | None = None
    ) -> tuple[int, bytes]:
        try:
            async with self._session.request(
                method,
                self._url + path,
                data=data,
                headers={**self._headers, **(headers or {})},
                ssl=self._ssl,
                timeout=self._timeout,
            ) as resp:
                return resp.status, await resp.read()
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise CannotConnect(f"{self._url}: {err or type(err).__name__}") from err

    async def version(self) -> str:
        status, body = await self._request("GET", "/version")
        if status != 200:
            raise NotHledgerWeb(f"/version answered HTTP {status}")
        try:
            value = json.loads(body)
        except ValueError:
            raise NotHledgerWeb("/version did not return JSON") from None
        if not isinstance(value, str):
            raise NotHledgerWeb("/version did not return a version string")
        return value

    async def transactions_body(self) -> bytes:
        status, body = await self._request("GET", "/transactions")
        if status != 200:
            raise NotHledgerWeb(f"/transactions answered HTTP {status}")
        return body

    async def writable(self) -> bool | None:
        """Whether the server accepts writes, without writing anything.

        The body isn't even JSON, so no hledger version could accept it as a
        transaction: hledger-web answers 400 when writes are allowed and 403
        under --allow=view. Anything else (other status, no connection) is
        unknown.
        """
        try:
            status, _ = await self._request(
                "PUT", "/add", data=b"x", headers={"Content-Type": "application/json"}
            )
        except CannotConnect:
            return None
        return {400: True, 403: False}.get(status)
