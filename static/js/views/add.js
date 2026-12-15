// "Add" screen: register what happened in a few seconds. Allowance spending is
// the default; the other transaction types are one click away.
import { api } from "../api.js";
import { addMonths, dateLabel, esc, money, moneyInput, moneyPlaceholder, monthLabel, parseMoney, todayIso } from "../format.js";

const TYPES = [
  "allowance_expense", "income", "fixed_expense_paid", "installment_paid",
  "lump_sum_payment", "prepayment", "new_card_purchase", "balance_adjustment",
];

// The form survives re-renders (language switch, after saving).
let form = null;
let editingId = null;
let confirmDelete = null;
// A new card purchase is saved only after its impact on the payoff was shown:
// { sig, result } for the exact entry the user saw the warning for.
let impactCheck = null;

function blankForm(type = "allowance_expense") {
  const today = todayIso();
  return {
    type, amount: "", date: today, note: "", category: "", method: "pix",
    fixed_expense_id: "", debt_id: "", installment_month: today.slice(0, 7), discount: "",
    installments_count: "", first_month: addMonths(today.slice(0, 7), 1), sign: "+",
  };
}

function debtsOf(plan, kind) {
  return plan.debts.filter((d) => d.kind === kind);
}

// Pre-fill sensible defaults when the type changes, so the common case is one Enter.
function applyDefaults(plan, analysis) {
  if (form.type === "allowance_expense" && !form.category) form.category = plan.categories[0]?.name || "";
  if (form.type === "fixed_expense_paid") {
    const fixed = plan.fixed_expenses.find((f) => f.id === form.fixed_expense_id) || plan.fixed_expenses[0];
    if (fixed && !form.fixed_expense_id) {
      form.fixed_expense_id = fixed.id;
      form.amount = moneyInput(fixed.amount, plan);
    }
  }
  if (["installment_paid", "prepayment", "new_card_purchase"].includes(form.type)) {
    const options = debtsOf(plan, "installments");
    if (!options.some((d) => d.id === form.debt_id)) form.debt_id = options[0]?.id || "";
    if (form.type === "installment_paid" && !form.amount) {
      const due = analysis.upcoming.find((u) => u.kind === "installment" && u.ref === form.debt_id);
      if (due) form.amount = moneyInput(due.amount, plan);
    }
  }
  if (form.type === "lump_sum_payment") {
    const options = debtsOf(plan, "lump_sum");
    if (!options.some((d) => d.id === form.debt_id)) form.debt_id = options[0]?.id || "";
  }
}

function select(name, options, value, label) {
  return `<label class="field"><span class="field-label">${label}</span>
    <select name="${name}">${options.map((o) => `<option value="${esc(o.value)}" ${o.value === value ? "selected" : ""}>${esc(o.label)}</option>`).join("")}</select></label>`;
}

function typeFields(plan) {
  const t = (key) => I18n.t(`add.${key}`);
  const f = form;
  const debtSelect = (kind) => {
    const options = debtsOf(plan, kind).map((d) => ({ value: d.id, label: d.name }));
    return options.length ? select("debt_id", options, f.debt_id, t("debt")) : `<p class="notice">${t(`no_${kind}`)}</p>`;
  };
  switch (f.type) {
    case "allowance_expense":
      return `
        <div class="chips" role="radiogroup" aria-label="${esc(t("category"))}">
          ${plan.categories.map((c) => `
            <button type="button" role="radio" class="chip ${c.name === f.category ? "selected" : ""}" aria-checked="${c.name === f.category}"
              data-category="${esc(c.name)}">${esc(c.name)}</button>`).join("")}
        </div>
        ${select("method", ["pix", "debit", "cash", "card"].map((m) => ({ value: m, label: I18n.t(`add.methods.${m}`) })), f.method, t("method"))}`;
    case "fixed_expense_paid":
      return plan.fixed_expenses.length
        ? select("fixed_expense_id", plan.fixed_expenses.map((x) => ({ value: x.id, label: x.name })), f.fixed_expense_id, t("fixed"))
        : `<p class="notice">${t("no_fixed")}</p>`;
    case "installment_paid":
      return `${debtSelect("installments")}
        <label class="field"><span class="field-label">${t("installment_month")}</span>
        <input type="month" name="installment_month" value="${esc(f.installment_month)}"></label>`;
    case "lump_sum_payment":
      return debtSelect("lump_sum");
    case "prepayment":
      return `${debtSelect("installments")}
        <label class="field"><span class="field-label">${t("discount")}</span>
        <input type="text" inputmode="decimal" name="discount" value="${esc(f.discount)}" placeholder="${moneyPlaceholder(plan)}"></label>
        <p class="hint">${t("prepayment_hint")}</p>`;
    case "new_card_purchase":
      return `${debtSelect("installments")}
        <div class="grid-2">
          <label class="field"><span class="field-label">${t("installments_count")}</span>
          <input type="number" min="1" max="120" name="installments_count" value="${esc(f.installments_count)}"></label>
          <label class="field"><span class="field-label">${t("first_month")}</span>
          <input type="month" name="first_month" value="${esc(f.first_month)}"></label>
        </div>
        <p class="hint">${t("purchase_hint")}</p>`;
    case "balance_adjustment":
      return `
        <div class="chips" role="radiogroup" aria-label="${esc(t("direction"))}">
          <button type="button" role="radio" class="chip ${f.sign === "+" ? "selected" : ""}" aria-checked="${f.sign === "+"}" data-sign="+">${t("add_money")}</button>
          <button type="button" role="radio" class="chip ${f.sign === "-" ? "selected" : ""}" aria-checked="${f.sign === "-"}" data-sign="-">${t("remove_money")}</button>
        </div>
        <p class="hint">${t("adjustment_hint")}</p>`;
    default:
      return "";
  }
}

