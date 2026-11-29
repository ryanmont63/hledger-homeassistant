# hledger for Home Assistant — v1 design

2026-11-28

## Intent

Bring an hledger journal's numbers into Home Assistant as ordinary entities,
set up entirely from the HA UI, so a user can build their own budgets, limits,
charts, dashboards and notifications with HA's existing tools (templates,
helpers, automations, blueprints, an LLM). hledger stays the record; HA does
the presentation and automation.

The integration supplies **facts, not opinions**. No envelope model, no budget
logic, no notification policy is built in.

Replaces, for new users, the current hand-built MQTT publisher, whose fixed
entity IDs make a second person/journal require manual reconfiguration.

## Goals (v1)

- Install via HACS; configure in Settings → Devices & services. No YAML, no MQTT.
- One config entry per journal, linked to an HA person. Adding a person = add
  the integration again (an admin does this; see "Per-user setup").
- A balance sensor for each account the user picks.
- "Upcoming" and "overdue" sensors that carry the individual uncleared
  transactions, so users can build notifications, and create their own
  calendar events (`calendar.create_event`) or to-dos (`todo.add_item`) with
  automations, with no calendar entity in the integration.
- Works with stable hledger releases (1.52 tested). Preview releases (1.99.x)
  are not supported; each new stable release gets checked when it ships.
  (Decided 2026-11-28.)

## Non-goals (v1)

- Running hledger inside HA. Data comes from `hledger-web`.
- Writing to the journal (no to-do checkboxes, no "mark cleared").
- hledger query language, valuation/market prices, report options.
- Budgets, limits, safe-to-spend, envelope maths. Users build these with
  templates; recipes may be documented later.
- An HA add-on (see "Later").
- A calendar or to-do entity of our own (see "Later"); v1 gives the data for
  users to make their own.
- Per-user privacy: HA has no entity-level permissions (see "Per-user setup").

## Anti-goals

- A number in HA that disagrees with hledger for the same thing. Every sensor
  documents the hledger command that reproduces it.
- A setup that silently allows the journal to be written over the network.
- Hundreds of entities created without the user asking for them.

## Verified facts this design rests on (2026-11-28, hledger 1.52.4)

| Fact | How checked | Consequence |
|---|---|---|
| `hledger-web --serve-api` serves `/version`, `/accountnames`, `/transactions`, `/accounts` as JSON | ran it | Data source |
| JSON API **ignores queries** (`/transactions?q=…` returns everything) | ran it | Integration filters itself |
| `/accounts` balances **include future-dated transactions** | 2050-dated txn counted | Balances computed from `/transactions`, dated ≤ today |
| Edits to the journal and to `include`d files appear on the next request, no restart | edited both while serving | Polling is enough |
| A journal edit that breaks parsing → API keeps serving the **last good data with HTTP 200** | unbalanced txn appended | Integration cannot detect a broken journal; mitigated by a "data last changed" sensor and docs |
| `--auto` and `--forecast=…` flags apply to API output; generated txns carry hidden tags `_modified-transaction` / `_generated-transaction` | ran it | Forecast supported for free, distinguishable |
| Default `--allow=add` lets anyone reaching the port **append transactions** via `PUT /add` | wrote a txn | Docs and add-on must use `--allow=view` |
| Invalid `PUT /add` body → **400** when writable, **403** with `--allow=view`; journal untouched | probed | Setup can safely detect and warn about a writable server |
| Real journal (887 txns, 2,360 postings): `/transactions` 1.5 MB in ~35 ms; no ETag/Last-Modified | timed | Full fetch per poll is fine at minutes-scale intervals |
| 1.99.1 renamed posting field `ptype` → `preal` | release notes | Parser reads only needed fields, tolerates both |
| Official binaries: linux **x64 only**; arm64 exists only as a one-off test build. Alpine edge `hledger-web` 1.52.4: **x86_64 only** | GitHub releases API, pkgs.alpinelinux.org | An add-on can't cover Raspberry Pi (aarch64) without building hledger from source → add-on deferred |

## Architecture

