"""Setup and options flows for hledger."""

from __future__ import annotations

import json
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from . import ledger
from .api import CannotConnect, HledgerError, HledgerWebClient, NotHledgerWeb, normalize_url
from .const import (
    CONF_ACCOUNTS,
    CONF_COMMODITY,
    CONF_COST_ACCOUNT,
    CONF_COST_MODE,
    CONF_CURRENCY,
    CONF_REAL_ONLY,
    CONF_EXPENSE_PREFIX,
    CONF_HIDE_TAGS,
    CONF_NAME,
    CONF_NAME_TAG,
    CONF_ONLY_ACCOUNTS,
    CONF_OVERDUE_DAYS,
    CONF_PASSWORD,
    CONF_PERSON,
    CONF_SCAN_INTERVAL,
    CONF_UPCOMING_DAYS,
    CONF_URL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    COST_MODES,
    DEFAULT_COST_MODE,
    DEFAULT_EXPENSE_PREFIX,
    DEFAULT_OVERDUE_DAYS,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_UPCOMING_DAYS,
    DOMAIN,
    MAX_OVERDUE_DAYS,
    MAX_SCAN_INTERVAL,
    MAX_UPCOMING_DAYS,
    MIN_SCAN_INTERVAL,
)

DEFAULT_TITLE = "hledger"


def make_client(hass: HomeAssistant, data: dict[str, Any]) -> HledgerWebClient:
    return HledgerWebClient(
        async_get_clientsession(hass, verify_ssl=data.get(CONF_VERIFY_SSL, True)),
        data[CONF_URL],
        data.get(CONF_USERNAME),
        data.get(CONF_PASSWORD),
        data.get(CONF_VERIFY_SSL, True),
    )


async def fetch_journal(hass: HomeAssistant, client: HledgerWebClient) -> ledger.Journal:
    """Fetch and parse /transactions. Raises HledgerError or ValueError."""
    body = await client.transactions_body()
    raw = await hass.async_add_executor_job(json.loads, body)
    return await hass.async_add_executor_job(ledger.parse, raw)


def _account_boxes(options: list[str]) -> SelectSelector:
    """Several accounts, as tick boxes."""
    return SelectSelector(SelectSelectorConfig(options=options, multiple=True, mode=SelectSelectorMode.LIST))


# The options form keeps each account list in its own collapsed section.
SECTIONS = {"balance_accounts": CONF_ACCOUNTS, "list_accounts": CONF_ONLY_ACCOUNTS}


def _flatten(user_input: dict[str, Any]) -> dict[str, Any]:
    """Options form input with the account lists lifted out of their sections."""
    flat = {k: v for k, v in user_input.items() if k not in SECTIONS}
    for section_key, field in SECTIONS.items():
        if field in (user_input.get(section_key) or {}):
            flat[field] = user_input[section_key][field]
    return flat


def _days(maximum: int) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(min=0, max=maximum, step=1, mode=NumberSelectorMode.BOX, unit_of_measurement="days")
    )


def default_options(accounts: list[str]) -> dict[str, Any]:
    return {
        CONF_ACCOUNTS: accounts,
        CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL,
        CONF_EXPENSE_PREFIX: DEFAULT_EXPENSE_PREFIX,
        CONF_UPCOMING_DAYS: DEFAULT_UPCOMING_DAYS,
        CONF_OVERDUE_DAYS: DEFAULT_OVERDUE_DAYS,
        CONF_HIDE_TAGS: [],
        CONF_ONLY_ACCOUNTS: [],
        CONF_REAL_ONLY: False,
        CONF_NAME_TAG: "",
        CONF_COST_MODE: DEFAULT_COST_MODE,
        CONF_COST_ACCOUNT: "",
    }


class HledgerConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._journal: ledger.Journal | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> HledgerOptionsFlow:
        return HledgerOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {
                CONF_URL: normalize_url(user_input[CONF_URL]),
                CONF_USERNAME: user_input.get(CONF_USERNAME) or None,
                CONF_PASSWORD: user_input.get(CONF_PASSWORD) or None,
                CONF_VERIFY_SSL: user_input.get(CONF_VERIFY_SSL, True),
            }
            await self.async_set_unique_id(data[CONF_URL])
            self._abort_if_unique_id_configured()
            client = make_client(self.hass, data)
            writable = None
            try:
                await client.version()
                self._journal = await fetch_journal(self.hass, client)
                writable = await client.writable()
            except CannotConnect:
                errors["base"] = "cannot_connect"
            except NotHledgerWeb:
                errors["base"] = "not_hledger_web"
            except ValueError:
                errors["base"] = "invalid_data"
            if not errors:
                self._data = data
                if writable:
                    return await self.async_step_writable()
                return await self.async_step_journal()
        defaults = user_input or {}
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_URL, default=defaults.get(CONF_URL, "")): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.URL)
                    ),
                    vol.Optional(CONF_USERNAME): TextSelector(),
                    vol.Optional(CONF_PASSWORD): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
                    vol.Optional(CONF_VERIFY_SSL, default=defaults.get(CONF_VERIFY_SSL, True)): BooleanSelector(),
                }
            ),
            errors=errors,
        )

    async def async_step_writable(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Warn that the server accepts writes; continue or go back."""
        return self.async_show_menu(step_id="writable", menu_options=["journal", "user"])

    async def async_step_journal(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        assert self._journal is not None
        commodities = ledger.commodities_by_use(self._journal) or ["$"]
        if user_input is not None:
            person = user_input.get(CONF_PERSON) or None
            name = (user_input.get(CONF_NAME) or "").strip()
            if not name and person and (state := self.hass.states.get(person)):
                name = state.name
            self._data.update(
                {
                    CONF_NAME: name or DEFAULT_TITLE,
                    CONF_PERSON: person,
                    CONF_COMMODITY: user_input[CONF_COMMODITY],
                    CONF_CURRENCY: user_input[CONF_CURRENCY].strip().upper(),
                }
            )
            return await self.async_step_accounts()
        return self.async_show_form(
            step_id="journal",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_PERSON): EntitySelector(EntitySelectorConfig(domain="person")),
                    vol.Optional(CONF_NAME): TextSelector(),
                    vol.Required(CONF_COMMODITY, default=commodities[0]): SelectSelector(
                        SelectSelectorConfig(options=commodities, custom_value=True, mode=SelectSelectorMode.DROPDOWN)
                    ),
                    vol.Required(CONF_CURRENCY, default=self.hass.config.currency): TextSelector(),
                }
            ),
        )

    async def async_step_accounts(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        assert self._journal is not None
        names = ledger.account_names(self._journal)
        if user_input is not None:
            return self.async_create_entry(
                title=self._data[CONF_NAME],
                data=self._data,
                options=default_options(list(user_input[CONF_ACCOUNTS])),
            )
        top_level = [n for n in names if ":" not in n]
        return self.async_show_form(
            step_id="accounts",
            data_schema=vol.Schema({vol.Required(CONF_ACCOUNTS, default=top_level): _account_boxes(names)}),
        )


class HledgerOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = _flatten(user_input)
        if user_input is not None and user_input.get(CONF_COST_MODE) == "outflow" and not user_input.get(
            CONF_COST_ACCOUNT
        ):
            errors[CONF_COST_ACCOUNT] = "cost_account_required"
        if user_input is not None and not errors:
            return self.async_create_entry(
                data={
                    CONF_ACCOUNTS: list(user_input[CONF_ACCOUNTS]),
                    CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                    CONF_EXPENSE_PREFIX: user_input[CONF_EXPENSE_PREFIX].strip().strip(":"),
                    CONF_UPCOMING_DAYS: int(user_input[CONF_UPCOMING_DAYS]),
                    CONF_OVERDUE_DAYS: int(user_input[CONF_OVERDUE_DAYS]),
                    CONF_HIDE_TAGS: [t.strip() for t in user_input.get(CONF_HIDE_TAGS, []) if t.strip()],
                    CONF_ONLY_ACCOUNTS: list(user_input.get(CONF_ONLY_ACCOUNTS, [])),
                    CONF_REAL_ONLY: user_input[CONF_REAL_ONLY],
                    CONF_NAME_TAG: (user_input.get(CONF_NAME_TAG) or "").strip(),
                    CONF_COST_MODE: user_input.get(CONF_COST_MODE, DEFAULT_COST_MODE),
                    CONF_COST_ACCOUNT: user_input.get(CONF_COST_ACCOUNT) or "",
                }
            )
        try:
            journal = await fetch_journal(self.hass, make_client(self.hass, dict(self.config_entry.data)))
        except (HledgerError, ValueError):
            return self.async_abort(reason="cannot_connect")
        opts = {**default_options([]), **self.config_entry.options, **(user_input or {})}
        # Keep selected accounts that have disappeared, so they can be deselected.
        names = sorted(
            set(ledger.account_names(journal))
            | set(opts[CONF_ACCOUNTS])
            | set(opts[CONF_ONLY_ACCOUNTS])
            | ({opts[CONF_COST_ACCOUNT]} if opts[CONF_COST_ACCOUNT] else set())
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required("balance_accounts"): section(
                        vol.Schema(
                            {vol.Required(CONF_ACCOUNTS, default=opts[CONF_ACCOUNTS]): _account_boxes(names)}
                        ),
                        {"collapsed": True},
                    ),
                    # The selector itself rejects values outside min..max.
                    vol.Required(CONF_SCAN_INTERVAL, default=opts[CONF_SCAN_INTERVAL]): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL, step=1,
                            mode=NumberSelectorMode.BOX, unit_of_measurement="s",
                        )
                    ),
                    vol.Required(CONF_COST_MODE, default=opts[CONF_COST_MODE]): SelectSelector(
                        SelectSelectorConfig(
                            options=list(COST_MODES), translation_key="cost_mode", mode=SelectSelectorMode.LIST
                        )
                    ),
                    vol.Required(CONF_EXPENSE_PREFIX, default=opts[CONF_EXPENSE_PREFIX]): TextSelector(),
                    # suggested_value, not default: "" isn't one of the choices.
                    vol.Optional(
                        CONF_COST_ACCOUNT, description={"suggested_value": opts[CONF_COST_ACCOUNT] or None}
                    ): SelectSelector(
                        SelectSelectorConfig(options=names, mode=SelectSelectorMode.DROPDOWN)
                    ),
                    vol.Optional(CONF_NAME_TAG, default=opts[CONF_NAME_TAG]): TextSelector(),
                    vol.Required(CONF_UPCOMING_DAYS, default=opts[CONF_UPCOMING_DAYS]): _days(MAX_UPCOMING_DAYS),
                    vol.Required(CONF_OVERDUE_DAYS, default=opts[CONF_OVERDUE_DAYS]): _days(MAX_OVERDUE_DAYS),
                    vol.Optional(CONF_HIDE_TAGS, default=opts[CONF_HIDE_TAGS]): TextSelector(
                        TextSelectorConfig(multiple=True)
                    ),
                    vol.Required("list_accounts"): section(
                        vol.Schema(
                            {vol.Optional(CONF_ONLY_ACCOUNTS, default=opts[CONF_ONLY_ACCOUNTS]): _account_boxes(names)}
                        ),
                        {"collapsed": True},
                    ),
                    vol.Required(
                        CONF_REAL_ONLY, default=opts[CONF_REAL_ONLY]
                    ): BooleanSelector(),
                }
            ),
            errors=errors,
        )
