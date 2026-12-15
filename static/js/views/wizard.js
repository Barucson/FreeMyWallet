// Step-by-step plan setup. The draft lives in memory until "Create plan";
// money fields keep the raw text the user typed and are parsed on validation.
import { api } from "../api.js";
import { addMonths, esc, money, monthLabel, moneyInput, parseMoney, todayIso } from "../format.js";

const STEPS = ["basics", "income", "fixed", "allowance", "debts", "review"];
let draft = null;
let step = 0;
let error = "";
let previewData = null;
let focusedStep = -1;

function newDraft() {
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
  };
}

function newDebt() {
  return {
    name: "", kind: "installments", amount: "", schedule: [],
    gen_count: "", gen_amount: "", gen_first: draft.start_month,
  };
}

const planView = () => ({ locale: draft.locale, currency: draft.currency });

// ---------------------------------------------------------------- steps

function field(label, input, hint = "") {
  return `<label class="field"><span class="field-label">${label}</span>${input}${hint ? `<span class="hint">${hint}</span>` : ""}</label>`;
}

function textInput(bind, value, attrs = "") {
  return `<input type="text" data-bind="${bind}" value="${esc(value)}" ${attrs}>`;
}

function moneyField(bind, value, attrs = "") {
  return `<input type="text" inputmode="decimal" data-bind="${bind}" value="${esc(value)}" placeholder="0,00" ${attrs}>`;
}

