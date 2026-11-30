# Budget card design

Date: 2026-11-30. Status: draft for approval.

## Intent

The Finance dashboard shows each budget category as a `config-template-card` gauge. The gauges look clunky. They show only what was spent, never what is left or what the goal is, and there is no view of the whole month's budget. Ryan wants one card that shows the month at a glance:

- how much is left (or over) overall;
- for each category, how much is left out of its goal.

The card ships inside the hledger integration, so installing or updating the integration through HACS also installs the card. It reads plain entities rather than anything hledger-specific, so anyone with the integration can point it at their own goal and spent sensors.

## Goals

- A Lovelace card, `custom:hledger-budget-card`, laid out like mockup A ("bars", chosen 2026-11-30):
  - **Header:** a label (default "<Month> budget"), then the overall amount left or over as the large number. Top right: "$spent of $goal" and "N days left". Below that, a full-width bar.
  - **One row per category:** the name on the left. On the right, "$X left" or "$X over" (red), followed by muted "of $goal". A thin bar sits underneath.
  - **Bar colour:** success (green) normally, warning (orange) from `warn_at` % of the goal spent (default 90), error (red) once spent is more than the goal. The fill is capped at 100%.
  - **Pace tick** (on by default): a thin vertical mark at the fraction of the calendar month that has passed, drawn on every bar.
- Generic configuration. Each category is either:
  - one entity whose attributes hold the goal and the amount spent (attribute names configurable, defaulting to `goal` and `spent`); or
  - two entities whose states are the goal and the amount spent.
