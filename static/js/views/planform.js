// The plan form, shared by the setup wizard (one section per step) and the
// Plan > Edit screen (all sections on one page). A "draft" keeps the raw text
// the user typed in money fields; it is parsed only on validation.
import { addMonths, esc, moneyInput, moneyPlaceholder, parseMoney, todayIso } from "../format.js";
import { categoryIcon, icon } from "../icons.js";

let nextKey = 0;
const newKey = () => `new-${++nextKey}`;

export function newDraft() {
  const pt = I18n.language === "pt-BR";
  return {
    name: "",
    start_month: todayIso().slice(0, 7),
    currency: pt ? "BRL" : "USD",
    locale: pt ? "pt-BR" : "en-US",
    income: "",
    payday_kind: "fixed_day",
    payday_day: 5,
    opening: "",
    fixed: [{ name: "", amount: "" }],
    allowance: "",
    categories: ["food", "leisure", "transport", "other"].map((key) => ({
      name: I18n.t(`wizard.default_categories.${key}`),
      limit: "",
    })),
    debts: [],
    priority: null, // only the edit screen orders debts
    extra: {}, // fields the form does not edit (thresholds), kept as they are
  };
}

// A saved plan (as the API returns it) -> an editable draft.
export function draftFromPlan(plan) {
  const view = { locale: plan.locale, currency: plan.currency };
  const text = (cents) => moneyInput(cents, view);
  return {
    name: plan.name,
    start_month: plan.start_date.slice(0, 7),
    currency: plan.currency,
    locale: plan.locale,
    income: text(plan.monthly_income),
    payday_kind: plan.payday.kind,
    payday_day: plan.payday.day,
    opening: "",
    fixed: plan.fixed_expenses.map((f) => ({ id: f.id, name: f.name, amount: text(f.amount) })),
    allowance: text(plan.allowance),
    categories: plan.categories.map((c) => ({ orig: c.name, name: c.name, limit: c.limit === null ? "" : text(c.limit) })),
    debts: plan.debts.map((d) => ({
      id: d.id,
      key: d.id,
      name: d.name,
      kind: d.kind,
      amount: d.kind === "lump_sum" ? text(d.amount) : "",
      schedule: Object.keys(d.installments || {}).sort().map((month) => ({ month, amount: text(d.installments[month]) })),
      gen_count: "", gen_amount: "", gen_first: plan.start_date.slice(0, 7),
    })),
    priority: [...plan.priority],
    extra: { thresholds: plan.thresholds },
  };
}

function newDebt(draft) {
  return {
    key: newKey(), name: "", kind: "installments", amount: "", schedule: [],
    gen_count: "", gen_amount: "", gen_first: draft.start_month,
  };
}

const planView = (draft) => ({ locale: draft.locale, currency: draft.currency });

// ---------------------------------------------------------------- sections

function field(label, input, hint = "") {
  return `<label class="field"><span class="field-label">${label}</span>${input}${hint ? `<span class="hint">${hint}</span>` : ""}</label>`;
}

function textInput(bind, value, attrs = "") {
  return `<input type="text" data-bind="${bind}" value="${esc(value)}" ${attrs}>`;
}

// Placeholder of empty money fields; set from the draft's locale each time a
// section renders (see the wrapper after ``sections``).
let zero = "0,00";

function moneyField(bind, value, attrs = "") {
  const placeholder = attrs.includes("placeholder=") ? "" : `placeholder="${zero}"`;
  return `<input type="text" inputmode="decimal" data-bind="${bind}" value="${esc(value)}" ${placeholder} ${attrs}>`;
}

const removeButton = (action, i, extra = "") =>
  `<button type="button" class="icon-btn" data-action="${action}" data-index="${i}" ${extra} aria-label="${esc(I18n.t("common.remove"))}" title="${esc(I18n.t("common.remove"))}">${icon("x")}</button>`;

