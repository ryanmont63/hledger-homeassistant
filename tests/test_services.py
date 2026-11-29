"""The hledger.balance action, end to end in a test Home Assistant."""

from datetime import datetime

import pytest
from homeassistant.exceptions import ServiceValidationError
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hledger.const import DOMAIN

from .common import NOON_PACIFIC, make_entry, mock_server, setup


@pytest.fixture
async def entry(hass, aioclient_mock, freezer):
    freezer.move_to(NOON_PACIFIC)
    mock_server(aioclient_mock)
    e = make_entry(hass)
    await setup(hass, e)
    return e


async def balance(hass, **data):
    return await hass.services.async_call(
        DOMAIN, "balance", data, blocking=True, return_response=True
    )


async def test_all_expenses_by_status(hass, entry):
    r = await balance(hass, config_entry_id=entry.entry_id, account=["expenses"], depth=2)
    assert (r["total"], r["cleared"], r["pending"], r["unmarked"]) == (1447.2, 1300.2, 105.0, 42.0)
    assert r["accounts"] == {
        "expenses:food": 85.2,
        "expenses:foodtruck": 15.0,
        "expenses:general": 12.0,
        "expenses:household": 30.0,
        "expenses:rent": 1200.0,
        "expenses:utilities": 105.0,
    }
    assert r["other_commodities"] == {"EUR": 12.5}
    assert r["begin"] is None
    assert r["end"] == "2026-11-29"
    assert r["hledger_command"] == "hledger bal -e 2026-11-29 -N --depth 2 '^expenses(:|$)'"
    assert datetime.fromisoformat(r["data_as_of"]).tzinfo is not None


async def test_filters(hass, entry):
    r = await balance(
        hass, config_entry_id=entry.entry_id, account="expenses", begin="2026-11-20",
        status=["cleared", "unmarked"], exclude_tags=["bill"],
    )
    assert r["total"] == 30.0
    assert r["accounts"] == {"expenses:household": 30.0}
    assert r["begin"] == "2026-11-20"
    assert r["hledger_command"] == (
        "hledger bal -b 2026-11-20 -e 2026-11-29 -N -C -U 'not:tag:^bill$' '^expenses(:|$)'"
    )


async def test_end_and_include_tags(hass, entry):
    r = await balance(
        hass, config_entry_id=entry.entry_id, account=["expenses"], end="2026-12-04",
        include_tags=["bill"],
    )
    # rent 1200 (bill:rent) + phone 45 + internet 60 + streaming 15.99 (12-01);
    # insurance (12-20) is past the end
    assert r["total"] == 1320.99
    assert r["end"] == "2026-12-04"


async def test_status_empty_means_all(hass, entry):
    r = await balance(hass, config_entry_id=entry.entry_id, account=["expenses"], status=[])
    assert r["total"] == 1447.2


async def test_case_insensitive_account(hass, entry):
    r = await balance(hass, config_entry_id=entry.entry_id, account=["Expenses:Food"])
    assert r["total"] == 85.2


async def test_real_only(hass, entry):
    full = await balance(hass, config_entry_id=entry.entry_id, account=["budget"])
    real = await balance(hass, config_entry_id=entry.entry_id, account=["budget"], real_only=True)
    assert (full["total"], real["total"]) == (-1.0, 0.0)
    assert "--real" in real["hledger_command"]


async def test_forecast(hass, entry):
    base = dict(config_entry_id=entry.entry_id, account=["expenses:rent"],
                begin="2026-12-01", end="2026-12-02")
    assert (await balance(hass, **base))["total"] == 0.0
    r = await balance(hass, **base, forecast=True)
    assert r["total"] == 1200.0
    assert "--forecast=PERIOD" in r["hledger_command"]


async def test_whole_journal_by_default(hass, entry):
    r = await balance(hass, config_entry_id=entry.entry_id)
    # every posting through today, virtual (budget:tracking) included
    assert r["total"] == -1.0
    assert r["hledger_command"] == "hledger bal -e 2026-11-29 -N"


async def test_unknown_account(hass, entry):
    with pytest.raises(ServiceValidationError) as err:
        await balance(hass, config_entry_id=entry.entry_id, account=["expenses", "nope", "gone"])
    assert err.value.translation_key == "unknown_accounts"
    assert err.value.translation_placeholders == {"accounts": "nope, gone"}
    assert str(err.value) == "These accounts aren't in the journal: nope, gone"


async def test_begin_must_be_before_end(hass, entry):
    with pytest.raises(ServiceValidationError) as err:
        await balance(hass, config_entry_id=entry.entry_id, begin="2026-11-29", end="2026-11-29")
    assert err.value.translation_key == "begin_not_before_end"


async def test_entry_not_found(hass, entry):
    other = MockConfigEntry(domain="sun")
    other.add_to_hass(hass)
    for entry_id in ("does-not-exist", other.entry_id):
        with pytest.raises(ServiceValidationError) as err:
            await balance(hass, config_entry_id=entry_id)
        assert err.value.translation_key == "entry_not_found"


async def test_entry_not_loaded(hass, entry):
    assert await hass.config_entries.async_unload(entry.entry_id)
    with pytest.raises(ServiceValidationError) as err:
        await balance(hass, config_entry_id=entry.entry_id)
    assert err.value.translation_key == "entry_not_loaded"
    assert err.value.translation_placeholders == {"name": "Ryan"}


async def test_bad_field_values_are_rejected(hass, entry):
    for bad in ({"status": ["paid"]}, {"depth": 0}, {"begin": "not a date"}):
        with pytest.raises(Exception):
            await balance(hass, config_entry_id=entry.entry_id, **bad)


async def test_two_journals(hass, entry, aioclient_mock):
    url2 = "http://hledger2.test:5000"
    aioclient_mock.get(f"{url2}/version", json="1.52.4")
    aioclient_mock.get(f"{url2}/transactions", content=b"[]")
    aioclient_mock.put(f"{url2}/add", status=403)
    second = MockConfigEntry(
        domain=DOMAIN, unique_id=url2, title="Alex",
        data={**entry.data, "url": url2, "name": "Alex"}, options=dict(entry.options),
    )
    second.add_to_hass(hass)
    await setup(hass, second)
    a = await balance(hass, config_entry_id=entry.entry_id, account=["expenses"])
    with pytest.raises(ServiceValidationError):  # Alex's empty journal has no expenses
        await balance(hass, config_entry_id=second.entry_id, account=["expenses"])
    b = await balance(hass, config_entry_id=second.entry_id)
    assert (a["total"], b["total"]) == (1447.2, 0.0)


async def test_action_exists_without_entries(hass):
    assert await async_setup_component(hass, DOMAIN, {})
    assert hass.services.has_service(DOMAIN, "balance")


async def test_answers_from_last_refresh(hass, entry, aioclient_mock, freezer):
    """No fetch per call; data_as_of is the refresh the answer came from."""
    calls = aioclient_mock.call_count
    r = await balance(hass, config_entry_id=entry.entry_id)
    assert aioclient_mock.call_count == calls
    assert r["data_as_of"] == entry.runtime_data.data.last_refresh.isoformat()


async def test_tomorrow_is_todays_date_not_the_refresh_date(hass, entry, freezer):
    freezer.move_to("2026-11-30T20:00:00+00:00")  # two days on, no refresh in between
    r = await balance(hass, config_entry_id=entry.entry_id)
    assert r["end"] == "2026-12-01"
