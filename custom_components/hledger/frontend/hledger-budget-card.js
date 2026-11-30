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
  // The visual editor can leave a cleared field as "" or undefined, so
  // defaults are applied per key rather than by spreading over them.
  const warnAt = Number(config.warn_at);
  return {
    ...config,
    show_pace: config.show_pace ?? true,
    warn_at: config.warn_at !== "" && config.warn_at != null && Number.isFinite(warnAt) ? warnAt : 90,
    goal_attribute: config.goal_attribute || "goal",
    spent_attribute: config.spent_attribute || "spent",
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

// Re-render when a referenced entity's state object changed, or when the local
// hour changed (days left, the pace tick and the default title depend on time).
export function needsRender(seen, states, ids, now) {
  if (!seen) return true;
  if (ids.some((id) => seen.states[id] !== states[id])) return true;
  const s = seen.stamp;
  return (
    s.getFullYear() !== now.getFullYear() ||
    s.getMonth() !== now.getMonth() ||
    s.getDate() !== now.getDate() ||
    s.getHours() !== now.getHours()
  );
}

export function buildModel(config, hass, now) {
  const states = hass.states;
  const rows = config.categories.map((item) => {
    const row = resolveRow(item, states, config);
    if (!row.available) return { ...row, percent: 0, color: null };
    return {
      ...row,
      percent: fillPercent(row.goal, row.spent),
      color: barColor(row.goal, row.spent, config.warn_at),
    };
  });
  const live = rows.filter((r) => r.available);
  const goal = live.reduce((sum, r) => sum + r.goal, 0);
  const spent = live.reduce((sum, r) => sum + r.spent, 0);
  const daysEntity = config.days_left ? states[config.days_left] : undefined;
  const daysState = daysEntity ? Number(daysEntity.state) : NaN;
  const lang = hass.locale?.language ?? "en";
  return {
    title: config.title || `${now.toLocaleString(lang, { month: "long" })} budget`,
    goal,
    spent,
    left: goal - spent,
    available: live.length > 0,
    percent: fillPercent(goal, spent),
    color: barColor(goal, spent, config.warn_at),
    daysLeft: daysEntity && usable(daysEntity) && Number.isFinite(daysState) ? daysState : daysLeftInMonth(now),
    pace: config.show_pace ? paceFraction(now) : null,
    rows,
  };
}

const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ESCAPES[c]);

function leftText(left, fmt) {
  return left < -0.005
    ? `<span class="over">${esc(fmt(left))} over</span>`
    : `${esc(fmt(left))} left`;
}

const FALLBACK = { success: "#43a047", warning: "#ffa600", error: "#db4437" };

function barHTML(percent, color, pace, cls) {
  const fill = color
    ? `<div class="fill" style="width:${percent.toFixed(1)}%;background:var(--${color}-color, ${FALLBACK[color]})"></div>`
    : "";
  const tick = pace === null ? "" : `<div class="tick" style="left:${(pace * 100).toFixed(1)}%"></div>`;
  return `<div class="bar ${cls}">${fill}${tick}</div>`;
}

export function renderHTML(model, fmt) {
  const days = model.daysLeft === 1 ? "1 day left" : `${esc(model.daysLeft)} days left`;
  const header = `
    <div class="head">
      <div>
        <div class="muted">${esc(model.title)}</div>
        <div class="big">${model.available ? leftText(model.left, fmt) : `<span class="muted big">unavailable</span>`}</div>
      </div>
      <div class="muted right">${model.available ? `${esc(fmt(model.spent))} of ${esc(fmt(model.goal))}<br>` : ""}${days}</div>
    </div>
    ${barHTML(model.percent, model.available ? model.color : null, model.pace, "total")}`;
  const rows = model.rows
    .map((r) => {
      const amount = r.available
        ? `${leftText(r.left, fmt)} <span class="muted">of ${esc(fmt(r.goal))}</span>`
        : `<span class="muted">unavailable</span>`;
      return `
    <div class="row" data-entity="${esc(r.entityId)}">
      <div class="line"><span>${esc(r.name)}</span><span>${amount}</span></div>
      ${barHTML(r.percent, r.color, model.pace, "")}
    </div>`;
    })
    .join("");
  return header + rows;
}