function buildTransaction() {
  const f = form;
  const amount = parseMoney(f.amount);
  if (!(amount > 0)) throw new Error(I18n.t("add.errors.amount"));
  if (!/^\d{4}-\d{2}-\d{2}$/.test(f.date)) throw new Error(I18n.t("add.errors.date"));
  const tx = { type: f.type, date: f.date, month: f.date.slice(0, 7), amount, note: f.note.trim() };
  switch (f.type) {
    case "allowance_expense":
      if (!f.category) throw new Error(I18n.t("add.errors.category"));
      Object.assign(tx, { category: f.category, method: f.method });
      break;
    case "fixed_expense_paid":
      tx.fixed_expense_id = f.fixed_expense_id;
      break;
    case "installment_paid":
      Object.assign(tx, { debt_id: f.debt_id, installment_month: f.installment_month });
      break;
    case "lump_sum_payment":
      tx.debt_id = f.debt_id;
      break;
    case "prepayment": {
      const discount = f.discount.trim() ? parseMoney(f.discount) : 0;
      if (discount === null || discount < 0) throw new Error(I18n.t("add.errors.amount"));
      Object.assign(tx, { debt_id: f.debt_id, discount });
      break;
    }
    case "new_card_purchase": {
      const count = Number(f.installments_count);
      if (!Number.isInteger(count) || count < 1 || count > 120) throw new Error(I18n.t("add.errors.count"));
      Object.assign(tx, { debt_id: f.debt_id, installments_count: count, first_month: f.first_month });
      break;
    }
    case "balance_adjustment":
      if (f.sign === "-") tx.amount = -amount;
      break;
  }
  return tx;
}

function fromTransaction(tx, plan) {
  return {
    ...blankForm(tx.type),
    ...Object.fromEntries(Object.entries(tx).filter(([, v]) => v !== null && v !== undefined)),
    amount: moneyInput(Math.abs(tx.amount), plan),
    discount: tx.discount ? moneyInput(tx.discount, plan) : "",
    installments_count: tx.installments_count ? String(tx.installments_count) : "",
    sign: tx.amount < 0 ? "-" : "+",
    months: undefined,
  };
}

function impactHtml(result, plan) {
  const debt = `+${money(result.extra_debt, plan)}`;
  let key = "add.impact_same";
  if (result.after_payoff === null) key = "add.impact_never";
  else if (result.shift_months > 0) key = "add.impact_late";
  const warn = key !== "add.impact_same";
  return `
    <div class="notice ${warn ? "notice-warn" : ""} purchase-impact" role="alert">
      <p><strong>${esc(I18n.t(key, {
        before: monthLabel(result.before_payoff), after: monthLabel(result.after_payoff), debt,
      }))}</strong></p>
      <p class="muted small">${esc(I18n.t("add.impact_hint"))}</p>
    </div>`;
}