export const sections = {
  basics(draft) {
    return `
      ${field(I18n.t("wizard.plan_name"), textInput("name", draft.name, `placeholder="${esc(I18n.t("wizard.plan_name_placeholder"))}" maxlength="80"`))}
      <div class="grid-2">
        ${field(I18n.t("wizard.currency"), `<select data-bind="currency">
          ${["BRL", "USD", "EUR"].map((c) => `<option ${c === draft.currency ? "selected" : ""}>${c}</option>`).join("")}
        </select>`)}
        ${field(I18n.t("wizard.number_format"), `<select data-bind="locale">
          <option value="pt-BR" ${draft.locale === "pt-BR" ? "selected" : ""}>1.234,56</option>
          <option value="en-US" ${draft.locale === "en-US" ? "selected" : ""}>1,234.56</option>
        </select>`)}
      </div>
      ${field(I18n.t("wizard.start_month"), `<input type="month" data-bind="start_month" value="${esc(draft.start_month)}">`,
        I18n.t("wizard.start_month_hint"))}`;
  },

  income(draft, { edit = false } = {}) {
    return `
      ${field(I18n.t("wizard.income"), moneyField("income", draft.income), I18n.t("wizard.income_hint"))}
      <div class="grid-2">
        ${field(I18n.t("wizard.payday_kind"), `<select data-bind="payday_kind" data-rerender>
          <option value="fixed_day" ${draft.payday_kind === "fixed_day" ? "selected" : ""}>${I18n.t("wizard.payday_fixed")}</option>
          <option value="business_day" ${draft.payday_kind === "business_day" ? "selected" : ""}>${I18n.t("wizard.payday_business")}</option>
        </select>`)}
        ${field(I18n.t(draft.payday_kind === "fixed_day" ? "wizard.payday_day" : "wizard.payday_nth"),
          `<input type="number" min="1" max="${draft.payday_kind === "fixed_day" ? 31 : 23}" data-bind="payday_day" value="${esc(draft.payday_day)}">`,
          draft.payday_kind === "business_day" ? I18n.t("wizard.payday_business_hint") : "")}
      </div>
      ${edit ? "" : field(I18n.t("wizard.opening"), moneyField("opening", draft.opening), I18n.t("wizard.opening_hint"))}`;
  },

  fixed(draft) {
    const rows = draft.fixed.map((f, i) => `
      <div class="row-edit">
        <span class="row-lead" aria-hidden="true">${icon("receipt-text")}</span>
        ${textInput(`fixed.${i}.name`, f.name, `placeholder="${esc(I18n.t("wizard.fixed_name"))}" aria-label="${esc(I18n.t("wizard.fixed_name"))}"`)}
        ${moneyField(`fixed.${i}.amount`, f.amount, `aria-label="${esc(I18n.t("common.amount"))}"`)}
        ${removeButton("remove-fixed", i)}
      </div>`).join("");
    return `
      <p class="muted" style="margin-bottom:14px">${I18n.t("wizard.fixed_hint")}</p>
      <div class="edit-rows">${rows}</div>
      <button type="button" class="btn btn-small add-row" data-action="add-fixed">${icon("plus")}${I18n.t("wizard.fixed_add")}</button>`;
  },

  allowance(draft, { edit = false } = {}) {
    const rows = draft.categories.map((c, i) => `
      <div class="row-edit">
        <span class="row-lead" aria-hidden="true">${icon(categoryIcon(c.name))}</span>
        ${textInput(`categories.${i}.name`, c.name, `aria-label="${esc(I18n.t("wizard.category_name"))}"`)}
        ${moneyField(`categories.${i}.limit`, c.limit, `placeholder="${esc(I18n.t("wizard.no_limit"))}" aria-label="${esc(I18n.t("wizard.category_limit"))}"`)}
        ${removeButton("remove-category", i)}
      </div>`).join("");
    return `
      ${field(I18n.t("wizard.allowance"), moneyField("allowance", draft.allowance), I18n.t("wizard.allowance_hint"))}
      <h3 class="section-title">${I18n.t("wizard.categories")}</h3>
      <p class="hint" style="margin:-4px 0 12px">${I18n.t("wizard.categories_hint")}${edit ? ` ${I18n.t("plan.rename_hint")}` : ""}</p>
      <div class="edit-rows">${rows}</div>
      <button type="button" class="btn btn-small add-row" data-action="add-category">${icon("plus")}${I18n.t("wizard.category_add")}</button>`;
  },

  debts(draft) {
    const cards = draft.debts.map((d, i) => {
      const body = d.kind === "lump_sum"
        ? field(I18n.t("wizard.debt_amount"), moneyField(`debts.${i}.amount`, d.amount))
        : `
          <div class="generator">
            <p class="generator-title">${icon("calendar")}${I18n.t("wizard.generator")}</p>
            <div class="grid-3">
              ${field(I18n.t("wizard.gen_count"), `<input type="number" min="1" max="120" data-bind="debts.${i}.gen_count" value="${esc(d.gen_count)}">`)}
              ${field(I18n.t("wizard.gen_amount"), moneyField(`debts.${i}.gen_amount`, d.gen_amount))}
              ${field(I18n.t("wizard.gen_first"), `<input type="month" data-bind="debts.${i}.gen_first" value="${esc(d.gen_first)}">`)}
            </div>
            <button type="button" class="btn btn-small" data-action="generate" data-index="${i}">${icon("list-checks")}${I18n.t("wizard.gen_fill")}</button>
          </div>
          <div class="edit-rows">
            ${d.schedule.map((r, j) => `
              <div class="row-edit">
                <input type="month" data-bind="debts.${i}.schedule.${j}.month" value="${esc(r.month)}" aria-label="${esc(I18n.t("common.month"))}">
                ${moneyField(`debts.${i}.schedule.${j}.amount`, r.amount, `aria-label="${esc(I18n.t("common.amount"))}"`)}
                ${removeButton("remove-row", i, `data-row="${j}"`)}
              </div>`).join("")}
          </div>
          <button type="button" class="btn btn-small btn-ghost add-row" data-action="add-row" data-index="${i}">${icon("plus")}${I18n.t("wizard.add_month")}</button>`;
      return `
        <div class="debt-card">
          <div class="debt-card-head">
            <span class="card-title"><span class="row-icon">${icon(d.kind === "lump_sum" ? "hand-coins" : "credit-card")}</span>${I18n.t("wizard.debt_n", { n: i + 1 })}</span>
            <button type="button" class="btn btn-small btn-ghost danger-text" data-action="remove-debt" data-index="${i}">${icon("trash-2")}${I18n.t("wizard.debt_remove")}</button>
          </div>
          <div class="grid-2">
            ${field(I18n.t("wizard.debt_name"), textInput(`debts.${i}.name`, d.name, `placeholder="${esc(I18n.t("wizard.debt_name_placeholder"))}" maxlength="80"`))}
            ${field(I18n.t("wizard.debt_kind"), `<select data-bind="debts.${i}.kind" data-rerender>
              <option value="installments" ${d.kind === "installments" ? "selected" : ""}>${I18n.t("wizard.kind_installments")}</option>
              <option value="lump_sum" ${d.kind === "lump_sum" ? "selected" : ""}>${I18n.t("wizard.kind_lump_sum")}</option>
            </select>`, I18n.t(d.kind === "installments" ? "wizard.kind_installments_hint" : "wizard.kind_lump_sum_hint"))}
          </div>
          ${body}
        </div>`;
    }).join("");
    return `
      <p class="muted" style="margin-bottom:16px">${I18n.t("wizard.debts_hint")}</p>
      ${cards}
      ${draft.debts.length ? "" : `<div class="empty" style="border:1px dashed var(--border-strong);border-radius:var(--r);margin-bottom:14px">
        <span class="empty-icon">${icon("credit-card")}</span><p class="empty-title">${I18n.t("wizard.debts_empty")}</p>
        <p class="empty-text">${I18n.t("wizard.debts_empty_hint")}</p></div>`}
      <button type="button" class="btn ${draft.debts.length ? "" : "btn-primary"}" data-action="add-debt">${icon("plus")}${I18n.t("wizard.debt_add")}</button>`;
  },

  // Drag to reorder, with up / down buttons for keyboard users.
  priority(draft) {
    syncPriority(draft);
    const byKey = Object.fromEntries(draft.debts.map((d) => [d.key, d]));
    if (!draft.priority.length) return `<p class="muted">${I18n.t("wizard.r_no_debts")}</p>`;
    const last = draft.priority.length - 1;
    return `
      <p class="muted small">${I18n.t("plan.priority_hint")} ${I18n.t("plan.drag_hint")}</p>
      <ol class="priority-list" data-priority>
        ${draft.priority.map((key, i) => {
          const d = byKey[key];
          return `
            <li draggable="true" data-key="${esc(key)}">
              <span class="drag-handle" aria-hidden="true">${icon("grip-vertical")}</span>
              <span class="priority-pos">${i + 1}</span>
              <span class="priority-name">${esc(d.name.trim() || I18n.t("plan.unnamed_debt"))}
                <span class="tag">${I18n.t(d.kind === "lump_sum" ? "wizard.kind_lump_sum" : "wizard.kind_installments")}</span></span>
              <span class="priority-move">
                <button type="button" class="icon-btn icon-btn-sm" data-action="prio-up" data-index="${i}" ${i === 0 ? "disabled" : ""}
                  aria-label="${esc(I18n.t("plan.move_up", { name: d.name }))}">${icon("arrow-up")}</button>
                <button type="button" class="icon-btn icon-btn-sm" data-action="prio-down" data-index="${i}" ${i === last ? "disabled" : ""}
                  aria-label="${esc(I18n.t("plan.move_down", { name: d.name }))}">${icon("arrow-down")}</button>
              </span>
            </li>`;
        }).join("")}
      </ol>`;
  },
};

