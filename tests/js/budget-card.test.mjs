import { test } from "node:test";
import assert from "node:assert/strict";
import {
  validateConfig,
  resolveRow,
  formatMoney,
  fillPercent,
  barColor,
  paceFraction,
  daysLeftInMonth,
  buildModel,
  renderHTML,
  needsRender,
} from "../../custom_components/hledger/frontend/hledger-budget-card.js";

const CFG = { goal_attribute: "goal", spent_attribute: "spent" };
const close = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, `${a} != ${b}`);

test("validateConfig rejects bad configs", () => {
  assert.throws(() => validateConfig({}));
  assert.throws(() => validateConfig({ categories: [] }));
  assert.throws(() => validateConfig({ categories: [{ name: "x" }] }));
  assert.throws(() => validateConfig({ categories: [{ goal: "a" }] }));
});

test("validateConfig fills defaults", () => {
  const c = validateConfig({ categories: [{ entity: "sensor.a" }] });
  assert.equal(c.show_pace, true);
  assert.equal(c.warn_at, 90);
  assert.equal(c.goal_attribute, "goal");
  assert.equal(c.spent_attribute, "spent");
});

const rentStates = {
  "sensor.rent": {
    state: "31.07",
    attributes: { goal: 1379.96, spent: 1348.89, friendly_name: "Ryan budget Rent" },
  },
};

test("resolveRow attribute form", () => {
  const r = resolveRow({ entity: "sensor.rent" }, rentStates, CFG);
  assert.equal(r.name, "Ryan budget Rent");
  assert.equal(r.goal, 1379.96);
  assert.equal(r.spent, 1348.89);
  assert.equal(r.available, true);
  assert.equal(r.entityId, "sensor.rent");
  close(r.left, 31.07);
  assert.equal(resolveRow({ entity: "sensor.rent", name: "Rent" }, rentStates, CFG).name, "Rent");
});

test("resolveRow two-entity form", () => {
  const states = {
    "input_number.g": { state: "50", attributes: {} },
    "sensor.s": { state: "62.5", attributes: {} },
  };
  const r = resolveRow({ name: "Fun", goal: "input_number.g", spent: "sensor.s" }, states, CFG);
  assert.equal(r.left, -12.5);
  assert.equal(r.entityId, "sensor.s");
  assert.equal(r.available, true);
});

test("resolveRow unavailable cases", () => {
  const cases = [
    {},
    { "sensor.x": { state: "unavailable", attributes: { goal: 1, spent: 1 } } },
    { "sensor.x": { state: "unknown", attributes: { goal: 1, spent: 1 } } },
    { "sensor.x": { state: "3", attributes: { goal: "abc", spent: 1 } } },
    { "sensor.x": { state: "3", attributes: { goal: null, spent: 1 } } },
    { "sensor.x": { state: "3", attributes: { spent: 1 } } },
  ];
  for (const states of cases) {
    const r = resolveRow({ entity: "sensor.x" }, states, CFG);
    assert.equal(r.available, false);
    assert.equal(r.left, null);
    assert.equal(r.goal, null);
    assert.equal(r.name, "sensor.x");
  }
});

test("formatMoney", () => {
  assert.equal(formatMoney(31.07, "en-US", "USD"), "$31.07");
  assert.equal(formatMoney(-13.26, "en-US", "USD"), "$13.26");
  assert.equal(formatMoney(1379.96, "en-US", "USD"), "$1,380");
  assert.equal(formatMoney(99.5, "en-US", "USD"), "$99.50");
});

test("fillPercent", () => {
  assert.equal(fillPercent(100, 50), 50);
  assert.equal(fillPercent(100, 150), 100);
  assert.equal(fillPercent(0, 0), 0);
  assert.equal(fillPercent(0, 10), 100);
});

test("barColor", () => {
  assert.equal(barColor(100, 89.9, 90), "success");
  assert.equal(barColor(100, 90, 90), "warning");
  assert.equal(barColor(100, 100, 90), "warning");
  assert.equal(barColor(100, 100.01, 90), "error");
  assert.equal(barColor(0, 0, 90), "success");
  assert.equal(barColor(0, 5, 90), "error");
});

test("daysLeftInMonth", () => {
  assert.equal(daysLeftInMonth(new Date(2026, 10, 30, 12)), 1);
  assert.equal(daysLeftInMonth(new Date(2026, 10, 1)), 30);
  assert.equal(daysLeftInMonth(new Date(2028, 1, 1)), 29);
});

test("paceFraction", () => {
  assert.equal(paceFraction(new Date(2026, 10, 1, 0, 0, 0)), 0);
  assert.equal(paceFraction(new Date(2026, 10, 16, 0)), 0.5);
  const p = paceFraction(new Date(2026, 10, 30, 23, 59));
  assert.ok(p > 0.99 && p < 1, String(p));
});

