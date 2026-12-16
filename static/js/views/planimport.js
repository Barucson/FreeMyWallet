// Set up a plan from JSON written by an AI: copy the instructions, give
// them to any chat AI with your statements, bills or screenshots, paste the
// answer back, check what was read and create the plan (or fine-tune it in
// the wizard first). Nothing is saved before "Create plan".
import { api } from "../api.js";
import { esc, money, moneyInput, monthLabel, monthLongHtml } from "../format.js";
import { icon } from "../icons.js";
import { draftFromPlan } from "./planform.js";
import { copy } from "./review.js";
import { startWizard } from "./wizard.js";

let prompt = null; // { text, language, copied }
let answer = "";
let result = null; // what /api/plans/import/read returned
let error = "";
let busy = false;

function stepTitle(n, done, title) {
  return `<h2 class="card-title"><span class="step-dot">${done ? icon("check") : n}</span>${title}</h2>`;
}

function promptCard() {
  const p = prompt;
  return `
    <section class="card step-card ${p?.copied ? "done" : ""}">
      <div class="card-head">${stepTitle(1, Boolean(p?.copied), I18n.t("plan_import.step1_title"))}</div>
      <p class="muted small">${I18n.t("plan_import.step1_text")}</p>
      <ul class="import-tips">
        <li>${icon("file-text")}<span>${I18n.t("plan_import.tip_attach")}</span></li>
        <li>${icon("bot")}<span>${I18n.t("plan_import.tip_any_ai")}</span></li>
        <li>${icon("list-checks")}<span>${I18n.t("plan_import.tip_review")}</span></li>
      </ul>
      <div class="step-actions">
        <button type="button" class="btn ${p?.copied ? "" : "btn-primary"}" data-do="copy">${icon("copy")}${I18n.t(p?.copied ? "plan_import.copy_again" : "plan_import.copy")}</button>
      </div>
      ${p ? `
        <div class="notice ${p.copied ? "notice-good" : "notice-warn"}" role="status" style="margin-top:14px">
          ${icon(p.copied ? "clipboard-check" : "triangle-alert")}
          <span class="notice-body"><strong>${esc(I18n.t(p.copied ? "plan_import.copied_title" : "review.copy_failed_title"))}</strong>
          <span class="small muted">${esc(I18n.t(p.copied ? "plan_import.copied" : "plan_import.copy_failed"))}</span></span>
        </div>
        <details class="disclosure" style="margin-top:12px" ${p.copied ? "" : "open"}>
          <summary>${I18n.t("plan_import.show_prompt")}${icon("chevron-down")}</summary>
          <textarea class="report-text" readonly rows="14" aria-label="${esc(I18n.t("plan_import.show_prompt"))}">${esc(p.text)}</textarea>
        </details>` : ""}
      <p class="privacy-note">${icon("shield-check")}<span>${I18n.t("plan_import.privacy")}</span></p>
    </section>`;
}

function answerCard() {
  return `
    <section class="card step-card ${result ? "done" : ""}">
      <div class="card-head">${stepTitle(2, Boolean(result), I18n.t("plan_import.step2_title"))}</div>
      <p class="muted small">${I18n.t("plan_import.step2_text")}</p>
      <label class="field" style="margin-top:12px">
        <span class="label">${I18n.t("plan_import.answer_label")}</span>
        <textarea data-field="answer" rows="9" spellcheck="false" placeholder="${esc(I18n.t("plan_import.answer_placeholder"))}">${esc(answer)}</textarea>
      </label>
      <p class="form-error" role="alert">${error ? `${icon("octagon-alert")}<span>${esc(error)}</span>` : ""}</p>
      <div class="step-actions">
        <button type="button" class="btn btn-primary" data-do="read" ${busy ? "disabled" : ""}>${icon("clipboard-paste")}${I18n.t("plan_import.read")}</button>
        <label class="btn btn-ghost file-btn">${icon("upload")}${I18n.t("plan_import.file")}
          <input type="file" accept=".json,.txt,.md,application/json,text/plain" data-field="file" hidden></label>
      </div>
    </section>`;
}