- The overall header is always the sum of the category rows: total goal and total spent across the configured entities. It has no separate total entity, and spending outside the configured categories is not shown (Ryan's decision, 2026-11-30).
- It ships with the integration and loads automatically on every dashboard, with no resource to add by hand.
- It shows up in the dashboard "Add card" picker, with a visual editor for the simple options.

## Non-goals

- Other cards (bills due, transactions). Ryan asked for one card for now.
- Lit, TypeScript, a bundler, or a separate HACS frontend repository. Approach 1 was chosen: plain JS with no build step.
- Working out budgets in the card, or calling `hledger.balance` from the browser. The numbers come from sensors.
- Changes to `/config/hledger_budget.yaml` or the sensors.

## Anti-goals

- Looking out of place in HA. Use HA theme variables, never fixed colours: `--ha-card-background`/`ha-card`, `--primary-text-color`, `--secondary-text-color`, `--success-color`, `--warning-color`, `--error-color`, `--divider-color` for the bar track. It must look right in light and dark themes.
- A broken or blank card when an entity is missing or unavailable. That row shows the name with a muted "unavailable", and the rest of the card renders.
- A stale cached copy of the JS after an integration update.

## Approaches (decided)

1. **Chosen: bundled in the integration as plain JS, no build step.**
   - One web component file, served by the integration and registered with the frontend.
   - The visual editor comes from HA's `getConfigForm` schema.
   - The cost is no TypeScript or Lit, which is acceptable for one card.
2. Bundled, TypeScript and Lit, compiled. Nicer for a family of cards, but Node, a bundler and a committed build file are overhead for one card.
3. Separate HACS frontend repository. A second repo and a second install, which goes against the cards coming with the integration.

## Configuration

```yaml
type: custom:hledger-budget-card
title: November budget              # optional; default "<current month name> budget"
days_left: sensor.ryan_budget_month_days_left   # optional; omitted = days left in the calendar month
show_pace: true                     # optional, default true
warn_at: 90                         # optional, percent of goal, default 90
goal_attribute: goal                # optional, default "goal"
spent_attribute: spent              # optional, default "spent"
categories:
  - entity: sensor.ryan_budget_rent # goal/spent from its attributes
    name: Rent                      # optional; default = entity friendly_name
  - name: Fun                       # two-entity form: states are the numbers
    goal: input_number.fun_goal
    spent: sensor.fun_spent
```

- Validation: `categories` must be a non-empty list. Each item has either `entity`, or both `goal` and `spent`. On invalid config, `setConfig` throws, so HA shows its standard error card.
- Display order follows the config order.

## Behaviour details

- **Money formatting** uses `Intl.NumberFormat(hass.locale.language, {style: "currency", currency: hass.config.currency})`. Amounts under 100 show cents; 100 and above are whole numbers, as in the mockup. A negative "left" displays as "$X over".
- **Left** = goal − spent, computed by the card. It never comes from the entity state, so both config forms behave the same.
- **Header:**
  - left = Σ goal − Σ spent over the rows that are available. Unavailable rows are left out of both sums.
  - With `days_left` set, its state is used. Otherwise the days to the end of the calendar month are counted, including today.
- **Pace** = (day of month − 1 + fraction of today elapsed) / days in month, using the browser's local time.
- **Tap a row:** opens HA's more-info dialog for that row's entity (the `entity`, or the `spent` entity in the two-entity form), via the `hass-more-info` event.
- **Re-rendering:** the card renders only when one of its referenced entities' state objects changed, compared by reference.
- **Card size:** `getCardSize()` returns 2 + number of categories.
- **Picker and editor:**
  - It registers in `window.customCards` with a name and description.
  - `getStubConfig(hass)` picks up to 3 sensors that have both `goal` and `spent` attributes.
  - `getConfigForm()` exposes title, days_left entity, show_pace, warn_at and the two attribute names. The categories list is edited in the YAML/code editor, since ha-form has no good list-of-objects selector. *(My call. Revisit if HA's form gains one.)*

## Shipping it

- **File:** `custom_components/hledger/frontend/hledger-budget-card.js`, an ES module.
- **Exports:** the pure helpers (`resolveRow`, `formatMoney`, `barColor`, `paceFraction`, `daysLeftInMonth`) are exported for tests.
- **Registration guard:** the element is defined only when `customElements` exists, and not already defined.
- **Serving it (`async_setup` in `__init__.py`):**
  - register a static path `/hledger_static/hledger-budget-card.js` with `StaticPathConfig(url, path, cache_headers=True)` through `hass.http.async_register_static_paths`;
  - then call `homeassistant.components.frontend.add_extra_js_url(hass, f"{url}?v={VERSION}")`, where VERSION is the manifest version, read once at setup so updates bust the cache.
  - This runs once per HA start, not per entry. HA only loads the integration, and so only calls `async_setup`, when at least one hledger entry exists. Without an entry the card is not served, and the README tells non-hledger users to add the JS file as a dashboard resource by hand. (My call: the integration has no YAML key, and adding one just for this isn't worth it.)
- **Manifest:** `"dependencies": ["frontend", "http"]`. Version bumped to 0.3.0.
- **HACS:** no change. HACS installs the whole `custom_components/hledger` directory, including `frontend/`.

## Tests

- **Python** (`tests/test_frontend.py`, pytest-homeassistant-custom-component):
  - after setup of the `hledger` component, the static path serves the JS file (HTTP 200 via `hass_client`);
  - the frontend's extra module URL set contains `/hledger_static/hledger-budget-card.js?v=<version>`.
- **JS** (`tests/js/budget-card.test.mjs`, run with `node --test`, no npm dependencies):
  - unit tests of the exported helpers: both config forms, missing or unavailable entities, non-numeric states, over-budget, the warn threshold boundary, pace on the 1st and last day, days left, and formatting under and over 100;
  - one render smoke test, either with a minimal DOM stub or by checking the generated HTML string from a pure `renderHTML(model)` helper. Builder's choice; prefer the pure helper.
- Add the node test command to the repo's test instructions (README "Development"), next to pytest.

## Rollout (after release)

- Ryan updates through HACS and restarts HA.
- On `dashboard-finance`, I replace these with one `hledger-budget-card`: the "Budget left this month" gauge, the three category gauge sections, and the Remaining and Spent tiles. The card uses the ten `sensor.ryan_budget_<c>` sensors and `days_left: sensor.ryan_budget_month_days_left`. Its header then equals `month_remaining` (budgeted spending only). The $89.75 of unbudgeted debt this month is not shown, by decision.
- The "Still to come" and "Days left" tiles and the "Bills due" markdown stay. "Days left" may go if it repeats the header; Ryan decides after seeing it.
- After that, `config-template-card` is no longer needed by this dashboard. Removing it from HACS is Ryan's choice.

## Left to the builder

- Internal structure of the component: shadow DOM, template strings and helper split.
- Exact spacing and type sizes, staying close to mockup A (`.superpowers/brainstorm/.../budget-card.html`).
- README section text for the card.
