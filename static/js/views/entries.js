// Entry rows shared by the dashboard ("latest entries") and the Add screen.
import { dayGroup, esc, money, seriesColor } from "../format.js";
import { TYPE_ICON, categoryIcon, icon } from "../icons.js";

// Colour of a category: its place in the plan, so it matches the dashboard bars.
export function categoryColor(plan, name) {
  const index = plan.categories.findIndex((c) => c.name === name);
  return seriesColor(index < 0 ? plan.categories.length : index);
}

export function isIncoming(tx) {
  return tx.type === "income" || (tx.type === "balance_adjustment" && tx.amount > 0);
}

// What the entry refers to: its category, debt or bill.
export function subject(tx, plan) {
  if (tx.category) return tx.category;
  if (tx.debt_id) return plan.debts.find((d) => d.id === tx.debt_id)?.name || tx.debt_id;
  if (tx.fixed_expense_id) return plan.fixed_expenses.find((x) => x.id === tx.fixed_expense_id)?.name || tx.fixed_expense_id;
  return "";
}

// New card purchases add debt instead of leaving the account; show them
// without a sign, the others as money in (+) or out (−).
function amountText(tx, plan) {
  if (tx.type === "new_card_purchase") return money(tx.amount, plan);
  if (isIncoming(tx)) return `+${money(Math.abs(tx.amount), plan)}`;
  return `−${money(Math.abs(tx.amount), plan)}`;
}

export function txIcon(tx, plan) {
  if (tx.type === "allowance_expense") {
    return `<span class="row-icon" style="--c:${categoryColor(plan, tx.category)};background:color-mix(in srgb, var(--c) 20%, transparent);color:var(--c)">${icon(categoryIcon(tx.category))}</span>`;
  }
  const tone = isIncoming(tx) ? "tone-good" : "";
  return `<span class="row-icon ${tone}">${icon(TYPE_ICON[tx.type] || "circle-dot")}</span>`;
}

export function txRow(tx, plan, { actions = "", className = "" } = {}) {
  const what = subject(tx, plan);
  const title = tx.note || what || I18n.t(`add.types.${tx.type}`);
  const meta = [tx.note && what ? what : "", I18n.t(`add.types.${tx.type}`)].filter(Boolean).join(" · ");
  return `
    <li class="row-item tx-item ${className}">
      ${txIcon(tx, plan)}
      <span class="row-main">
        <span class="row-title">${esc(title)}</span>
        <span class="row-meta">${esc(meta)}</span>
      </span>
      <span class="row-end">
        ${actions}
        <span class="row-amount ${isIncoming(tx) ? "positive" : ""}">${amountText(tx, plan)}</span>
      </span>
    </li>`;
}

// Rows grouped under "Today", "Yesterday", "Mon, 12 Dec"...
export function groupedRows(txs, row) {
  const groups = [];
  for (const tx of txs) {
    const label = dayGroup(tx.date);
    if (groups.at(-1)?.label !== label) groups.push({ label, items: [] });
    groups.at(-1).items.push(tx);
  }
  return groups.map((g) => `
    <p class="tx-group-title">${esc(g.label)}</p>
    <ul class="rows-list">${g.items.map(row).join("")}</ul>`).join("");
}
