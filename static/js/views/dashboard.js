// Dashboard: answers, in order, "am I OK?", "when am I free?", "what can I
// spend today?", then what is due this month, the debts and the latest entries.
import { api } from "../api.js";
import {
  dateLabel, esc, money, moneyHtml, monthLabel, monthLongHtml, monthsBetween, pct, seriesColor, todayIso,
} from "../format.js";
import { categoryIcon, icon } from "../icons.js";
import { startEntry } from "./add.js";
import { groupedRows, txRow } from "./entries.js";

export const TONE = { green: "good", yellow: "warn", red: "bad" };
export const STATUS_ICON = { green: "circle-check", yellow: "triangle-alert", red: "octagon-alert" };

function months(n) {
  return I18n.t(n === 1 ? "dashboard.months_one" : "dashboard.months_other", { n });
}

// The open ring: the drawn arc is the debt still owed; the gap is what was
// paid. The coin sits just past the end of the arc, "slipping out".
function ring(remaining, total) {
  const r = 80;
  const c = 2 * Math.PI * r;
  const share = total > 0 ? remaining / total : 0;
  const arc = c * share;
  const angle = 2 * Math.PI * share + (share > 0.97 ? 0 : 0.24);
  const coinR = share > 0.97 ? r + 22 : r;
  const x = 100 + coinR * Math.cos(angle);
  const y = 100 + coinR * Math.sin(angle);
  const paid = Math.round(pct(total - remaining, total));
  return `
    <div class="ring" aria-hidden="true">
      <svg viewBox="0 0 200 200">
        <circle class="ring-track" cx="100" cy="100" r="${r}"/>
        ${share > 0 ? `<circle class="ring-arc" cx="100" cy="100" r="${r}" stroke-dasharray="${arc.toFixed(2)} ${c.toFixed(2)}"/>` : ""}
        <circle class="ring-coin" cx="${x.toFixed(2)}" cy="${y.toFixed(2)}" r="9"/>
      </svg>
      <div class="ring-label">
        <span class="ring-pct">${paid}<small>%</small></span>
        <span class="ring-caption">${I18n.t("dashboard.ring_caption")}</span>
      </div>
    </div>`;
}

function hero(a, plan) {
  const c = a.comparison;
  const level = a.status.level;
  const tone = TONE[level];
  const paid = a.total_debt - a.remaining_total;
  const share = pct(paid, a.total_debt);
  const free = a.remaining_total === 0;
  const never = !free && !a.payoff_month;

  let standing;
  if (never) standing = I18n.t("dashboard.never");
  else if (c.delay_months > 0) standing = I18n.t("dashboard.behind", { months: months(c.delay_months) });
  else if (c.delay_months < 0) standing = I18n.t("dashboard.ahead", { months: months(-c.delay_months) });
  else standing = I18n.t("dashboard.on_track");

  let title;
  let sub;
  if (free) {
    title = `<em>${I18n.t("dashboard.free_title")}</em>`;
    sub = I18n.t("dashboard.free_sub");
  } else if (never) {
    title = `<em>${I18n.t("dashboard.never_title")}</em>`;
    sub = I18n.t("dashboard.never_sub");
  } else {
    title = monthLongHtml(a.payoff_month);
    const left = Math.max(0, monthsBetween(a.today.slice(0, 7), a.payoff_month));
    sub = I18n.t(left === 0 ? "dashboard.countdown_now" : "dashboard.countdown", { months: months(left) });
    if (c.baseline_payoff && c.baseline_payoff !== a.payoff_month) {
      sub += ` · ${I18n.t("dashboard.baseline_was", { month: monthLabel(c.baseline_payoff) })}`;
    }
  }

  let value = "";
  if (!free && c.value_ahead > 0) value = I18n.t("dashboard.value_ahead", { value: money(c.value_ahead, plan) });
  else if (!free && c.value_ahead < 0) value = I18n.t("dashboard.value_behind", { value: money(-c.value_ahead, plan) });

  return `
    <section class="card dash-hero status-${tone} ${free ? "is-free" : ""}" aria-labelledby="hero-title">
      <div class="hero-main">
        <div class="hero-top">
          <span class="pill tone-${tone}">${icon(STATUS_ICON[level])}${I18n.t(`status.${level}`)}</span>
          <span class="hero-delta">${esc(standing)}</span>
        </div>
        <p class="overline">${I18n.t(free ? "dashboard.free_overline" : "dashboard.free_in")}</p>
        <h1 id="hero-title" class="freedom-date">${title}</h1>
        <p class="hero-sub">${esc(sub)}${value ? ` · ${esc(value)}` : ""}</p>
        ${a.status.reasons.length ? `
          <ul class="hero-reasons tone-${tone}">
            ${a.status.reasons.map((r) => `<li>${icon("info")}<span>${I18n.t(`reasons.${r}`)}</span></li>`).join("")}
          </ul>` : ""}
        ${a.total_debt > 0 ? `
          <div class="hero-progress">
            <div class="progress" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(share)}"
              aria-valuetext="${esc(I18n.t("dashboard.debt_of", { paid: money(paid, plan), total: money(a.total_debt, plan) }))}">
              <span style="--p:${share}%"></span>
            </div>
            <div class="hero-progress-legend">
              <span>${I18n.t("dashboard.paid_label", { paid: `<strong>${esc(money(paid, plan))}</strong>`, total: esc(money(a.total_debt, plan)) })}</span>
              <span>${I18n.t("dashboard.left_label", { left: `<strong>${esc(money(a.remaining_total, plan))}</strong>` })}</span>
            </div>
          </div>` : ""}
      </div>
      ${a.total_debt > 0 ? ring(a.remaining_total, a.total_debt) : ""}
    </section>`;
}

