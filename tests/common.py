"""Helpers shared by tests that set up a config entry."""

from pathlib import Path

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


def make_entry(hass, person=None, **options) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=URL,
        title="Ryan",
        data={
            CONF_URL: URL, CONF_USERNAME: None, CONF_PASSWORD: None, CONF_VERIFY_SSL: True,
            CONF_NAME: "Ryan", CONF_PERSON: person, CONF_COMMODITY: "$", CONF_CURRENCY: "USD",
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
