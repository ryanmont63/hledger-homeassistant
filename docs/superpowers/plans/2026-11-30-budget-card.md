# Budget Card Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship `custom:hledger-budget-card`, a bars-style monthly budget card, inside the hledger integration so it loads automatically on every dashboard.

**Architecture:** The card is one plain ES-module web component. Its pure helpers (config validation, row resolution, money formatting, colours, pace, model building, HTML rendering) are exported so `node --test` can test them without a DOM. The element class is defined only where `customElements` exists. The integration's `async_setup` serves the file from a static path and registers it with the frontend through `add_extra_js_url`, using a `?v=<version>` cache-buster.

**Tech Stack:** Vanilla JS (ES2022, shadow DOM, no libraries), Node 26 `node:test`, Python 3.14, pytest-homeassistant-custom-component 0.13.375 (HA 2026.10).

**Spec:** `docs/superpowers/specs/2026-11-30-budget-card-design.md`

## Global Constraints

- No build step, no npm dependencies, no Lit or TypeScript. One file: `custom_components/hledger/frontend/hledger-budget-card.js`.
- Colours come only from HA theme variables: `--primary-text-color`, `--secondary-text-color`, `--success-color`, `--warning-color`, `--error-color`, `--divider-color` (track), and `ha-card` for the background.
- The header is always the sum of the available category rows. There is no `total` option and no unbudgeted note.
- Static URL: `/hledger_static/hledger-budget-card.js`. Registered URL: `/hledger_static/hledger-budget-card.js?v=<manifest version>`.
- Manifest version becomes `0.3.0`.
- Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

- **Entity states that are `unknown`, `unavailable`, missing, or non-numeric strings.** The row shows "unavailable", the header excludes it, and nothing renders `NaN`. Covered in Task 1 (`resolveRow` tests).
- **A goal of 0** (no budget that month, as rent briefly had). There's no divide-by-zero. With spent > 0 the bar is a full red error bar; with spent = 0 it's an empty success bar. Covered in Task 1 (`barColor`/`fillPercent`).
- **Names containing `<`, `&` or quotes.** These are HTML-escaped in `renderHTML`. Covered in Task 2.
- **The test suite under the new manifest dependencies.** The test venv has no `hass_frontend`, so `frontend` must not be a hard dependency, or every existing test fails to set up. Covered in Task 3.
- **The last day of the month and the 1st.** `daysLeftInMonth` returns 1 on the last day; `paceFraction` is about 0 on the 1st at midnight and below 1 on the last day. Covered in Task 1.

---

### Task 1: Pure helpers

**Files:**
- Create: `custom_components/hledger/frontend/hledger-budget-card.js` (helpers only in this task)
- Test: `tests/js/budget-card.test.mjs`

**Interfaces:**
- Produces (all named exports):
  - `validateConfig(config: object): object`. Throws `Error` with a readable message when `categories` is missing or empty, or an item has neither `entity` nor both `goal` and `spent`. Returns the config with defaults filled in: `show_pace: true`, `warn_at: 90`, `goal_attribute: "goal"`, `spent_attribute: "spent"`.
  - `resolveRow(item, states, cfg): {name, entityId, goal, spent, left, available}`. `states` is `hass.states`. `entityId` is `item.entity ?? item.spent`.
    - Name: `item.name`, else the entity's `attributes.friendly_name`, else the entity id.
    - Numbers are parsed with `Number()`.
    - `available` is false when an entity is missing, its state is `unavailable` or `unknown`, or either number is not finite. In that case goal, spent and left are `null`.
  - `formatMoney(value: number, locale: string, currency: string): string`. Formats `Math.abs(value)` with `Intl.NumberFormat` style currency: 2 fraction digits when the absolute value is under 100, otherwise 0.
  - `fillPercent(goal, spent): number`. Range 0–100. Returns 100 when goal ≤ 0 and spent > 0, and 0 when both are 0.
  - `barColor(goal, spent, warnAt): "success"|"warning"|"error"`.
    - error: spent > goal + 0.005.
    - warning: goal > 0 and spent/goal × 100 ≥ warnAt.
    - success: otherwise.
  - `paceFraction(now: Date): number`. Equals `(now.getDate() - 1 + secondsIntoDay/86400) / daysInMonth`.
  - `daysLeftInMonth(now: Date): number`. Equals `daysInMonth - now.getDate() + 1`.