const renderers = {
  basics() {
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

  income() {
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
      ${field(I18n.t("wizard.opening"), moneyField("opening", draft.opening), I18n.t("wizard.opening_hint"))}`;
  },

  fixed() {
    const rows = draft.fixed.map((f, i) => `
      <div class="row-edit">
        ${textInput(`fixed.${i}.name`, f.name, `placeholder="${esc(I18n.t("wizard.fixed_name"))}" aria-label="${esc(I18n.t("wizard.fixed_name"))}"`)}
        ${moneyField(`fixed.${i}.amount`, f.amount, `aria-label="${esc(I18n.t("common.amount"))}"`)}
        <button type="button" class="icon-btn" data-action="remove-fixed" data-index="${i}" aria-label="${esc(I18n.t("common.remove"))}">×</button>
      </div>`).join("");
    return `
      <p class="muted">${I18n.t("wizard.fixed_hint")}</p>
      <div class="rows">${rows}</div>
      <button type="button" class="btn btn-small" data-action="add-fixed">+ ${I18n.t("wizard.fixed_add")}</button>`;
  },

  allowance() {
    const rows = draft.categories.map((c, i) => `
      <div class="row-edit">
        ${textInput(`categories.${i}.name`, c.name, `aria-label="${esc(I18n.t("wizard.category_name"))}"`)}
        ${moneyField(`categories.${i}.limit`, c.limit, `placeholder="${esc(I18n.t("wizard.no_limit"))}" aria-label="${esc(I18n.t("wizard.category_limit"))}"`)}
        <button type="button" class="icon-btn" data-action="remove-category" data-index="${i}" aria-label="${esc(I18n.t("common.remove"))}">×</button>
      </div>`).join("");
    return `
      ${field(I18n.t("wizard.allowance"), moneyField("allowance", draft.allowance), I18n.t("wizard.allowance_hint"))}
      <h3 class="subhead">${I18n.t("wizard.categories")}</h3>
      <p class="muted small">${I18n.t("wizard.categories_hint")}</p>
      <div class="rows">${rows}</div>
      <button type="button" class="btn btn-small" data-action="add-category">+ ${I18n.t("wizard.category_add")}</button>`;
  },

  debts() {
    const cards = draft.debts.map((d, i) => {
      const body = d.kind === "lump_sum"
        ? field(I18n.t("wizard.debt_amount"), moneyField(`debts.${i}.amount`, d.amount))
        : `
          <div class="generator">
            <span class="muted small">${I18n.t("wizard.generator")}</span>
            <div class="grid-3">
              ${field(I18n.t("wizard.gen_count"), `<input type="number" min="1" max="120" data-bind="debts.${i}.gen_count" value="${esc(d.gen_count)}">`)}
              ${field(I18n.t("wizard.gen_amount"), moneyField(`debts.${i}.gen_amount`, d.gen_amount))}
              ${field(I18n.t("wizard.gen_first"), `<input type="month" data-bind="debts.${i}.gen_first" value="${esc(d.gen_first)}">`)}
            </div>
            <button type="button" class="btn btn-small" data-action="generate" data-index="${i}">${I18n.t("wizard.gen_fill")}</button>
          </div>
          <div class="rows">
            ${d.schedule.map((r, j) => `
              <div class="row-edit">
                <input type="month" data-bind="debts.${i}.schedule.${j}.month" value="${esc(r.month)}" aria-label="${esc(I18n.t("common.month"))}">
                ${moneyField(`debts.${i}.schedule.${j}.amount`, r.amount, `aria-label="${esc(I18n.t("common.amount"))}"`)}
                <button type="button" class="icon-btn" data-action="remove-row" data-index="${i}" data-row="${j}" aria-label="${esc(I18n.t("common.remove"))}">×</button>
              </div>`).join("")}
          </div>
          <button type="button" class="btn btn-small btn-ghost" data-action="add-row" data-index="${i}">+ ${I18n.t("wizard.add_month")}</button>`;
      return `
        <div class="debt-card">
          <div class="grid-2">
            ${field(I18n.t("wizard.debt_name"), textInput(`debts.${i}.name`, d.name, `placeholder="${esc(I18n.t("wizard.debt_name_placeholder"))}" maxlength="80"`))}
            ${field(I18n.t("wizard.debt_kind"), `<select data-bind="debts.${i}.kind" data-rerender>
              <option value="installments" ${d.kind === "installments" ? "selected" : ""}>${I18n.t("wizard.kind_installments")}</option>
              <option value="lump_sum" ${d.kind === "lump_sum" ? "selected" : ""}>${I18n.t("wizard.kind_lump_sum")}</option>
            </select>`, I18n.t(d.kind === "installments" ? "wizard.kind_installments_hint" : "wizard.kind_lump_sum_hint"))}
          </div>
          ${body}
          <button type="button" class="btn btn-small btn-ghost danger-text" data-action="remove-debt" data-index="${i}">${I18n.t("wizard.debt_remove")}</button>
        </div>`;
    }).join("");
    return `
      <p class="muted">${I18n.t("wizard.debts_hint")}</p>
      ${cards}
      <button type="button" class="btn" data-action="add-debt">+ ${I18n.t("wizard.debt_add")}</button>`;
  },

  review() {
    if (!previewData) return `<p class="muted">${I18n.t("common.loading")}</p>`;
    const p = previewData;
    const plan = planView();
    const deficit = p.months.some((m) => m.deficit > 0);
    const warnings = [];
    if (p.available <= 0) warnings.push(I18n.t("wizard.warn_no_money"));
    if (!p.payoff_month && p.total_debt > 0) warnings.push(I18n.t("wizard.warn_never"));
    else if (deficit) warnings.push(I18n.t("wizard.warn_deficit"));
    return `
      <div class="stats">
        <div class="stat"><span class="stat-label">${I18n.t("wizard.r_available")}</span><strong>${money(p.available, plan)}</strong></div>
        <div class="stat"><span class="stat-label">${I18n.t("wizard.r_total")}</span><strong>${money(p.total_debt, plan)}</strong></div>
        <div class="stat"><span class="stat-label">${I18n.t("wizard.r_payoff")}</span><strong>${p.total_debt ? monthLabel(p.payoff_month) : "—"}</strong></div>
      </div>
      ${warnings.map((w) => `<p class="notice notice-warn">⚠️ ${esc(w)}</p>`).join("")}
      ${p.plan.debts.length ? `
        <table class="table">
          <thead><tr><th>${I18n.t("wizard.r_debt")}</th><th class="num">${I18n.t("wizard.r_amount")}</th><th class="num">${I18n.t("wizard.r_paid_off")}</th></tr></thead>
          <tbody>${p.plan.debts.map((d) => `
            <tr><td>${esc(d.name)}</td>
            <td class="num">${money(d.kind === "lump_sum" ? d.amount : Object.values(d.installments).reduce((a, b) => a + b, 0), plan)}</td>
            <td class="num">${monthLabel(p.debt_payoff[d.id])}</td></tr>`).join("")}
          </tbody>
        </table>` : `<p class="muted">${I18n.t("wizard.r_no_debts")}</p>`}
      <p class="muted small">${I18n.t("wizard.r_explain")}</p>`;
  },
};

// ---------------------------------------------------------------- validation

function money_(text, { required = true, allowNegative = false } = {}) {
  if (String(text ?? "").trim() === "") return required ? NaN : null;
  const cents = parseMoney(text);
  if (cents === null || (!allowNegative && cents < 0)) return NaN;
  return cents;
}

function validate(name) {
  const t = (key, params) => I18n.t(`wizard.errors.${key}`, params);
  if (name === "basics") {
    if (!draft.name.trim()) return t("name");
    if (!/^\d{4}-\d{2}$/.test(draft.start_month)) return t("start_month");
  }
  if (name === "income") {
    const income = money_(draft.income);
    if (!(income > 0)) return t("income");
    const day = Number(draft.payday_day);
    const max = draft.payday_kind === "fixed_day" ? 31 : 23;
    if (!Number.isInteger(day) || day < 1 || day > max) return t("payday", { max });
    if (Number.isNaN(money_(draft.opening, { required: false, allowNegative: true }))) return t("amount");
  }
  if (name === "fixed") {
    const used = draft.fixed.filter((f) => f.name.trim() || String(f.amount).trim());
    for (const f of used) {
      if (!f.name.trim()) return t("fixed_name");
      if (Number.isNaN(money_(f.amount))) return t("amount_of", { name: f.name });
    }
    if (duplicate(used.map((f) => f.name))) return t("duplicate", { name: duplicate(used.map((f) => f.name)) });
  }
  if (name === "allowance") {
    if (Number.isNaN(money_(draft.allowance))) return t("allowance");
    const cats = draft.categories.filter((c) => c.name.trim());
    if (!cats.length) return t("categories");
    for (const c of cats) if (Number.isNaN(money_(c.limit, { required: false }))) return t("amount_of", { name: c.name });
    if (duplicate(cats.map((c) => c.name))) return t("duplicate", { name: duplicate(cats.map((c) => c.name)) });
  }
  if (name === "debts") {
    for (const d of draft.debts) {
      if (!d.name.trim()) return t("debt_name");
      if (d.kind === "lump_sum" && !(money_(d.amount) > 0)) return t("amount_of", { name: d.name });
      if (d.kind === "installments") {
        if (!d.schedule.length) return t("schedule", { name: d.name });
        for (const r of d.schedule) {
          if (!/^\d{4}-\d{2}$/.test(r.month) || !(money_(r.amount) > 0)) return t("amount_of", { name: d.name });
        }
      }
    }
    if (duplicate(draft.debts.map((d) => d.name))) return t("duplicate", { name: duplicate(draft.debts.map((d) => d.name)) });
  }
  return "";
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

function buildPlan() {
  return {
    name: draft.name.trim(),
    start_date: `${draft.start_month}-01`,
    currency: draft.currency,
    locale: draft.locale,
    monthly_income: money_(draft.income),
    payday: { kind: draft.payday_kind, day: Number(draft.payday_day) },
    fixed_expenses: draft.fixed
      .filter((f) => f.name.trim())
      .map((f) => ({ name: f.name.trim(), amount: money_(f.amount) })),
    allowance: money_(draft.allowance),
    categories: draft.categories
      .filter((c) => c.name.trim())
      .map((c) => ({ name: c.name.trim(), limit: money_(c.limit, { required: false }) })),
    debts: draft.debts.map((d) => {
      if (d.kind === "lump_sum") return { name: d.name.trim(), kind: d.kind, amount: money_(d.amount) };
      const installments = {};
      for (const r of d.schedule) installments[r.month] = (installments[r.month] || 0) + money_(r.amount);
      return { name: d.name.trim(), kind: d.kind, installments };
    }),
  };
}

// ---------------------------------------------------------------- rendering

function setPath(path, value) {
  const parts = path.split(".");
  let node = draft;
  for (const part of parts.slice(0, -1)) node = node[part];
  node[parts.at(-1)] = value;
}

export async function render(root, ctx) {
  if (!draft) draft = newDraft();
  const name = STEPS[step];
  root.innerHTML = `
    <section class="wizard card">
      <ol class="steps" aria-label="${esc(I18n.t("wizard.progress"))}">
        ${STEPS.map((s, i) => `<li class="${i === step ? "current" : i < step ? "done" : ""}" ${i === step ? 'aria-current="step"' : ""}>${I18n.t(`wizard.steps.${s}`)}</li>`).join("")}
      </ol>
      <h1>${I18n.t(`wizard.titles.${name}`)}</h1>
      <form class="wizard-body" novalidate>
        ${renderers[name]()}
        <p class="form-error" role="alert">${esc(error)}</p>
        <div class="wizard-nav">
          ${step > 0 ? `<button type="button" class="btn btn-ghost" data-action="back">${I18n.t("common.back")}</button>` : `<a class="btn btn-ghost" href="#/${ctx.info ? "dashboard" : "welcome"}">${I18n.t("common.cancel")}</a>`}
          ${name === "review"
            ? `<button type="submit" class="btn btn-primary" ${previewData ? "" : "disabled"}>${I18n.t("wizard.create")}</button>`
            : `<button type="submit" class="btn btn-primary">${I18n.t("common.next")}</button>`}
        </div>
      </form>
    </section>`;

  const form = root.querySelector("form");
  const rerender = () => render(root, ctx);

  form.addEventListener("input", (event) => {
    const bind = event.target.dataset.bind;
    if (bind) setPath(bind, event.target.value);
  });
  form.addEventListener("change", (event) => {
    if (event.target.dataset.rerender !== undefined) rerender();
  });

  form.addEventListener("click", (event) => {
    const button = event.target.closest("[data-action]");
    if (!button) return;
    const i = Number(button.dataset.index);
    const actions = {
      back: () => { step -= 1; error = ""; },
      "add-fixed": () => draft.fixed.push({ name: "", amount: "" }),
      "remove-fixed": () => draft.fixed.splice(i, 1),
      "add-category": () => draft.categories.push({ name: "", limit: "" }),
      "remove-category": () => draft.categories.splice(i, 1),
      "add-debt": () => draft.debts.push(newDebt()),
      "remove-debt": () => draft.debts.splice(i, 1),
      "add-row": () => {
        const rows = draft.debts[i].schedule;
        rows.push({ month: rows.length ? addMonths(rows.at(-1).month, 1) : draft.start_month, amount: "" });
      },
      "remove-row": () => draft.debts[i].schedule.splice(Number(button.dataset.row), 1),
      generate: () => {
        const d = draft.debts[i];
        const count = Number(d.gen_count);
        const amount = money_(d.gen_amount);
        if (!Number.isInteger(count) || count < 1 || count > 120 || !(amount > 0) || !/^\d{4}-\d{2}$/.test(d.gen_first)) {
          error = I18n.t("wizard.errors.generator");
          return;
        }
        error = "";
        d.schedule = Array.from({ length: count }, (_, k) => ({
          month: addMonths(d.gen_first, k), amount: moneyInput(amount, planView()),
        }));
      },
    };
    if (actions[button.dataset.action]) {
      actions[button.dataset.action]();
      rerender();
    }
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (name === "review") {
      form.querySelector("[type=submit]").disabled = true;
      try {
        await api.createPlan(buildPlan(), money_(draft.opening, { required: false, allowNegative: true }) || 0);
      } catch (e) {
        error = e.message;
        return rerender();
      }
      draft = null; step = 0; error = ""; previewData = null; focusedStep = -1;
      await ctx.refreshPlan();
      ctx.toast(I18n.t("wizard.created"));
      return ctx.go("dashboard");
    }
    error = validate(name);
    if (error) return rerender();
    step += 1;
    if (STEPS[step] === "review") {
      previewData = null;
      rerender();
      try {
        previewData = await api.preview(buildPlan());
      } catch (e) {
        error = e.message;
      }
    }
    rerender();
  });

  // Focus the first field when a step opens, so the wizard works from the
  // keyboard; not on every redraw, or adding a row would jump to the top.
  if (focusedStep !== step) {
    form.querySelector("input, select")?.focus();
    focusedStep = step;
  }
}
