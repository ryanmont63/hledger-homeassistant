"""Tests for the missing-accounts repair."""

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component

from custom_components.hledger.const import CONF_ACCOUNTS, CONF_ONLY_ACCOUNTS, DOMAIN

from .common import NOON_PACIFIC, make_entry, mock_server, setup


async def setup_with_missing(hass, aioclient_mock, freezer):
    freezer.move_to(NOON_PACIFIC)
    mock_server(aioclient_mock)
    entry = make_entry(
        hass, accounts=["assets:checking", "expenses:gone"], only_accounts=["expenses:gone", "assets"]
    )
    await setup(hass, entry)
    return entry


async def test_missing_account_issue_and_unavailable(hass, aioclient_mock, freezer):
    entry = await setup_with_missing(hass, aioclient_mock, freezer)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"missing_accounts_{entry.entry_id}")
    assert issue is not None
    assert issue.is_fixable
    assert issue.translation_placeholders == {"accounts": "expenses:gone", "name": "Ryan"}
    assert hass.states.get("sensor.ryan_expenses_gone").state == STATE_UNAVAILABLE
    assert hass.states.get("sensor.ryan_assets_checking").state == "1412.8"


async def test_no_issue_when_all_present(hass, aioclient_mock, freezer):
    freezer.move_to(NOON_PACIFIC)
    mock_server(aioclient_mock)
    entry = make_entry(hass)
    await setup(hass, entry)
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"missing_accounts_{entry.entry_id}") is None


async def test_fix_flow_removes_missing_accounts(hass, aioclient_mock, freezer):
    entry = await setup_with_missing(hass, aioclient_mock, freezer)
    assert await async_setup_component(hass, "repairs", {})
    manager = hass.data["repairs"]["flow_manager"]
    issue_id = f"missing_accounts_{entry.entry_id}"
    result = await manager.async_init(DOMAIN, context={"issue_id": issue_id})
    assert result["step_id"] == "confirm"
    assert result["description_placeholders"] == {"accounts": "expenses:gone", "name": "Ryan"}
    result = await manager.async_configure(result["flow_id"], {})
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    assert entry.options[CONF_ACCOUNTS] == ["assets:checking"]
    assert entry.options[CONF_ONLY_ACCOUNTS] == ["assets"]
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None
    assert hass.states.get("sensor.ryan_expenses_gone") is None


async def test_issue_removed_with_entry(hass, aioclient_mock, freezer):
    entry = await setup_with_missing(hass, aioclient_mock, freezer)
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"missing_accounts_{entry.entry_id}") is None