- [ ] **Step 1: Write the failing tests** in `tests/js/budget-card.test.mjs`, using `node:test` and `node:assert/strict`, importing from `../../custom_components/hledger/frontend/hledger-budget-card.js`. Cases:
  - `validateConfig`:
    - `{}` throws;
    - `{categories: []}` throws;
    - `{categories: [{name: "x"}]}` throws;
    - `{categories: [{goal: "a"}]}` throws;
    - `{categories: [{entity: "sensor.a"}]}` returns `show_pace === true`, `warn_at === 90`, `goal_attribute === "goal"`.
  - `resolveRow`, attribute form: `sensor.rent` with state `"31.07"` and attributes `{goal: 1379.96, spent: 1348.89, friendly_name: "Ryan budget Rent"}` gives `{name: "Ryan budget Rent", goal: 1379.96, spent: 1348.89, available: true}`, with `left` within 1e-9 of 31.07. With `name: "Rent"` set, the name is `"Rent"`.
  - `resolveRow`, two-entity form: `goal: input_number.g` with state `"50"` and `spent: sensor.s` with state `"62.5"` give left -12.5 and entityId `sensor.s`.
  - `resolveRow`, unavailable: a missing entity, state `"unavailable"`, state `"unknown"`, or attribute `goal: "abc"` each give `available === false` and `left === null`.
  - `formatMoney`:
    - `(31.07, "en-US", "USD")` gives `"$31.07"`;
    - `(-13.26, …)` gives `"$13.26"`;
    - `(1379.96, …)` gives `"$1,380"`;
    - `(99.5, …)` gives `"$99.50"`.
  - `fillPercent`: `(100, 50)` is 50; `(100, 150)` is 100; `(0, 0)` is 0; `(0, 10)` is 100.
  - `barColor` with warn 90: `(100, 89.9)` is success; `(100, 90)` is warning; `(100, 100)` is warning; `(100, 100.01)` is error; `(0, 0)` is success; `(0, 5)` is error.
  - `daysLeftInMonth`: `new Date(2026, 10, 30, 12)` gives 1; `new Date(2026, 10, 1)` gives 30; `new Date(2028, 1, 1)` gives 29.
  - `paceFraction`: `new Date(2026, 10, 1, 0, 0, 0)` gives 0; `new Date(2026, 10, 16, 0)` gives 0.5; `new Date(2026, 10, 30, 23, 59)` is between 0.99 and 1.

- [ ] **Step 2: Run and watch it fail**

  Run: `node --test tests/js/`
  Expected: FAIL. The module isn't found.

- [ ] **Step 3: Implement the helpers** in `hledger-budget-card.js` with the signatures above. No element code yet. A file header comment names the card and points at the spec.

- [ ] **Step 4: Run tests**

  Run: `node --test tests/js/`
  Expected: all pass.

- [ ] **Step 5: Commit**: `git add custom_components/hledger/frontend tests/js && git commit -m "feat(card): budget card helpers"`, with the trailer.

### Task 2: Model, rendering and the custom element

**Files:**
- Modify: `custom_components/hledger/frontend/hledger-budget-card.js`
- Modify: `tests/js/budget-card.test.mjs`
- Modify: `README.md` (new "Budget card" section before "Development", plus `node --test tests/js/` in Development)