function today(a, plan) {
  const cy = a.cycle;
  // Scale to the allowance, or to what was spent when it went over.
  const scale = Math.max(cy.allowance, cy.spent, 1);
  const cats = cy.categories.map((c, i) => ({ ...c, color: seriesColor(i) }));
  const segments = cats.filter((c) => c.spent > 0).map((c) => `
    <span style="width:${(c.spent / scale) * 100}%;background:${c.color}" title="${esc(`${c.name}: ${money(c.spent, plan)}`)}"></span>`).join("");
  const pace = Math.min(100, (cy.expected_spent / scale) * 100);
  return `
    <section class="card dash-today" aria-labelledby="today-title">
      <div class="card-head">
        <h2 id="today-title" class="card-title">${icon("wallet")}${I18n.t("dashboard.today_title")}</h2>
      </div>
      <p class="big-number ${cy.per_day === 0 && cy.remaining <= 0 ? "negative" : ""}">${moneyHtml(cy.per_day, plan)}</p>
      <p class="big-caption">${I18n.t("dashboard.per_day_caption", { date: dateLabel(cy.end) })}</p>
      <div class="today-meta">
        <div class="stat"><span class="stat-label">${I18n.t("dashboard.left_in_cycle")}</span>
          <span class="stat-value ${cy.remaining < 0 ? "negative" : ""}">${money(cy.remaining, plan)}</span></div>
        <div class="stat"><span class="stat-label">${I18n.t("dashboard.days_left")}</span>
          <span class="stat-value">${cy.days_left}</span></div>
      </div>
      <div class="allowance-bar" role="img" aria-label="${esc(I18n.t("dashboard.allowance_of", { spent: money(cy.spent, plan), total: money(cy.allowance, plan) }))}">
        <div class="segbar">${segments}</div>
        <span class="pace-mark" style="left:${pace}%" title="${esc(I18n.t("dashboard.pace_mark", { value: money(cy.expected_spent, plan) }))}"></span>
      </div>
      <div class="allowance-legend">
        <span>${I18n.t("dashboard.allowance_of", { spent: money(cy.spent, plan), total: money(cy.allowance, plan) })}</span>
        <span class="nowrap"><span class="pace-key"></span>${I18n.t("dashboard.pace_label")}</span>
      </div>
      ${cy.over_pace ? `<div class="notice notice-warn" style="margin-top:14px">${icon("triangle-alert")}<span>${I18n.t("dashboard.over_pace", { expected: money(cy.expected_spent, plan) })}</span></div>` : ""}
      <details class="disclosure" style="margin-top:14px">
        <summary>${I18n.t("dashboard.see_categories")}${icon("chevron-down")}</summary>
        <ul class="cat-list">
          ${cats.map((c) => {
            const over = c.limit !== null && c.spent > c.limit;
            return `
              <li class="cat-row" style="--c:${c.color}">
                <span class="swatch-icon">${icon(categoryIcon(c.name))}</span>
                <span class="cat-name">${esc(c.name)}</span>
                <span class="cat-amount ${over ? "negative" : ""}">${money(c.spent, plan)}${c.limit !== null ? ` <span class="faint">/ ${money(c.limit, plan)}</span>` : ""}</span>
                ${c.limit !== null ? `<div class="progress"><span style="--p:${pct(c.spent, c.limit)}%;--bar:${over ? "var(--bad)" : c.color}"></span></div>` : ""}
              </li>`;
          }).join("")}
        </ul>
      </details>
    </section>`;
}

