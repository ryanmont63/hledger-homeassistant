"""Tests for setup, the coordinator and unload."""

from datetime import date, timedelta

import aiohttp
from homeassistant.config_entries import ConfigEntryState

from custom_components.hledger.const import CONF_SCAN_INTERVAL

from .common import NOON_PACIFIC, URL, make_entry, mock_server, setup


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