// Every section renders with the money placeholder of the draft's locale.
for (const [name, renderSection] of Object.entries(sections)) {
  sections[name] = (draft, options) => {
    zero = moneyPlaceholder(draft);
    return renderSection(draft, options);
  };
}

// Keep the priority list in step with the debts: removed debts leave it, new
// ones join at the end using the engine's default (lump sums first).
function syncPriority(draft) {
  if (!draft.priority) draft.priority = [];
  const keys = new Set(draft.debts.map((d) => d.key));
  draft.priority = draft.priority.filter((k) => keys.has(k));
  for (const kind of ["lump_sum", "installments"]) {
    for (const d of draft.debts) {
      if (d.kind === kind && !draft.priority.includes(d.key)) draft.priority.push(d.key);
    }
  }
}

// ---------------------------------------------------------------- validation

export function cents(text, { required = true, allowNegative = false } = {}) {
  if (String(text ?? "").trim() === "") return required ? NaN : null;
  const value = parseMoney(text);
  if (value === null || (!allowNegative && value < 0)) return NaN;
  return value;
}

function duplicate(names) {
  const seen = new Set();
  for (const n of names) {
    const key = n.trim().toLocaleLowerCase();
    if (seen.has(key)) return n.trim();
    seen.add(key);
  }
  return "";
}