function thisMonth(a, plan) {
  const bills = a.upcoming.filter((u) => u.kind !== "payday");
  const payday = a.upcoming.find((u) => u.kind === "payday");
  const due = bills.reduce((sum, u) => sum + u.amount, 0);
  const short = due - a.balance;
  return `
    <section class="card dash-month" aria-labelledby="month-title">
      <div class="card-head">
        <h2 id="month-title" class="card-title">${icon("calendar")}${I18n.t("dashboard.month_title")}</h2>
      </div>
      <div class="balance-line">
        <div>
          <p class="stat-label">${I18n.t("dashboard.balance_title")}</p>
          <p class="big-number small-big ${a.balance < 0 ? "negative" : ""}">${moneyHtml(a.balance, plan)}</p>
        </div>
        ${bills.length ? `<div style="text-align:right"><p class="stat-label">${I18n.t("dashboard.to_pay")}</p><p class="row-amount">${money(due, plan)}</p></div>` : ""}
      </div>
      ${bills.length && short > 0 ? `<div class="notice notice-warn" style="margin:12px 0 4px">${icon("triangle-alert")}<span>${I18n.t("dashboard.balance_short", { value: money(short, plan) })}</span></div>` : ""}
      <ul class="rows-list">
        ${bills.map((u, i) => `
          <li class="row-item">
            <span class="row-icon">${icon(u.kind === "fixed" ? "receipt-text" : "credit-card")}</span>
            <span class="row-main">
              <span class="row-title">${esc(u.name)}</span>
              <span class="row-meta">${I18n.t(`dashboard.kind_${u.kind}`)}${u.overdue ? ` · <span class="tag tag-warn">${I18n.t("dashboard.overdue")}</span>` : ""}</span>
            </span>
            <span class="row-end">
              <span class="row-amount">${money(u.amount, plan)}</span>
              <button type="button" class="btn btn-small" data-pay="${i}" aria-label="${esc(I18n.t("dashboard.pay_named", { name: u.name }))}">${icon("check")}${I18n.t("dashboard.pay")}</button>
            </span>
          </li>`).join("")}
        ${!bills.length ? `<li class="row-item"><span class="row-icon tone-good">${icon("circle-check")}</span><span class="row-main"><span class="row-title">${I18n.t("dashboard.all_bills_paid")}</span><span class="row-meta">${I18n.t("dashboard.all_bills_paid_hint")}</span></span></li>` : ""}
        ${payday ? `
          <li class="row-item">
            <span class="row-icon tone-good">${icon("banknote-arrow-down")}</span>
            <span class="row-main">
              <span class="row-title">${I18n.t("dashboard.payday_item", { date: dateLabel(payday.due) })}</span>
              <span class="row-meta">${I18n.t("dashboard.payday_hint")}</span>
            </span>
            <span class="row-amount positive">+${money(payday.amount, plan)}</span>
          </li>` : ""}
      </ul>
    </section>`;
}

function debts(a, plan) {
  const order = [...plan.priority, ...a.debts.map((d) => d.id).filter((id) => !plan.priority.includes(id))];
  const list = order.map((id) => a.debts.find((d) => d.id === id)).filter(Boolean);
  const focus = list.find((d) => d.remaining > 0)?.id;
  return `
    <section class="card dash-debts" aria-labelledby="debts-title">
      <div class="card-head">
        <h2 id="debts-title" class="card-title">${icon("credit-card")}${I18n.t("dashboard.debt_title")}</h2>
        <a class="btn btn-small btn-ghost" href="#/timeline">${I18n.t("dashboard.see_timeline")}${icon("arrow-right")}</a>
      </div>
      ${list.length ? `<div>${list.map((d) => {
        const p = pct(d.total - d.remaining, d.total);
        const done = d.remaining === 0;
        return `
          <div class="debt-row ${done ? "is-paid" : ""}">
            <span class="debt-name"><span>${esc(d.name)}</span>
              ${done ? `<span class="tag tag-good">${icon("check")}${I18n.t("dashboard.debt_done")}</span>` : ""}
              ${d.id === focus ? `<span class="tag tag-accent">${I18n.t("dashboard.focus")}</span>` : ""}</span>
            <span class="row-amount">${money(d.remaining, plan)}</span>
            <div class="progress" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(p)}"
              aria-label="${esc(I18n.t("dashboard.paid_pct", { pct: Math.round(p) }))}"><span style="--p:${p}%"></span></div>
            <div class="debt-foot">
              <span>${done ? I18n.t("dashboard.debt_done_hint") : I18n.t("dashboard.debt_payoff", { month: monthLabel(d.payoff_month) })}</span>
              <span class="tnum">${I18n.t("dashboard.paid_pct", { pct: Math.round(p) })}</span>
            </div>
          </div>`;
      }).join("")}</div>` : `
        <div class="empty"><span class="empty-icon">${icon("party-popper")}</span>
          <p class="empty-title">${I18n.t("dashboard.no_debts")}</p></div>`}
    </section>`;
}

