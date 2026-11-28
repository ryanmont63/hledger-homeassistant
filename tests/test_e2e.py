"""End to end: a real hledger-web, the real setup flow, real entity states."""

import asyncio
import shutil
import socket
import subprocess
import time
from pathlib import Path

import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType

from custom_components.hledger.const import (
    CONF_ACCOUNTS,
    CONF_COMMODITY,
    CONF_CURRENCY,
    CONF_NAME,
    CONF_URL,
    CONF_VERIFY_SSL,
    DOMAIN,
)

from .common import NOON_PACIFIC

JOURNAL = Path(__file__).parent / "fixtures" / "main.journal"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def hledger_web():
    port = _free_port()
    proc = subprocess.Popen(
        ["hledger-web", "-f", str(JOURNAL), "--serve-api", "--allow=view",
         "--host", "127.0.0.1", "--port", str(port), "--forecast=2026-12-01..2027-01-01"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                break
        except OSError:
            time.sleep(0.1)
    yield url
    proc.terminate()
    proc.wait()


@pytest.mark.skipif(shutil.which("hledger-web") is None, reason="hledger-web not installed")
@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
async def test_setup_against_real_hledger_web(hass, hledger_web, freezer):
    freezer.move_to(NOON_PACIFIC)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_URL: hledger_web, CONF_VERIFY_SSL: True}
    )
    assert result["step_id"] == "journal", result.get("errors")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: "Ryan", CONF_COMMODITY: "$", CONF_CURRENCY: "USD"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ACCOUNTS: ["assets:checking", "expenses", "expenses:food"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    await asyncio.sleep(0)

    assert hass.states.get("sensor.ryan_assets_checking").state == "1412.8"
    expenses = hass.states.get("sensor.ryan_expenses")
    assert expenses.state == "1447.2"
    assert expenses.attributes["scheduled"] == 2573.19
    assert expenses.attributes["other_commodities"] == {"EUR": 12.5}
    upcoming = hass.states.get("sensor.ryan_upcoming")
    assert upcoming.state == "3"
    assert upcoming.attributes["total"] == 1275.99
    assert upcoming.attributes["items"][2]["forecast"] is True
    assert upcoming.attributes["items"][0]["id"] == f"{JOURNAL}:44"
    assert hass.states.get("sensor.ryan_overdue").state == "3"
    assert hass.states.get("binary_sensor.ryan_writable").state == "off"
    assert hass.states.get("sensor.ryan_transactions").state == "14"