// Returns a translated error message for one section, or "".
export function validate(draft, name) {
  const t = (key, params) => I18n.t(`wizard.errors.${key}`, params);
  if (name === "basics") {
    if (!draft.name.trim()) return t("name");
    if (!/^\d{4}-\d{2}$/.test(draft.start_month)) return t("start_month");
  }
  if (name === "income") {
    if (!(cents(draft.income) > 0)) return t("income");
    const day = Number(draft.payday_day);
    const max = draft.payday_kind === "fixed_day" ? 31 : 23;
    if (!Number.isInteger(day) || day < 1 || day > max) return t("payday", { max });
    if (Number.isNaN(cents(draft.opening, { required: false, allowNegative: true }))) return t("amount");
  }
  if (name === "fixed") {
    const used = draft.fixed.filter((f) => f.name.trim() || String(f.amount).trim());
    for (const f of used) {
      if (!f.name.trim()) return t("fixed_name");
      if (Number.isNaN(cents(f.amount))) return t("amount_of", { name: f.name });
    }
    const dup = duplicate(used.map((f) => f.name));
    if (dup) return t("duplicate", { name: dup });
  }
  if (name === "allowance") {
    if (Number.isNaN(cents(draft.allowance))) return t("allowance");
    const cats = draft.categories.filter((c) => c.name.trim());
    if (!cats.length) return t("categories");
    for (const c of cats) if (Number.isNaN(cents(c.limit, { required: false }))) return t("amount_of", { name: c.name });
    const dup = duplicate(cats.map((c) => c.name));
    if (dup) return t("duplicate", { name: dup });
  }
  if (name === "debts") {
    for (const d of draft.debts) {
      if (!d.name.trim()) return t("debt_name");
      if (d.kind === "lump_sum" && !(cents(d.amount) > 0)) return t("amount_of", { name: d.name });
      if (d.kind === "installments") {
        if (!d.schedule.length) return t("schedule", { name: d.name });
        for (const r of d.schedule) {
          if (!/^\d{4}-\d{2}$/.test(r.month) || !(cents(r.amount) > 0)) return t("amount_of", { name: d.name });
        }
      }
    }
    const dup = duplicate(draft.debts.map((d) => d.name));
    if (dup) return t("duplicate", { name: dup });
  }
  return "";
}