function recent(txs, plan) {
  return `
    <section class="card dash-recent" aria-labelledby="recent-title">
      <div class="card-head">
        <h2 id="recent-title" class="card-title">${icon("history")}${I18n.t("dashboard.recent_title")}</h2>
        ${txs.length ? `<a class="btn btn-small btn-ghost" href="#/add">${I18n.t("dashboard.see_all")}${icon("arrow-right")}</a>` : ""}
      </div>
      ${txs.length ? groupedRows(txs, (tx) => txRow(tx, plan)) : `
        <div class="empty">
          <span class="empty-icon">${icon("list-checks")}</span>
          <p class="empty-title">${I18n.t("dashboard.recent_empty")}</p>
          <p class="empty-text">${I18n.t("dashboard.recent_empty_hint")}</p>
          <a class="btn btn-primary" href="#/add">${icon("plus")}${I18n.t("nav.new_entry")}</a>
        </div>`}
    </section>`;
}

// One tap pays a bill or this month's installment, with undo. An overdue
// installment opens the Add form instead, to choose which month is paid.
async function pay(u, ctx, rerender) {
  if (u.kind === "installment" && u.overdue) {
    startEntry({ type: "installment_paid", debt_id: u.ref, amount: u.amount });
    return ctx.go("add");
  }
  const date = todayIso();
  const tx = u.kind === "fixed"
    ? { type: "fixed_expense_paid", fixed_expense_id: u.ref }
    : { type: "installment_paid", debt_id: u.ref, installment_month: u.due };
  Object.assign(tx, { date, month: date.slice(0, 7), amount: u.amount, note: "" });
  const saved = await api.addTransaction(tx);
  await rerender();
  ctx.toast(I18n.t("dashboard.paid_toast", { name: u.name }), {
    action: {
      label: I18n.t("common.undo"),
      run: async () => {
        await api.deleteTransaction(saved.id);
        ctx.toast(I18n.t("common.undone"), { tone: "neutral", icon: "undo-2" });
        if (ctx.route === "dashboard") rerender();
      },
    },
  });
}

export async function render(root, ctx) {
  const [a, txs] = await Promise.all([api.analysis(), api.transactions(6)]);
  const plan = ctx.info.plan;
  const name = plan.name;
  root.innerHTML = `
    <header class="page-head">
      <div>
        <p class="overline">${esc(name)}</p>
        <p class="page-title">${I18n.t(greetingKey())}</p>
      </div>
      <div class="page-actions">
        <a class="btn" href="#/review">${icon("sparkles")}${I18n.t("dashboard.ask_ai")}</a>
      </div>
    </header>
    <div class="dash">
      ${hero(a, plan)}
      ${today(a, plan)}
      ${thisMonth(a, plan)}
      ${debts(a, plan)}
      ${recent(txs, plan)}
    </div>`;

  const bills = a.upcoming.filter((u) => u.kind !== "payday");
  root.querySelector(".dash").addEventListener("click", async (event) => {
    const button = event.target.closest("[data-pay]");
    if (!button) return;
    button.disabled = true;
    try {
      await pay(bills[Number(button.dataset.pay)], ctx, () => render(root, ctx));
    } catch (error) {
      button.disabled = false;
      ctx.toast(error.message, { tone: "bad" });
    }
  });
}

function greetingKey() {
  const hour = new Date().getHours();
  if (hour < 12) return "dashboard.hello_morning";
  if (hour < 18) return "dashboard.hello_afternoon";
  return "dashboard.hello_evening";
}