function describe(tx, plan) {
  if (tx.category) return tx.category;
  if (tx.debt_id) return plan.debts.find((d) => d.id === tx.debt_id)?.name || tx.debt_id;
  if (tx.fixed_expense_id) return plan.fixed_expenses.find((x) => x.id === tx.fixed_expense_id)?.name || tx.fixed_expense_id;
  return "";
}

function recentList(txs, plan) {
  if (!txs.length) return `<p class="muted">${I18n.t("add.empty")}</p>`;
  return `<ul class="tx-list">${txs.map((tx) => {
    const incoming = tx.type === "income" || (tx.type === "balance_adjustment" && tx.amount > 0);
    const detail = describe(tx, plan);
    const confirming = confirmDelete === tx.id;
    return `
      <li class="${editingId === tx.id ? "editing" : ""}">
        <div class="tx-main">
          <span class="tx-title">${esc(tx.note || detail || I18n.t(`add.types.${tx.type}`))}</span>
          <span class="muted small">${dateLabel(tx.date)} · ${I18n.t(`add.types.${tx.type}`)}${detail && tx.note ? ` · ${esc(detail)}` : ""}</span>
        </div>
        <span class="num ${incoming ? "positive" : ""}">${incoming ? "+" : ""}${money(tx.type === "balance_adjustment" ? tx.amount : (incoming ? tx.amount : -tx.amount), plan)}</span>
        <div class="tx-actions">
          <button type="button" class="btn btn-small btn-ghost" data-edit="${tx.id}">${I18n.t("common.edit")}</button>
          <button type="button" class="btn btn-small ${confirming ? "btn-danger" : "btn-ghost"}" data-delete="${tx.id}">${confirming ? I18n.t("common.confirm_delete") : I18n.t("common.delete")}</button>
        </div>
      </li>`;
  }).join("")}</ul>`;
}

function submitLabel() {
  if (impactCheck) return I18n.t("add.impact_confirm");
  return I18n.t(editingId ? "common.save_changes" : "add.save");
}

