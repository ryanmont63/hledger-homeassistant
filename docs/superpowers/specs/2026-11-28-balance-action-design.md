# `hledger.balance` action — design

Status: approved by Ryan on 2026-11-28 (the design as played back in conversation;
items marked *builder's call* were settled while writing this up).

## Why

The integration's sensors are balances as of today. Ryan's old MQTT bridge
(`~/.local/bin/hledger-ha` on homehub) also publishes values that are slices of
the journal: "spent this pay period, without bucket allocations", "envelope
remaining, pending left out", "projected bills this pay period", "safe to spend
through the next payday". None of those can be built from the current sensors.

Rather than teaching the integration about pay periods or buckets (an
opinionated budgeting model, which the v1 spec rules out), add one general
query: a Home Assistant action that answers "what would `hledger balance`
print for this slice?" A trigger-based template sensor calls it on a schedule
and keeps the answer as its state. Anything else a user would ask
`hledger balance` can then be asked from Home Assistant.

Success: every value the old bridge publishes can be rebuilt exactly with the
action plus templates, so the bridge can be retired; and each answer carries the
hledger command that prints the same number.

## Goals

- One action, `hledger.balance`, that returns a response (Home Assistant
  `SupportsResponse.ONLY`).
- Filters that each stand for one hledger flag or query term (approach A).
- Results equal to the `hledger_command` it reports, checked against real
  hledger output in tests and against Ryan's real journal before pushing.
- Examples that rebuild the old bridge's values.

## Non-goals

- hledger's query language as text (approach B, rejected).
- hledger period expressions ("every 2 weeks from …"); templates compute dates.
- Sign flipping (`--invert`): templates negate.
- Secondary dates (`--date2`), regex account patterns, tag value matching
  (`tag:name=value`), market-price conversion (`-X`), multi-period reports.
- Fetching fresh data per call.
- Migrating Ryan's dashboard and automations (separate step, after this ships).

## Anti-goals

- An answer that silently differs from what its `hledger_command` prints.
- A budgeting model in the integration (pay periods, buckets, envelopes).

## Approaches considered

- **A. Structured fields (chosen).** Each field maps to one hledger flag.
  Home Assistant renders a real form with pickers and validates input; each
  rule can be proved against hledger. Less expressive than hledger's syntax.
- **B. hledger query text** (`"expenses not:tag:bucket status:*"`). Familiar
  and expressive, but means reimplementing part of hledger's query language
  and rejecting everything outside that part. Rejected.
- **C. Built-in "pay period" sensors.** Encodes one budgeting model in the
  integration; contrary to the v1 spec's "facts, not opinions". Rejected.

## The action

### Fields

| Field | Required | Selector | Meaning | hledger equivalent |
|---|---|---|---|---|
| `config_entry_id` | yes | config entry (integration `hledger`) | which journal; shown as "Journal" | which hledger-web |
| `account` | no | text, multiple | one or more accounts; each includes its subaccounts; a posting counts once even if several match. Default: every account | `'^acct(:\|$)'` per account |
| `begin` | no | date | count postings dated on or after this date | `-b DATE` |
| `end` | no | date | count postings dated before this date. Default: tomorrow (through today) | `-e DATE` |
| `status` | no | select, multiple: cleared, pending, unmarked | only postings with these statuses. Default: all three | `-C` / `-P` / `-U` |
| `include_tags` | no | text, multiple | only postings that have every one of these tags | `tag:'^name$'` per tag |
| `exclude_tags` | no | text, multiple | leave out postings that have any of these tags | `not:tag:'^name$'` per tag |
| `depth` | no | number 1–20 | one row per account cut to this depth | `--depth N` |
| `real_only` | no | boolean, default false | leave out virtual `(…)` and `[…]` postings | `--real` |
| `forecast` | no | boolean, default false | count `~` periodic transactions (only present when hledger-web runs with `--forecast`) | `--forecast` |

Field key is `config_entry_id`, Home Assistant's convention for "which
integration entry" (*builder's call*); its label is "Journal".

### Rules (all must match hledger 1.52)

- **Date:** a posting's own date (`; date:`) if set, else its transaction's.
- **Status:** a posting's own status if marked, else its transaction's
  (`Posting.status` already holds this).
- **Tags:** a posting has a tag if the posting or its transaction has it.
  hledger's JSON lists transaction tags only on the transaction (checked on
  Ryan's journal: `bucket:` is on the transaction line, `ptags` is empty), so
  both must be checked. Hidden `_` tags can't be named.
- **Case:** account and tag names match case-insensitively, as hledger's
  queries do (*builder's call*, so the reported command and the answer agree;
  the sensors keep their existing exact matching).
- **Generated transactions** (`_generated-transaction`) count only with
  `forecast: true`.
- **Commodities:** only the entry's main commodity is added up; others are
  reported separately, as the sensors do.
- **Unknown account:** an account not in the journal (parents included)
  counts as zero, as in hledger, and is listed in the response's
  `unknown_accounts` (*revised after the final review*: hledger-web doesn't
  report declared-but-unused accounts, so a new envelope declared before its
  first posting looked like a typo, and an error there stopped every sensor in
  the template's trigger block).
- **Tag names** with `=`, `:`, whitespace or a leading `_` are an error:
  hledger reads `tag:a=b` as a value match and hidden tags aren't visible
  here, so the answer would differ from the command.
- **Case** is compared with `str.lower`, letter by letter, as hledger does
  (`casefold` would match `STRASSE` to `Straße`; hledger doesn't).
- **Blank values** (empty strings, null) for optional fields, and blank list
  entries, count as not given, so templates can leave a field out.
- **begin ≥ end:** an error (*builder's call*).
- **Rows (`accounts`):** each matched posting's account cut to `depth`
  segments (or left whole with no `depth`), amounts summed per row. Rows that
  sum to zero are left out, like hledger without `-E`. This is what
  `hledger bal --depth N` prints in its default flat mode.
- **Freshness:** answers come from the last refresh, never a new fetch.
  If the entry isn't loaded (setup failed, disabled), the action raises an
  error saying so.
- **"Tomorrow"** is computed from Home Assistant's current local date at call
  time, not the date of the last refresh.

### Response

```yaml
total: 30.0              # main commodity; sum of all matched postings
cleared: 30.0            # the part from cleared postings
pending: 0.0
unmarked: 0.0
accounts:                # rows, sorted by name; zero rows left out
  expenses:food: 17.5
  expenses:pets: 12.5
other_commodities: {}    # e.g. {"EUR": 12.5}: summed across rows, zero left out
begin: "2026-11-27"      # null when not given
end: "2026-11-29"        # the end actually used
hledger_command: "hledger bal -b 2026-11-27 -e 2026-11-29 -N --depth 2 -C -U 'not:tag:^bucket$' '^expenses(:|$)'"
unknown_accounts: []     # given accounts not in the journal (count as zero)
data_as_of: "2026-11-29T04:19:54+00:00"   # the refresh the answer came from
```

Numbers are floats rounded to the commodity's display precision, as the
sensors use (`ledger.to_number`).

`hledger_command`: flags in a fixed order — `-b`, `-e`, `-N`, `--depth`,
status flags (`-C`, `-P`, `-U`, only when not all three), `--real`,
`--forecast`, `--auto` (when the journal has auto postings, as the sensors
do), then tag terms, then account patterns, each shell-quoted. With no
accounts the command has no account pattern. The command prints the same
rows and total for the main commodity.

With `forecast: true` the command has `--forecast=PERIOD` written literally,
and the action's description says to replace `PERIOD` with the one
hledger-web was started with (*builder's call*). hledger-web makes `~`
transactions only for its own forecast period, which the integration can't
see; a bare `--forecast` would use hledger's default period and could print a
different number, so the placeholder makes the difference visible instead of
silent. Ryan's hledger-web runs without `--forecast`, and his projected bills
are pending (`!`) entries, not `~` rules, so none of his examples use it.

## Where it lives

- `ledger.py`: a pure `query(journal, q: Query, commodity) -> QueryResult` and
  `query_command(q, auto) -> str`, no Home Assistant imports, like the rest.
- A new `services.py` registering the action in `async_setup`
  (component level, so it exists before entries load), with
  `CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)`.
- `services.yaml` (fields and selectors), `strings.json` / `en.json`
  (`services` and `exceptions` sections; errors are `ServiceValidationError`
  with translation keys), `icons.json` (service icon).

## The old bridge, exactly

Source: `~/.local/bin/hledger-ha` on homehub (read 2026-11-28). Settings:
`LEDGER_FILE=~/finance/current.journal`, `COMMODITY=$`, `DEPTH=2`,
`PAY_PERIOD="every 2 weeks from 2026-01-02"`, `RECURRING_DAYS=14`.
Every report is `hledger balance expenses --depth 2 -X $ -O json` plus:

| Value | Extra hledger arguments | Published as |
|---|---|---|
| pay period | `-p "every 2 weeks from 2026-01-02 to tomorrow"`; the last interval is the current one: `start` inclusive, `end` exclusive (= next payday) | — |
| days left | `end − today` in days (counts today, not payday) | `pay_period_days_left` |
| remaining | `-U -C -e tomorrow --invert` | per row `<slug>_remaining`, total `expenses_total_remaining` |
| spent | `-U -C -b start -e tomorrow not:tag:bucket` | per row `<slug>_spent`, total `expenses_total_spent` |
| projected | `-b start -e end status:! not:tag:bucket` | total `expenses_projected` |
| safe to spend | `-e end --invert` (all statuses) | total `expenses_safe_to_spend` |
| safe per day | `safe / max(days_left, 1)`, rounded to cents | `expenses_safe_per_day` |
| recurring due | `hledger print tag:recurring status:! -e "in 15 days"` (no begin: all overdue ones too); per item `date`, `days_until`, `name` (the `Recurring` tag's value, else description), `amount` (sum of positive `$` amounts), `from` (first account with a negative amount); state = count; attributes `items`, `total`, `next` | `recurring_due` |

Row slug: account lowercased, non-alphanumerics → `_`; the row `expenses`
itself is titled "Other". A category with a remaining row but no spending
this period publishes `spent = 0`. Money is rounded to cents.

Mapping onto the action (each a template sensor in the example):
- the bridge's account argument `expenses` is an unanchored regex; in Ryan's
  journal it matches exactly `expenses` and its subaccounts, so
  `account: [expenses]` is equivalent (checked in the homehub comparison);
- `-X $` converts nothing for these accounts (checked: no non-`$` amounts
  under `expenses`), so it is dropped;
- `--invert` becomes negation in the template;
- `status:!` is `status: [pending]`; `-U -C` is `status: [cleared, unmarked]`;
- recurring due needs no action: it is the upcoming and overdue items with a
  `Recurring` tag (case-insensitive name, as hledger's `tag:recurring`) and
  status pending, with the upcoming window at 14 days and the overdue window
  at 0 (no limit). `amount` = the item's positive main-commodity postings,
  `from` = its first posting with a negative amount, both from `postings`.

## Examples to ship

`examples/budget.yaml`: trigger-based template sensors that rebuild every row
of the table above, refreshed every 5 minutes, when "Data last changed" moves,
and at Home Assistant start. Pay-period dates are computed in the template
from the anchor `2026-01-02` and 14 days, as variables at the top so a user
changes them in one place. Per-category remaining and spent are attributes
(`accounts` rows) on the total sensors, plus one example per-category sensor
built from an attribute (*builder's call*: one action call per report rather
than one per category).

The examples run in a test Home Assistant (as the existing examples are) and
their values are checked against hledger. Before pushing, each of the
bridge's queries is run with hledger 1.52.4 on homehub against Ryan's
journal and compared with `query` on the same journal fetched from
homehub's hledger-web (`http://homehub:5000`, started without `--auto`
or `--forecast`); the bridge's own last published values
(`~/.local/state/hledger-ha/last.json`) are compared too. Reached over SSH
(`homehub`); nothing is written there.

## Testing

- Unit tests for each rule against fixtures whose expected numbers come from
  real hledger 1.52 output (`hledger bal … -O json`) captured once and checked
  in.
- A test that runs real hledger (skipped if not installed) on the fixture
  journal for a set of queries and compares rows and totals with `query`.
- Action tests: registration, response shape, every error, two journals.
- Before pushing: run `query` on Ryan's real journal (hledger-web on homehub)
  and compare with hledger 1.52.4 on homehub for each example query.

## Rules checked against hledger 1.52.4 (2026-11-28)

On a scratch journal: transaction tags count for their postings in `tag:`
queries; tag and account queries ignore case; `tag:bucket` unanchored also
matches `buckets:` (hence `'^name$'` in the command); a posting's own date is
used by `-b`/`-e`; a posting's own status wins over its transaction's; several
`tag:` terms must all match and several `not:tag:` terms all exclude; several
status flags combine with OR; `--depth 2` in flat mode cuts rows to two
segments, keeps a row for postings directly to a parent, and keeps
differently-cased accounts (`expenses:Food`, `expenses:food`) as separate rows.

## Smaller calls (*builder's calls*)

- An empty `status` list means the default (all three).
- The unknown-account check ignores case, like the matching.
- A row whose main-commodity sum is zero is left out of `accounts` even if it
  has other commodities; those still count in `other_commodities`.

## Left to the builder

Internal names, module split, test layout, exact error wording, and the
fixture additions needed to exercise each rule.
