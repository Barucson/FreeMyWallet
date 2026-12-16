// Step-by-step plan setup. The draft lives in memory until "Create plan".
// The form sections themselves are shared with Plan > Edit (planform.js).
// A side panel recalculates the debt-free date while the user types.
import { api } from "../api.js";
import { esc, money, monthLabel, monthLongHtml } from "../format.js";
import { icon } from "../icons.js";
import { bindForm, buildPlan, cents, newDraft, sections, validate } from "./planform.js";

const STEPS = ["basics", "income", "fixed", "allowance", "debts", "review"];
let draft = null;
let step = 0;
let error = "";
let previewData = null;
let focusedStep = -1;
let liveTimer = null;
let liveRun = 0;
let live = null; // last preview of the whole draft, for the side panel

const view = () => ({ locale: draft.locale, currency: draft.currency });
const amount = (text) => {
  const value = cents(text, { required: false });
  return Number.isFinite(value) ? value : 0;
};

function totals() {
  const income = amount(draft.income);
  const fixed = draft.fixed.reduce((sum, f) => sum + amount(f.amount), 0);
  const allowance = amount(draft.allowance);
  const debt = draft.debts.reduce((sum, d) => sum + (d.kind === "lump_sum"
    ? amount(d.amount)
    : d.schedule.reduce((s, r) => s + amount(r.amount), 0)), 0);
  return { income, fixed, allowance, free: income - fixed - allowance, debt };
}

// The draft can be previewed once every money section reads cleanly.
function previewable() {
  const named = { ...draft, name: draft.name.trim() || "-" };
  return ["income", "fixed", "allowance", "debts"].every((name) => !validate(named, name)) && draft.debts.length > 0;
}

function asideHtml() {
  const t = totals();
  const p = view();
  const date = live && previewable() ? live.payoff_month : null;
  return `
    <section class="card live-card" aria-live="polite">
      <p class="overline">${I18n.t("dashboard.free_in")}</p>
      <p class="live-date">${date ? monthLongHtml(date) : `<span class="faint">${I18n.t("wizard.live_pending")}</span>`}</p>
      <dl class="live-list">
        <div><dt>${I18n.t("wizard.r_income")}</dt><dd>${money(t.income, p)}</dd></div>
        <div><dt>${I18n.t("wizard.r_fixed")}</dt><dd>${t.fixed ? `−${money(t.fixed, p)}` : money(0, p)}</dd></div>
        <div><dt>${I18n.t("wizard.r_allowance")}</dt><dd>${t.allowance ? `−${money(t.allowance, p)}` : money(0, p)}</dd></div>
        <div style="border-top:1px solid var(--border);padding-top:10px"><dt>${I18n.t("wizard.r_available")}</dt>
          <dd class="${t.free < 0 ? "negative" : t.free > 0 ? "positive" : ""}">${money(t.free, p)}</dd></div>
        <div><dt>${I18n.t("wizard.r_total")}</dt><dd>${money(t.debt, p)}</dd></div>
      </dl>
      <p class="live-privacy">${icon("lock", { className: "icon-sm" })}<span>${I18n.t("wizard.live_privacy")}</span></p>
    </section>`;
}

function refreshAside(root) {
  const slot = root.querySelector(".wizard-aside");
  if (slot) slot.innerHTML = asideHtml();
  clearTimeout(liveTimer);
  if (!previewable()) return;
  liveTimer = setTimeout(async () => {
    const run = ++liveRun;
    try {
      const result = await api.preview(buildPlan({ ...draft, name: draft.name.trim() || "-" }));
      if (run !== liveRun) return;
      live = result;
      const current = root.querySelector(".wizard-aside");
      if (current) current.innerHTML = asideHtml();
    } catch {
      // Incomplete draft: the panel keeps showing the totals only.
    }
  }, 400);
}

