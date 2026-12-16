// Plan > Edit: every section of the plan on one page. Saving creates a new
// version; "See impact" shows the payoff before and after without saving.
import { api } from "../api.js";
import { esc, monthLabel } from "../format.js";
import { icon } from "../icons.js";
import { bindForm, buildPlan, categoryRenames, draftFromPlan, sections, validate } from "./planform.js";

const SECTIONS = ["basics", "income", "fixed", "allowance", "debts", "priority"];
const SECTION_ICON = { basics: "settings", income: "banknote-arrow-down", fixed: "receipt-text", allowance: "shopping-cart", debts: "credit-card", priority: "list-checks" };
let draft = null;
let loadedVersion = null; // "planId:version" the draft was made from
let resetBaseline = false;
let note = "";
let error = "";
let impact = null;

function firstError() {
  for (const name of SECTIONS) {
    const message = validate(draft, name);
    if (message) return { name, message };
  }
  return null;
}

function body() {
  return {
    plan: buildPlan(draft),
    reset_baseline: resetBaseline,
    category_renames: categoryRenames(draft),
    note: note.trim(),
    // The version the draft came from: if another tab saved meanwhile, the
    // server refuses instead of undoing that change.
    base_version: Number(loadedVersion.split(":")[1]),
  };
}

function statusText(summary) {
  return I18n.t(`status.${summary.status.level}`);
}

function impactHtml() {
  if (!impact) return "";
  const { before, after } = impact;
  const changed = before.payoff_month !== after.payoff_month;
  const later = after.payoff_month && before.payoff_month && after.payoff_month > before.payoff_month;
  return `
    <div class="impact ${later ? "tone-warn" : ""}" role="status">
      ${icon(later ? "hourglass" : "rocket")}
      <div>
      <p><strong>${I18n.t(changed ? "plan.impact_payoff" : "plan.impact_same", {
        before: monthLabel(before.payoff_month), after: monthLabel(after.payoff_month),
      })}</strong></p>
      <p class="muted small">${I18n.t("plan.impact_status", { before: statusText(before), after: statusText(after) })}
        · ${I18n.t("plan.impact_baseline", { month: monthLabel(after.baseline_payoff) })}</p>
      </div>
    </div>
    ${after.deficit_months.length ? `<div class="notice notice-warn" style="margin-bottom:12px">${icon("triangle-alert")}<span>${I18n.t("wizard.warn_deficit")}</span></div>` : ""}`;
}

export async function render(root, ctx) {
  const key = `${ctx.info.id}:${ctx.info.version}`;
  if (!draft || loadedVersion !== key) {
    draft = draftFromPlan(ctx.info.plan);
    loadedVersion = key;
    resetBaseline = false; note = ""; error = ""; impact = null;
  }

  root.innerHTML = `
    <header class="page-head">
      <div>
        <p class="overline"><a href="#/plan">${esc(ctx.info.plan.name)}</a></p>
        <h1 class="page-title">${I18n.t("plan.edit_title")}</h1>
        <p class="page-lead">${I18n.t("plan.edit_lead", { version: ctx.info.version })}</p>
      </div>
    </header>
    <nav class="section-nav" aria-label="${esc(I18n.t("plan.sections_nav"))}">
      ${SECTIONS.map((name) => `<button type="button" class="btn btn-small btn-ghost" data-jump="${name}">${icon(SECTION_ICON[name])}${I18n.t(`plan.sections.${name}`)}</button>`).join("")}
    </nav>
    <form class="plan-edit" novalidate>
      ${SECTIONS.map((name) => `
        <section class="card form-section" id="section-${name}">
          <div class="card-head"><h2 class="card-title">${icon(SECTION_ICON[name])}${I18n.t(`plan.sections.${name}`)}</h2></div>
          ${sections[name](draft, { edit: true })}
        </section>`).join("")}
      <section class="card form-section save-bar">
        <label class="check">
          <input type="checkbox" data-field="reset" ${resetBaseline ? "checked" : ""}>
          <span><strong>${I18n.t("plan.reset_baseline")}</strong><br><span class="hint">${I18n.t("plan.reset_baseline_hint")}</span></span>
        </label>
        <label class="field">
          <span class="field-label">${I18n.t("plan.note")}</span>
          <input type="text" data-field="note" maxlength="500" value="${esc(note)}" placeholder="${esc(I18n.t("plan.note_placeholder"))}">
        </label>
        ${impactHtml()}
        <p class="form-error" role="alert">${error ? `${icon("octagon-alert")}<span>${esc(error)}</span>` : ""}</p>
        <div class="form-actions">
          <a class="btn btn-ghost spacer" href="#/plan">${I18n.t("common.cancel")}</a>
          <button type="button" class="btn" data-do="impact">${icon("chart-line")}${I18n.t("plan.see_impact")}</button>
          <button type="submit" class="btn btn-primary">${icon("check")}${I18n.t("plan.save")}</button>
        </div>
      </section>
    </form>`;

  root.querySelector(".section-nav").addEventListener("click", (event) => {
    const button = event.target.closest("[data-jump]");
    if (!button) return;
    const target = document.getElementById(`section-${button.dataset.jump}`);
    target.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
    target.querySelector("input, select, button")?.focus({ preventScroll: true });
  });

  const form = root.querySelector("form");
  const rerender = () => {
    const y = window.scrollY;
    render(root, ctx).then(() => window.scrollTo(0, y));
  };
  bindForm(form, () => draft, () => { impact = null; rerender(); }, (message) => { error = message; });

  // Any change makes an earlier impact preview stale.
  form.addEventListener("input", (event) => {
    if (event.target.dataset.field === "note") note = event.target.value;
    else if (event.target.dataset.bind && impact) {
      impact = null;
      form.querySelector(".impact")?.remove();
    }
  });
  form.querySelector("[data-field=reset]").addEventListener("change", (event) => {
    resetBaseline = event.target.checked;
    impact = null;
    form.querySelector(".impact")?.remove();
  });

  const check = () => {
    const problem = firstError();
    if (!problem) return true;
    error = problem.message;
    rerender();
    document.getElementById(`section-${problem.name}`)?.scrollIntoView({ block: "start" });
    return false;
  };

  form.querySelector("[data-do=impact]").addEventListener("click", async () => {
    if (!check()) return;
    try {
      impact = await api.simulatePlan(body());
      error = "";
    } catch (e) {
      error = e.message;
    }
    rerender();
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!check()) return;
    const submit = form.querySelector("[type=submit]");
    submit.disabled = true;
    try {
      const saved = await api.updatePlan(body());
      draft = null;
      await ctx.refreshPlan();
      ctx.toast(I18n.t("plan.saved", { version: saved.version }), { icon: "check" });
      ctx.go("plan");
    } catch (e) {
      error = e.message;
      submit.disabled = false;
      rerender();
    }
  });
}