const fakeHass = (extra = {}) => ({
  locale: { language: "en-US" },
  config: { currency: "USD" },
  states: {
    "sensor.rent": { state: "31.07", attributes: { goal: 1379.96, spent: 1348.89, friendly_name: "Rent" } },
    "sensor.food": { state: "-13.26", attributes: { goal: 560.38, spent: 573.64, friendly_name: "Food" } },
    ...extra,
  },
});
const NOV30 = new Date(2026, 10, 30, 12);
const cats = [{ entity: "sensor.rent" }, { entity: "sensor.food" }, { entity: "sensor.gone" }];

test("buildModel sums available rows", () => {
  const m = buildModel(validateConfig({ categories: cats }), fakeHass(), NOV30);
  assert.equal(m.rows.length, 3);
  close(m.goal, 1940.34);
  close(m.spent, 1922.53);
  close(m.left, 1940.34 - 1922.53);
  assert.equal(m.daysLeft, 1);
  assert.equal(m.title, "November budget");
  assert.equal(m.rows[1].color, "error");
  assert.equal(m.rows[1].percent, 100);
  assert.equal(m.rows[2].available, false);
  assert.ok(m.pace > 0.95 && m.pace < 1);
});

test("buildModel days_left entity, with fallback", () => {
  const cfg = validateConfig({ categories: cats, days_left: "sensor.d" });
  assert.equal(buildModel(cfg, fakeHass({ "sensor.d": { state: "5", attributes: {} } }), NOV30).daysLeft, 5);
  assert.equal(
    buildModel(cfg, fakeHass({ "sensor.d": { state: "unavailable", attributes: {} } }), NOV30).daysLeft,
    1,
  );
});

test("buildModel show_pace false and custom title", () => {
  const m = buildModel(validateConfig({ categories: cats, show_pace: false, title: "Budget" }), fakeHass(), NOV30);
  assert.equal(m.pace, null);
  assert.equal(m.title, "Budget");
});

test("renderHTML", () => {
  const hass = fakeHass({ "sensor.evil": { state: "1", attributes: { goal: 10, spent: 1 } } });
  const m = buildModel(
    validateConfig({ categories: [...cats, { entity: "sensor.evil", name: '<b>&"' }] }),
    hass,
    NOV30,
  );
  const html = renderHTML(m, (n) => formatMoney(n, "en-US", "USD"));
  assert.ok(html.includes('data-entity="sensor.rent"'));
  assert.ok(html.includes("$13.26 over"));
  assert.ok(html.includes("$31.07 left"));
  assert.ok(html.includes("unavailable"));
  assert.ok(html.includes("&lt;b&gt;&amp;&quot;"));
  assert.ok(!html.includes("<b>"));
});

test("validateConfig: cleared editor fields fall back to defaults", () => {
  const c = validateConfig({
    categories: [{ entity: "sensor.a" }],
    warn_at: undefined,
    show_pace: undefined,
    goal_attribute: "",
    spent_attribute: "",
  });
  assert.equal(c.warn_at, 90);
  assert.equal(c.show_pace, true);
  assert.equal(c.goal_attribute, "goal");
  assert.equal(c.spent_attribute, "spent");
  assert.equal(validateConfig({ categories: [{ entity: "sensor.a" }], warn_at: "75", show_pace: false }).warn_at, 75);
  assert.equal(validateConfig({ categories: [{ entity: "sensor.a" }], show_pace: false }).show_pace, false);
});

test("needsRender: entity change, or a new hour even with no entity change", () => {
  const a = { state: "1" };
  const states = { "sensor.a": a };
  const ten = new Date(2026, 10, 30, 10, 5);
  const seen = { states: { "sensor.a": a }, stamp: ten };
  assert.equal(needsRender(null, states, ["sensor.a"], ten), true);
  assert.equal(needsRender(seen, states, ["sensor.a"], new Date(2026, 10, 30, 10, 59)), false);
  assert.equal(needsRender(seen, { "sensor.a": { state: "1" } }, ["sensor.a"], ten), true);
  assert.equal(needsRender(seen, states, ["sensor.a"], new Date(2026, 10, 30, 11, 0)), true);
  assert.equal(needsRender(seen, states, ["sensor.a"], new Date(2026, 11, 1, 10, 0)), true);
});

test("all rows unavailable: header says unavailable, not $0 left", () => {
  const m = buildModel(validateConfig({ categories: [{ entity: "sensor.gone" }] }), fakeHass(), NOV30);
  assert.equal(m.available, false);
  const html = renderHTML(m, (n) => formatMoney(n, "en-US", "USD"));
  assert.ok(!html.includes("$0.00"), html);
  assert.ok(html.includes("unavailable"));
  assert.equal(buildModel(validateConfig({ categories: cats }), fakeHass(), NOV30).available, true);
});