export async function render(root, ctx) {
  const plan = ctx.info.plan;
  const [analysis, txs] = await Promise.all([api.analysis(), api.transactions(20)]);
  if (!form) form = blankForm();
  applyDefaults(plan, analysis);
  const cy = analysis.cycle;

  root.innerHTML = `
    <div class="add-layout">
      <section class="card">
        <h1 class="card-title">${editingId ? I18n.t("add.edit_title") : I18n.t("add.title")}</h1>
        <div class="type-tabs" role="tablist" aria-label="${esc(I18n.t("add.type"))}">
          ${TYPES.map((type) => `<button type="button" role="tab" class="tab ${type === form.type ? "selected" : ""}" aria-selected="${type === form.type}" data-type="${type}">${I18n.t(`add.types.${type}`)}</button>`).join("")}
        </div>
        <form id="tx-form" novalidate>
          <label class="field amount-field"><span class="field-label">${I18n.t(form.type === "new_card_purchase" ? "add.total" : "common.amount")}</span>
            <input type="text" inputmode="decimal" name="amount" value="${esc(form.amount)}" placeholder="${moneyPlaceholder(plan)}" autocomplete="off" class="amount-input">
          </label>
          ${typeFields(plan)}
          <div class="grid-2">
            <label class="field"><span class="field-label">${I18n.t("add.date")}</span>
              <input type="date" name="date" value="${esc(form.date)}"></label>
            <label class="field"><span class="field-label">${I18n.t("add.note")}</span>
              <input type="text" name="note" value="${esc(form.note)}" maxlength="200" placeholder="${esc(I18n.t("add.note_placeholder"))}"></label>
          </div>
          <div class="impact-slot">${impactCheck ? impactHtml(impactCheck.result, plan) : ""}</div>
          <p class="form-error" role="alert"></p>
          <div class="form-actions">
            ${editingId ? `<button type="button" class="btn btn-ghost" data-cancel>${I18n.t("common.cancel")}</button>` : ""}
            <button type="submit" class="btn btn-primary">${submitLabel()} <kbd>Enter</kbd></button>
          </div>
        </form>
      </section>
      <aside class="add-side">
        <section class="card summary-card">
          <div><span class="stat-label">${I18n.t("add.allowance_left")}</span><strong class="${cy.remaining < 0 ? "negative" : ""}">${money(cy.remaining, plan)}</strong></div>
          <div><span class="stat-label">${I18n.t("dashboard.per_day")}</span><strong>${money(cy.per_day, plan)}</strong></div>
          <div><span class="stat-label">${I18n.t("dashboard.balance_title")}</span><strong class="${analysis.balance < 0 ? "negative" : ""}">${money(analysis.balance, plan)}</strong></div>
        </section>
        <section class="card">
          <h2 class="card-title">${I18n.t("add.recent")}</h2>
          ${recentList(txs, plan)}
        </section>
      </aside>
    </div>`;

  const formEl = root.querySelector("#tx-form");
  const errorEl = root.querySelector(".form-error");
  const rerender = () => render(root, ctx);

  // Any change to the entry invalidates the warning the user saw.
  const dropImpact = () => {
    if (!impactCheck) return;
    impactCheck = null;
    root.querySelector(".impact-slot").innerHTML = "";
    root.querySelector('#tx-form [type="submit"]').innerHTML = `${esc(submitLabel())} <kbd>Enter</kbd>`;
  };

  formEl.addEventListener("input", (event) => {
    const { name, value } = event.target;
    if (name in form) form[name] = value;
    dropImpact();
  });
  formEl.addEventListener("change", (event) => {
    if (event.target.name === "fixed_expense_id") {
      const fixed = plan.fixed_expenses.find((x) => x.id === event.target.value);
      if (fixed) form.amount = moneyInput(fixed.amount, plan);
      rerender();
    }
  });

  // Listen on the freshly rendered layout, not on root: root outlives renders
  // and would pile up one listener per render.
  root.querySelector(".add-layout").addEventListener("click", async (event) => {
    const el = event.target.closest("button");
    if (!el) return;
    if (el.dataset.type || el.dataset.cancel !== undefined || el.dataset.edit) impactCheck = null;
    if (el.dataset.type) {
      const keep = { date: form.date, note: form.note };
      form = { ...blankForm(el.dataset.type), ...keep };
      return rerender();
    }
    if (el.dataset.category !== undefined) {
      form.category = el.dataset.category;
      root.querySelectorAll("[data-category]").forEach((b) => {
        const on = b === el;
        b.classList.toggle("selected", on);
        b.setAttribute("aria-checked", on);
      });
      return root.querySelector(".amount-input").focus();
    }
    if (el.dataset.sign) {
      form.sign = el.dataset.sign;
      return rerender();
    }
    if (el.dataset.cancel !== undefined) {
      editingId = null;
      form = blankForm();
      return rerender();
    }
    if (el.dataset.edit) {
      const tx = txs.find((t) => t.id === Number(el.dataset.edit));
      editingId = tx.id;
      confirmDelete = null;
      form = fromTransaction(tx, plan);
      return rerender();
    }
    if (el.dataset.delete) {
      const id = Number(el.dataset.delete);
      if (confirmDelete !== id) {
        confirmDelete = id; // two clicks to delete; no blocking browser dialog
        return rerender();
      }
      await api.deleteTransaction(id);
      confirmDelete = null;
      if (editingId === id) { editingId = null; form = blankForm(); }
      ctx.toast(I18n.t("add.deleted"));
      return rerender();
    }
  });

  formEl.addEventListener("submit", async (event) => {
    event.preventDefault();
    let tx;
    try {
      tx = buildTransaction();
      if (tx.type === "new_card_purchase") {
        const sig = JSON.stringify([editingId, tx]);
        if (impactCheck?.sig !== sig) {
          // First Enter: show what the purchase does to the payoff. The
          // second one (same entry) saves it.
          impactCheck = { sig, result: await api.simulateTransaction(tx, editingId) };
          root.querySelector(".impact-slot").innerHTML = impactHtml(impactCheck.result, plan);
          formEl.querySelector('[type="submit"]').innerHTML = `${esc(submitLabel())} <kbd>Enter</kbd>`;
          errorEl.textContent = "";
          return;
        }
      }
      if (editingId) await api.updateTransaction(editingId, tx);
      else await api.addTransaction(tx);
    } catch (error) {
      errorEl.textContent = error.message;
      return;
    }
    ctx.toast(I18n.t(editingId ? "add.updated" : "add.saved"));
    // Keep the type, category and date: people often register several in a row.
    const keep = { type: form.type, category: form.category, method: form.method, date: form.date, debt_id: form.debt_id };
    form = { ...blankForm(form.type), ...keep };
    editingId = null;
    confirmDelete = null;
    impactCheck = null;
    rerender();
  });

  const amount = root.querySelector(".amount-input");
  amount.focus();
  amount.setSelectionRange(amount.value.length, amount.value.length);
}
