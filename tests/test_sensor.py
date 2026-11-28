"""Tests for the entities."""

from datetime import timedelta
from pathlib import Path

import aiohttp
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.hledger.const import CONF_ACCOUNTS, DOMAIN
from custom_components.hledger.sensor import ItemListSensor

from .common import NOON_PACIFIC, URL, make_entry, mock_server, setup


async def setup_ryan(hass, aioclient_mock, freezer, **kw):
    freezer.move_to(NOON_PACIFIC)
    mock_server(aioclient_mock)
    entry = make_entry(hass, **kw)
    coordinator = await setup(hass, entry)
    return entry, coordinator


async def test_balance_sensor(hass, aioclient_mock, freezer):
    await setup_ryan(hass, aioclient_mock, freezer)
    state = hass.states.get("sensor.ryan_assets_checking")
    assert state.state == "1412.8"
    assert state.attributes["unit_of_measurement"] == "USD"
    assert state.attributes["device_class"] == "monetary"
    assert state.attributes["state_class"] == "total"
    assert state.attributes["account"] == "assets:checking"
    assert state.attributes["cleared"] == 1469.8
    assert state.attributes["uncleared"] == -57.0
    assert state.attributes["scheduled"] == 302.8
    assert state.attributes["other_commodities"] == {}
    assert state.attributes["hledger_command"] == (
        "hledger bal -e 2026-11-29 -N --depth 2 '^assets:checking(:|$)'"
    )
    assert state.attributes["person"] is None
    food = hass.states.get("sensor.ryan_expenses_food")
    assert food.state == "85.2"
    assert food.attributes["other_commodities"] == {"EUR": 12.5}


async def test_item_list_sensors(hass, aioclient_mock, freezer):
    await setup_ryan(hass, aioclient_mock, freezer)
    up = hass.states.get("sensor.ryan_upcoming")
    assert up.state == "3"
    assert up.attributes["total"] == 1275.99
    assert up.attributes["window_start"] == "2026-11-28"
    assert up.attributes["window_end"] == "2026-12-05"
    assert up.attributes["truncated"] is False
    assert [i["description"] for i in up.attributes["items"]] == ["Internet", "Streaming", "expenses:rent"]
    over = hass.states.get("sensor.ryan_overdue")
    assert over.state == "3"
    assert over.attributes["total"] == 75.0
    assert over.attributes["window_start"] == "2026-10-29"
    assert over.attributes["window_end"] == "2026-11-27"


async def test_item_lists_use_options(hass, aioclient_mock, freezer):
    await setup_ryan(hass, aioclient_mock, freezer, upcoming_days=30, overdue_days=0, hide_tags=["bill"])
    up = hass.states.get("sensor.ryan_upcoming")
    assert [i["description"] for i in up.attributes["items"]] == ["expenses:rent"]
    over = hass.states.get("sensor.ryan_overdue")
    assert [i["description"] for i in over.attributes["items"]] == ["Old forgotten", "Cafe Paris", "Split status"]
    assert over.attributes["window_start"] is None


def test_items_not_recorded():
    assert {"items", "total"} <= ItemListSensor._unrecorded_attributes


async def test_diagnostic_entities(hass, aioclient_mock, freezer):
    await setup_ryan(hass, aioclient_mock, freezer)
    assert hass.states.get("sensor.ryan_last_refresh").state == "2026-11-28T20:00:00+00:00"
    assert hass.states.get("sensor.ryan_data_last_changed").state == "2026-11-28T20:00:00+00:00"
    assert hass.states.get("sensor.ryan_transactions").state == "14"
    assert hass.states.get("binary_sensor.ryan_writable").state == "off"
    registry = er.async_get(hass)
    for entity_id in ("sensor.ryan_last_refresh", "sensor.ryan_transactions", "binary_sensor.ryan_writable"):
        assert registry.async_get(entity_id).entity_category == "diagnostic"


