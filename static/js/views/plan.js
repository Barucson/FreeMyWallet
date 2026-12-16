// Plan: what the active plan says, its version history (with revert) and
// every plan stored (switch, create, delete).
import { api } from "../api.js";
import { esc, money, monthLabel } from "../format.js";
import { icon } from "../icons.js";

// Destructive buttons need a second click; this holds the one waiting for it.
let armed = null;

function dateTime(iso) {
  return new Intl.DateTimeFormat(I18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(iso));
}

function debtTotal(d) {
  return d.kind === "lump_sum" ? d.amount : Object.values(d.installments).reduce((a, b) => a + b, 0);
}

function summary(info, analysis) {
  const p = info.plan;
  const fixed = p.fixed_expenses.reduce((sum, f) => sum + f.amount, 0);
  const available = p.monthly_income - fixed - p.allowance;
  const byId = Object.fromEntries(p.debts.map((d) => [d.id, d]));
  const payday = I18n.t(p.payday.kind === "fixed_day" ? "plan.payday_fixed" : "plan.payday_business", { day: p.payday.day });
  const flow = (glyph, label, value, sign = "", extra = "") => `
    <div class="flow-row ${extra}">${icon(glyph)}<span>${label}</span>
      <span class="num">${sign ? `<span class="flow-sign">${sign}</span>` : ""}${money(value, p)}</span></div>`;
  return `
    <div class="plan-side">
      <section class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">${icon("wallet")}${I18n.t("plan.flow_title")}</h2>
            <p class="card-sub">${esc(payday)}</p>
          </div>
        </div>
        <div class="flow">
          ${flow("banknote-arrow-down", I18n.t("plan.income"), p.monthly_income)}
          ${flow("receipt-text", I18n.t("plan.fixed_n", { n: p.fixed_expenses.length }), fixed, "−")}
          ${flow("shopping-cart", I18n.t("plan.allowance"), p.allowance, "−")}
          ${flow("mountain", I18n.t("plan.available"), available, "=", `is-total ${available < 0 ? "negative" : ""}`)}
        </div>
      </section>
      <section class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">${icon("list-checks")}${I18n.t("plan.priority")}</h2>
            <p class="card-sub">${I18n.t("plan.priority_hint")}</p>
          </div>
        </div>
        ${p.priority.length ? `
          <div class="table-wrap"><table class="table prio-table">
            <thead><tr><th>#</th><th>${I18n.t("wizard.r_debt")}</th><th class="num">${I18n.t("wizard.r_amount")}</th>
              <th class="num">${I18n.t("plan.baseline_payoff")}</th><th class="num">${I18n.t("plan.projected_payoff")}</th></tr></thead>
            <tbody>${p.priority.map((id, i) => {
              const d = byId[id];
              const now = analysis.debts.find((x) => x.id === id);
              const late = now?.payoff_month && now?.baseline_payoff && now.payoff_month > now.baseline_payoff;
              return `<tr><td>${i + 1}</td>
                <td>${esc(d.name)} <span class="tag">${I18n.t(d.kind === "lump_sum" ? "wizard.kind_lump_sum" : "wizard.kind_installments")}</span></td>
                <td class="num">${money(debtTotal(d), p)}</td>
                <td class="num faint">${monthLabel(now?.baseline_payoff)}</td>
                <td class="num ${late ? "negative" : ""}">${now?.remaining === 0 ? `<span class="tag tag-good">${icon("check")}${I18n.t("dashboard.debt_done")}</span>` : monthLabel(now?.payoff_month)}</td></tr>`;
            }).join("")}</tbody>
          </table></div>` : `<div class="empty"><span class="empty-icon">${icon("party-popper")}</span><p class="empty-title">${I18n.t("wizard.r_no_debts")}</p></div>`}
      </section>
    </div>`;
}

function versions(list, info) {
  return `
    <section class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">${icon("history")}${I18n.t("plan.versions")}</h2>
          <p class="card-sub">${I18n.t("plan.versions_hint")}</p>
        </div>
      </div>
      <ul class="rows-list">
        ${list.map((v) => {
          const current = v.version === info.version;
          const source = I18n.t(`plan.sources.${v.source}`, { version: v.note });
          const note = v.source === "revert" ? "" : v.note;
          const key = `revert-${v.id}`;
          return `
            <li class="row-item">
              <span class="version-no ${current ? "current" : ""}">v${v.version}</span>
              <span class="row-main">
                <span class="row-title">${esc(source)}${current ? ` <span class="tag tag-accent">${I18n.t("plan.current")}</span>` : ""}</span>
                <span class="row-meta">${dateTime(v.created_at)}${note ? ` · ${esc(note)}` : ""}</span>
              </span>
              ${current ? "" : `<button type="button" class="btn btn-small ${armed === key ? "btn-danger" : "btn-ghost"}" data-do="revert" data-id="${v.id}">
                ${icon("rotate-ccw")}${I18n.t(armed === key ? "plan.revert_confirm" : "plan.revert", { version: v.version })}</button>`}
            </li>`;
        }).join("")}
      </ul>
    </section>`;
}