// ---------------------------------------------------------------- building

function newId(name) {
  // Same shape as the ids the server makes: readable slug + random suffix.
  const slug = name.normalize("NFKD").replace(/[^\x00-\x7f]/g, "").toLowerCase()
    .replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 24) || "item";
  const hex = Array.from(crypto.getRandomValues(new Uint8Array(3)), (b) => b.toString(16).padStart(2, "0")).join("");
  return `${slug}-${hex}`;
}

export function buildPlan(draft) {
  // Debts that are new get their id here so the priority list can name them.
  const ids = {};
  for (const d of draft.debts) ids[d.key] = d.id || (draft.priority ? newId(d.name.trim()) : undefined);
  const plan = {
    ...draft.extra,
    name: draft.name.trim(),
    start_date: `${draft.start_month}-01`,
    currency: draft.currency,
    locale: draft.locale,
    monthly_income: cents(draft.income),
    payday: { kind: draft.payday_kind, day: Number(draft.payday_day) },
    fixed_expenses: draft.fixed
      .filter((f) => f.name.trim())
      .map((f) => ({ ...(f.id ? { id: f.id } : {}), name: f.name.trim(), amount: cents(f.amount) })),
    allowance: cents(draft.allowance),
    categories: draft.categories
      .filter((c) => c.name.trim())
      .map((c) => ({ name: c.name.trim(), limit: cents(c.limit, { required: false }) })),
    debts: draft.debts.map((d) => {
      const base = { ...(ids[d.key] ? { id: ids[d.key] } : {}), name: d.name.trim(), kind: d.kind };
      if (d.kind === "lump_sum") return { ...base, amount: cents(d.amount) };
      const installments = {};
      for (const r of d.schedule) installments[r.month] = (installments[r.month] || 0) + cents(r.amount);
      return { ...base, installments };
    }),
  };
  if (draft.priority) {
    syncPriority(draft);
    plan.priority = draft.priority.map((key) => ids[key]);
  }
  return plan;
}

// Categories renamed in the form: their entries follow the new name.
export function categoryRenames(draft) {
  const renames = {};
  for (const c of draft.categories) {
    if (c.orig && c.name.trim() && c.name.trim() !== c.orig) renames[c.orig] = c.name.trim();
  }
  return renames;
}

// ---------------------------------------------------------------- events

function setPath(draft, path, value) {
  const parts = path.split(".");
  let node = draft;
  for (const part of parts.slice(0, -1)) node = node[part];
  node[parts.at(-1)] = value;
}