```
journal files ──► hledger-web --serve-api --allow=view   (user's machine or later an add-on)
                         │  HTTP JSON, polled
                         ▼
custom_components/hledger
  api.py          HTTP client: /version, /transactions, write-probe
  ledger.py       pure Python, no HA imports: parse JSON → balances, lists
  coordinator.py  DataUpdateCoordinator: fetch + ledger.compute every N min
  config_flow.py  setup + options
  sensor.py       balance, upcoming, overdue, diagnostics
  diagnostics.py  redacted config + counts
```

`ledger.py` holds all the arithmetic and is unit-tested against JSON fixtures
captured from hledger 1.52.4 and 1.99.x.

### Data rules (ledger.py)

- **Amounts:** `Decimal(decimalMantissa).scaleb(-decimalPlaces)`; never floats.
- **Posting date:** posting's `pdate` if set, else transaction `tdate`.
- **Posting status:** posting's `pstatus` if not `Unmarked`, else the transaction's
  `tstatus` (hledger's own rule).
- **Account match (inclusive):** account `A` includes postings to `A` and
  `A:*`, like `hledger bal -H` tree mode.
- **Balance as of today:** sum of matching postings with posting date ≤ today
  (HA's local date), all statuses, excluding `_generated-transaction`s.
  Reproduce with `hledger bal -e <tomorrow> -N --depth <levels in ACCOUNT> '^ACCOUNT(:|$)'`
  (verified: includes subaccounts and the parent's own postings, excludes
  look-alike siblings such as `expenses:foodtruck` and future-dated entries).
  This exact string is the sensor's `hledger_command` attribute.
- **Virtual postings:** included (hledger default). Option *real postings only*
  leaves out all virtual postings, `(…)` and `[…]`, exactly like hledger's `--real`
  (and the sensor's command then includes `--real`). Kind read from `preal` or `ptype`.
- **Commodities:** each entry has one *main commodity*, the one the sensors
  report. Other commodities in an account appear in an attribute and never
  get added in.
- **Signs:** raw hledger signs (expenses positive, income and liabilities
  negative). Users flip them in templates. No per-account invert in v1.

## Entities (per config entry; device = the journal)

Names use `has_entity_name`, so IDs read `sensor.<entry>_<account_slug>`, e.g.
`sensor.ryan_expenses_food`. `unique_id = f"{entry_id}:{account}"`.

### Balance sensors: one per selected account

- state: balance as of today in the main commodity
- `device_class: monetary`, `state_class: total`, unit = currency code from setup
  (HA monetary sensors need an ISO code, e.g. `USD`, not `$`)
- attributes: `account`, `cleared` (cleared-only balance), `uncleared`,
  `scheduled` (balance including future-dated txns), `other_commodities`
  (`{"EUR": "12.50"}`), `hledger_command` (the reproducing command)
- `state_class: total` gives HA long-term statistics, so the built-in history
  and statistics charts work with no extra code.

### `sensor.<entry>_upcoming` and `sensor.<entry>_overdue`

The size of both lists is set by **date windows, not item counts**, so a
quiet journal shows only what's near and a busy one can be narrowed.

- **upcoming:** uncleared transactions dated from today through today +
  *upcoming window* days (option, default 7, range 0–365; 0 = today only).
- **overdue:** uncleared transactions dated before today and no older than
  *overdue window* days (option, default 30, range 1–3650, or 0 = no limit).
- Forecast transactions (`_generated-transaction`, present only when
  hledger-web runs with `--forecast`) can appear in upcoming, flagged
  `forecast: true`. They never count as overdue.
- state: number of items
- attributes: `total` (sum of item `cost`), `window_start`, `window_end`
  (dates), `items` (sorted by date, then file and line), `truncated` (bool).
  `items` and `total` are excluded from the recorder; HA's 16 KB attribute limit
  only applies to recorded attributes.
- **Safety ceiling:** at most 1,000 items per list. Past that, the list is
  cut, `truncated` is true, and a warning is logged naming the window option to
  narrow. Not a user setting; normal use never reaches it.

Each item, passing through what hledger provides (verified present in
hledger-web's JSON):

```yaml
id: /home/user/finance/bills.journal:412   # see below
date: 2026-11-30
date2: null              # secondary date (tdate2), if set
days_until: 2            # negative when overdue
status: pending          # pending (!) or unmarked
code: ""                 # (code) field
description: "Lender | armchair"
payee: Lender            # hledger's rule: text before "|", else whole description
note: armchair           # text after "|", else ""
comment: "Recurring:Lender"   # transaction comment as written (tcomment, trimmed)
tags: {Recurring: Lender}     # name → value; hidden "_" tags omitted
forecast: false
cost: 31.12              # per the cost option; main commodity
postings:
  - account: assets:bank:check
    amount: -31.12       # main commodity only; see other_amounts
    commodity: "$"
    other_amounts: {}    # {"EUR": -5.00} for other commodities
    status: unmarked     # the posting's own status
    date: null           # posting date (pdate), if set
    date2: null
    comment: lender
    tags: {}             # the posting's own tags; hidden "_" tags omitted
    virtual: false       # true for (…) or […] postings
```

- `id`: `"<file>:<line>"` from hledger's `tsourcepos`, stable while the entry
  doesn't move in the file. Forecast copies share their `~` rule's position, so
  their id is `"<rule file>:<line>:<date>"`. Automations use it to skip items
  they've already added.
- `description` empty: falls back to the value of the *name tag* option
  (e.g. `Recurring`), else the first account not under `assets`, else the
  first account; `payee` follows. (Revised 2026-11-28: the user's recurring
  entries keep the payee in a tag.)
- Amounts are numbers (from Decimal, rounded to the commodity's precision);
  `cost` follows the *cost* option (added 2026-11-28 after real-journal
  testing): *expense postings* (default) = sum of postings under the expense
  prefix, 0 if none; or *money leaving an account* = minus the sum of real
  (non-virtual) postings to a chosen account and its subaccounts, so money
  coming in counts negative.
- Duplicate tag names keep the last value (hledger allows repeats; rare).
- The README ships example automations built on these sensors: "add new
  upcoming items to a to-do list (skip ones already there)", "create a
  calendar event per upcoming item", and a "due tomorrow" notification.

### Diagnostic entities (entity_category: diagnostic)

- `sensor.<entry>_last_refresh`: timestamp of last successful fetch
- `sensor.<entry>_data_last_changed`: timestamp when fetched data last differed
  (body hash). This is the only hint that an edit didn't take, e.g. a broken
  journal still serving old data.
- `sensor.<entry>_transactions`: count
- `binary_sensor.<entry>_writable`: on if the write probe got 400 (server
  accepts writes). Lets users alert on a misconfigured server. Probed at setup
  and then hourly, not every poll; each probe is one rejected request in
  hledger-web's log and never writes.

Fetch failures mark every entity unavailable (`UpdateFailed`), with the
reason in the log.

## Setup flow

1. **Connect:** URL (e.g. `http://192.168.1.20:5000`), optional username and
   password (HTTP basic, for a reverse proxy, since hledger-web has no auth),
   verify-SSL toggle.
   Validation: `/version` answers; `/transactions` parses; write probe.
   Errors: cannot connect / not hledger-web / unreadable data.
   If writable, show a **warning step** explaining `--allow=view` with
   *Continue anyway* or *Back*.
2. **Journal:** person (optional dropdown of HA persons), name (device and
   entity prefix; defaults to the person's name, e.g. "Ryan"), main commodity
   (dropdown of commodities found, most-used first), currency code (defaults to
   HA's configured currency).
3. **Accounts:** multi-select of all account names (parents included),
   preselected: the top-level accounts that exist. Hint: "pick what you'll
   build on; you can change this later."

Duplicate guard: the same URL can't be added twice.

## Options flow (changeable later)

- Accounts: tick boxes in a collapsed section (setup shows them on its own page). Deselected accounts' entities are removed from
  the entity registry.
- Refresh interval: default 5 min, minimum 30 s.
- Cost measured as: *expense postings* (default) or *money leaving an
  account*; expense prefix (default `expenses`); account the money leaves
  (required for the second mode).
- Name tag: for transactions with no description (default none).
- Upcoming window: days ahead, default 7, range 0–365.
- Overdue window: days back, default 30, range 1–3650, or 0 for no limit.
- Hide from upcoming/overdue: transactions with these tags (list); only these
  accounts (list, optional).
- Real postings only (hledger's `--real`): default off.

## Per-user setup

- Each person gets their own config entry, optionally linked to an HA
  `person`. The link sets the default name (so devices and entity IDs read
  `sensor.ryan_…`, `sensor.alex_…`) and is exposed as a `person` attribute on
  every entity, so dashboards and automations can filter by it.
- Two journals can be served by two hledger-web instances (different ports)
  on one machine; the duplicate guard is per URL.
- **HA limits, stated in the README:** only admins can add or configure
  integrations, so an admin runs setup for each person. HA has no per-entity
  permissions: any HA user can read any entity through developer tools or the
  API. Per-user dashboards and views ("visible to") keep things tidy but are
  not privacy.

## Errors and edge cases (each gets a test)

- Account selected in options no longer in the journal → entity unavailable,
  plus a repair issue offering to remove it.
- Main commodity absent from an account → state `0`, other commodities in the
  attribute.
- Empty journal → sensors `0`, item lists empty.
- A transaction moves to another line (an edit above it) → its item `id`
  changes, so an id-only dedupe may add a duplicate. The README's examples
  match on id or on date + description, and say why.
- hledger-web restarts mid-poll → one failed refresh, recovers next poll.
- Time zone: "today" is HA's configured time zone, not the server's.
- 1.52 vs 1.99 JSON (`ptype`/`preal`) → same results.
- Very large journals: JSON parsed in an executor thread, not the event loop.

## Testing

- `ledger.py`: plain `pytest` with JSON fixtures from 1.52.4 and 1.99.x: dates,
  statuses, pdate, inclusive matching, Decimal maths, commodities, virtual
  postings, generated transactions excluded.
- Integration: `pytest-homeassistant-custom-component` for config flow (all
  branches incl. writable warning), options, entity creation and removal,
  unavailable on failure, upcoming/overdue windows and item ids, person link.
- Manual: against a real hledger-web on the LAN and the HA companion app.

## Docs to ship

README: what it is; running hledger-web (command plus a systemd unit) with
`--serve-api --allow=view --host <lan-ip>`; the security note (no auth; keep it
on a trusted network or behind a proxy); setup walkthrough; example templates
(envelope remaining with sign flip, safe to spend, monthly change via
`utility_meter`, with its caveat that back-dated edits aren't reflected); an
example automations from the upcoming/overdue sensors: due-tomorrow
notification, add to a to-do list, create calendar events. Per-user section
(below) restated plainly.

## Later (not v1)

0. **Calendar and to-do entities** in the integration itself: a read-only
   calendar of uncleared transactions; a to-do with write-back needs
   `--allow=edit` (see 4).

1. **Period-change sensors** (spent this month / this pay cycle) computed from
   transactions, which is correct under back-dated edits, unlike `utility_meter`.
   *Done in 0.2.0 as the general `hledger.balance` action instead of fixed
   sensors: see `docs/superpowers/specs/2026-11-28-balance-action-design.md`.*
2. **Statistics backfill:** import past daily balances into long-term stats
   so charts have history on day one.
3. **Add-on** packaging `hledger-web` reading a journal from `/share`. amd64
   first; aarch64 once hledger publishes arm64 Linux binaries, or with a
   from-source build. Supervisor discovery so the integration finds it.
4. To-do entity with write-back (mark cleared). Needs `--allow=edit` and
   careful design.

## Open decisions

- Integration domain and display name: `hledger` / "hledger" (not taken in HA
  core as far as known; verify before publishing).
- Whether to publish to the HACS default list or keep it as a custom repository.

## Left to the builder

Code structure inside the files above, exact wording of UI strings, slug
rules for account names, log messages.
