// Dashboard: status, debt progress, allowance cycle, balance and what is due.
import { api } from "../api.js";
import { SERIES, dateLabel, esc, money, monthLabel, pct } from "../format.js";

const STATUS_ICON = { green: "●", yellow: "▲", red: "■" };

function months(n) {
  return I18n.t(n === 1 ? "dashboard.months_one" : "dashboard.months_other", { n });
}

function statusCard(a, plan) {
  const c = a.comparison;
  const level = a.status.level;
  let standing;
  if (!a.payoff_month && a.remaining_total > 0) standing = I18n.t("dashboard.never");
  else if (c.delay_months > 0) standing = I18n.t("dashboard.behind", { months: months(c.delay_months) });
  else if (c.delay_months < 0) standing = I18n.t("dashboard.ahead", { months: months(-c.delay_months) });
  else standing = I18n.t("dashboard.on_track");

  let value = "";
  if (c.value_ahead > 0) value = I18n.t("dashboard.value_ahead", { value: money(c.value_ahead, plan) });
  else if (c.value_ahead < 0) value = I18n.t("dashboard.value_behind", { value: money(-c.value_ahead, plan) });

  const payoff = a.remaining_total === 0
    ? I18n.t("dashboard.all_paid")
    : I18n.t("dashboard.payoff", { month: monthLabel(a.payoff_month), baseline: monthLabel(c.baseline_payoff) });

  return `
    <section class="card status-card status-${level}" aria-labelledby="status-title">
      <div class="status-head">
        <span class="status-pill"><span aria-hidden="true">${STATUS_ICON[level]}</span> ${I18n.t(`status.${level}`)}</span>
      </div>
      <h1 id="status-title" class="status-title">${esc(standing)}</h1>
      <p class="status-sub">${esc(payoff)}${value ? ` · ${esc(value)}` : ""}</p>
      ${a.status.reasons.length ? `<ul class="reasons">${a.status.reasons.map((r) => `<li>${I18n.t(`reasons.${r}`)}</li>`).join("")}</ul>` : ""}
    </section>`;
}

function debtCard(a, plan) {
  const paid = a.total_debt - a.remaining_total;
  return `
    <section class="card" aria-labelledby="debt-title">
      <h2 id="debt-title" class="card-title">${I18n.t("dashboard.debt_title")}</h2>
      <p class="hero-number">${money(a.remaining_total, plan)}</p>
      <p class="muted small">${I18n.t("dashboard.debt_of", { paid: money(paid, plan), total: money(a.total_debt, plan) })}</p>
      <div class="bar" role="img" aria-label="${esc(I18n.t("dashboard.paid_pct", { pct: Math.round(pct(paid, a.total_debt)) }))}">
        <span class="bar-fill" style="width:${pct(paid, a.total_debt)}%"></span>
      </div>
      <ul class="debt-list">
        ${a.debts.map((d) => {
          const p = pct(d.total - d.remaining, d.total);
          return `
          <li>
            <div class="debt-row">
              <span class="debt-name">${esc(d.name)}</span>
              <span class="num">${money(d.remaining, plan)}</span>
            </div>
            <div class="bar bar-thin" role="img" aria-label="${esc(I18n.t("dashboard.paid_pct", { pct: Math.round(p) }))}"><span class="bar-fill" style="width:${p}%"></span></div>
            <div class="debt-row muted small">
              <span>${d.remaining === 0 ? I18n.t("dashboard.debt_done") : I18n.t("dashboard.debt_payoff", { month: monthLabel(d.payoff_month) })}</span>
              <span>${Math.round(p)}%</span>
            </div>
          </li>`;
        }).join("")}
      </ul>
    </section>`;
}

