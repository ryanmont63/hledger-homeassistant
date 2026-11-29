# hledger.balance Action Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Home Assistant action `hledger.balance` that answers "what would `hledger balance` print for this slice?" from the journal the integration already holds, plus examples that rebuild Ryan's old MQTT bridge values.

**Architecture:** Pure query engine in `ledger.py` (no HA imports), proved against real hledger output; a thin `services.py` that validates fields, picks the config entry and formats the response; example trigger-based template sensors run in a test Home Assistant.

**Tech Stack:** Python 3.13+, Home Assistant 2026.10 custom integration, pytest-homeassistant-custom-component 0.13.375, hledger 1.52.4.

**Spec:** `docs/superpowers/specs/2026-11-28-balance-action-design.md` (and the v1 spec `docs/design.md`).

## Global Constraints

- Home Assistant 2026.10 or newer; `manifest.json` `requirements` stays `[]`.
- Stable hledger only, 1.52+; tested with 1.52.4.
- Money arithmetic in `Decimal`; floats only at the HA boundary via `ledger.to_number`.
- `ledger.py` imports nothing from Home Assistant.
- `strings.json` and `translations/en.json` identical; no `<` or `>` in either; placeholders only where `tests/test_strings.py` allows.
- Every answer must equal what its `hledger_command` prints (main commodity rows and total).
- Commit email is the repo-local GitHub noreply address (already configured).

## Review Focus

1. Tag on the transaction line, posting has none — `exclude_tags: [bucket]` must still drop it (Ryan's journal does exactly this).
2. A tag whose name merely contains the requested one (`buckets` vs `bucket`) must not match.
3. Accounts or tags in a different case (`Expenses:Food`) must match, and rows must keep the journal's own spelling.
4. Postings with their own date or status must be filtered by those, not the transaction's.
5. Forecast (`~`) transactions must be ignored unless `forecast: true`.

Each is a case in `tests/fixtures/query_cases.json` (Task 1), checked against real hledger.

---

### Task 1: Query engine in ledger.py

**Files:**
- Create: `tests/fixtures/query.journal`, `tests/fixtures/transactions_query_1_52.json`, `tests/fixtures/query_cases.json`, `tests/capture_query_cases.py`
- Modify: `custom_components/hledger/ledger.py`
- Test: `tests/test_query.py`

**Interfaces:**
- Produces (in `ledger.py`):
  ```python
  STATUSES = ("cleared", "pending", "unmarked")

  @dataclass(frozen=True)
  class Query:
      end: date                                   # exclusive
      accounts: tuple[str, ...] = ()              # () = every account
      begin: date | None = None                   # inclusive
      statuses: frozenset[str] = frozenset(STATUSES)
      include_tags: tuple[str, ...] = ()
      exclude_tags: tuple[str, ...] = ()
      depth: int | None = None
      real_only: bool = False
      forecast: bool = False

  @dataclass(frozen=True)
  class QueryResult:
      total: Decimal
      cleared: Decimal
      pending: Decimal
      unmarked: Decimal
      accounts: dict[str, Decimal]    # sorted by name, zero rows dropped
      other: dict[str, Decimal]       # other commodities, zero dropped

  def query(journal: Journal, q: Query, commodity: str) -> QueryResult
  def query_command(q: Query, auto: bool = False) -> str
  def unknown_accounts(journal: Journal, accounts: Iterable[str]) -> list[str]  # case-insensitive
  ```

- [ ] **Step 1: Write `tests/fixtures/query.journal`** — `$` amounts with explicit commodity, covering every Review Focus line plus: a transaction-level `bucket:` tag; a posting-level `buckets:` tag; `trip:`/`extra:` tags on one transaction; `expenses:Food` and `expenses:food` and `expenses:food:grocery`; a posting with `; date:` moving it past a boundary; a pending transaction and an unmarked transaction with one `*` and one `!` posting; a posting directly to `expenses`; an unbalanced virtual `(expenses:virt)`; one `EUR` posting under `expenses:food`; a `~ monthly from 2026-12-01` rule; a far-future (2050) cleared posting.

- [ ] **Step 2: Write `tests/capture_query_cases.py`** — a script (not a test, `python tests/capture_query_cases.py`) that (a) writes `transactions_query_1_52.json` by starting `hledger-web -f query.journal --serve-api --forecast=2026-12-01..2027-01-01` on a free port and saving `/transactions`, and (b) for each case in a `CASES` list writes `{"name", "query": {...Query fields as JSON...}, "command_args": [...], "rows": {account: "decimal string"}, "total": "decimal string"}` into `query_cases.json` by running `hledger -f query.journal bal -N -O json <command_args>` (forecast cases add `--forecast=2026-12-01..2027-01-01`) and reading `$` amounts from `[rows, total]` (each row `[name, _, _, amounts]`; amount quantity from `aquantity.decimalMantissa`/`decimalPlaces`). `command_args` comes from `ledger.query_command(q).split()`-equivalent (use `shlex.split` and drop the leading `hledger bal`). Cases (≥ 16): all expenses; each status alone; cleared+unmarked; begin only; begin+end; posting-date boundary; include one tag; include two tags; exclude tag on transaction; exclude `bucket` vs `buckets`; mixed-case account `EXPENSES:FOOD`; two overlapping accounts `expenses` + `expenses:food`; depth 1; depth 2; real_only; forecast true over December; no accounts (whole journal) with end in 2051.

- [ ] **Step 3: Run the capture script and inspect `query_cases.json`**
  Run: `.venv/bin/python tests/capture_query_cases.py && python3 -m json.tool tests/fixtures/query_cases.json | head -60`
  Expected: one entry per case; the `bucket` vs `buckets` cases differ; the forecast case's total includes 1200.
  (Writing it needs `query_command`; write `Query` and `query_command` first, test-first, in Step 4–6, then run this.)

- [ ] **Step 4: Write failing tests in `tests/test_query.py`**
  - `test_command_*`: exact strings, e.g.
    ```python
    q = Query(end=date(2026, 11, 29), begin=date(2026, 11, 20), accounts=("expenses",),
              statuses=frozenset({"cleared", "unmarked"}), exclude_tags=("bucket",), depth=2)
    assert query_command(q) == ("hledger bal -b 2026-11-20 -e 2026-11-29 -N --depth 2 -C -U "
                                "'not:tag:^bucket$' '^expenses(:|$)'")
    ```
    plus: no begin, all statuses (no status flags), `--real`, `--forecast=PERIOD`, `--auto` when `auto=True`, include tag `'tag:^trip$'`, no accounts, account with regex metacharacters escaped (`expenses:a.b` → `'^expenses:a\.b(:|$)'`).
  - `test_case[name]` parametrized over `query_cases.json`: `query(parse(raw), Query(**case), "$")` rows and total equal the captured decimals; `cleared + pending + unmarked == total`.
  - `test_unknown_accounts`: `unknown_accounts(j, ["expenses", "EXPENSES:FOOD", "nope"]) == ["nope"]`.
  - `test_other_commodities`: EUR shows in `other`, not in rows or total.
  - `test_against_real_hledger` (skipif no `hledger`): re-run every case's `command_args` with real hledger and compare to `query` (guards against a stale capture).

- [ ] **Step 5: Run to verify they fail**
  Run: `.venv/bin/pytest tests/test_query.py -q`
  Expected: ImportError / FAIL (`Query` not defined).

- [ ] **Step 6: Implement `Query`, `QueryResult`, `query`, `query_command`, `unknown_accounts`**
  Matching rules exactly as the spec's "Rules" section: posting date and effective status; tags = transaction tags ∪ posting tags, names compared with `casefold()`; accounts compared case-insensitively with `account_matches` semantics; `t.generated` skipped unless `forecast`; row key = posting account cut to `depth` segments (journal spelling); command flag order `-b -e -N --depth -C -P -U --real --forecast=PERIOD --auto`, then `tag:` terms, `not:tag:` terms, then account patterns, each `shlex.quote`d, status flags only when not all three.

- [ ] **Step 7: Capture (Step 3), then run tests to verify they pass**
  Run: `.venv/bin/pytest tests/test_query.py -q`
  Expected: all pass, including `test_against_real_hledger`.

- [ ] **Step 8: Commit**
  `git add tests/fixtures/query.journal tests/fixtures/transactions_query_1_52.json tests/fixtures/query_cases.json tests/capture_query_cases.py tests/test_query.py custom_components/hledger/ledger.py && git commit -m "feat: balance query engine checked against hledger"`

### Task 2: The `hledger.balance` action

**Files:**
- Create: `custom_components/hledger/services.py`, `custom_components/hledger/services.yaml`, `custom_components/hledger/icons.json`
- Modify: `custom_components/hledger/__init__.py`, `custom_components/hledger/const.py`, `custom_components/hledger/strings.json`, `custom_components/hledger/translations/en.json`, `tests/test_strings.py`
- Test: `tests/test_services.py`

**Interfaces:**
- Consumes: Task 1's `Query`, `query`, `query_command`, `unknown_accounts`, `STATUSES`; `ledger.to_number`; `HledgerData.last_refresh`, `.journal`.
- Produces: action `hledger.balance` (`SupportsResponse.ONLY`); `const.SERVICE_BALANCE = "balance"`; `services.async_setup_services(hass) -> None`; `__init__.async_setup(hass, config) -> bool`; `CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)`.
- Field keys: `config_entry_id`, `account`, `begin`, `end`, `status`, `include_tags`, `exclude_tags`, `depth`, `real_only`, `forecast`.
- Response keys: `total`, `cleared`, `pending`, `unmarked`, `accounts`, `other_commodities`, `begin`, `end` (ISO strings, `begin` may be null), `hledger_command`, `data_as_of` (ISO datetime of `last_refresh`).
- Errors (`ServiceValidationError`, `translation_domain=DOMAIN`): `entry_not_found`, `entry_not_loaded` (placeholder `name`), `unknown_accounts` (placeholder `accounts`), `begin_not_before_end`.

- [ ] **Step 1: Write failing tests in `tests/test_services.py`** (fixture: main fixture via `mock_server` + `make_entry`, frozen at `NOON_PACIFIC`; call with `blocking=True, return_response=True`):
  - `test_all_expenses_by_status`: `account: [expenses], depth: 2` → `total 1447.2, cleared 1300.2, pending 105.0, unmarked 42.0`; `accounts == {"expenses:food": 85.2, "expenses:foodtruck": 15.0, "expenses:general": 12.0, "expenses:household": 30.0, "expenses:rent": 1200.0, "expenses:utilities": 105.0}`; `other_commodities == {"EUR": 12.5}`; `end == "2026-11-29"`; `begin is None`; `hledger_command == "hledger bal -e 2026-11-29 -N --depth 2 '^expenses(:|$)'"`; `data_as_of` parses as a datetime.
  - `test_filters`: `begin 2026-11-20, status [cleared, unmarked], exclude_tags [bill]` → `total 30.0` (household only).
  - `test_status_empty_means_all`, `test_case_insensitive_account` (`Expenses:Food` → 85.2).
  - Errors: unknown account (`nope` → `unknown_accounts`, message names it), `begin` == `end`, entry id of another domain / missing (`entry_not_found`), entry not loaded (`entry_not_loaded`).
  - `test_two_journals`: two entries on different URLs answer independently.
  - `test_action_registered_before_entries`: `hass.services.has_service("hledger", "balance")` after `async_setup_component(hass, "hledger", {})` with no entries.
  - In `tests/test_strings.py`: allow `{"name", "accounts"}` under `exceptions`; add `test_services_strings_cover_services_yaml` (every field in `services.yaml` has a name and description in `strings.json` `services.balance.fields`).

- [ ] **Step 2: Run to verify they fail**
  Run: `.venv/bin/pytest tests/test_services.py tests/test_strings.py -q`
  Expected: FAIL (service not found).

- [ ] **Step 3: Implement.** `async_setup` calls `async_setup_services`. Schema with `vol.Schema` (no `vol.All` at the top level — the frontend serializes `services.yaml`, not this schema, but keep it plain): `cv.string` for entry id, `vol.All(cv.ensure_list, [cv.string])` for lists, `cv.date` for dates, `vol.In(STATUSES)` items, `vol.Range(1, 20)` int for depth, `cv.boolean`. Default `end` = `dt_util.now().date() + 1 day`. Look up the entry with `hass.config_entries.async_get_entry`; check `entry.domain == DOMAIN` and `entry.state is ConfigEntryState.LOADED`. Run `query` directly (it's fast; no executor). `services.yaml` selectors: `config_entry: {integration: hledger}`, `text: {multiple: true}` for account/tags, `date`, `select: {multiple: true, options: [cleared, pending, unmarked], translation_key: status}`, `number: {min: 1, max: 20, mode: box}`, `boolean`. `icons.json`: `{"services": {"balance": {"service": "mdi:scale-balance"}}}`. `strings.json`: `services.balance` name "Balance", description including the forecast `PERIOD` note; `selector.status.options`; `exceptions.*.message`.

- [ ] **Step 4: Run tests**
  Run: `.venv/bin/pytest -q`
  Expected: all pass (existing 109 + new).

- [ ] **Step 5: Commit**
  `git add -A custom_components tests && git commit -m "feat: hledger.balance action"`

### Task 3: Examples, docs, version

**Files:**
- Create: `examples/budget.yaml`
- Modify: `tests/test_examples.py`, `README.md`, `docs/design.md` (one paragraph pointing at the new spec), `custom_components/hledger/manifest.json` (`version` → `0.2.0`)

**Interfaces:**
- Consumes: Task 2's action and response keys; existing sensors `sensor.ryan_data_last_changed`, `sensor.ryan_upcoming`, `sensor.ryan_overdue`.
- Produces: `examples/budget.yaml` as a `template:` list (one trigger block) whose sensors are `sensor.ryan_pay_period_days_left`, `sensor.ryan_total_remaining` (attribute `accounts`: per-category remaining, negated), `sensor.ryan_total_spent` (attribute `accounts`), `sensor.ryan_projected_bills`, `sensor.ryan_safe_to_spend`, `sensor.ryan_safe_to_spend_per_day`, `sensor.ryan_food_remaining` (from the attribute), `sensor.ryan_recurring_due` (attributes `items`, `total`, `next`, as the bridge). Placeholder entry id `YOUR_HLEDGER_ENTRY_ID`. Triggers: `time_pattern` every 5 minutes, `state` of `sensor.ryan_data_last_changed`, `homeassistant` start. `actions:` first sets variables `anchor: "2026-01-02"`, `days: 14`, computes `start`/`end`/`today`, then four `hledger.balance` calls with response variables.

- [ ] **Step 1: Write failing test `test_budget_example`** in `tests/test_examples.py`: load `budget.yaml`, replace the placeholder with the entry id, `async_setup_component(hass, "template", {"template": ...})`, fire `homeassistant_start`, block. At 2026-11-28 (pay period 2026-11-20 to 2026-12-04, Upcoming window 14, Overdue window 0):
  - days left `6`
  - total remaining `-1342.2`; its `accounts["expenses:rent"] == -1200.0`
  - total spent `30.0`
  - projected bills `60.0`
  - safe to spend `-1463.19`
  - safe per day `round(-1463.19 / 6, 2)`
  - food remaining `-85.2`
  - recurring due `0` with `items == []`
  Plus `test_budget_refreshes_on_data_change`: after `mock_server` serves a body with one more expense and the coordinator refreshes, total spent changes.

- [ ] **Step 2: Run to verify it fails**
  Run: `.venv/bin/pytest tests/test_examples.py -q`
  Expected: FAIL (file missing).

- [ ] **Step 3: Write `examples/budget.yaml`**, comments explaining each sensor's hledger equivalent, how to find the entry id, and that sign flipping is in the template.

- [ ] **Step 4: Run all tests**
  Run: `.venv/bin/pytest -q`
  Expected: all pass.

- [ ] **Step 5: README** — new "## The `hledger.balance` action" section after Entities: fields table, response sample, the rules (dates, statuses, tags, case, forecast), errors, a short template-sensor example, link to `examples/budget.yaml`; list it under Examples. Bump manifest version.

- [ ] **Step 6: Commit**
  `git add -A examples tests README.md docs/design.md custom_components/hledger/manifest.json && git commit -m "docs: balance action examples rebuilding the old bridge"`

### Task 4: Real-journal check (release gate)

**Files:** none committed; script in the session scratchpad.

- [ ] **Step 1:** Fetch `/transactions` from `http://homehub:5000` (read-only GET) into the scratchpad; for each bridge query in the spec's table, build the `Query` (pay period 2026-11-20..2026-12-04, today = HA's local date), run `ledger.query`, and run the same `query_command` with `~/.local/opt/hledger-1.52.4/hledger -f ~/finance/current.journal ... -O json` over SSH on homehub. Also compare with `~/.local/state/hledger-ha/last.json` (the bridge's own published values).
  Expected: every total and row equal; any difference is a bug to fix with a failing test first.
- [ ] **Step 2:** Delete the scratch copy of the journal data.

### Task 5: Finish

- [ ] Final whole-branch review (fresh reviewer), fixes test-first.
- [ ] Merge `balance-action` into `trunk`, run the suite, push `trunk` to `origin`.
