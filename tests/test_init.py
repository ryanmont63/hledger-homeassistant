"""Tests for setup, the coordinator and unload."""

from datetime import date, timedelta
from pathlib import Path

import aiohttp
from homeassistant.config_entries import ConfigEntryState
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hledger.const import (
    CONF_ACCOUNTS,
    CONF_COMMODITY,
    CONF_CURRENCY,
    CONF_EXCLUDE_UNBALANCED_VIRTUAL,
    CONF_EXPENSE_PREFIX,
    CONF_HIDE_TAGS,
    CONF_NAME,
    CONF_ONLY_ACCOUNTS,
    CONF_OVERDUE_DAYS,
    CONF_PASSWORD,
    CONF_PERSON,
    CONF_SCAN_INTERVAL,
    CONF_UPCOMING_DAYS,
    CONF_URL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    DOMAIN,
)

URL = "http://hledger.test:5000"
BODY = (Path(__file__).parent / "fixtures" / "transactions_1_52.json").read_bytes()
NOON_PACIFIC = "2026-11-28T20:00:00+00:00"


def mock_server(aioclient_mock, body=BODY, add_status=403):
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{URL}/version", json="1.52.4")
    aioclient_mock.get(f"{URL}/transactions", content=body)
    aioclient_mock.put(f"{URL}/add", status=add_status)


def make_entry(hass, **options) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=URL,
        title="Ryan",
        data={
            CONF_URL: URL, CONF_USERNAME: None, CONF_PASSWORD: None, CONF_VERIFY_SSL: True,
            CONF_NAME: "Ryan", CONF_PERSON: None, CONF_COMMODITY: "$", CONF_CURRENCY: "USD",
        },
        options={
            CONF_ACCOUNTS: ["assets:checking", "expenses:food"], CONF_SCAN_INTERVAL: 300,
            CONF_EXPENSE_PREFIX: "expenses", CONF_UPCOMING_DAYS: 7, CONF_OVERDUE_DAYS: 30,
            CONF_HIDE_TAGS: [], CONF_ONLY_ACCOUNTS: [], CONF_EXCLUDE_UNBALANCED_VIRTUAL: False,
            **options,
        },
    )
    entry.add_to_hass(hass)
    return entry


async def setup(hass, entry):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry.runtime_data


def put_calls(aioclient_mock) -> int:
    return sum(1 for c in aioclient_mock.mock_calls if c[0] == "PUT")


async def test_setup_and_data(hass, aioclient_mock, freezer):
    freezer.move_to(NOON_PACIFIC)
    mock_server(aioclient_mock)
    entry = make_entry(hass)
    coordinator = await setup(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    data = coordinator.data
    assert data.today == date(2026, 11, 28)
    assert data.version == "1.52.4"
    assert data.transaction_count == 14
    assert data.writable is False
    assert len(data.journal.transactions) == 14
    assert coordinator.update_interval == timedelta(seconds=300)


async def test_today_uses_ha_timezone(hass, aioclient_mock, freezer):
    assert hass.config.time_zone == "US/Pacific"
    freezer.move_to("2026-11-29T03:00:00+00:00")  # 19:00 on the 28th in Pacific time
    mock_server(aioclient_mock)
    coordinator = await setup(hass, make_entry(hass))
    assert coordinator.data.today == date(2026, 11, 28)


async def test_first_refresh_failure_retries(hass, aioclient_mock):
    aioclient_mock.get(f"{URL}/version", exc=aiohttp.ClientConnectionError())
    aioclient_mock.get(f"{URL}/transactions", exc=aiohttp.ClientConnectionError())
    entry = make_entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_refresh_failure_then_recovery(hass, aioclient_mock, freezer):
    freezer.move_to(NOON_PACIFIC)
    mock_server(aioclient_mock)
    coordinator = await setup(hass, make_entry(hass))
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{URL}/transactions", exc=aiohttp.ClientConnectionError())
    await coordinator.async_refresh()
    assert coordinator.last_update_success is False
    mock_server(aioclient_mock)
    await coordinator.async_refresh()
    assert coordinator.last_update_success is True


async def test_invalid_data_fails_refresh(hass, aioclient_mock, freezer):
    freezer.move_to(NOON_PACIFIC)
    mock_server(aioclient_mock)
    coordinator = await setup(hass, make_entry(hass))
    mock_server(aioclient_mock, body=b"<html>oops</html>")
    await coordinator.async_refresh()
    assert coordinator.last_update_success is False


async def test_data_last_changed(hass, aioclient_mock, freezer):
    freezer.move_to(NOON_PACIFIC)
    mock_server(aioclient_mock)
    coordinator = await setup(hass, make_entry(hass))
    first_changed = coordinator.data.data_last_changed
    first_refresh = coordinator.data.last_refresh
    freezer.tick(timedelta(minutes=5))
    await coordinator.async_refresh()
    assert coordinator.data.data_last_changed == first_changed
    assert coordinator.data.last_refresh > first_refresh
    freezer.tick(timedelta(minutes=5))
    mock_server(aioclient_mock, body=b"[]")
    await coordinator.async_refresh()
    assert coordinator.data.data_last_changed > first_changed
    assert coordinator.data.transaction_count == 0


async def test_writable_probed_hourly(hass, aioclient_mock, freezer):
    freezer.move_to(NOON_PACIFIC)
    mock_server(aioclient_mock)
    coordinator = await setup(hass, make_entry(hass))
    assert put_calls(aioclient_mock) == 1
    freezer.tick(timedelta(minutes=30))
    await coordinator.async_refresh()
    assert put_calls(aioclient_mock) == 1
    freezer.tick(timedelta(minutes=31))
    mock_server(aioclient_mock, add_status=400)
    await coordinator.async_refresh()
    assert put_calls(aioclient_mock) == 1  # counter reset by mock_server; one new probe
    assert coordinator.data.writable is True


async def test_options_change_reloads(hass, aioclient_mock, freezer):
    freezer.move_to(NOON_PACIFIC)
    mock_server(aioclient_mock)
    entry = make_entry(hass)
    coordinator = await setup(hass, entry)
    hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_SCAN_INTERVAL: 60})
    await hass.async_block_till_done()
    assert entry.runtime_data is not coordinator
    assert entry.runtime_data.update_interval == timedelta(seconds=60)


async def test_unload(hass, aioclient_mock, freezer):
    freezer.move_to(NOON_PACIFIC)
    mock_server(aioclient_mock)
    entry = make_entry(hass)
    await setup(hass, entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED
