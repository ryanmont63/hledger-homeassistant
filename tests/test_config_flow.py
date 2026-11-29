"""Tests for the setup and options flows."""

from pathlib import Path

import aiohttp
import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hledger.const import (
    CONF_ACCOUNTS,
    CONF_COST_ACCOUNT,
    CONF_COST_MODE,
    CONF_NAME_TAG,
    CONF_COMMODITY,
    CONF_CURRENCY,
    CONF_REAL_ONLY,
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
TOP_LEVEL = ["assets", "budget", "equity", "expenses", "liabilities"]


def mock_server(aioclient_mock, *, add_status=403, version="1.52.4", body=BODY):
    aioclient_mock.get(f"{URL}/version", json=version)
    aioclient_mock.get(f"{URL}/transactions", content=body)
    aioclient_mock.put(f"{URL}/add", status=add_status)


async def start(hass):
    return await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})


async def submit_user(hass, flow_id, url=URL):
    return await hass.config_entries.flow.async_configure(flow_id, {CONF_URL: url, CONF_VERIFY_SSL: True})


async def test_happy_path(hass, aioclient_mock):
    mock_server(aioclient_mock)
    result = await start(hass)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    result = await submit_user(hass, result["flow_id"], url=" hledger.test:5000/ ")
    assert result["step_id"] == "journal"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: "Ryan", CONF_COMMODITY: "$", CONF_CURRENCY: "USD"}
    )
    assert result["step_id"] == "accounts"
    schema_default = next(k for k in result["data_schema"].schema if k == CONF_ACCOUNTS).default()
    assert schema_default == TOP_LEVEL
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ACCOUNTS: ["assets:checking", "expenses:food"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Ryan"
    assert result["data"] == {
        CONF_URL: URL,
        CONF_USERNAME: None,
        CONF_PASSWORD: None,
        CONF_VERIFY_SSL: True,
        CONF_NAME: "Ryan",
        CONF_PERSON: None,
        CONF_COMMODITY: "$",
        CONF_CURRENCY: "USD",
    }
    assert result["options"] == {
        CONF_ACCOUNTS: ["assets:checking", "expenses:food"],
        CONF_SCAN_INTERVAL: 300,
        CONF_EXPENSE_PREFIX: "expenses",
        CONF_UPCOMING_DAYS: 7,
        CONF_OVERDUE_DAYS: 30,
        CONF_HIDE_TAGS: [],
        CONF_ONLY_ACCOUNTS: [],
        CONF_REAL_ONLY: False,
        CONF_NAME_TAG: "",
        CONF_COST_MODE: "expenses",
        CONF_COST_ACCOUNT: "",
    }
    assert result["result"].unique_id == URL


async def test_commodity_choices_and_currency_default(hass, aioclient_mock):
    mock_server(aioclient_mock)
    hass.config.currency = "CAD"
    result = await submit_user(hass, (await start(hass))["flow_id"])
    schema = result["data_schema"].schema
    commodity_key = next(k for k in schema if k == CONF_COMMODITY)
    assert schema[commodity_key].config["options"] == ["$", "EUR"]
    assert commodity_key.default() == "$"
    assert next(k for k in schema if k == CONF_CURRENCY).default() == "CAD"


@pytest.mark.parametrize(
    ("setup", "error"),
    [
        (lambda m: m.get(f"{URL}/version", exc=aiohttp.ClientConnectionError()), "cannot_connect"),
        (lambda m: m.get(f"{URL}/version", text="<html></html>"), "not_hledger_web"),
        (
            lambda m: (m.get(f"{URL}/version", json="1.52.4"), m.get(f"{URL}/transactions", text="not json")),
            "invalid_data",
        ),
        (
            lambda m: (m.get(f"{URL}/version", json="1.52.4"), m.get(f"{URL}/transactions", json=[{"x": 1}])),
            "invalid_data",
        ),
    ],
)
async def test_user_step_errors(hass, aioclient_mock, setup, error):
    setup(aioclient_mock)
    aioclient_mock.put(f"{URL}/add", status=403)
    result = await submit_user(hass, (await start(hass))["flow_id"])
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}


async def test_already_configured(hass, aioclient_mock):
    mock_server(aioclient_mock)
    MockConfigEntry(domain=DOMAIN, unique_id=URL, data={CONF_URL: URL}).add_to_hass(hass)
    result = await submit_user(hass, (await start(hass))["flow_id"])
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_writable_warning_continue(hass, aioclient_mock):
    mock_server(aioclient_mock, add_status=400)
    result = await submit_user(hass, (await start(hass))["flow_id"])
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "writable"
    assert result["menu_options"] == ["journal", "user"]
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "journal"})
    assert result["step_id"] == "journal"


async def test_writable_warning_back(hass, aioclient_mock):
    mock_server(aioclient_mock, add_status=400)
    result = await submit_user(hass, (await start(hass))["flow_id"])
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "user"})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"


async def test_person_sets_default_name(hass, aioclient_mock):
    mock_server(aioclient_mock)
    hass.states.async_set("person.alex", "home", {"friendly_name": "Alex"})
    result = await submit_user(hass, (await start(hass))["flow_id"])
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PERSON: "person.alex", CONF_COMMODITY: "$", CONF_CURRENCY: "USD"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_ACCOUNTS: ["assets"]})
    assert result["title"] == "Alex"
    assert result["data"][CONF_NAME] == "Alex"
    assert result["data"][CONF_PERSON] == "person.alex"


async def test_no_name_no_person_defaults(hass, aioclient_mock):
    mock_server(aioclient_mock)
    result = await submit_user(hass, (await start(hass))["flow_id"])
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_COMMODITY: "$", CONF_CURRENCY: "USD"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_ACCOUNTS: ["assets"]})
    assert result["title"] == "hledger"


async def test_credentials_stored(hass, aioclient_mock):
    mock_server(aioclient_mock)
    result = await start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_URL: URL, CONF_USERNAME: "ryan", CONF_PASSWORD: "pw", CONF_VERIFY_SSL: False}
    )
    assert aioclient_mock.mock_calls[0][3]["Authorization"].startswith("Basic ")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: "R", CONF_COMMODITY: "$", CONF_CURRENCY: "USD"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_ACCOUNTS: ["assets"]})
    assert (result["data"][CONF_USERNAME], result["data"][CONF_PASSWORD], result["data"][CONF_VERIFY_SSL]) == (
        "ryan", "pw", False,
    )


# --- options flow --------------------------------------------------------------------------


def make_entry(hass) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=URL,
        title="Ryan",
        data={
            CONF_URL: URL, CONF_USERNAME: None, CONF_PASSWORD: None, CONF_VERIFY_SSL: True,
            CONF_NAME: "Ryan", CONF_PERSON: None, CONF_COMMODITY: "$", CONF_CURRENCY: "USD",
        },
        options={
            CONF_ACCOUNTS: ["assets"], CONF_SCAN_INTERVAL: 300, CONF_EXPENSE_PREFIX: "expenses",
            CONF_UPCOMING_DAYS: 7, CONF_OVERDUE_DAYS: 30, CONF_HIDE_TAGS: [], CONF_ONLY_ACCOUNTS: [],
            CONF_REAL_ONLY: False,
        },
    )
    entry.add_to_hass(hass)
    return entry


NEW_OPTIONS = {
    CONF_ACCOUNTS: ["assets:checking", "expenses"],
    CONF_SCAN_INTERVAL: 60,
    CONF_EXPENSE_PREFIX: "expenses:utilities",
    CONF_UPCOMING_DAYS: 14,
    CONF_OVERDUE_DAYS: 0,
    CONF_HIDE_TAGS: ["bill"],
    CONF_ONLY_ACCOUNTS: ["assets:checking"],
    CONF_REAL_ONLY: True,
    CONF_NAME_TAG: "Recurring",
    CONF_COST_MODE: "outflow",
    CONF_COST_ACCOUNT: "assets:checking",
}


def as_form(options: dict) -> dict:
    """What the options form submits: the account lists sit inside their sections."""
    form = {k: v for k, v in options.items() if k not in (CONF_ACCOUNTS, CONF_ONLY_ACCOUNTS)}
    form["balance_accounts"] = {CONF_ACCOUNTS: options[CONF_ACCOUNTS]}
    if CONF_ONLY_ACCOUNTS in options:
        form["list_accounts"] = {CONF_ONLY_ACCOUNTS: options[CONF_ONLY_ACCOUNTS]}
    return form


def section_selector(result, section_key, field):
    schema = result["data_schema"].schema
    sec = schema[next(k for k in schema if k == section_key)]
    return sec, sec.schema.schema[next(k for k in sec.schema.schema if k == field)]


async def test_options_flow_saves(hass, aioclient_mock):
    mock_server(aioclient_mock)
    entry = make_entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "init"
    _, accounts = section_selector(result, "balance_accounts", CONF_ACCOUNTS)
    assert "expenses:food:groceries" in accounts.config["options"]
    result = await hass.config_entries.options.async_configure(result["flow_id"], as_form(NEW_OPTIONS))
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == NEW_OPTIONS


async def test_options_flow_keeps_missing_selected_account(hass, aioclient_mock):
    """An account no longer in the journal stays selectable so it can be deselected."""
    mock_server(aioclient_mock)
    entry = make_entry(hass)
    hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_ACCOUNTS: ["expenses:gone"]})
    result = await hass.config_entries.options.async_init(entry.entry_id)
    _, accounts = section_selector(result, "balance_accounts", CONF_ACCOUNTS)
    assert "expenses:gone" in accounts.config["options"]


async def test_options_flow_rejects_short_interval(hass, aioclient_mock):
    mock_server(aioclient_mock)
    entry = make_entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    with pytest.raises(Exception):  # schema validation (vol.Invalid / InvalidData)
        await hass.config_entries.options.async_configure(
            result["flow_id"], as_form({**NEW_OPTIONS, CONF_SCAN_INTERVAL: 10})
        )


async def test_options_flow_server_down(hass, aioclient_mock):
    aioclient_mock.get(f"{URL}/transactions", exc=aiohttp.ClientConnectionError())
    entry = make_entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "cannot_connect"


async def test_forms_serialize_for_frontend(hass, aioclient_mock):
    """Every form must convert to the frontend's JSON form format."""
    import probatio
    from homeassistant.helpers import config_validation as cv

    def ser(result):
        probatio.to_field_list(result["data_schema"], custom_serializer=cv.custom_serializer)

    mock_server(aioclient_mock)
    result = await start(hass)
    ser(result)
    result = await submit_user(hass, result["flow_id"])
    ser(result)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_COMMODITY: "$", CONF_CURRENCY: "USD"}
    )
    ser(result)
    entry = make_entry(hass)
    ser(await hass.config_entries.options.async_init(entry.entry_id))


def _selector(result, key):
    schema = result["data_schema"].schema
    return schema[next(k for k in schema if k == key)]


async def test_account_choosers_are_tick_boxes_in_collapsed_sections(hass, aioclient_mock):
    """Setup's own accounts page shows tick boxes; options keep them in collapsed sections."""
    mock_server(aioclient_mock)
    result = await submit_user(hass, (await start(hass))["flow_id"])
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_COMMODITY: "$", CONF_CURRENCY: "USD"}
    )
    assert _selector(result, CONF_ACCOUNTS).config["mode"] == "list"
    entry = make_entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    for section_key, field in (("balance_accounts", CONF_ACCOUNTS), ("list_accounts", CONF_ONLY_ACCOUNTS)):
        sec, sel = section_selector(result, section_key, field)
        assert sec.options["collapsed"] is True
        assert (sel.config["mode"], sel.config["multiple"]) == ("list", True)
    top_level = {str(k) for k in result["data_schema"].schema}
    assert CONF_ACCOUNTS not in top_level and CONF_ONLY_ACCOUNTS not in top_level


async def test_options_outflow_needs_an_account(hass, aioclient_mock):
    mock_server(aioclient_mock)
    entry = make_entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    bad = as_form(NEW_OPTIONS)
    bad.pop(CONF_COST_ACCOUNT)
    result = await hass.config_entries.options.async_configure(result["flow_id"], bad)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_COST_ACCOUNT: "cost_account_required"}
    result = await hass.config_entries.options.async_configure(result["flow_id"], as_form(NEW_OPTIONS))
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_COST_ACCOUNT] == "assets:checking"
