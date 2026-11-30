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