function allowanceCard(a, plan) {
  const cy = a.cycle;
  // Scale to the allowance, or to what was spent when it went over.
  const scale = Math.max(cy.allowance, cy.spent, 1);
  const cats = cy.categories.map((c, i) => ({ ...c, color: SERIES[i] || SERIES.at(-1) }));
  const segments = cats.filter((c) => c.spent > 0).map((c) => `
    <span class="stack-seg" style="width:${(c.spent / scale) * 100}%;background:${c.color}"
      title="${esc(`${c.name}: ${money(c.spent, plan)}`)}"></span>`).join("");
  return `
    <section class="card" aria-labelledby="allowance-title">
      <h2 id="allowance-title" class="card-title">${I18n.t("dashboard.allowance_title")}</h2>
      <p class="hero-number ${cy.remaining < 0 ? "negative" : ""}">${money(cy.remaining, plan)}</p>
      <p class="muted small">${I18n.t("dashboard.allowance_of", { spent: money(cy.spent, plan), total: money(cy.allowance, plan) })}</p>
      <div class="stack" role="img" aria-label="${esc(I18n.t("dashboard.allowance_chart"))}">${segments}</div>
      <div class="per-day">
        <div><span class="stat-label">${I18n.t("dashboard.per_day")}</span><strong>${money(cy.per_day, plan)}</strong></div>
        <div><span class="stat-label">${I18n.t("dashboard.days_left")}</span><strong>${cy.days_left}</strong></div>
        <div><span class="stat-label">${I18n.t("dashboard.next_payday")}</span><strong>${dateLabel(cy.end)}</strong></div>
      </div>
      ${cy.over_pace ? `<p class="notice notice-warn">▲ ${I18n.t("dashboard.over_pace", { expected: money(cy.expected_spent, plan) })}</p>` : ""}
      <table class="table legend-table">
        <caption class="sr-only">${I18n.t("dashboard.allowance_chart")}</caption>
        <thead><tr><th>${I18n.t("dashboard.category")}</th><th class="num">${I18n.t("dashboard.spent")}</th><th class="num">${I18n.t("dashboard.limit")}</th></tr></thead>
        <tbody>${cats.map((c) => `
          <tr>
            <td><span class="swatch" style="background:${c.color}" aria-hidden="true"></span>${esc(c.name)}</td>
            <td class="num">${money(c.spent, plan)}${c.limit !== null && c.spent > c.limit ? ` <span class="over">${I18n.t("dashboard.over_limit")}</span>` : ""}</td>
            <td class="num muted">${c.limit === null ? "—" : money(c.limit, plan)}</td>
          </tr>`).join("")}
        </tbody>
      </table>
    </section>`;
}

function accountCard(a, plan) {
  const items = a.upcoming.map((u) => {
    const label = u.kind === "payday" ? I18n.t("dashboard.payday_item", { date: dateLabel(u.due) }) : esc(u.name);
    const tag = u.kind === "payday" ? "" : `<span class="tag">${I18n.t(`dashboard.kind_${u.kind}`)}</span>`;
    return `<li><span>${label} ${tag}</span><span class="num ${u.kind === "payday" ? "positive" : ""}">${u.kind === "payday" ? "+" : ""}${money(u.amount, plan)}</span></li>`;
  }).join("");
  return `
    <section class="card" aria-labelledby="account-title">
      <h2 id="account-title" class="card-title">${I18n.t("dashboard.balance_title")}</h2>
      <p class="hero-number ${a.balance < 0 ? "negative" : ""}">${money(a.balance, plan)}</p>
      <p class="muted small">${I18n.t("dashboard.balance_hint")}</p>
      <h3 class="subhead">${I18n.t("dashboard.upcoming")}</h3>
      <ul class="upcoming">${items}</ul>
      <a class="btn btn-primary btn-block" href="#/add">${I18n.t("dashboard.add")}</a>
    </section>`;
}

export async function render(root, ctx) {
  const a = await api.analysis();
  const plan = ctx.info.plan;
  root.innerHTML = `
    <div class="page-head">
      <p class="muted">${esc(plan.name)}</p>
    </div>
    ${statusCard(a, plan)}
    <div class="grid-cards">
      ${debtCard(a, plan)}
      ${allowanceCard(a, plan)}
      ${accountCard(a, plan)}
    </div>`;
}