async def test_writable_on(hass, aioclient_mock, freezer):
    freezer.move_to(NOON_PACIFIC)
    mock_server(aioclient_mock, add_status=400)
    await setup(hass, make_entry(hass))
    assert hass.states.get("binary_sensor.ryan_writable").state == "on"


async def test_writable_unknown_is_unavailable(hass, aioclient_mock, freezer):
    freezer.move_to(NOON_PACIFIC)
    mock_server(aioclient_mock, add_status=500)
    await setup(hass, make_entry(hass))
    assert hass.states.get("binary_sensor.ryan_writable").state == STATE_UNAVAILABLE


async def test_person_attribute(hass, aioclient_mock, freezer):
    await setup_ryan(hass, aioclient_mock, freezer, person="person.alex")
    for entity_id in ("sensor.ryan_assets_checking", "sensor.ryan_upcoming", "sensor.ryan_overdue"):
        assert hass.states.get(entity_id).attributes["person"] == "person.alex"


async def test_device(hass, aioclient_mock, freezer):
    entry, _ = await setup_ryan(hass, aioclient_mock, freezer)
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert len(devices) == 1
    device = devices[0]
    assert device.identifiers == {(DOMAIN, entry.entry_id)}
    assert (device.name, device.manufacturer, device.model, device.sw_version) == (
        "Ryan", "hledger", "hledger-web", "1.52.4",
    )
    assert device.entry_type is dr.DeviceEntryType.SERVICE


async def test_unique_ids(hass, aioclient_mock, freezer):
    entry, _ = await setup_ryan(hass, aioclient_mock, freezer)
    registry = er.async_get(hass)
    assert registry.async_get("sensor.ryan_assets_checking").unique_id == f"{entry.entry_id}:balance:assets:checking"
    assert registry.async_get("sensor.ryan_upcoming").unique_id == f"{entry.entry_id}:upcoming"


async def test_unavailable_on_failure(hass, aioclient_mock, freezer):
    _, coordinator = await setup_ryan(hass, aioclient_mock, freezer)
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{URL}/transactions", exc=aiohttp.ClientConnectionError())
    freezer.tick(timedelta(minutes=5))
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.ryan_assets_checking").state == STATE_UNAVAILABLE
    assert hass.states.get("sensor.ryan_upcoming").state == STATE_UNAVAILABLE


async def test_deselected_accounts_removed(hass, aioclient_mock, freezer):
    entry, _ = await setup_ryan(hass, aioclient_mock, freezer)
    registry = er.async_get(hass)
    assert registry.async_get("sensor.ryan_expenses_food") is not None
    hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_ACCOUNTS: ["assets:checking"]})
    await hass.async_block_till_done()
    assert registry.async_get("sensor.ryan_expenses_food") is None
    assert hass.states.get("sensor.ryan_expenses_food") is None
    assert hass.states.get("sensor.ryan_assets_checking").state == "1412.8"


async def test_hledger_command_has_auto_when_server_uses_auto(hass, aioclient_mock, freezer):
    freezer.move_to(NOON_PACIFIC)
    body = (Path(__file__).parent / "fixtures" / "transactions_auto_1_52.json").read_bytes()
    mock_server(aioclient_mock, body=body)
    await setup(hass, make_entry(hass, accounts=["budget:food"]))
    state = hass.states.get("sensor.ryan_budget_food")
    assert state.state == "-5.0"
    assert state.attributes["hledger_command"] == "hledger bal -e 2026-11-29 -N --depth 2 --auto '^budget:food(:|$)'"


async def test_item_lists_use_cost_and_name_options(hass, aioclient_mock, freezer):
    await setup_ryan(
        hass, aioclient_mock, freezer, cost_mode="outflow", cost_account="assets:checking", name_tag="Recurring"
    )
    up = hass.states.get("sensor.ryan_upcoming")
    assert [i["cost"] for i in up.attributes["items"]] == [60.0, 0.0, 1200.0]
    assert up.attributes["total"] == 1260.0
