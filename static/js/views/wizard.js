// Step-by-step plan setup. The draft lives in memory until "Create plan".
// The form sections themselves are shared with Plan > Edit (planform.js).
import { api } from "../api.js";
import { esc, money, monthLabel } from "../format.js";
import { bindForm, buildPlan, cents, newDraft, sections, validate } from "./planform.js";

const STEPS = ["basics", "income", "fixed", "allowance", "debts", "review"];
let draft = null;
let step = 0;
let error = "";
let previewData = null;
let focusedStep = -1;

function review() {
  if (!previewData) return `<p class="muted">${I18n.t("common.loading")}</p>`;
  const p = previewData;
  const plan = { locale: draft.locale, currency: draft.currency };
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
        ${name === "review" ? review() : sections[name](draft)}
        <p class="form-error" role="alert">${esc(error)}</p>
        <div class="wizard-nav">
          ${step > 0
            ? `<button type="button" class="btn btn-ghost" data-step="back">${I18n.t("common.back")}</button>`
            : `<a class="btn btn-ghost" href="#/${ctx.info ? "plan" : "welcome"}">${I18n.t("common.cancel")}</a>`}
          ${name === "review"
            ? `<button type="submit" class="btn btn-primary" ${previewData ? "" : "disabled"}>${I18n.t("wizard.create")}</button>`
            : `<button type="submit" class="btn btn-primary">${I18n.t("common.next")}</button>`}
        </div>
      </form>
    </section>`;

  const form = root.querySelector("form");
  const rerender = () => render(root, ctx);
  bindForm(form, () => draft, rerender, (message) => { error = message; });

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
      draft = null; step = 0; error = ""; previewData = null; focusedStep = -1;
      await ctx.refreshPlan();
      ctx.toast(I18n.t("wizard.created"));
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