function resultCard() {
  const r = result;
  const plan = r.plan;
  const p = { locale: plan.locale, currency: plan.currency };
  const m = (cents) => esc(money(cents, p));
  const fixed = plan.fixed_expenses.reduce((sum, f) => sum + f.amount, 0);
  const deficit = r.months.some((row) => row.deficit > 0);
  const flow = (glyph, label, value, sign = "", extra = "") => `
    <div class="flow-row ${extra}">${icon(glyph)}<span>${label}</span>
      <span class="num">${sign ? `<span class="flow-sign">${sign}</span>` : ""}${m(value)}</span></div>`;
  const debtRow = (d) => {
    const months = Object.keys(d.installments || {}).sort();
    const total = d.kind === "lump_sum" ? d.amount : months.reduce((s, k) => s + d.installments[k], 0);
    const detail = d.kind === "lump_sum"
      ? I18n.t("plan_import.lump_sum")
      : I18n.t("plan_import.installments_range", { n: months.length, first: monthLabel(months[0]), last: monthLabel(months.at(-1)) });
    const payoff = r.debt_payoff[d.id];
    return `
      <li class="row-item">
        <span class="row-icon">${icon(d.kind === "lump_sum" ? "hand-coins" : "credit-card")}</span>
        <span class="row-main"><span class="row-title">${esc(d.name)}</span>
          <span class="row-meta">${esc(detail)}${payoff ? ` · ${esc(I18n.t("plan_import.paid_off", { month: monthLabel(payoff) }))}` : ""}</span></span>
        <span class="row-amount num">${m(total)}</span>
      </li>`;
  };
  return `
    <section class="card step-card import-result" tabindex="-1">
      <div class="card-head">${stepTitle(3, false, I18n.t("plan_import.step3_title"))}</div>
      <div class="import-hero">
        <div>
          <p class="overline">${esc(plan.name)}</p>
          <p class="overline" style="margin-top:14px">${I18n.t("dashboard.free_in")}</p>
          <p class="live-date">${r.payoff_month ? monthLongHtml(r.payoff_month) : `<span class="faint">${I18n.t("plan_import.never")}</span>`}</p>
          <p class="muted small">${I18n.t("plan_import.total_debt", { total: money(r.total_debt, p) })}</p>
        </div>
      </div>
      ${r.notes.length ? `
        <div class="notice notice-warn" style="margin-top:16px">${icon("info")}
          <span class="notice-body"><strong>${I18n.t("plan_import.notes_title")}</strong>
          <ul class="import-notes">${r.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul></span></div>` : ""}
      ${deficit ? `<div class="notice notice-warn" style="margin-top:10px">${icon("triangle-alert")}<span>${I18n.t("wizard.warn_deficit")}</span></div>` : ""}
      ${r.ignored.length ? `<p class="muted small" style="margin-top:10px">${esc(I18n.t("plan_import.ignored", { fields: r.ignored.join(", ") }))}</p>` : ""}
      <div class="import-grid">
        <div>
          <h3 class="import-sub">${I18n.t("plan.flow_title")}</h3>
          <div class="flow">
            ${flow("banknote-arrow-down", I18n.t("plan.income"), plan.monthly_income)}
            ${flow("receipt-text", I18n.t("plan.fixed_n", { n: plan.fixed_expenses.length }), fixed, "−")}
            ${flow("shopping-cart", I18n.t("plan.allowance"), plan.allowance, "−")}
            ${flow("mountain", I18n.t("plan.available"), r.available, "=", `is-total ${r.available < 0 ? "negative" : ""}`)}
          </div>
          <p class="muted small">${I18n.t("plan_import.opening", { amount: money(r.opening_balance, p) })}
            · ${I18n.t(`plan_import.payday_${plan.payday.kind}`, { day: plan.payday.day })}</p>
          ${plan.fixed_expenses.length ? `
            <h3 class="import-sub">${I18n.t("wizard.steps.fixed")}</h3>
            <ul class="import-list">${plan.fixed_expenses.map((f) => `<li><span>${esc(f.name)}</span><span class="num">${m(f.amount)}</span></li>`).join("")}</ul>` : ""}
          <h3 class="import-sub">${I18n.t("plan_import.categories")}</h3>
          <ul class="import-list">${plan.categories.map((c) => `<li><span>${esc(c.name)}</span><span class="num muted">${c.limit === null ? esc(I18n.t("review.no_limit")) : m(c.limit)}</span></li>`).join("")}</ul>
        </div>
        <div>
          <h3 class="import-sub">${I18n.t("plan_import.debts_in_order")}</h3>
          ${plan.debts.length ? `<ol class="rows-list">${plan.priority.map((id) => debtRow(plan.debts.find((d) => d.id === id))).join("")}</ol>`
            : `<p class="muted">${I18n.t("wizard.r_no_debts")}</p>`}
        </div>
      </div>
      <div class="import-actions">
        <button type="button" class="btn btn-ghost" data-do="adjust">${icon("pencil")}${I18n.t("plan_import.adjust")}</button>
        <button type="button" class="btn btn-primary btn-large" data-do="create" ${busy ? "disabled" : ""}>${icon("rocket")}${I18n.t("wizard.create")}</button>
      </div>
    </section>`;
}

export async function render(root, ctx) {
  root.innerHTML = `
    <div class="page-head">
      <div>
        <p class="overline">${icon("sparkles", { className: "icon-sm" })}${I18n.t("plan_import.overline")}</p>
        <h1 class="page-title">${I18n.t("plan_import.title")}</h1>
        <p class="page-lead">${I18n.t("plan_import.lead")}</p>
      </div>
      <div class="page-actions"><a class="btn btn-ghost" href="#/setup">${icon("form")}${I18n.t("plan_import.manual")}</a></div>
    </div>
    <div class="import-layout">
      ${promptCard()}
      ${answerCard()}
      ${result ? resultCard() : ""}
    </div>`;

  const rerender = () => render(root, ctx);
  const area = root.querySelector('[data-field="answer"]');
  area.addEventListener("input", () => { answer = area.value; });

  root.querySelector('[data-do="copy"]').addEventListener("click", async (event) => {
    event.currentTarget.disabled = true;
    try {
      if (!prompt || prompt.language !== I18n.language) {
        const data = await api.importPrompt(I18n.language);
        prompt = { text: data.prompt, language: I18n.language };
      }
      prompt.copied = await copy(prompt.text);
      if (prompt.copied) ctx.toast(I18n.t("plan_import.copied_title"), { icon: "clipboard-check" });
    } catch (e) {
      ctx.toast(e.message, { tone: "bad" });
    }
    rerender();
  });

  const read = async () => {
    error = "";
    if (!answer.trim()) {
      error = I18n.t("errors.v.response_empty");
      return rerender();
    }
    busy = true;
    rerender();
    try {
      result = await api.readPlanImport(answer, I18n.language);
    } catch (e) {
      result = null;
      error = e.message;
    }
    busy = false;
    rerender();
    if (result) root.querySelector(".import-result")?.focus();
    root.querySelector(result ? ".import-result" : ".form-error")?.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  root.querySelector('[data-do="read"]').addEventListener("click", read);

  root.querySelector('[data-field="file"]').addEventListener("change", async (event) => {
    const file = event.target.files[0];
    if (!file) return;
    answer = await file.text();
    await read();
  });

  root.querySelector('[data-do="adjust"]')?.addEventListener("click", () => {
    const draft = draftFromPlan(result.plan);
    if (result.opening_balance) draft.opening = moneyInput(result.opening_balance, result.plan);
    startWizard(draft);
    ctx.go("setup");
  });

  root.querySelector('[data-do="create"]')?.addEventListener("click", async (event) => {
    event.currentTarget.disabled = true;
    try {
      await api.createPlan(result.plan, result.opening_balance);
    } catch (e) {
      error = e.message;
      result = null;
      return rerender();
    }
    prompt = null; answer = ""; result = null; error = "";
    await ctx.refreshPlan();
    ctx.toast(I18n.t("wizard.created"), { icon: "rocket" });
    ctx.go("dashboard");
  });
}