function plans(list) {
  return `
    <section class="card">
      <div class="card-head">
        <h2 class="card-title">${icon("layers")}${I18n.t("plan.plans")}</h2>
        <a class="btn btn-small btn-ghost" href="#/import">${icon("sparkles")}${I18n.t("plan.import")}</a>
        <a class="btn btn-small" href="#/setup">${icon("plus")}${I18n.t("plan.new")}</a>
      </div>
      <ul class="rows-list">
        ${list.map((p) => {
          const key = `delete-${p.id}`;
          return `
            <li class="row-item">
              <span class="row-icon ${p.is_active ? "tone-good" : ""}">${icon(p.is_active ? "circle-check" : "map")}</span>
              <span class="row-main">
                <span class="row-title">${esc(p.name)}
                  ${p.is_demo ? `<span class="tag">${I18n.t("plan.demo")}</span>` : ""}</span>
                <span class="row-meta">${p.is_active ? `${I18n.t("plan.active")} · ` : ""}${I18n.t("plan.plan_meta", { version: p.version, date: dateTime(p.created_at) })}</span>
              </span>
              <span class="row-actions">
                ${p.is_active ? "" : `<button type="button" class="btn btn-small" data-do="activate" data-id="${p.id}">${I18n.t("plan.use")}</button>`}
                <button type="button" class="${armed === key ? "btn btn-small btn-danger" : "icon-btn icon-btn-sm"}" data-do="delete" data-id="${p.id}"
                  aria-label="${esc(I18n.t("plan.delete_named", { name: p.name }))}" title="${esc(I18n.t("plan.delete_named", { name: p.name }))}">
                  ${armed === key ? `${icon("trash-2")}${I18n.t("common.confirm_delete")}` : icon("trash-2")}</button>
              </span>
            </li>`;
        }).join("")}
      </ul>
    </section>`;
}

export async function render(root, ctx) {
  const [analysis, versionList, planList] = await Promise.all([api.analysis(), api.versions(), api.plans()]);
  const p = ctx.info.plan;
  root.innerHTML = `
    <header class="page-head">
      <div>
        <p class="overline">${I18n.t("plan.version_of", { version: ctx.info.version, date: dateTime(ctx.info.created_at) })}</p>
        <h1 class="page-title">${esc(p.name)}</h1>
      </div>
      <div class="page-actions">
        <a class="btn btn-primary" href="#/plan-edit">${icon("pencil")}${I18n.t("plan.edit")}</a>
      </div>
    </header>
    <div class="plan-layout">
      ${summary(ctx.info, analysis)}
      <div class="plan-side">
        ${versions(versionList, ctx.info)}
        ${plans(planList)}
      </div>
    </div>`;

  const rerender = () => render(root, ctx);
  root.querySelector(".plan-layout").addEventListener("click", async (event) => {
    const button = event.target.closest("[data-do]");
    if (!button) return;
    const id = Number(button.dataset.id);
    const action = button.dataset.do;
    const key = `${action}-${id}`;

    if (action === "activate") {
      armed = null;
      await api.activatePlan(id);
      await ctx.refreshPlan();
      ctx.toast(I18n.t("plan.switched", { name: ctx.info.plan.name }));
      return rerender();
    }
    // Revert and delete: first click arms, second click acts.
    if (armed !== key) {
      armed = key;
      await rerender();
      root.querySelector(`[data-do="${action}"][data-id="${id}"]`)?.focus();
      return;
    }
    armed = null;
    try {
      if (action === "revert") {
        const info = await api.revertVersion(id);
        ctx.toast(I18n.t("plan.reverted", { version: info.version }), { icon: "rotate-ccw" });
      } else if (action === "delete") {
        const result = await api.deletePlan(id);
        ctx.toast(I18n.t("plan.deleted"));
        if (!result.has_plan) {
          await ctx.refreshPlan();
          return ctx.go("welcome");
        }
      }
    } catch (e) {
      ctx.toast(e.message, { tone: "bad" });
    }
    await ctx.refreshPlan();
    rerender();
  });
}
