"""Tests for the hledger-web HTTP client."""

import asyncio
import hashlib
import json
import shutil
import socket
import subprocess
from pathlib import Path

import aiohttp
import pytest
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.hledger.api import (
    CannotConnect,
    HledgerWebClient,
    NotHledgerWeb,
    normalize_url,
)

URL = "http://hledger.test:5000"
FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
async def client(hass, aioclient_mock):
    return HledgerWebClient(async_get_clientsession(hass), URL)


def test_normalize_url():
    assert normalize_url(" 192.168.1.5:5000/ ") == "http://192.168.1.5:5000"
    assert normalize_url("https://h.example/ledger/") == "https://h.example/ledger"
    assert normalize_url("http://h:5000") == "http://h:5000"


async def test_version(client, aioclient_mock):
    aioclient_mock.get(f"{URL}/version", json="1.52.4")
    assert await client.version() == "1.52.4"


async def test_version_html_is_not_hledger(client, aioclient_mock):
    aioclient_mock.get(f"{URL}/version", text="<html>router login</html>", headers={"Content-Type": "text/html"})
    with pytest.raises(NotHledgerWeb):
        await client.version()


async def test_version_json_but_not_string(client, aioclient_mock):
    aioclient_mock.get(f"{URL}/version", json={"status": "ok"})
    with pytest.raises(NotHledgerWeb):
        await client.version()


async def test_version_404_is_not_hledger(client, aioclient_mock):
    aioclient_mock.get(f"{URL}/version", status=404)
    with pytest.raises(NotHledgerWeb):
        await client.version()


async def test_connection_error(client, aioclient_mock):
    aioclient_mock.get(f"{URL}/version", exc=aiohttp.ClientConnectionError())
    with pytest.raises(CannotConnect):
        await client.version()


async def test_timeout(client, aioclient_mock):
    aioclient_mock.get(f"{URL}/transactions", exc=asyncio.TimeoutError())
    with pytest.raises(CannotConnect):
        await client.transactions_body()


async def test_transactions_body(client, aioclient_mock):
    aioclient_mock.get(f"{URL}/transactions", text="[]")
    assert await client.transactions_body() == b"[]"


async def test_transactions_non_200(client, aioclient_mock):
    aioclient_mock.get(f"{URL}/transactions", status=500)
    with pytest.raises(NotHledgerWeb):
        await client.transactions_body()


@pytest.mark.parametrize(("status", "expected"), [(400, True), (403, False), (500, None), (404, None)])
async def test_writable(client, aioclient_mock, status, expected):
    aioclient_mock.put(f"{URL}/add", status=status)
    assert await client.writable() is expected
    method, url, data, _headers = aioclient_mock.mock_calls[-1]
    assert (method, str(url)) == ("PUT", f"{URL}/add")
    # The probe body must not even be JSON, so no hledger version could ever
    # accept it as a transaction.
    with pytest.raises(ValueError):
        json.loads(data)


async def test_writable_connection_error_is_none(client, aioclient_mock):
    aioclient_mock.put(f"{URL}/add", exc=aiohttp.ClientConnectionError())
    assert await client.writable() is None


async def test_basic_auth(hass, aioclient_mock):
    aioclient_mock.get(f"{URL}/version", json="1.52.4")
    c = HledgerWebClient(async_get_clientsession(hass), URL, "ryan", "secret")
    await c.version()
    headers = aioclient_mock.mock_calls[-1][3]
    assert headers["Authorization"] == "Basic cnlhbjpzZWNyZXQ="  # ryan:secret


async def test_no_auth_header_without_username(client, aioclient_mock):
    aioclient_mock.get(f"{URL}/version", json="1.52.4")
    await client.version()
    assert "Authorization" not in (aioclient_mock.mock_calls[-1][3] or {})


# --- against a real hledger-web -----------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def _serve(allow: str):
    port = _free_port()
    proc = subprocess.Popen(
        ["hledger-web", "-f", str(FIXTURES / "main.journal"), "--serve-api",
         "--host", "127.0.0.1", "--port", str(port), f"--allow={allow}"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return proc, f"http://127.0.0.1:{port}"


async def _wait_ready(c: HledgerWebClient):
    for _ in range(100):
        try:
            return await c.version()
        except CannotConnect:
            await asyncio.sleep(0.1)
    raise AssertionError("hledger-web did not start")


@pytest.mark.skipif(shutil.which("hledger-web") is None, reason="hledger-web not installed")
@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
async def test_against_real_hledger_web():
    journal = FIXTURES / "main.journal"
    before = hashlib.sha256(journal.read_bytes()).hexdigest()
    async with aiohttp.ClientSession() as session:
        for allow, writable in (("view", False), ("add", True)):
            proc, url = await _serve(allow)
            try:
                c = HledgerWebClient(session, url)
                version = await _wait_ready(c)
                assert version[0].isdigit()
                assert await c.writable() is writable
                assert len(json.loads(await c.transactions_body())) == 13
            finally:
                proc.terminate()
                proc.wait()
    assert hashlib.sha256(journal.read_bytes()).hexdigest() == before
