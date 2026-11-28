"""Run the README's example automations and templates in a real (test) Home Assistant."""

from pathlib import Path

import pytest
import yaml
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from .common import mock_server, make_entry, setup

EXAMPLES = Path(__file__).parent.parent / "examples"

# The example "due tomorrow" automation schedules a 9:00 timer that is still
# pending when a test ends; that's expected.
pytestmark = pytest.mark.parametrize("expected_lingering_timers", [True])


@pytest.fixture(autouse=True)
def config_dir(hass, tmp_path):
    """local_todo/local_calendar write .ics files under the config dir."""
    (tmp_path / ".storage").mkdir()
    hass.config.config_dir = str(tmp_path)


async def setup_world(hass, aioclient_mock, freezer, now="2026-11-28T20:00:00+00:00"):
    freezer.move_to(now)
    mock_server(aioclient_mock)
    await setup(hass, make_entry(hass))
    for domain, data in (
        ("local_todo", {"todo_list_name": "Bills", "storage_key": "bills"}),
        ("local_calendar", {"calendar_name": "Bills", "storage_key": "bills"}),
    ):
        entry = MockConfigEntry(domain=domain, data=data)
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
    notify_calls = async_mock_service(hass, "notify", "mobile_app_ryans_phone")
    automations = yaml.safe_load((EXAMPLES / "automations.yaml").read_text())
    assert await async_setup_component(hass, "automation", {"automation": automations})
    await hass.async_block_till_done()
    return notify_calls


async def run(hass, entity_id):
    await hass.services.async_call(
        "automation", "trigger", {"entity_id": entity_id, "skip_condition": False}, blocking=True
    )
    await hass.async_block_till_done()


async def todo_items(hass):
    resp = await hass.services.async_call(
        "todo", "get_items", {"entity_id": "todo.bills"}, blocking=True, return_response=True
    )
    return resp["todo.bills"]["items"]


async def calendar_events(hass):
    resp = await hass.services.async_call(
        "calendar", "get_events",
        {"entity_id": "calendar.bills", "start_date_time": "2026-11-01T00:00:00", "duration": {"days": 90}},
        blocking=True, return_response=True,
    )
    return resp["calendar.bills"]["events"]


async def test_todo_example_adds_once(hass, aioclient_mock, freezer):
    await setup_world(hass, aioclient_mock, freezer)
    await run(hass, "automation.hledger_upcoming_to_to_do_list_ryan")
    items = await todo_items(hass)
    assert sorted(i["summary"] for i in items) == ["Internet · 60.00", "Streaming · 15.99", "expenses:rent · 1200.00"]
    streaming = next(i for i in items if i["summary"].startswith("Streaming"))
    assert streaming["due"] == "2026-12-01"
    assert "hledger:/journals/bills.journal:1" in streaming["description"]
    await run(hass, "automation.hledger_upcoming_to_to_do_list_ryan")
    assert len(await todo_items(hass)) == 3  # no duplicates on a second run


async def test_calendar_example_adds_once(hass, aioclient_mock, freezer):
    await setup_world(hass, aioclient_mock, freezer)
    await run(hass, "automation.hledger_upcoming_to_calendar_ryan")
    events = await calendar_events(hass)
    assert sorted(e["summary"] for e in events) == [
        "! Internet · 60.00", "Streaming · 15.99", "expenses:rent · 1200.00",
    ]
    internet = next(e for e in events if "Internet" in e["summary"])
    assert (internet["start"], internet["end"]) == ("2026-11-28", "2026-11-29")
    await run(hass, "automation.hledger_upcoming_to_calendar_ryan")
    assert len(await calendar_events(hass)) == 3


async def test_due_tomorrow_example(hass, aioclient_mock, freezer):
    # On the 30th, Streaming and the forecast rent (both 12-01) are due tomorrow.
    calls = await setup_world(hass, aioclient_mock, freezer, now="2026-11-30T20:00:00+00:00")
    await run(hass, "automation.hledger_bills_due_tomorrow_ryan")
    assert len(calls) == 1
    message = calls[0].data["message"]
    assert "Streaming: 15.99" in message
    assert "expenses:rent: 1200.00" in message
    assert calls[0].data["title"] == "Due tomorrow"


async def test_due_tomorrow_example_quiet_when_nothing_due(hass, aioclient_mock, freezer):
    calls = await setup_world(hass, aioclient_mock, freezer)  # the 28th: nothing on the 29th
    await run(hass, "automation.hledger_bills_due_tomorrow_ryan")
    assert calls == []


async def test_template_examples(hass, aioclient_mock, freezer):
    freezer.move_to("2026-11-28T20:00:00+00:00")
    mock_server(aioclient_mock)
    await setup(hass, make_entry(hass))
    config = yaml.safe_load((EXAMPLES / "templates.yaml").read_text())
    assert await async_setup_component(hass, "template", {"template": config["template"]})
    assert await async_setup_component(hass, "utility_meter", {"utility_meter": config["utility_meter"]})
    await hass.async_block_till_done()
    assert hass.states.get("sensor.ryan_food_envelope").state == "-85.2"
    # Checking already includes everything dated today or earlier (overdue and
    # today's items), so only later upcoming items come off:
    # 1412.80 - (Streaming 15.99 + forecast rent 1200.00) = 196.81
    assert hass.states.get("sensor.ryan_safe_to_spend").state == "196.81"
    assert hass.states.get("sensor.ryan_food_this_month") is not None


async def test_todo_dedupe_not_fooled_by_longer_keys(hass, aioclient_mock, freezer):
    """An existing ':440' id or a longer description must not hide ':44' or a shorter one."""
    await setup_world(hass, aioclient_mock, freezer)
    for item, description in (
        ("decoy 1", "hledger:/journals/main.journal:440"),
        ("decoy 2", "hledger:2026-12-01 Streaming service"),
    ):
        await hass.services.async_call(
            "todo", "add_item", {"entity_id": "todo.bills", "item": item, "description": description}, blocking=True
        )
    await run(hass, "automation.hledger_upcoming_to_to_do_list_ryan")
    summaries = sorted(i["summary"] for i in await todo_items(hass))
    assert summaries == [
        "Internet · 60.00", "Streaming · 15.99", "decoy 1", "decoy 2", "expenses:rent · 1200.00",
    ]


async def test_calendar_dedupe_not_fooled_by_longer_keys(hass, aioclient_mock, freezer):
    await setup_world(hass, aioclient_mock, freezer)
    await hass.services.async_call(
        "calendar", "create_event",
        {"entity_id": "calendar.bills", "summary": "decoy", "start_date": "2026-11-28", "end_date": "2026-11-29",
         "description": "hledger:/journals/main.journal:440"},
        blocking=True,
    )
    await run(hass, "automation.hledger_upcoming_to_calendar_ryan")
    assert len(await calendar_events(hass)) == 4