**Interfaces:**
- Consumes: the Task 1 helpers.
- Produces:
  - `buildModel(config, hass, now: Date): {title, goal, spent, left, daysLeft, pace, rows}`.
    - `config` is already validated.
    - `rows` is a `resolveRow` result per category, each with `percent: fillPercent(...)` and `color: barColor(...)` added.
    - `goal`, `spent` and `left` are sums over the available rows.
    - `title` is `config.title`, or `${now.toLocaleString(hass.locale?.language ?? "en", {month: "long"})} budget`.
    - `daysLeft` is `Number(hass.states[config.days_left].state)` when that entity is set and its state is finite, else `daysLeftInMonth(now)`.
    - `pace` is `config.show_pace ? paceFraction(now) : null`.
  - `renderHTML(model, fmt: (n) => string): string`. Returns the inner HTML of the card. Text is escaped. Each row carries `data-entity="<entityId>"`. "over" text and the header amount use class `over` (red) when left < 0. An unavailable row shows the name and a muted "unavailable", with no bar fill.
  - The element `hledger-budget-card`, defined only inside `if (typeof customElements !== "undefined" && !customElements.get("hledger-budget-card"))`. The class declaration lives inside that block, because `HTMLElement` doesn't exist in Node.
    - `setConfig(c)` calls `validateConfig`.
    - `set hass(h)` re-renders only when any referenced entity's state object changed by reference, or on the first call.
    - `getCardSize()` returns `2 + categories.length`.
    - A click on `[data-entity]` dispatches `new CustomEvent("hass-more-info", {bubbles: true, composed: true, detail: {entityId}})`.
    - Static `getStubConfig(hass)` takes up to 3 sensors whose attributes contain both `goal` and `spent`, falling back to `{categories: [{entity: "sensor.example"}]}`.
    - Static `getConfigForm()` returns `{schema: [...]}` with `title` (text), `days_left` (entity selector, sensor domain), `show_pace` (boolean), `warn_at` (number 1–100), `goal_attribute` and `spent_attribute` (text).
  - Push `{type: "hledger-budget-card", name: "hledger budget", description: "Monthly budget: left vs goal per category", preview: true}` onto `window.customCards`, inside the same guard.
  - Styles are a `<style>` block in the shadow root, using only the Global Constraints variables. Bar track height is 10px in the header and 6px for rows. The pace tick is a 2px absolutely positioned mark. Follow the layout of mockup A in `.superpowers/brainstorm/724646-1796076077/content/budget-card.html`.

- [ ] **Step 1: Write the failing tests** (add them to the same file):
  - `buildModel`, using a fake hass `{states, locale: {language: "en-US"}, config: {currency: "USD"}}` with rent (1379.96/1348.89) and food (560.38/573.64) attribute entities plus one missing entity, at `now = new Date(2026, 10, 30, 12)`:
    - `rows.length === 3`;
    - `goal` within 1e-9 of 1940.34, `spent` within 1e-9 of 1922.53;
    - `daysLeft === 1`, `title === "November budget"`;
    - food `color === "error"`;
    - the missing row has `available === false`.
  - `buildModel` with `days_left: "sensor.d"` and state `"5"` gives `daysLeft === 5`. With state `"unavailable"` it falls back to 1.
  - `buildModel` with `show_pace: false` gives `pace === null`.
  - `renderHTML`:
    - the output contains `data-entity="sensor.rent"`;
    - contains `"over"` for food;
    - contains `"unavailable"` for the missing row;
    - a category named `<b>&"` renders as `&lt;b&gt;&amp;&quot;` and never as a raw `<b>`.

- [ ] **Step 2: Run and watch it fail**

  Run: `node --test tests/js/`
  Expected: FAIL. `buildModel` is not exported.

- [ ] **Step 3: Implement** `buildModel`, `renderHTML`, the guarded element class, `window.customCards` and the styles, as in Interfaces.

- [ ] **Step 4: Run tests**

  Run: `node --test tests/js/`
  Expected: all pass. The import still works in Node; the guard prevents a `HTMLElement` ReferenceError.

- [ ] **Step 5: Browser smoke check** (no HA needed).
  - Write a throwaway `scratch.html` in the scratchpad, not the repo. It imports the module, creates `<hledger-budget-card>`, calls `setConfig` with the 10 November categories, and sets a fake `hass`.
  - Open it in the built-in browser through a local static server (`python3 -m http.server`, run from the repo root, with the page in `.superpowers/`, which is git-ignored).
  - Screenshot it in light and dark (`resize_window` `colorScheme`). HA variables are undefined outside HA, so give each `var()` a sensible fallback in the stylesheet.
  - Expected: it looks like mockup A, with no console errors.

