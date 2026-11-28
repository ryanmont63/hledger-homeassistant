"""Tests for config entry diagnostics."""

from custom_components.hledger.diagnostics import async_get_config_entry_diagnostics

from .common import NOON_PACIFIC, URL, make_entry, mock_server, setup


async def test_diagnostics_redacted(hass, aioclient_mock, freezer):
    freezer.move_to(NOON_PACIFIC)
    mock_server(aioclient_mock)
    entry = make_entry(hass)
    hass.config_entries.async_update_entry(entry, data={**entry.data, "username": "ryan", "password": "hunter2"})
    await setup(hass, entry)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    text = str(diag)
    assert URL not in text
    assert "Ryan" not in text
    assert "ryan" not in text
    assert "hunter2" not in text
    assert diag["entry"]["data"]["url"] == "**REDACTED**"
    assert diag["entry"]["data"]["password"] == "**REDACTED**"
    assert diag["entry"]["options"]["upcoming_days"] == 7
    assert diag["data"]["version"] == "1.52.4"
    assert diag["data"]["transaction_count"] == 14
    assert diag["data"]["writable"] is False
    assert diag["data"]["commodities"] == ["$", "EUR"]
    assert diag["data"]["account_count"] > 10
    assert diag["data"]["missing_accounts"] == []
