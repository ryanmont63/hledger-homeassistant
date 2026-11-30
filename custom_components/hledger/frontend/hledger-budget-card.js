// hledger budget card: a month's budget at a glance, as bars.
// Design: docs/superpowers/specs/2026-11-30-budget-card-design.md
// Plain ES module, no build step. The pure helpers are exported for tests;
// the custom element is only defined where customElements exists.

const UNAVAILABLE = new Set(["unavailable", "unknown"]);

export function validateConfig(config) {
  if (!config || !Array.isArray(config.categories) || config.categories.length === 0) {
    throw new Error("hledger-budget-card: 'categories' must be a non-empty list");
  }
  config.categories.forEach((item, i) => {
    const ok = item && (item.entity || (item.goal && item.spent));
    if (!ok) {
      throw new Error(
        `hledger-budget-card: category ${i + 1} needs 'entity', or both 'goal' and 'spent'`,
      );
    }
  });
  return {
    show_pace: true,
    warn_at: 90,
    goal_attribute: "goal",
    spent_attribute: "spent",
    ...config,
  };
}

function usable(stateObj) {
  return stateObj && !UNAVAILABLE.has(stateObj.state);
}

export function resolveRow(item, states, cfg) {
  const entityId = item.entity ?? item.spent;
  const main = states[entityId];
  const name = item.name ?? main?.attributes?.friendly_name ?? entityId;
  let goal = NaN;
  let spent = NaN;
  if (item.entity) {
    if (usable(main)) {
      goal = Number(main.attributes?.[cfg.goal_attribute]);
      spent = Number(main.attributes?.[cfg.spent_attribute]);
    }
  } else {
    const g = states[item.goal];
    if (usable(g) && usable(main)) {
      goal = Number(g.state);
      spent = Number(main.state);
    }
  }
  // Number(null) and Number("") are 0, so treat missing attributes as unusable too.
  const raw = item.entity
    ? [main?.attributes?.[cfg.goal_attribute], main?.attributes?.[cfg.spent_attribute]]
    : [states[item.goal]?.state, main?.state];
  const available =
    Number.isFinite(goal) && Number.isFinite(spent) && raw.every((v) => v !== null && v !== undefined && v !== "");
  if (!available) {
    return { name, entityId, goal: null, spent: null, left: null, available: false };
  }
  return { name, entityId, goal, spent, left: goal - spent, available: true };
}

export function formatMoney(value, locale, currency) {
  const abs = Math.abs(value);
  const digits = abs < 100 ? 2 : 0;
  return new Intl.NumberFormat(locale, {
    style: "currency",
    currency: currency || "USD",
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(abs);
}

export function fillPercent(goal, spent) {
  if (goal <= 0) return spent > 0 ? 100 : 0;
  return Math.min(Math.max((spent / goal) * 100, 0), 100);
}

export function barColor(goal, spent, warnAt) {
  if (spent > goal + 0.005) return "error";
  if (goal > 0 && (spent / goal) * 100 >= warnAt) return "warning";
  return "success";
}

function daysInMonth(now) {
  return new Date(now.getFullYear(), now.getMonth() + 1, 0).getDate();
}

export function paceFraction(now) {
  const seconds = now.getHours() * 3600 + now.getMinutes() * 60 + now.getSeconds();
  return (now.getDate() - 1 + seconds / 86400) / daysInMonth(now);
}

export function daysLeftInMonth(now) {
  return daysInMonth(now) - now.getDate() + 1;
}