- [ ] **Step 6: README.** Add a "Budget card" section:
  - what it shows;
  - the full YAML example from the spec's Configuration section;
  - the attribute and two-entity forms;
  - that it loads automatically once a journal is configured, and that otherwise the JS file can be added as a dashboard resource by hand.

  In Development, add `node --test tests/js/`.

- [ ] **Step 7: Commit**: `git add -A custom_components/hledger/frontend tests/js README.md && git commit -m "feat(card): hledger-budget-card element"`, with the trailer.

### Task 3: Serve and register the card from the integration

**Files:**
- Modify: `custom_components/hledger/__init__.py` (`async_setup`)
- Modify: `custom_components/hledger/manifest.json`
- Modify: `custom_components/hledger/const.py` (URL constant)
- Test: `tests/test_frontend.py`

**Interfaces:**
- Consumes: the card file at `custom_components/hledger/frontend/hledger-budget-card.js`.
- Produces:
  - `CARD_URL = "/hledger_static/hledger-budget-card.js"` in `const.py`.
  - `async_setup` registers `StaticPathConfig(CARD_URL, str(path), True)` via `await hass.http.async_register_static_paths([...])` when `hass.http` is not None.
  - It then calls `add_extra_js_url(hass, f"{CARD_URL}?v={version}")` when `DATA_EXTRA_MODULE_URL in hass.data`. Both imports come from `homeassistant.components.frontend`, and `version` is read from `manifest.json` next to `__init__.py` with an executor job.

- [ ] **Step 1: Write the failing tests** in `tests/test_frontend.py`.
  - `test_card_registered_with_frontend(hass)`:
    - before setup, seed `hass.data[DATA_EXTRA_MODULE_URL] = UrlManager(lambda *a: None, [])`;
    - `await async_setup_component(hass, "http", {})`, then `await async_setup_component(hass, "hledger", {})`;
    - assert `f"{CARD_URL}?v=0.3.0"` is in `hass.data[DATA_EXTRA_MODULE_URL].urls`.
  - `test_card_served(hass, hass_client)`: same setup. A `GET CARD_URL` returns 200, and the body contains `customElements.define("hledger-budget-card"`.
  - `test_setup_without_frontend(hass)`: with nothing seeded and no http, `async_setup_component(hass, "hledger", {})` is True. This is the existing path every other test uses.

- [ ] **Step 2: Run and watch it fail**

  Run: `.venv/bin/pytest tests/test_frontend.py -v`
  Expected: the first two FAIL (URL not registered, 404 or import error for `CARD_URL`).

- [ ] **Step 3: Implement.**
  - Manifest: `"dependencies": ["http"]`, `"after_dependencies": ["frontend"]`, `"version": "0.3.0"`.
  - Do not make `frontend` a hard dependency. The test venv lacks `hass_frontend`, so it would fail to set up. In real HA the frontend is always loaded at bootstrap, before custom integrations.
  - Add the registration to `async_setup`, before `async_setup_services`.

- [ ] **Step 4: Run the whole suite**

  Run: `.venv/bin/pytest -q && node --test tests/js/`
  Expected: everything passes, including all pre-existing tests.
  - If adding `http` as a dependency breaks existing tests (for example, port binding), rule on it.
  - The fallback is `"dependencies": []` with `"after_dependencies": ["http", "frontend"]`, keeping the `hass.http is not None` guard. Ledger it.

- [ ] **Step 5: Commit**: `git add custom_components/hledger tests/test_frontend.py && git commit -m "feat(card): serve and register the budget card; v0.3.0"`, with the trailer.

---

## After the plan (not tasks; needs Ryan)

- Push and release v0.3.0. Ryan updates through HACS and restarts HA.
- Swap the card onto `dashboard-finance` as the spec's Rollout section describes, and check it in the browser. This needs an HA login in the pane.