// Wire a form element to a draft. ``getDraft`` returns the current draft;
// ``rerender`` redraws; ``onError`` shows a message from an action.
export function bindForm(form, getDraft, rerender, onError) {
  form.addEventListener("input", (event) => {
    const bind = event.target.dataset.bind;
    if (bind) setPath(getDraft(), bind, event.target.value);
  });
  form.addEventListener("change", (event) => {
    if (event.target.dataset.rerender !== undefined) rerender();
  });

  form.addEventListener("click", (event) => {
    const button = event.target.closest("[data-action]");
    if (!button || !form.contains(button)) return;
    const draft = getDraft();
    const i = Number(button.dataset.index);
    const move = (from, to) => {
      const [key] = draft.priority.splice(from, 1);
      draft.priority.splice(to, 0, key);
    };
    const actions = {
      "add-fixed": () => draft.fixed.push({ name: "", amount: "" }),
      "remove-fixed": () => draft.fixed.splice(i, 1),
      "add-category": () => draft.categories.push({ name: "", limit: "" }),
      "remove-category": () => draft.categories.splice(i, 1),
      "add-debt": () => draft.debts.push(newDebt(draft)),
      "remove-debt": () => draft.debts.splice(i, 1),
      "add-row": () => {
        const rows = draft.debts[i].schedule;
        rows.push({ month: rows.length ? addMonths(rows.at(-1).month, 1) : draft.start_month, amount: "" });
      },
      "remove-row": () => draft.debts[i].schedule.splice(Number(button.dataset.row), 1),
      generate: () => {
        const d = draft.debts[i];
        const count = Number(d.gen_count);
        const amount = cents(d.gen_amount);
        if (!Number.isInteger(count) || count < 1 || count > 120 || !(amount > 0) || !/^\d{4}-\d{2}$/.test(d.gen_first)) {
          onError(I18n.t("wizard.errors.generator"));
          return;
        }
        onError("");
        d.schedule = Array.from({ length: count }, (_, k) => ({
          month: addMonths(d.gen_first, k), amount: moneyInput(amount, planView(draft)),
        }));
      },
      "prio-up": () => move(i, i - 1),
      "prio-down": () => move(i, i + 1),
    };
    const action = actions[button.dataset.action];
    if (!action) return;
    action();
    rerender();
    // Keep keyboard focus on the item that moved (the form was redrawn, so
    // look it up in the document, not in the old element).
    const act = button.dataset.action;
    if (act.startsWith("prio-")) {
      const to = act === "prio-up" ? i - 1 : i + 1;
      const same = document.querySelector(`[data-action="${act}"][data-index="${to}"]`);
      (same && !same.disabled ? same : document.querySelector(`[data-action^="prio-"][data-index="${to}"]:not(:disabled)`))?.focus();
    }
  });

  // Drag and drop for the priority list.
  let dragged = null;
  form.addEventListener("dragstart", (event) => {
    const item = event.target.closest?.("[data-priority] li");
    if (!item) return;
    dragged = item.dataset.key;
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", dragged);
    item.classList.add("dragging");
  });
  form.addEventListener("dragover", (event) => {
    const item = event.target.closest?.("[data-priority] li");
    if (!item || dragged === null) return;
    event.preventDefault();
    form.querySelectorAll("[data-priority] li.drop-target").forEach((li) => li.classList.remove("drop-target"));
    if (item.dataset.key !== dragged) item.classList.add("drop-target");
  });
  form.addEventListener("drop", (event) => {
    const item = event.target.closest?.("[data-priority] li");
    if (!item || dragged === null) return;
    event.preventDefault();
    const draft = getDraft();
    const from = draft.priority.indexOf(dragged);
    const to = draft.priority.indexOf(item.dataset.key);
    if (from >= 0 && to >= 0 && from !== to) {
      draft.priority.splice(from, 1);
      draft.priority.splice(to, 0, dragged);
    }
    dragged = null;
    rerender();
  });
  form.addEventListener("dragend", () => {
    dragged = null;
    form.querySelectorAll("[data-priority] li").forEach((li) => li.classList.remove("dragging", "drop-target"));
  });
}