function review() {
  if (!previewData) return `<p class="muted">${I18n.t("common.loading")}</p>`;
  const p = previewData;
  const plan = view();
  const deficit = p.months.some((m) => m.deficit > 0);
  const warnings = [];
  if (p.available <= 0) warnings.push(I18n.t("wizard.warn_no_money"));
  if (!p.payoff_month && p.total_debt > 0) warnings.push(I18n.t("wizard.warn_never"));
  else if (deficit) warnings.push(I18n.t("wizard.warn_deficit"));
  return `
    ${p.total_debt ? `
      <div class="review-hero">
        <p class="overline">${I18n.t("dashboard.free_in")}</p>
        <p class="live-date">${p.payoff_month ? monthLongHtml(p.payoff_month) : I18n.t("dashboard.never_title")}</p>
        <p class="muted small">${I18n.t("wizard.r_explain")}</p>
      </div>` : ""}
    <div class="stats" style="margin-bottom:18px">
      <div class="stat"><span class="stat-label">${I18n.t("wizard.r_available")}</span><span class="stat-value">${money(p.available, plan)}</span></div>
      <div class="stat"><span class="stat-label">${I18n.t("wizard.r_total")}</span><span class="stat-value">${money(p.total_debt, plan)}</span></div>
      <div class="stat"><span class="stat-label">${I18n.t("wizard.r_payoff")}</span><span class="stat-value">${p.total_debt ? monthLabel(p.payoff_month) : "—"}</span></div>
    </div>
    ${warnings.map((w) => `<div class="notice notice-warn">${icon("triangle-alert")}<span>${esc(w)}</span></div>`).join("")}
    ${p.plan.debts.length ? `
      <table class="table" style="margin-top:16px">
        <thead><tr><th>${I18n.t("wizard.r_debt")}</th><th class="num">${I18n.t("wizard.r_amount")}</th><th class="num">${I18n.t("wizard.r_paid_off")}</th></tr></thead>
        <tbody>${p.plan.debts.map((d) => `
          <tr><td>${esc(d.name)}</td>
          <td class="num">${money(d.kind === "lump_sum" ? d.amount : Object.values(d.installments).reduce((a, b) => a + b, 0), plan)}</td>
          <td class="num">${monthLabel(p.debt_payoff[d.id])}</td></tr>`).join("")}
        </tbody>
      </table>` : `<div class="empty"><span class="empty-icon">${icon("party-popper")}</span><p class="empty-title">${I18n.t("wizard.r_no_debts")}</p></div>`}`;
}

// Open the wizard with a ready draft (a plan read from an AI's JSON), so the
// user can go through it and fine-tune anything before creating it.
export function startWizard(ready) {
  draft = ready;
  step = 0;
  error = "";
  previewData = null;
  focusedStep = -1;
  live = null;
}

export async function render(root, ctx) {
  if (!draft) {
    draft = newDraft();
    live = null;
  }
  const name = STEPS[step];
  root.innerHTML = `
    <div class="wizard-layout">
      <section class="card wizard">
        <ol class="steps" aria-label="${esc(I18n.t("wizard.progress"))}">
          ${STEPS.map((s, i) => `<li class="${i === step ? "current" : i < step ? "done" : ""}" ${i === step ? 'aria-current="step"' : ""}><span>${I18n.t(`wizard.steps.${s}`)}</span></li>`).join("")}
        </ol>
        <div class="wizard-head">
          <p class="overline">${I18n.t("wizard.step_of", { n: step + 1, total: STEPS.length })}</p>
          <h1 class="wizard-title">${I18n.t(`wizard.titles.${name}`)}</h1>
          <p class="wizard-lead">${I18n.t(`wizard.leads.${name}`)}</p>
          ${step === 0 ? `<a class="import-link" href="#/import">${icon("sparkles", { className: "icon-sm" })}<span>${I18n.t("plan_import.wizard_link")}</span>${icon("arrow-right", { className: "icon-sm" })}</a>` : ""}
        </div>
        <form class="wizard-body" novalidate>
          ${name === "review" ? review() : sections[name](draft)}
          <p class="form-error" role="alert">${error ? `${icon("octagon-alert")}<span>${esc(error)}</span>` : ""}</p>
          <div class="wizard-nav">
            ${step > 0
              ? `<button type="button" class="btn btn-ghost" data-step="back">${icon("chevron-left")}${I18n.t("common.back")}</button>`
              : `<a class="btn btn-ghost" href="#/${ctx.info ? "plan" : "welcome"}">${I18n.t("common.cancel")}</a>`}
            ${name === "review"
              ? `<button type="submit" class="btn btn-primary btn-large" ${previewData ? "" : "disabled"}>${icon("rocket")}${I18n.t("wizard.create")}</button>`
              : `<button type="submit" class="btn btn-primary">${I18n.t("common.next")}${icon("chevron-right")}</button>`}
          </div>
        </form>
      </section>
      <aside class="wizard-aside">${asideHtml()}</aside>
    </div>`;

  const form = root.querySelector("form");
  const rerender = () => render(root, ctx);
  bindForm(form, () => draft, rerender, (message) => { error = message; });
  form.addEventListener("input", () => refreshAside(root));
  refreshAside(root);

  form.querySelector("[data-step=back]")?.addEventListener("click", () => {
    step -= 1;
    error = "";
    rerender();
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (name === "review") {
      form.querySelector("[type=submit]").disabled = true;
      try {
        await api.createPlan(buildPlan(draft), cents(draft.opening, { required: false, allowNegative: true }) || 0);
      } catch (e) {
        error = e.message;
        return rerender();
      }
      draft = null; step = 0; error = ""; previewData = null; focusedStep = -1; live = null;
      await ctx.refreshPlan();
      ctx.toast(I18n.t("wizard.created"), { icon: "rocket" });
      return ctx.go("dashboard");
    }
    error = validate(draft, name);
    if (error) return rerender();
    step += 1;
    if (STEPS[step] === "review") {
      previewData = null;
      rerender();
      try {
        previewData = await api.preview(buildPlan(draft));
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
