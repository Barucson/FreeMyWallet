// Plan: what the active plan says, its version history (with revert) and
// every plan stored (switch, create, delete).
import { api } from "../api.js";
import { esc, money, monthLabel } from "../format.js";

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
  return `
    <section class="card">
      <div class="card-head">
        <div>
          <h1 class="plan-name">${esc(p.name)}</h1>
          <p class="muted small">${I18n.t("plan.version_of", { version: info.version, date: dateTime(info.created_at) })}</p>
        </div>
        <a class="btn btn-primary" href="#/plan-edit">${I18n.t("plan.edit")}</a>
      </div>
      <div class="stats stats-4">
        <div class="stat"><span class="stat-label">${I18n.t("plan.income")}</span><strong>${money(p.monthly_income, p)}</strong><span class="hint">${esc(payday)}</span></div>
        <div class="stat"><span class="stat-label">${I18n.t("plan.fixed")}</span><strong>${money(fixed, p)}</strong></div>
        <div class="stat"><span class="stat-label">${I18n.t("plan.allowance")}</span><strong>${money(p.allowance, p)}</strong></div>
        <div class="stat"><span class="stat-label">${I18n.t("plan.available")}</span><strong>${money(available, p)}</strong></div>
      </div>
      <h2 class="card-title">${I18n.t("plan.priority")}</h2>
      <p class="muted small">${I18n.t("plan.priority_hint")}</p>
      ${p.priority.length ? `
        <table class="table">
          <thead><tr><th>#</th><th>${I18n.t("wizard.r_debt")}</th><th class="num">${I18n.t("wizard.r_amount")}</th>
            <th class="num">${I18n.t("plan.baseline_payoff")}</th><th class="num">${I18n.t("plan.projected_payoff")}</th></tr></thead>
          <tbody>${p.priority.map((id, i) => {
            const d = byId[id];
            const now = analysis.debts.find((x) => x.id === id);
            return `<tr><td class="muted">${i + 1}</td>
              <td>${esc(d.name)} <span class="tag">${I18n.t(d.kind === "lump_sum" ? "wizard.kind_lump_sum" : "wizard.kind_installments")}</span></td>
              <td class="num">${money(debtTotal(d), p)}</td>
              <td class="num">${monthLabel(now?.baseline_payoff)}</td>
              <td class="num">${monthLabel(now?.payoff_month)}</td></tr>`;
          }).join("")}</tbody>
        </table>` : `<p class="muted">${I18n.t("wizard.r_no_debts")}</p>`}
    </section>`;
}

function versions(list, info) {
  return `
    <section class="card">
      <h2 class="card-title">${I18n.t("plan.versions")}</h2>
      <p class="muted small">${I18n.t("plan.versions_hint")}</p>
      <ul class="version-list">
        ${list.map((v) => {
          const current = v.version === info.version;
          const source = I18n.t(`plan.sources.${v.source}`, { version: v.note });
          const note = v.source === "revert" ? "" : v.note;
          const key = `revert-${v.id}`;
          return `
            <li>
              <span class="version-no">v${v.version}</span>
              <span class="version-main">
                <span>${esc(source)}${current ? ` <span class="tag tag-accent">${I18n.t("plan.current")}</span>` : ""}</span>
                <span class="muted small">${dateTime(v.created_at)}${note ? ` · ${esc(note)}` : ""}</span>
              </span>
              ${current ? "" : `<button type="button" class="btn btn-small ${armed === key ? "btn-danger" : "btn-ghost"}" data-do="revert" data-id="${v.id}">
                ${I18n.t(armed === key ? "plan.revert_confirm" : "plan.revert", { version: v.version })}</button>`}
            </li>`;
        }).join("")}
      </ul>
    </section>`;
}

function plans(list) {
  return `
    <section class="card">
      <div class="card-head">
        <h2 class="card-title">${I18n.t("plan.plans")}</h2>
        <a class="btn btn-small" href="#/setup">+ ${I18n.t("plan.new")}</a>
      </div>
      <ul class="version-list">
        ${list.map((p) => {
          const key = `delete-${p.id}`;
          return `
            <li>
              <span class="version-main">
                <span>${esc(p.name)}
                  ${p.is_active ? `<span class="tag tag-accent">${I18n.t("plan.active")}</span>` : ""}
                  ${p.is_demo ? `<span class="tag">${I18n.t("plan.demo")}</span>` : ""}</span>
                <span class="muted small">${I18n.t("plan.plan_meta", { version: p.version, date: dateTime(p.created_at) })}</span>
              </span>
              <span class="row-actions">
                ${p.is_active ? "" : `<button type="button" class="btn btn-small" data-do="activate" data-id="${p.id}">${I18n.t("plan.use")}</button>`}
                <button type="button" class="btn btn-small ${armed === key ? "btn-danger" : "btn-ghost danger-text"}" data-do="delete" data-id="${p.id}"
                  aria-label="${esc(I18n.t("plan.delete_named", { name: p.name }))}">
                  ${I18n.t(armed === key ? "common.confirm_delete" : "common.delete")}</button>
              </span>
            </li>`;
        }).join("")}
      </ul>
    </section>`;
}

export async function render(root, ctx) {
  const [analysis, versionList, planList] = await Promise.all([api.analysis(), api.versions(), api.plans()]);
  root.innerHTML = `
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
        ctx.toast(I18n.t("plan.reverted", { version: info.version }));
      } else if (action === "delete") {
        const result = await api.deletePlan(id);
        ctx.toast(I18n.t("plan.deleted"));
        if (!result.has_plan) {
          await ctx.refreshPlan();
          return ctx.go("welcome");
        }
      }
    } catch (e) {
      ctx.toast(e.message);
    }
    await ctx.refreshPlan();
    rerender();
  });
}
