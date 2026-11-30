# hledger for Home Assistant

Bring your [hledger](https://hledger.org) journal's numbers into Home Assistant
as ordinary entities: a balance sensor for each account you choose, plus lists
of upcoming and overdue transactions. Build your own budgets, charts,
dashboards and notifications on top with Home Assistant's usual tools.

The integration supplies **facts, not opinions**: no budgeting model, no
limits, no notification rules are built in. Every balance sensor shows the
exact hledger command that gives the same number.

It only ever **reads** your journal.

## How it works

```
your journal ──► hledger-web --serve-api --allow=view ──► this integration ──► entities
```

hledger-web ships with hledger and serves your journal as JSON. The
integration polls it (every 5 minutes by default) and does the arithmetic
itself. hledger-web picks up edits to your journal, including `include`d
files, without a restart.

## Requirements

- Home Assistant 2026.10 or newer
- a stable hledger-web release, 1.52 or newer (tested with 1.52.4), running
  somewhere Home Assistant can reach. Preview releases (such as 1.99.x) aren't
  supported; new stable releases are tested as they come out.

## 1. Run hledger-web

On the machine that has your journal:

```bash
hledger-web -f ~/path/to/your.journal --serve-api --allow=view --host 0.0.0.0 --port 5000
```

- `--allow=view` makes it read-only. **Without it, anyone who can reach the
  port can add transactions to your journal.** The integration warns you during
  setup, and its "Writable" diagnostic sensor turns on, if the server accepts
  writes.
- `--host 0.0.0.0` listens on every network interface. Use your machine's LAN
  address to narrow that.
- hledger-web has **no login**. Keep it on a trusted network, or put it behind
  a reverse proxy that asks for a username and password (the integration
  supports that).
- Optional: `--forecast=<period>` adds your `~` periodic transactions to the
  upcoming list, and `--auto` applies `=` auto posting rules.

To keep it running, use the systemd unit in
[`examples/hledger-web.service`](examples/hledger-web.service).

## 2. Install

With [HACS](https://hacs.xyz): add this repository as a custom repository of
type *Integration*, install **hledger**, and restart Home Assistant.

Manually: copy `custom_components/hledger` into your Home Assistant
`config/custom_components/` folder and restart.

## 3. Set up

**Settings → Devices & services → Add integration → hledger**

1. **Connect:** hledger-web's address, e.g. `http://192.168.1.20:5000`.
   Username and password only if you put it behind a proxy.
2. **Whose journal is this?** Optionally link a Home Assistant person. The name
   (by default the person's) prefixes every entity, e.g.
   `sensor.ryan_expenses_food`. Choose the main commodity (balances are
   reported in it) and its currency code (e.g. `USD` for `$`).
3. **Accounts:** pick the accounts that should become balance sensors. Each one
   includes its subaccounts. You can change this any time under **Configure**.

### Several people

Add the integration once per journal, with one hledger-web per journal (on
different ports if they're on one machine). Each person gets their own device
and entity names.

Two Home Assistant limits to know about:

- Only Home Assistant **admins** can add or configure integrations, so an
  admin does the setup for each person.
- Home Assistant has **no per-entity permissions**: anyone with a Home
  Assistant login can see every entity, including other people's balances,
  through developer tools or the API. Dashboards (and individual views) can be
  shown only to certain users, which keeps things tidy, but it isn't privacy.

## Entities

For a journal named "Ryan":

### `sensor.ryan_<account>`: one per selected account

The account's balance **as of today**, including its subaccounts, in the main
commodity, with hledger's signs (expenses positive, income and liabilities
negative). Future-dated transactions aren't counted. It's a money sensor with
long-term statistics, so the history and statistics graph cards work with it.

| Attribute | Meaning |
|---|---|
| `cleared` | the part from cleared (`*`) postings |
| `uncleared` | the part from pending (`!`) and unmarked postings |
| `scheduled` | the balance including future-dated transactions |
| `other_commodities` | balances in other commodities, never added in, e.g. `{"EUR": 12.5}` |
| `hledger_command` | run this to get the same number from hledger |
| `account`, `person` | |

### `sensor.ryan_upcoming` and `sensor.ryan_overdue`

Transactions that aren't cleared, in a date window. The state is how many.

- **Upcoming:** dated today through *upcoming window* days ahead (default 7).
- **Overdue:** dated before today, back *overdue window* days (default 30; 0 =
  no limit).

| Attribute | Meaning |
|---|---|
| `items` | the transactions, by date (below) |
| `total` | the sum of their `cost` |
| `window_start`, `window_end` | the dates covered |
| `truncated` | true if more than 1,000 matched; narrow the window |

Each item:

```yaml
id: /home/user/finance/bills.journal:412   # file:line; stable while the entry doesn't move
date: 2026-11-30
date2: null              # secondary date, if any
days_until: 2            # negative when overdue
status: pending          # pending (!) or unmarked
code: ""
description: "Lender | armchair"
payee: Lender            # with no description: the name tag's value, else
note: armchair           #   the first non-asset account, else the first account
comment: "Recurring:Lender"
tags: {Recurring: Lender}
forecast: false          # true for ~ periodic transactions (needs --forecast)
cost: 31.12              # see the cost option; main commodity
postings:
  - account: assets:bank:check
    amount: -31.12
    commodity: "$"
    other_amounts: {}
    status: unmarked
    date: null
    date2: null
    comment: lender
    tags: {}
    virtual: false
```

### Diagnostics

`sensor.ryan_last_refresh`, `sensor.ryan_data_last_changed`,
`sensor.ryan_transactions`, and `binary_sensor.ryan_writable` (on = hledger-web
accepts writes; checked hourly without writing anything).

**If an edit to your journal doesn't show up:** hledger-web keeps serving the
last journal it could read when a new edit breaks it, and gives no error. If
"Data last changed" doesn't move after you save, run `hledger check` on your
journal.

## The `hledger.balance` action

Ask what `hledger balance` would print for any slice of your journal: a date
range, some statuses, with or without certain tags. The answer comes back as
the action's response, so a template sensor can keep it as its state. Use it
for anything the balance sensors don't cover, like "spent this pay period" or
"bills still pending before payday".

```yaml
action: hledger.balance
data:
  config_entry_id: 01JX...          # your journal's entry
  account: expenses
  begin: "2026-11-20"
  status: [cleared, unmarked]
  exclude_tags: bucket
  depth: 2
response_variable: spent
```

Response:

```yaml
total: 30.0
cleared: 0.0
pending: 0.0
unmarked: 30.0
accounts: {expenses:household: 30.0}   # one row per account; zero rows left out
other_commodities: {}
begin: "2026-11-20"
end: "2026-11-29"
hledger_command: "hledger bal -b 2026-11-20 -e 2026-11-29 -N --depth 2 -C -U 'not:tag:^bucket$' '^expenses(:|$)'"
unknown_accounts: []
data_as_of: "2026-11-28T20:00:00+00:00"
```

| Field | | hledger |
|---|---|---|
| `config_entry_id` | required: which journal. Pick it in the action editor; in YAML it's the entry id (in the address bar on the entry's page) | |
| `account` | one or more accounts, each with its subaccounts; empty = every account | `'^account(:\|$)'` |
| `begin` | count postings dated on or after this date | `-b` |
| `end` | count postings dated before this date; default tomorrow, i.e. through today | `-e` |
| `status` | `cleared`, `pending`, `unmarked`; default all | `-C` `-P` `-U` |
| `include_tags` | only postings with every one of these tags | `tag:'^name$'` |
| `exclude_tags` | leave out postings with any of these tags | `not:tag:'^name$'` |
| `depth` | one row per account cut to this many levels | `--depth` |
| `real_only` | leave out virtual `(…)` and `[…]` postings | `--real` |
| `forecast` | count `~` periodic transactions (needs hledger-web `--forecast`) | `--forecast` |

The rules are hledger's, and the tests check each one against real hledger:
a posting's own date (`; date:`) and status mark win over its transaction's; a
posting has its transaction's tags too (a `bucket:` tag on the transaction line
excludes all its postings); account and tag names ignore case. Only the main
commodity is added up; others are listed in `other_commodities`. To flip the
sign, negate in the template (`{{ -spent.total }}`).

Answers come from the integration's last refresh (`data_as_of`); calling the
action never contacts hledger-web. An account that isn't in the journal counts
as zero, as in hledger, and is listed in the response's `unknown_accounts`
(check it for typos; an account that is declared but has no postings yet shows
up there too, because hledger-web doesn't report those). The action fails, with
a message saying why, for a `begin` that isn't before `end`, a tag name hledger
would read differently (`name=value`, spaces, `:`, or a hidden `_name`), or a
journal that isn't loaded. A blank field, as a template gives for "leave it
out", counts as not given.

With `forecast: true`, the reported command says `--forecast=PERIOD`: replace
`PERIOD` with the period hledger-web was started with, since that decides
which `~` transactions exist.

To keep an answer as a sensor, use a trigger-based template that calls the
action and refreshes when "Data last changed" moves:

```yaml
template:
  - triggers:
      - trigger: time_pattern
        minutes: "/5"
      - trigger: state
        entity_id: sensor.ryan_data_last_changed
        not_to: [unavailable, unknown]
    actions:
      - action: hledger.balance
        data:
          config_entry_id: 01JX...
          account: expenses:food
          begin: "{{ now().date().replace(day=1) }}"
        response_variable: food
    sensor:
      - name: Ryan food this month
        unit_of_measurement: USD
        device_class: monetary
        state_class: total
        state: "{{ food.total }}"
```

[`examples/budget.yaml`](examples/budget.yaml) builds a whole pay-period
budget this way.

## Options

**Settings → Devices & services → hledger → Configure**

| Option | Default | |
|---|---|---|
| Balance sensor accounts | chosen at setup | tick boxes in a collapsed section; unticking one deletes its sensor |
| Refresh every | 300 s | 30 s to 1 day |
| Measure a transaction's cost as | Expense postings | or *Money leaving an account* |
| Expense account prefix | `expenses` | for *Expense postings*: postings here and in subaccounts make up `cost` |
| Account the money leaves | none | for *Money leaving an account*, e.g. your checking account; virtual postings don't count, money coming in counts negative |
| Name tag | none | for transactions with no description: use this tag's value as the name (e.g. `Recurring`) |
| Upcoming window | 7 days | 0–365; 0 = today only |
| Overdue window | 30 days | 0–3650; 0 = no limit |
| Hide transactions with these tags | none | applies to the upcoming and overdue lists |
| Upcoming and overdue: only these accounts | all | tick boxes in a collapsed section |
| Real postings only | off | leaves out virtual `(…)` and `[…]` postings, like hledger's `--real`; the `hledger_command` includes `--real` |

If a selected account disappears from your journal (renamed or removed), its
sensor becomes unavailable and a repair appears under **Settings → Repairs**
offering to remove it.

## Examples

All of these are tested against a real (test) Home Assistant.

- [`examples/automations.yaml`](examples/automations.yaml):
  - a phone notification at 9:00 listing what's due tomorrow
  - copy upcoming transactions into a to-do list (e.g. Local To-do), skipping
    ones already there
  - create an all-day calendar event per upcoming transaction (e.g. Local
    Calendar), skipping ones already there. Your phone's calendar app or the
    Home Assistant app then shows what's due.
- [`examples/budget.yaml`](examples/budget.yaml): a pay-period envelope
  budget on the `hledger.balance` action: days left in the pay period, total
  and per-category remaining and spent, pending bills before payday, safe to
  spend (total and per day), and recurring bills due. Each sensor shows the
  hledger command behind it. Its "safe to spend" is a different sensor from
  the one in `templates.yaml`; use one or the other.
- [`examples/templates.yaml`](examples/templates.yaml):
  - an envelope balance with the sign flipped
  - safe to spend: checking minus upcoming costs dated after today (overdue
    and today's items are already in the balance)
  - spending this month with a utility meter. Caveat: a utility meter only
    sees changes after it was created, so back-dated edits aren't reflected.

## Budget card

The integration ships a dashboard card, `custom:hledger-budget-card`. It shows a month's budget as bars.

![Budget card showing a June budget with $702 left and eight categories](docs/images/budget-card.png)

It has:
- a header with how much is left (or over) across all categories, spent of goal, and days left;
- one row per category with "$X left of $goal" and a bar. The bar is green normally, orange from 90% spent, and red once over.

A thin tick on every bar marks how far through the month you are. Spending to the right of it is ahead of pace. Tap a row to open that sensor's details.

The card only displays numbers. It reads the goal and spent amounts from whatever sensors you point it at, for example template sensors built with the `hledger.balance` action. Each category is either:
- one entity whose attributes hold the goal and the amount spent; or
- two entities whose states are the goal and the amount spent.

The header is always the sum of the categories.

```yaml
type: custom:hledger-budget-card
title: November budget              # optional; default "<month> budget"
days_left: sensor.budget_days_left  # optional; default = days left in the calendar month
show_pace: true                     # optional, default true
warn_at: 90                         # optional, % of goal where bars turn orange
goal_attribute: goal                # optional, default "goal"
spent_attribute: spent              # optional, default "spent"
categories:
  - entity: sensor.budget_rent      # goal/spent from its attributes
    name: Rent                      # optional; default = friendly name
  - name: Fun                       # or two entities whose states are the numbers
    goal: input_number.fun_goal
    spent: sensor.fun_spent
```

Unavailable sensors show "unavailable" on their row and are left out of the header.

The card loads automatically on every dashboard once at least one hledger journal is configured. Without one, copy `custom_components/hledger/frontend/hledger-budget-card.js` to `/config/www/` and add `/local/hledger-budget-card.js` as a JavaScript module under Settings → Dashboards → Resources.

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/pytest
node --test tests/js/   # budget card
```

Tests that start a real hledger-web are skipped if `hledger-web` isn't
installed. `tests/fixtures/main.journal` is the journal behind every expected
number.