const STYLE = `
  ha-card { padding: 16px; color: var(--primary-text-color, #212121); }
  .muted { color: var(--secondary-text-color, #727272); font-size: 12px; }
  .right { text-align: right; }
  .head { display: flex; justify-content: space-between; align-items: baseline; }
  .big { font-size: 28px; font-weight: 500; line-height: 1.3; }
  .over { color: var(--error-color, #db4437); }
  .bar { position: relative; height: 6px; border-radius: 6px; background: var(--divider-color, rgba(127,127,127,.25)); }
  .bar.total { height: 10px; border-radius: 10px; margin: 10px 0 14px; }
  .fill { height: 100%; border-radius: inherit; }
  .tick { position: absolute; top: -3px; bottom: -3px; width: 2px; margin-left: -1px; border-radius: 1px;
          background: var(--primary-text-color, #212121); opacity: .45; }
  .row { margin: 10px 0; cursor: pointer; }
  .row .line { display: flex; justify-content: space-between; font-size: 14px; margin-bottom: 4px; gap: 8px; }
`;

if (typeof customElements !== "undefined" && !customElements.get("hledger-budget-card")) {
  class HledgerBudgetCard extends HTMLElement {
    setConfig(config) {
      this._config = validateConfig(config);
      this._seen = null;
      if (this._hass) this._render();
    }

    set hass(hass) {
      this._hass = hass;
      if (!this._config) return;
      if (needsRender(this._seen, hass.states, this._entityIds(), new Date())) this._render();
    }

    _entityIds() {
      const c = this._config;
      const ids = c.categories.flatMap((i) => (i.entity ? [i.entity] : [i.goal, i.spent]));
      if (c.days_left) ids.push(c.days_left);
      return ids;
    }

    _render() {
      const hass = this._hass;
      const now = new Date();
      this._seen = {
        states: Object.fromEntries(this._entityIds().map((id) => [id, hass.states[id]])),
        stamp: now,
      };
      if (!this.shadowRoot) {
        this.attachShadow({ mode: "open" });
        this.shadowRoot.addEventListener("click", (ev) => {
          const row = ev.composedPath().find((el) => el.dataset?.entity);
          if (!row) return;
          this.dispatchEvent(
            new CustomEvent("hass-more-info", {
              bubbles: true,
              composed: true,
              detail: { entityId: row.dataset.entity },
            }),
          );
        });
      }
      const lang = hass.locale?.language ?? "en";
      const fmt = (n) => formatMoney(n, lang, hass.config?.currency);
      const model = buildModel(this._config, hass, now);
      this.shadowRoot.innerHTML = `<style>${STYLE}</style><ha-card>${renderHTML(model, fmt)}</ha-card>`;
    }

    getCardSize() {
      return 2 + (this._config?.categories.length ?? 0);
    }

    static getStubConfig(hass) {
      const found = Object.keys(hass?.states ?? {})
        .filter((id) => id.startsWith("sensor."))
        .filter((id) => {
          const a = hass.states[id].attributes ?? {};
          return "goal" in a && "spent" in a;
        })
        .slice(0, 3)
        .map((entity) => ({ entity }));
      return { categories: found.length ? found : [{ entity: "sensor.example" }] };
    }

    static getConfigForm() {
      return {
        schema: [
          { name: "title", selector: { text: {} } },
          { name: "days_left", selector: { entity: { domain: "sensor" } } },
          { name: "show_pace", selector: { boolean: {} } },
          { name: "warn_at", selector: { number: { min: 1, max: 100, mode: "box", unit_of_measurement: "%" } } },
          { name: "goal_attribute", selector: { text: {} } },
          { name: "spent_attribute", selector: { text: {} } },
        ],
      };
    }
  }

  customElements.define("hledger-budget-card", HledgerBudgetCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "hledger-budget-card",
    name: "hledger budget",
    description: "Monthly budget: left vs goal per category",
    preview: true,
  });
}
