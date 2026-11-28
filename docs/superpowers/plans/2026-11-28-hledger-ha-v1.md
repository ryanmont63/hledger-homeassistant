# hledger Home Assistant integration v1 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A HACS custom integration `hledger` that polls a view-only `hledger-web` and exposes per-person account balance sensors, upcoming/overdue transaction-list sensors and diagnostics, configured entirely in the HA UI.

**Architecture:** `api.py` fetches raw JSON; `ledger.py` (pure Python, no HA imports) parses and computes everything with `Decimal`; a `DataUpdateCoordinator` holds the parsed journal; entity platforms only read computed results. Setup and options are config/options flows; one config entry per journal/person.

**Tech Stack:** Python ≥ 3.14.2, Home Assistant 2026.10 (tested 2026.10.4), aiohttp (HA's shared session), pytest + pytest-homeassistant-custom-component 0.13.375, hledger-web 1.52.4 for fixtures.

**Spec:** `docs/design.md`

## Global Constraints

- Domain `hledger`; folder `custom_components/hledger/`; no external requirements (`"requirements": []`).
- `manifest.json`: `"config_flow": true`, `"iot_class": "local_polling"`, `"integration_type": "service"`, `"version": "0.1.0"`. `hacs.json`: `{"name": "hledger", "homeassistant": "2026.10.0"}`.
- Never write to the journal. The only non-GET request is the write probe `PUT /add` with body `{}`.
- All money maths in `Decimal` from `decimalMantissa`/`decimalPlaces`; floats only when writing entity state/attributes, rounded to the commodity's precision.
- "Today" = `dt_util.now().date()` (HA's configured time zone).
- Signs are hledger's raw signs.
- `items` and `total` attributes are in `_unrecorded_attributes`.
- Safety ceiling: 1,000 items per list.
- Fixture paths in committed JSON use the `/journals/` prefix.

## Review Focus

- Main commodity missing from an account, or the journal has no postings in it → state `0`, other commodities in the attribute, no exception (Task 2 test `test_balance_main_commodity_absent`).
- Account names with spaces, apostrophes or regex characters → `hledger_command` is shell-quoted and still exact (Task 2 test `test_reproduce_command_quoting`).
- The URL points at something that isn't hledger-web (HTML page, 404, non-JSON) → setup error `not_hledger_web`, not a crash (Task 3 + Task 4 tests).
- Late evening in HA's time zone, when the UTC date has already rolled over → "today" is still HA's local date (Task 5 test `test_today_uses_ha_timezone`).
- Accounts removed in options → their entities are deleted from the registry, not left unavailable (Task 6 test `test_deselected_accounts_removed`).

## Hand-computed fixture values (today = 2026-11-28, main `$`, prefix `expenses`)

Fixture: `tests/fixtures/main.journal` + `bills.journal`, captured as `transactions_1_52.json` (hledger-web 1.52.4, `--forecast=2026-12-01..2027-01-01`) and `transactions_1_99_synth.json` (`ptype` renamed `preal`).

| Account | state | cleared | uncleared | scheduled | other |
|---|---|---|---|---|---|
| `assets:checking` | 1412.80 | 1469.80 | -57.00 | 302.80 | {} |
| `expenses:food` | 85.20 | 85.20 | 0 | 1085.20 | {"EUR": 12.50} |
| `expenses` | 1447.20 | 1300.20 | 147.00 | 2573.19 | {"EUR": 12.50} |
| `assets:euro` | 0 | | | | {"EUR": 87.50} |
| `budget:tracking` | -1.00 (0 with unbalanced virtual excluded) | | | | |

Rules behind the numbers: only postings with effective date ≤ today, excluding `_generated-transaction`s; `expenses:foodtruck` is not under `expenses:food`; Card payment's checking posting has `pdate` 2026-11-22; effective posting status = the posting's own if not Unmarked, else the transaction's (so "Split status"'s checking posting is cleared, its household posting uncleared). `expenses`: cleared = rent 1200 + groceries 84.20 + food 1 + food truck 15; uncleared = general 12 + phone 45 + household 30 + internet 60; scheduled adds the 2050 food 1000, insurance 110 and streaming 15.99 (future-dated, not generated). The forecast rent counts in no balance.

Upcoming, window 7 (2026-11-28..2026-12-05): Internet (11-28, pending, cost 60, id `/journals/main.journal:44`), Streaming (12-01, unmarked, 15.99, `/journals/bills.journal:1`), forecast rent (12-01, forecast, 1200, description `expenses:rent`, id `/journals/bills.journal:9:2026-12-01`). Count 3, total 1275.99. Window 30 adds Insurance → 4.

Overdue, window 30 (2026-10-29..2026-11-27): Phone Co (11-10, pending, 45, days_until -18), Cafe Paris (11-25, unmarked, cost 0), Split status (11-26, unmarked, 30). Count 3, total 75.00. Window 0 adds Old forgotten (09-01, 12) → 4, total 87.00.

---

### Task 1: Scaffold, fixtures, test harness

**Files:** Create `custom_components/hledger/{__init__.py,manifest.json,const.py}`, `hacs.json`, `pytest.ini` (`asyncio_mode = auto`, `testpaths = tests`), `requirements_test.txt` (`pytest-homeassistant-custom-component==0.13.375`), `.gitignore` (`.venv/`, `__pycache__/`, `.pytest_cache/`), `tests/__init__.py`, `tests/conftest.py` (autouse `auto_enable_custom_integrations`; fixtures `raw_transactions` (1.52 JSON) and `raw_transactions_199`). Fixtures already in `tests/fixtures/`.

**Interfaces — Produces (`const.py`):** `DOMAIN = "hledger"`; data keys `CONF_URL, CONF_USERNAME, CONF_PASSWORD, CONF_VERIFY_SSL, CONF_NAME, CONF_PERSON, CONF_COMMODITY, CONF_CURRENCY`; option keys `CONF_ACCOUNTS, CONF_SCAN_INTERVAL, CONF_EXPENSE_PREFIX, CONF_UPCOMING_DAYS, CONF_OVERDUE_DAYS, CONF_HIDE_TAGS, CONF_ONLY_ACCOUNTS, CONF_EXCLUDE_UNBALANCED_VIRTUAL`; defaults `DEFAULT_SCAN_INTERVAL = 300`, `MIN_SCAN_INTERVAL = 30`, `DEFAULT_EXPENSE_PREFIX = "expenses"`, `DEFAULT_UPCOMING_DAYS = 7`, `DEFAULT_OVERDUE_DAYS = 30`, `ITEM_CEILING = 1000`, `WRITE_PROBE_INTERVAL = timedelta(hours=1)`.

- [ ] `git init`, files above, `.venv/bin/pytest` runs with 0 tests collected and no errors. Commit.

### Task 2: `ledger.py` — parse, balances, item lists

**Files:** Create `custom_components/hledger/ledger.py`, `tests/test_ledger.py`.

**Interfaces — Produces:**
```python
@dataclass(frozen=True) class Posting: account: str; amounts: dict[str, Decimal]; status: str  # "cleared"|"pending"|"unmarked" (effective)
    own_status: str; date: date; date2: date | None; own_date: date | None; own_date2: date | None
    comment: str; tags: dict[str, str]; virtual: str  # "no"|"unbalanced"|"balanced"
@dataclass(frozen=True) class Txn: date: date; date2: date | None; status: str; code: str; description: str
    comment: str; tags: dict[str, str]; generated: bool; file: str; line: int; postings: tuple[Posting, ...]
@dataclass(frozen=True) class Journal: transactions: tuple[Txn, ...]; precision: dict[str, int]
@dataclass(frozen=True) class Balance: state: Decimal; cleared: Decimal; uncleared: Decimal; scheduled: Decimal; other: dict[str, Decimal]
@dataclass(frozen=True) class ItemList: items: list[dict]; total: Decimal; start: date | None; end: date; truncated: bool
@dataclass(frozen=True) class ListFilter: expense_prefix: str; hide_tags: frozenset[str]; only_accounts: tuple[str, ...]

def parse(raw: list[dict]) -> Journal                      # raises ValueError("unreadable …") on missing required keys
def account_names(journal: Journal) -> list[str]           # all accounts + parents, sorted
def commodities_by_use(journal: Journal) -> list[str]      # most postings first, ties by name
def account_matches(account: str, selected: str) -> bool   # selected or selected + ":" prefix
def balances(journal: Journal, accounts: list[str], today: date, commodity: str, exclude_unbalanced_virtual: bool) -> dict[str, Balance]
def reproduce_command(account: str, today: date) -> str
def upcoming(journal: Journal, today: date, days: int, commodity: str, flt: ListFilter) -> ItemList
def overdue(journal: Journal, today: date, days: int, commodity: str, flt: ListFilter) -> ItemList   # days 0 = no limit
def to_number(q: Decimal, commodity: str, journal: Journal) -> float
```
Rules (from spec): posting `virtual` from `ptype` or `preal` (`RegularPosting`→no, `VirtualPosting`→unbalanced, `BalancedVirtualPosting`→balanced); effective posting date = `pdate` or `tdate`; effective status = posting's if not Unmarked else transaction's; `generated` = `_generated-transaction` in ttags; tags omit names starting `_`, duplicates keep last; `comment` = `tcomment`/`pcomment` stripped; precision per commodity = max `asprecision` seen (int only). Lists use transaction status (not Cleared), skip `generated` in overdue, sort `(date, file, line)`, ceiling `ITEM_CEILING` → `truncated`, with a `logging.warning` naming the option. Item dict exactly the spec's schema (`id, date, date2, days_until, status, code, description, payee, note, comment, tags, forecast, cost, postings[…]`); dates as ISO strings; numbers via `to_number`; payee/note split on the first `|` with both sides stripped; empty description → first posting's account (payee too). `reproduce_command` = `f"hledger bal -e {today+1day} -N --depth {levels} {shlex.quote('^' + re.escape(account) + '(:|$)')}"`.

- [ ] Step 1 tests (parametrize the journal fixture over 1.52 and 1.99-synth where marked ⓟ):
  - `test_parse_basic` ⓟ: 14 transactions; Grocer `date2 == date(2026,11,7)`; Card payment checking posting `own_date == date(2026,11,22)`, `budget:tracking` `virtual == "unbalanced"`; Internet `[assets:reserved]` `virtual == "balanced"`; forecast txn `generated is True`, `description == ""`; Landlord `tags == {"bill": "rent", "Recurring": "rent"}`, `code == "1001"`; `precision == {"$": 2, "EUR": 2}`.
  - `test_parse_rejects_garbage`: `parse([{"x": 1}])` raises `ValueError`; `parse([])` → empty Journal.
  - `test_account_names`: contains `expenses`, `expenses:food`, `expenses:food:groceries`, `expenses:foodtruck`, `budget`, `budget:tracking`; sorted.
  - `test_commodities_by_use`: `["$", "EUR"]`.
  - `test_balances` ⓟ: values from the "Hand-computed fixture values" section: `assets:checking` (1412.80, 1469.80, -57.00, 302.80, {}), `expenses:food` (85.20, 85.20, 0, 1085.20, {"EUR": Decimal("12.50")}), `expenses` (1447.20, 1300.20, 147.00, 2573.19, {"EUR": Decimal("12.50")}), `budget:tracking` state -1.00.
  - `test_balances_exclude_unbalanced_virtual`: `budget:tracking` 0; `assets:checking` unchanged 1412.80.
  - `test_balance_main_commodity_absent`: `balances(j, ["assets:euro"], today, "$", False)` → state 0, other {"EUR": Decimal("87.50")}; unknown account → all zero, other {}.
  - `test_reproduce_command`: `reproduce_command("expenses:food", date(2026,11,28)) == "hledger bal -e 2026-11-29 -N --depth 2 '^expenses:food(:|$)'"`.
  - `test_reproduce_command_quoting`: for `"expenses:kid's toys"` the result, run through `shlex.split`, yields last arg `"^expenses:kid's\\ toys(:|$)"` (re.escape of space) — assert equality with `'^' + re.escape("expenses:kid's toys") + '(:|$)'`.
  - `test_upcoming` ⓟ: window 7 → ids `["/journals/main.journal:44", "/journals/bills.journal:1", "/journals/bills.journal:9:2026-12-01"]`, total 1275.99, start 2026-11-28, end 2026-12-05; forecast item `forecast True`, `description == payee == "expenses:rent"`; window 30 → 4 items; window 0 → only Internet.
  - `test_overdue` ⓟ: window 30 → descriptions `["Phone Co", "Cafe Paris", "Split status"]`, Phone `days_until == -18`, Cafe `cost == 0.0`, total 75.00, start 2026-10-29, end 2026-11-27; window 0 → 4 items, total 87.00, start None.
  - `test_item_schema`: build an item for Landlord via `upcoming` on a journal whose only txn is Landlord marked unmarked and dated today (construct raw by copying the fixture dict and editing `tstatus`/`tdate`); assert keys exactly the schema, `payee == "Landlord"`, `note == "November rent"`, `comment == "bill:rent, Recurring:rent"`, `code == "1001"`, postings[0] == `{"account": "expenses:rent", "amount": 1200.0, "commodity": "$", "other_amounts": {}, "status": "unmarked", "date": None, "date2": None, "comment": "", "tags": {}, "virtual": False}`.
  - `test_filter_hide_tags_and_accounts`: `hide_tags={"bill"}` on upcoming window 7 → only the forecast item; `only_accounts=("liabilities",)` → only Streaming.
  - `test_ceiling`: synthetic journal of 1,005 unmarked txns dated today → 1,000 items, `truncated True`, total sums only the kept items, warning logged (`caplog`).
- [ ] Step 2 run `.venv/bin/pytest tests/test_ledger.py` → FAIL (import). Step 3 implement. Step 4 → PASS. Step 5 commit.

### Task 3: `api.py` — hledger-web client

**Files:** Create `custom_components/hledger/api.py`, `tests/test_api.py`.

**Interfaces — Produces:**
```python
class HledgerError(Exception); class CannotConnect(HledgerError); class NotHledgerWeb(HledgerError)
class HledgerWebClient:
    def __init__(self, session: aiohttp.ClientSession, url: str, username: str | None = None, password: str | None = None, verify_ssl: bool = True) -> None
    async def version(self) -> str               # GET /version, JSON string, else NotHledgerWeb
    async def transactions_body(self) -> bytes   # GET /transactions raw body; status != 200 → NotHledgerWeb; network/timeout → CannotConnect
    async def writable(self) -> bool | None      # PUT /add body b"{}" Content-Type application/json: 400→True, 403→False, else None
def normalize_url(url: str) -> str               # strip, add "http://" if no scheme, drop trailing "/"
```
Timeout 30 s per request; basic auth only when username set.

- [ ] Tests with `aioclient_mock`: version ok (`"1.52.4"`); HTML body on /version → `NotHledgerWeb`; 404 → `NotHledgerWeb`; `aiohttp.ClientError` → `CannotConnect`; writable 400/403/500 → True/False/None; basic auth header present when username given; `normalize_url(" 192.168.1.5:5000/ ") == "http://192.168.1.5:5000"`.
- [ ] `test_against_real_hledger_web` (skip if `shutil.which("hledger-web")` is None): start `hledger-web -f tests/fixtures/main.journal --serve-api --port <free> --allow=view`, wait for /version, assert `version()` starts with a digit, `writable()` is False, `json.loads(transactions_body())` has 13 txns; restart with `--allow=add` → `writable()` True; journal file unchanged (hash before/after). Use a real `aiohttp.ClientSession`.
- [ ] Fail → implement → pass → commit.

### Task 4: Config flow and options flow

**Files:** Create `config_flow.py`, `strings.json`, `translations/en.json`, `tests/test_config_flow.py`.

**Interfaces — Consumes:** `HledgerWebClient`, `normalize_url`, `ledger.parse/account_names/commodities_by_use`. **Produces:** `HledgerConfigFlow` (VERSION 1), `HledgerOptionsFlow`; entry `data` = url, username, password, verify_ssl, name, person, commodity, currency; entry `options` = accounts, scan_interval, expense_prefix, upcoming_days, overdue_days, hide_tags, only_accounts, exclude_unbalanced_virtual.

Steps: `user` (url, username optional, password optional, verify_ssl default True) → validate (`version`, `transactions_body` + `parse` in executor, `writable`) → errors `cannot_connect`, `not_hledger_web`, `invalid_data`; `async_set_unique_id(normalize_url(url))` + abort `already_configured`. If writable True → `writable` step as a **menu** with options `journal` ("Continue anyway") and `user` ("Back"). `journal` step: `person` (EntitySelector domain person, optional), `name` (default = person's friendly name if chosen else `"hledger"`; resolved on submit when left blank), `commodity` (SelectSelector from `commodities_by_use`), `currency` (default `hass.config.currency`). `accounts` step: SelectSelector multiple from `account_names`, default = top-level accounts present. Create entry titled `name`. Options flow: one form with all option keys; `scan_interval` NumberSelector 30–86400 s; upcoming 0–365; overdue 0–3650; hide_tags TextSelector multiple; only_accounts SelectSelector multiple custom_value off; requires fetching accounts via the entry's coordinator (`entry.runtime_data`).

- [ ] Tests: happy path creates entry with expected data/options (top-level default accounts `["assets", "budget", "equity", "expenses", "liabilities"]`); each error code; already_configured; writable → menu shown → "journal" continues, "user" goes back; person chosen → name defaults to person name; options flow saves values and validation rejects scan_interval 10. Fail → implement → pass → commit.

### Task 5: Coordinator and setup

**Files:** Create `coordinator.py`; modify `__init__.py`; `tests/test_init.py`.

**Interfaces — Produces:**
```python
@dataclass class HledgerData: journal: Journal; today: date; version: str; last_refresh: datetime; data_last_changed: datetime; writable: bool | None; transaction_count: int
class HledgerCoordinator(DataUpdateCoordinator[HledgerData]): def __init__(self, hass, entry, client: HledgerWebClient)
type HledgerConfigEntry = ConfigEntry[HledgerCoordinator]
async def async_setup_entry(hass, entry) -> bool; async def async_unload_entry(hass, entry) -> bool
```
Update: fetch body; sha256; parse with `hass.async_add_executor_job(json.loads, body)` then `parse`; `data_last_changed` updates only when hash differs; `writable` re-probed when last probe older than `WRITE_PROBE_INTERVAL`; `HledgerError`/`ValueError` → `UpdateFailed` with message. Interval from options. Options update listener reloads the entry. Platforms: `sensor`, `binary_sensor`.

- [ ] Tests (freezer at `2026-11-28T20:00:00+00:00`, HA tz US/Pacific): setup succeeds with mocked client; `today == date(2026,11,28)`; `test_today_uses_ha_timezone`: freezer `2026-11-29T03:00:00+00:00` → today still 2026-11-28; fetch failure → entities unavailable, then recovery; unchanged body keeps `data_last_changed`; changed body updates it; writable probed once within an hour across two refreshes. Fail → implement → pass → commit.

### Task 6: Sensors and binary sensor

**Files:** Create `entity.py` (base: device info, `person` attribute, `has_entity_name`), `sensor.py`, `binary_sensor.py`; `tests/test_sensor.py`.

**Interfaces — Consumes:** coordinator data + ledger functions. **Produces entities** (unique_id prefix `f"{entry_id}:"`):
- `balance:<account>` — name = account; `device_class` monetary; `state_class` total; unit = `currency`; state float of `Balance.state`; attributes `account`, `cleared`, `uncleared`, `scheduled`, `other_commodities` (`{c: float}`), `hledger_command`, `person`.
- `upcoming`, `overdue` — translation keys; state = item count; attributes `total`, `window_start` (ISO or None), `window_end`, `items`, `truncated`, `person`; `_unrecorded_attributes = frozenset({"items", "total"})`.
- `last_refresh`, `data_last_changed` — device_class timestamp, diagnostic. `transactions` — count, diagnostic.
- binary `writable` — device_class problem, diagnostic; unavailable when probe result None.
- Device: identifiers `{(DOMAIN, entry_id)}`, name = entry title, manufacturer `"hledger"`, model `"hledger-web"`, sw_version = version, entry_type service.
On setup, remove registry entries with unique_id prefix `f"{entry_id}:balance:"` whose account isn't selected.

- [ ] Tests (fixture journal, freezer today 2026-11-28, entry title "Ryan", accounts `["assets:checking", "expenses:food"]`): `sensor.ryan_assets_checking` state `"1412.8"`, unit USD, attributes match the hand-computed row and `hledger_command`; `sensor.ryan_upcoming` state `"3"` with 3 items; `sensor.ryan_overdue` state `"3"`; `binary_sensor.ryan_writable` off; person attribute set when entry has a person; `test_deselected_accounts_removed`: change options to `["assets:checking"]` → `sensor.ryan_expenses_food` gone from entity registry; recorder exclusion: `items` not in `_unrecorded_attributes`-filtered state (assert the class attribute). Fail → implement → pass → commit.

### Task 7: Repair for missing accounts, diagnostics

**Files:** Create `repairs.py`, `diagnostics.py`; modify `coordinator.py` (after refresh, create/delete issue `missing_accounts_<entry_id>` listing selected accounts absent from `account_names`); `tests/test_repairs.py`, `tests/test_diagnostics.py`.

- [ ] Tests: option includes `expenses:gone` → issue exists, its fix flow (confirm step) removes the account from options and the issue clears; balance sensor for the missing account is unavailable until fixed. Diagnostics redact `url`, `username`, `password`; include version, transaction count, options. Fail → implement → pass → commit.

### Task 8: README, examples, final verification

**Files:** Create `README.md` (sections in the spec's "Docs to ship" plus Per-user setup limits), `examples/automations.yaml` (three automations: due-tomorrow notify; add new upcoming items to a to-do list skipping existing ones by id or date+description; create calendar events per upcoming item), `examples/templates.yaml` (envelope remaining with sign flip; safe to spend; monthly change via utility_meter with its caveat), `examples/hledger-web.service` (systemd unit with `--serve-api --allow=view`).

- [ ] Validate example YAML parses (`python -c "import yaml,sys; [yaml.safe_load(open(f)) for f in sys.argv[1:]]" examples/*.yaml`).
- [ ] Full suite `.venv/bin/pytest -q` → all pass. Manual smoke: run `hledger-web` on the fixture and a scratch HA instance (`hass -c <scratch config>` with `custom_components` symlinked), complete setup in the UI, see entities. Commit.
