// "Add" screen: register what happened in a few seconds. Allowance spending is
// the default; the other entry types are one click away. Saving and deleting
// never ask "are you sure?": both offer undo instead.
import { api } from "../api.js";
import { addMonths, esc, money, moneyInput, moneyPlaceholder, monthLabel, parseMoney, todayIso } from "../format.js";
import { TYPE_ICON, categoryIcon, icon } from "../icons.js";
import { categoryColor, groupedRows, txRow } from "./entries.js";

const TYPES = [
  "allowance_expense", "income", "fixed_expense_paid", "installment_paid",
  "lump_sum_payment", "prepayment", "new_card_purchase", "balance_adjustment",
];

// The form survives re-renders (language switch, after saving).
let form = null;
let editingId = null;
// Values another screen asked to start with (amounts in cents).
let starting = null;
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

// Open the form pre-filled, e.g. from the dashboard's "Pay" on an overdue
// installment: startEntry({ type: "installment_paid", debt_id, amount }).
export function startEntry(values) {
  starting = values;
  editingId = null;
  impactCheck = null;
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

function currencySymbol(plan) {
  const parts = new Intl.NumberFormat(plan.locale || "pt-BR", { style: "currency", currency: plan.currency || "BRL" }).formatToParts(0);
  return parts.find((p) => p.type === "currency")?.value || "";
}

function select(name, options, value, label) {
  return `<label class="field"><span class="field-label">${label}</span>
    <select name="${name}">${options.map((o) => `<option value="${esc(o.value)}" ${o.value === value ? "selected" : ""}>${esc(o.label)}</option>`).join("")}</select></label>`;
}

function categoryChips(plan, analysis) {
  const spent = Object.fromEntries(analysis.cycle.categories.map((c) => [c.name, c]));
  return `
    <div class="chips" role="radiogroup" aria-label="${esc(I18n.t("add.category"))}">
      ${plan.categories.map((c) => {
        const on = c.name === form.category;
        const info = spent[c.name];
        const left = c.limit !== null && info ? c.limit - info.spent : null;
        return `
          <button type="button" role="radio" class="chip" aria-checked="${on}" tabindex="${on ? 0 : -1}" data-category="${esc(c.name)}"
            style="--c:${categoryColor(plan, c.name)}">
            <span class="chip-icon">${icon(categoryIcon(c.name))}</span>
            <span class="chip-text"><span>${esc(c.name)}</span>
              ${left !== null ? `<span class="chip-left ${left < 0 ? "negative" : ""}">${esc(I18n.t(left < 0 ? "add.over_by" : "add.left", { value: money(Math.abs(left), plan) }))}</span>` : ""}</span>
            <span class="chip-check">${icon("check")}</span>
          </button>`;
      }).join("")}
    </div>`;
}

function typeFields(plan, analysis) {
  const t = (key) => I18n.t(`add.${key}`);
  const f = form;
  const debtSelect = (kind) => {
    const options = debtsOf(plan, kind).map((d) => ({ value: d.id, label: d.name }));
    return options.length ? select("debt_id", options, f.debt_id, t("debt")) : `<div class="notice">${icon("info")}<span>${t(`no_${kind}`)}</span></div>`;
  };
  switch (f.type) {
    case "allowance_expense":
      return `
        ${categoryChips(plan, analysis)}
        ${select("method", ["pix", "debit", "cash", "card"].map((m) => ({ value: m, label: I18n.t(`add.methods.${m}`) })), f.method, t("method"))}`;
    case "fixed_expense_paid":
      return plan.fixed_expenses.length
        ? select("fixed_expense_id", plan.fixed_expenses.map((x) => ({ value: x.id, label: x.name })), f.fixed_expense_id, t("fixed"))
        : `<div class="notice">${icon("info")}<span>${t("no_fixed")}</span></div>`;
    case "installment_paid":
      return `<div class="grid-2">${debtSelect("installments")}
        <label class="field"><span class="field-label">${t("installment_month")}</span>
        <input type="month" name="installment_month" value="${esc(f.installment_month)}"></label></div>`;
    case "lump_sum_payment":
      return debtSelect("lump_sum");
    case "prepayment":
      return `<div class="grid-2">${debtSelect("installments")}
        <label class="field"><span class="field-label">${t("discount")}</span>
        <input type="text" inputmode="decimal" name="discount" value="${esc(f.discount)}" placeholder="${moneyPlaceholder(plan)}"></label></div>
        <p class="hint" style="margin:-8px 0 18px">${t("prepayment_hint")}</p>`;
    case "new_card_purchase":
      return `${debtSelect("installments")}
        <div class="grid-2">
          <label class="field"><span class="field-label">${t("installments_count")}</span>
          <input type="number" min="1" max="120" name="installments_count" value="${esc(f.installments_count)}"></label>
          <label class="field"><span class="field-label">${t("first_month")}</span>
          <input type="month" name="first_month" value="${esc(f.first_month)}"></label>
        </div>
        <p class="hint" style="margin:-8px 0 18px">${t("purchase_hint")}</p>`;
    case "balance_adjustment":
      return `
        <div class="field">
          <span class="field-label">${t("direction")}</span>
          <div class="segmented" role="radiogroup" aria-label="${esc(t("direction"))}">
            <button type="button" role="radio" aria-checked="${f.sign === "+"}" data-sign="+">${icon("plus")}${t("add_money")}</button>
            <button type="button" role="radio" aria-checked="${f.sign === "-"}" data-sign="-">${icon("arrow-down")}${t("remove_money")}</button>
          </div>
          <span class="hint">${t("adjustment_hint")}</span>
        </div>`;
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
    <div class="notice ${warn ? "notice-warn" : "notice-good"}" role="alert">
      ${icon(warn ? "hourglass" : "circle-check")}
      <span class="notice-body">
        <strong>${esc(I18n.t(key, { before: monthLabel(result.before_payoff), after: monthLabel(result.after_payoff), debt }))}</strong>
        <span class="muted small">${esc(I18n.t("add.impact_hint"))}</span>
      </span>
    </div>`;
}

function recentList(txs, plan) {
  if (!txs.length) {
    return `<div class="empty"><span class="empty-icon">${icon("list-checks")}</span>
      <p class="empty-title">${I18n.t("add.empty")}</p><p class="empty-text">${I18n.t("add.empty_hint")}</p></div>`;
  }
  return groupedRows(txs, (tx) => txRow(tx, plan, {
    className: editingId === tx.id ? "editing" : "",
    actions: `<span class="row-actions">
      <button type="button" class="icon-btn icon-btn-sm" data-edit="${tx.id}" aria-label="${esc(I18n.t("common.edit"))}" title="${esc(I18n.t("common.edit"))}">${icon("pencil")}</button>
      <button type="button" class="icon-btn icon-btn-sm" data-delete="${tx.id}" aria-label="${esc(I18n.t("common.delete"))}" title="${esc(I18n.t("common.delete"))}">${icon("trash-2")}</button>
    </span>`,
  }));
}

function submitLabel() {
  if (impactCheck) return I18n.t("add.impact_confirm");
  return I18n.t(editingId ? "common.save_changes" : "add.save");
}

function submitHtml() {
  return `${icon(impactCheck ? "check" : editingId ? "check" : "plus")}<span>${esc(submitLabel())}</span><kbd>Enter</kbd>`;
}

// What to keep in an undo: the entry as the server would accept it again.
function resendable(tx) {
  const copy = { ...tx };
  delete copy.id;
  return copy;
}

export async function render(root, ctx) {
  const plan = ctx.info.plan;
  const [analysis, txs] = await Promise.all([api.analysis(), api.transactions(20)]);
  if (starting) {
    const values = { ...starting };
    if (typeof values.amount === "number") values.amount = moneyInput(values.amount, plan);
    form = { ...blankForm(values.type), ...values };
    starting = null;
  }
  if (!form) form = blankForm();
  applyDefaults(plan, analysis);
  const cy = analysis.cycle;
  const cur = currencySymbol(plan);

  root.innerHTML = `
    <header class="page-head">
      <div>
        <p class="overline">${esc(plan.name)}</p>
        <h1 class="page-title">${editingId ? I18n.t("add.edit_title") : I18n.t("add.title")}</h1>
      </div>
    </header>
    <div class="add-layout">
      <section class="card entry-card" aria-labelledby="entry-legend">
        <h2 id="entry-legend" class="sr-only">${I18n.t("add.type")}</h2>
        <div class="type-picker" role="radiogroup" aria-label="${esc(I18n.t("add.type"))}">
          ${TYPES.map((type) => `<button type="button" role="radio" class="type-option" aria-checked="${type === form.type}" tabindex="${type === form.type ? 0 : -1}" data-type="${type}">${icon(TYPE_ICON[type])}${I18n.t(`add.types.${type}`)}</button>`).join("")}
        </div>
        <form id="tx-form" novalidate>
          <label class="field amount-field"><span class="field-label">${I18n.t(form.type === "new_card_purchase" ? "add.total" : "common.amount")}</span>
            <span class="amount-wrap">
              <span class="amount-cur" aria-hidden="true">${esc(cur)}</span>
              <input type="text" inputmode="decimal" name="amount" value="${esc(form.amount)}" placeholder="${moneyPlaceholder(plan)}" autocomplete="off" class="amount-input">
            </span>
          </label>
          ${typeFields(plan, analysis)}
          <div class="grid-2">
            <label class="field"><span class="field-label">${I18n.t("add.date")}</span>
              <input type="date" name="date" value="${esc(form.date)}"></label>
            <label class="field"><span class="field-label">${I18n.t("add.note")} <span class="faint">${I18n.t("common.optional")}</span></span>
              <input type="text" name="note" value="${esc(form.note)}" maxlength="200" placeholder="${esc(I18n.t("add.note_placeholder"))}"></label>
          </div>
          <div class="impact-slot">${impactCheck ? impactHtml(impactCheck.result, plan) : ""}</div>
          <p class="form-error" role="alert"></p>
          <div class="form-actions">
            ${editingId ? `<button type="button" class="btn btn-ghost" data-cancel>${I18n.t("common.cancel")}</button>` : ""}
            <button type="submit" class="btn btn-primary btn-large">${submitHtml()}</button>
          </div>
        </form>
      </section>
      <aside class="add-side">
        <div class="side-stats">
          <div class="stat"><span class="stat-label">${I18n.t("add.allowance_left")}</span><span class="stat-value ${cy.remaining < 0 ? "negative" : ""}">${money(cy.remaining, plan)}</span></div>
          <div class="stat"><span class="stat-label">${I18n.t("dashboard.per_day")}</span><span class="stat-value">${money(cy.per_day, plan)}</span></div>
        </div>
        <section class="card">
          <div class="card-head"><h2 class="card-title">${icon("history")}${I18n.t("add.recent")}</h2></div>
          ${recentList(txs, plan)}
        </section>
      </aside>
    </div>`;

  const formEl = root.querySelector("#tx-form");
  const errorEl = root.querySelector(".form-error");
  const rerender = () => render(root, ctx);
  const submitEl = formEl.querySelector('[type="submit"]');

  // Any change to the entry invalidates the warning the user saw.
  const dropImpact = () => {
    if (!impactCheck) return;
    impactCheck = null;
    root.querySelector(".impact-slot").innerHTML = "";
    submitEl.innerHTML = submitHtml();
  };

  formEl.addEventListener("input", (event) => {
    const { name, value } = event.target;
    if (name in form) form[name] = value;
    errorEl.textContent = "";
    dropImpact();
  });
  formEl.addEventListener("change", (event) => {
    if (event.target.name === "fixed_expense_id") {
      const fixed = plan.fixed_expenses.find((x) => x.id === event.target.value);
      if (fixed) form.amount = moneyInput(fixed.amount, plan);
      rerender();
    }
  });

  // Arrow keys move inside the radio groups (entry type, category).
  root.querySelectorAll('[role="radiogroup"]').forEach((group) => {
    group.addEventListener("keydown", (event) => {
      const keys = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 };
      if (!keys[event.key]) return;
      const items = [...group.querySelectorAll('[role="radio"]')];
      const index = items.indexOf(document.activeElement);
      if (index < 0) return;
      event.preventDefault();
      const next = items[(index + keys[event.key] + items.length) % items.length];
      next.focus();
      next.click();
    });
  });

  const undoDelete = (tx) => async () => {
    await api.addTransaction(resendable(tx));
    ctx.toast(I18n.t("common.undone"), { tone: "neutral", icon: "undo-2" });
    if (ctx.route === "add") rerender();
  };

  // Listen on the freshly rendered layout, not on root: root outlives renders
  // and would pile up one listener per render.
  root.querySelector(".add-layout").addEventListener("click", async (event) => {
    const el = event.target.closest("button");
    if (!el) return;
    if (el.dataset.type || el.dataset.cancel !== undefined || el.dataset.edit) impactCheck = null;
    if (el.dataset.type) {
      if (el.dataset.type === form.type) return;
      const keep = { date: form.date, note: form.note };
      form = { ...blankForm(el.dataset.type), ...keep };
      await rerender();
      return root.querySelector(`[data-type="${el.dataset.type}"]`)?.focus();
    }
    if (el.dataset.category !== undefined) {
      form.category = el.dataset.category;
      root.querySelectorAll("[data-category]").forEach((b) => {
        const on = b === el;
        b.setAttribute("aria-checked", on);
        b.tabIndex = on ? 0 : -1;
      });
      if (event.detail > 0) root.querySelector(".amount-input").focus(); // mouse / touch, not arrow keys
      return;
    }
    if (el.dataset.sign) {
      form.sign = el.dataset.sign;
      root.querySelectorAll("[data-sign]").forEach((b) => b.setAttribute("aria-checked", b === el));
      return;
    }
    if (el.dataset.cancel !== undefined) {
      editingId = null;
      form = blankForm();
      return rerender();
    }
    if (el.dataset.edit) {
      const tx = txs.find((t) => t.id === Number(el.dataset.edit));
      editingId = tx.id;
      form = fromTransaction(tx, plan);
      await rerender();
      window.scrollTo({ top: 0, behavior: "smooth" });
      return;
    }
    if (el.dataset.delete) {
      const id = Number(el.dataset.delete);
      const tx = txs.find((t) => t.id === id);
      el.disabled = true;
      await api.deleteTransaction(id);
      if (editingId === id) { editingId = null; form = blankForm(); }
      await rerender();
      ctx.toast(I18n.t("add.deleted"), { action: { label: I18n.t("common.undo"), run: undoDelete(tx) } });
    }
  });

  formEl.addEventListener("submit", async (event) => {
    event.preventDefault();
    let tx;
    let saved;
    const wasEditing = editingId;
    try {
      tx = buildTransaction();
      if (tx.type === "new_card_purchase") {
        const sig = JSON.stringify([editingId, tx]);
        if (impactCheck?.sig !== sig) {
          // First Enter: show what the purchase does to the payoff. The
          // second one (same entry) saves it.
          impactCheck = { sig, result: await api.simulateTransaction(tx, editingId) };
          root.querySelector(".impact-slot").innerHTML = impactHtml(impactCheck.result, plan);
          submitEl.innerHTML = submitHtml();
          errorEl.textContent = "";
          return;
        }
      }
      submitEl.disabled = true;
      saved = wasEditing ? await api.updateTransaction(wasEditing, tx) : await api.addTransaction(tx);
    } catch (error) {
      submitEl.disabled = false;
      errorEl.innerHTML = `${icon("octagon-alert")}<span></span>`;
      errorEl.querySelector("span").textContent = error.message;
      return;
    }
    // Keep the type, category and date: people often register several in a row.
    const keep = { type: form.type, category: form.category, method: form.method, date: form.date, debt_id: form.debt_id };
    form = { ...blankForm(form.type), ...keep };
    editingId = null;
    impactCheck = null;
    await rerender();

    let message = I18n.t(wasEditing ? "add.updated" : "add.saved");
    if (!wasEditing && tx.type === "allowance_expense") {
      const limit = plan.categories.find((c) => c.name === tx.category)?.limit;
      const fresh = await api.analysis().catch(() => null);
      const info = fresh?.cycle.categories.find((c) => c.name === tx.category);
      if (limit !== null && limit !== undefined && info) {
        message = I18n.t(info.spent > limit ? "add.saved_over" : "add.saved_left", {
          value: money(Math.abs(limit - info.spent), plan), name: tx.category,
        });
      }
    }
    ctx.toast(message, wasEditing ? {} : {
      action: {
        label: I18n.t("common.undo"),
        run: async () => {
          await api.deleteTransaction(saved.id);
          ctx.toast(I18n.t("common.undone"), { tone: "neutral", icon: "undo-2" });
          if (ctx.route === "add") rerender();
        },
      },
    });
  });

  const amount = root.querySelector(".amount-input");
  amount.focus();
  amount.setSelectionRange(amount.value.length, amount.value.length);
}
