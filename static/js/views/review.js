// AI review: generate the report, paste the AI's answer back, see what
// would change and approve it all, part of it, or nothing.
import { api } from "../api.js";
import { esc, money, monthLabel } from "../format.js";
import { icon } from "../icons.js";
import { renderMarkdown } from "../markdown.js";

let planId = null; // state below belongs to this plan
let lastReport = null; // { checkin_id, report, data, file, copied }
let selectedId = null; // check-in shown in the detail card
let selection = null; // { id, keys: Set } changes ticked for that check-in
let draftResponse = "";
let armedReject = false;
let impact = null;
let impactTimer = null;
let impactRun = 0;

const STATE_TAG = {
  ready: "tag-accent", applied: "tag-good", partial: "tag-good",
  no_block: "tag-warn", multiple_blocks: "tag-warn", invalid_json: "tag-warn", invalid: "tag-warn",
};
const ASSESSMENT_TAG = { better: "tag-good", worse: "tag-warn", on_track: "tag-accent" };

function dateTime(iso) {
  return new Intl.DateTimeFormat(I18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(iso));
}

export async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // Older browsers or a denied permission: fall back to a hidden textarea.
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.append(area);
    area.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch { ok = false; }
    area.remove();
    return ok;
  }
}

// ---------------------------------------------------------------- changes

function diff(from, to) {
  return `<span class="change-diff"><span class="before">${from}</span><span class="arrow" aria-hidden="true">${icon("arrow-right")}</span><span class="after">${to}</span></span>`;
}

function changeHtml(c, plan) {
  const m = (v) => esc(money(v, plan));
  const t = (key) => esc(I18n.t(key, { name: c.name }));
  switch (c.kind) {
    case "allowance":
      return `<span class="change-label">${t("review.c_allowance")}</span>${diff(m(c.before), m(c.after))}`;
    case "category": {
      const limit = (v) => (v === null ? esc(I18n.t("review.no_limit")) : m(v));
      return `<span class="change-label">${t("review.c_category")}</span>${diff(limit(c.before), limit(c.after))}`;
    }
    case "fixed":
      if (c.action === "add") return `<span class="change-label">${t("review.c_fixed_add")}</span>${diff("—", m(c.after))}`;
      if (c.action === "remove") return `<span class="change-label">${t("review.c_fixed_remove")}</span>${diff(m(c.before), esc(I18n.t("review.removed")))}`;
      return `<span class="change-label">${t("review.c_fixed_update")}</span>${diff(m(c.before), m(c.after))}`;
    case "debt": {
      if (typeof c.before === "number") {
        return `<span class="change-label">${t("review.c_debt_amount")}</span>${diff(m(c.before), m(c.after))}`;
      }
      const months = [...new Set([...Object.keys(c.before), ...Object.keys(c.after)])].sort();
      return `<span class="change-label">${t("review.c_debt_installments")}</span>
        <span class="change-months">${months.map((month) => `
          <span class="change-month"><span class="faint">${esc(monthLabel(month))}</span>
          ${diff(month in c.before ? m(c.before[month]) : esc(I18n.t("review.new_month")),
                 month in c.after ? m(c.after[month]) : esc(I18n.t("review.removed")))}</span>`).join("")}
        </span>`;
    }
    case "priority": {
      const list = (names) => `<ol class="change-order">${names.map((n) => `<li>${esc(n)}</li>`).join("")}</ol>`;
      return `<span class="change-label">${t("review.c_priority")}</span>
        <span class="change-diff change-diff-lists">${list(c.before)}<span class="arrow" aria-hidden="true">${icon("arrow-right")}</span>${list(c.after)}</span>`;
    }
    case "reset_baseline":
      return `<span class="change-label">${t("review.c_reset_baseline")}</span>`;
    default:
      return esc(c.key);
  }
}

function impactHtml() {
  if (!impact) return "";
  if (impact.error) return `<p class="form-error" role="alert">${icon("octagon-alert")}<span>${esc(impact.error)}</span></p>`;
  const { before, after } = impact;
  const status = (s) => I18n.t(`status.${s.status.level}`);
  const later = after.payoff_month && before.payoff_month && after.payoff_month > before.payoff_month;
  return `
    <div class="impact ${later ? "tone-warn" : ""}" role="status">
      ${icon(later ? "hourglass" : "rocket")}
      <div>
      <p><strong>${I18n.t(before.payoff_month !== after.payoff_month ? "plan.impact_payoff" : "plan.impact_same", {
        before: monthLabel(before.payoff_month), after: monthLabel(after.payoff_month),
      })}</strong></p>
      <p class="muted small">${I18n.t("plan.impact_status", { before: status(before), after: status(after) })}
        · ${I18n.t("plan.impact_baseline", { month: monthLabel(after.baseline_payoff) })}</p>
      </div>
    </div>
    ${after.deficit_months.length ? `<div class="notice notice-warn">${icon("triangle-alert")}<span>${I18n.t("wizard.warn_deficit")}</span></div>` : ""}`;
}

// ---------------------------------------------------------------- cards

function stepTitle(n, done, title) {
  return `<h2 class="card-title"><span class="step-dot">${done ? icon("check") : n}</span>${title}</h2>`;
}

function reportCard() {
  const r = lastReport;
  return `
    <section class="card step-card ${r ? "done" : ""}">
      <div class="card-head">${stepTitle(1, Boolean(r), I18n.t("review.step_report"))}</div>
      <p class="muted small">${I18n.t("review.step_report_hint")}</p>
      <div class="step-actions">
        <button type="button" class="btn ${r ? "" : "btn-primary"}" data-do="generate">${icon(r ? "rotate-ccw" : "file-text")}${I18n.t(r ? "review.generate_again" : "review.generate")}</button>
        ${r ? `
          <button type="button" class="btn btn-primary" data-do="copy-report">${icon("copy")}${I18n.t("review.copy_again")}</button>
          <button type="button" class="btn btn-ghost" data-do="copy-data">${I18n.t("review.copy_data")}</button>` : ""}
      </div>
      ${r ? `
        <div class="notice ${r.copied ? "notice-good" : "notice-warn"}" role="status" style="margin-top:14px">
          ${icon(r.copied ? "clipboard-check" : "triangle-alert")}
          <span class="notice-body"><strong>${esc(I18n.t(r.copied ? "review.copied_title" : "review.copy_failed_title"))}</strong>
          <span class="small muted">${esc(I18n.t(r.copied ? "review.copied" : "review.copy_failed", { file: r.file }))}</span></span>
        </div>
        <details class="disclosure" style="margin-top:12px" ${r.copied ? "" : "open"}>
          <summary>${I18n.t("review.show_report")}${icon("chevron-down")}</summary>
          <textarea class="report-text" readonly rows="14" aria-label="${esc(I18n.t("review.show_report"))}">${esc(r.report)}</textarea>
        </details>` : ""}
      <p class="privacy-note">${icon("shield-check")}<span>${I18n.t("review.privacy")}</span></p>
    </section>`;
}

function importCard() {
  return `
    <section class="card step-card">
      <div class="card-head">${stepTitle(3, false, I18n.t("review.step_import"))}</div>
      <p class="muted small" style="margin-bottom:14px">${I18n.t("review.step_import_hint")}</p>
      <label class="field">
        <span class="field-label">${I18n.t("review.response_label")}</span>
        <textarea data-field="response" rows="8" placeholder="${esc(I18n.t("review.response_placeholder"))}">${esc(draftResponse)}</textarea>
      </label>
      <div class="step-actions" style="margin-top:0">
        <button type="button" class="btn ${lastReport ? "btn-primary" : ""}" data-do="import">${icon("clipboard-paste")}${I18n.t("review.import")}</button>
      </div>
    </section>`;
}

function stateMessage(d) {
  if (d.state === "applied" || d.state === "partial") {
    return `<div class="notice notice-good">${icon("circle-check")}<span>${esc(I18n.t("review.msg_applied", { version: d.plan_version ?? "?" }))}</span></div>`;
  }
  const key = {
    waiting: "msg_waiting", no_block: "msg_no_block", multiple_blocks: "msg_multiple_blocks",
    invalid_json: "msg_invalid_json", invalid: "msg_invalid", no_changes: "msg_no_changes", rejected: "msg_rejected",
  }[d.state];
  if (!key) return "";
  const warn = ["no_block", "multiple_blocks", "invalid_json", "invalid"].includes(d.state);
  return `<div class="notice ${warn ? "notice-warn" : ""}">${icon(warn ? "triangle-alert" : "info")}<span>${esc(I18n.t(`review.${key}`))}</span></div>
    ${d.errors.length ? `<ul class="error-list">${d.errors.map((e) => `<li><code>${esc(e)}</code></li>`).join("")}</ul>` : ""}`;
}

function applyLabel(d) {
  return I18n.t(selection.keys.size === d.changes.length ? "review.apply_all" : "review.apply_selected");
}

function detailCard(d, plan) {
  const ready = d.state === "ready";
  return `
    <section class="card review-detail step-card">
      <div class="review-head">
        <span class="step-dot" aria-hidden="true">${["applied", "partial"].includes(d.state) ? icon("check") : 4}</span>
        <h2 class="detail-title" tabindex="-1">${esc(I18n.t("review.checkin_of", { date: dateTime(d.created_at) }))}</h2>
        <span class="tag ${STATE_TAG[d.state] || ""}">${I18n.t(`review.states.${d.state}`)}</span>
        ${d.assessment ? `<span class="tag ${ASSESSMENT_TAG[d.assessment] || ""}">${I18n.t(`review.assessments.${d.assessment}`)}</span>` : ""}
      </div>
      ${d.summary ? `<p class="review-summary">${esc(d.summary)}</p>` : ""}
      ${stateMessage(d)}
      ${d.warnings.length ? `
        <h3 class="sub-title">${I18n.t("review.warnings")}</h3>
        <ul class="warning-list">${d.warnings.map((w) => `<li>${esc(I18n.t(`review.w.${w.code}`, { name: w.name }))}</li>`).join("")}</ul>` : ""}
      ${ready ? `
        <fieldset class="changes">
          <legend class="sub-title">${I18n.t("review.changes")}</legend>
          <p class="muted small">${I18n.t("review.changes_hint")}</p>
          ${d.changes.map((c) => `
            <label class="change">
              <input type="checkbox" data-key="${esc(c.key)}" ${selection.keys.has(c.key) ? "checked" : ""}>
              <span class="change-body">${changeHtml(c, plan)}</span>
            </label>`).join("")}
        </fieldset>
        <div class="impact-slot">${impactHtml()}</div>
        <p class="form-error" role="alert"></p>
        <div class="apply-bar">
          <button type="button" class="btn btn-primary" data-do="apply" ${selection.keys.size ? "" : "disabled"}>${icon("check")}<span>${applyLabel(d)}</span></button>
          <button type="button" class="btn ${armedReject ? "btn-danger" : "btn-ghost"}" data-do="reject">
            ${I18n.t(armedReject ? "review.reject_confirm" : "review.reject")}</button>
        </div>` : ""}
      ${d.state === "no_changes" || ["no_block", "multiple_blocks", "invalid_json", "invalid"].includes(d.state) ? `
        <div class="apply-bar"><button type="button" class="btn ${armedReject ? "btn-danger" : "btn-ghost"}" data-do="reject">
          ${I18n.t(armedReject ? "review.reject_confirm" : "review.reject")}</button></div>` : ""}
      ${d.recommendations.length ? `
        <h3 class="sub-title">${I18n.t("review.recommendations")}</h3>
        <ul class="rec-list">${d.recommendations.map((r) => `<li>${icon("sparkles")}<span>${esc(r)}</span></li>`).join("")}</ul>` : ""}
      ${d.response ? `
        <details class="disclosure answer" style="margin-top:16px" ${ready ? "" : "open"}>
          <summary>${I18n.t("review.response")}${icon("chevron-down")}</summary>
          <div class="markdown">${renderMarkdown(d.response)}</div>
        </details>` : ""}
      ${d.report ? `
        <details class="disclosure answer" style="margin-top:8px">
          <summary>${I18n.t("review.show_report")}${icon("chevron-down")}</summary>
          <textarea class="report-text" readonly rows="12" aria-label="${esc(I18n.t("review.show_report"))}">${esc(d.report)}</textarea>
        </details>` : ""}
    </section>`;
}

function historyCard(list) {
  return `
    <section class="card">
      <div class="card-head"><h2 class="card-title">${icon("history")}${I18n.t("review.history")}</h2></div>
      ${list.length ? `
        <ul class="history-list">
          ${list.map((c) => `
            <li>
              <button type="button" class="history-item" data-open="${c.id}" ${c.id === selectedId ? 'aria-current="true"' : ""}>
                <span class="history-top">
                  <span>${esc(dateTime(c.created_at))}</span>
                  <span class="tag ${STATE_TAG[c.state] || ""}">${I18n.t(`review.states.${c.state}`)}</span>
                </span>
                ${c.summary ? `<span class="muted small history-summary">${esc(c.summary)}</span>` : ""}
              </button>
            </li>`).join("")}
        </ul>` : `<div class="empty"><span class="empty-icon">${icon("bot")}</span>
          <p class="empty-title">${I18n.t("review.history_empty")}</p><p class="empty-text">${I18n.t("review.history_empty_hint")}</p></div>`}
    </section>`;
}

// Where the user is in the loop: 1 generate, 2 take it to the AI, 3 paste
// the answer, 4 review the changes.
function stepper(detail) {
  const decided = ["applied", "partial", "rejected"];
  let current = lastReport ? 3 : 1;
  if (detail && detail.state !== "waiting" && !decided.includes(detail.state)) current = 4;
  if (detail && lastReport && detail.id === lastReport.checkin_id && decided.includes(detail.state)) current = 5;
  const steps = ["generate", "send", "paste", "decide"];
  return `
    <ol class="stepper" aria-label="${esc(I18n.t("review.steps_label"))}">
      ${steps.map((key, i) => {
        const n = i + 1;
        const state = n < current ? "done" : n === current ? "current" : "";
        return `<li class="${state}" ${state === "current" ? 'aria-current="step"' : ""}>
          <span class="step-dot">${state === "done" ? icon("check") : n}</span><span>${I18n.t(`review.steps.${key}`)}</span></li>`;
      }).join("")}
    </ol>`;
}

// ---------------------------------------------------------------- render

export async function render(root, ctx) {
  if (planId !== ctx.info.id) {
    planId = ctx.info.id;
    lastReport = null; selectedId = null; selection = null; draftResponse = ""; armedReject = false; impact = null;
  }
  const history = await api.checkins();
  if (selectedId !== null && !history.some((c) => c.id === selectedId)) selectedId = null;
  if (selectedId === null && history.length) selectedId = history[0].id;
  const detail = selectedId !== null ? await api.checkin(selectedId) : null;
  if (detail && selection?.id !== detail.id) {
    selection = { id: detail.id, keys: new Set(detail.changes.map((c) => c.key)) };
    impact = null;
    armedReject = false;
  }
  const plan = ctx.info.plan;

  root.innerHTML = `
    <header class="page-head">
      <div>
        <p class="overline">${esc(plan.name)}</p>
        <h1 class="page-title">${I18n.t("review.title")}</h1>
        <p class="page-lead">${I18n.t("review.lead")}</p>
      </div>
    </header>
    ${stepper(detail)}
    <div class="plan-layout review-layout">
      <div class="plan-side">
        ${reportCard()}
        ${importCard()}
        ${detail ? detailCard(detail, plan) : ""}
      </div>
      <div class="plan-side">${historyCard(history)}</div>
    </div>`;

  const rerender = () => render(root, ctx);
  const layout = root.querySelector(".review-layout");

  async function refreshImpact() {
    const slot = root.querySelector(".impact-slot");
    if (!slot || !detail) return;
    const run = ++impactRun; // ignore answers that arrive after a newer request
    if (!selection.keys.size) { impact = null; slot.innerHTML = ""; return; }
    try {
      const result = await api.previewCheckin(detail.id, [...selection.keys]);
      if (run === impactRun) impact = result;
    } catch (error) {
      if (run === impactRun) impact = { error: error.message };
    }
    if (run === impactRun) slot.innerHTML = impactHtml();
  }

  layout.addEventListener("input", (event) => {
    if (event.target.dataset.field === "response") draftResponse = event.target.value;
  });

  layout.addEventListener("change", (event) => {
    const key = event.target.dataset.key;
    if (key === undefined || !detail) return;
    if (event.target.checked) selection.keys.add(key);
    else selection.keys.delete(key);
    const button = root.querySelector('[data-do="apply"]');
    button.disabled = !selection.keys.size;
    button.querySelector("span").textContent = applyLabel(detail);
    clearTimeout(impactTimer);
    impactTimer = setTimeout(refreshImpact, 200);
  });

  layout.addEventListener("click", async (event) => {
    const open = event.target.closest("[data-open]");
    if (open) {
      selectedId = Number(open.dataset.open);
      await rerender();
      root.querySelector(".detail-title")?.focus();
      return;
    }
    const button = event.target.closest("[data-do]");
    if (!button) return;
    const action = button.dataset.do;
    if (action !== "reject") armedReject = false;

    if (action === "generate") {
      button.disabled = true;
      try {
        const report = await api.createReport(I18n.language);
        lastReport = { ...report, copied: await copy(report.report) };
        selectedId = report.checkin_id;
      } catch (error) {
        button.disabled = false;
        return ctx.toast(error.message, { tone: "bad" });
      }
      return rerender();
    }
    if (action === "copy-report" || action === "copy-data") {
      const ok = await copy(action === "copy-data" ? lastReport.data : lastReport.report);
      return ctx.toast(ok ? I18n.t(action === "copy-data" ? "review.data_copied" : "review.copied_title")
        : I18n.t("review.copy_failed", { file: lastReport.file }), ok ? { icon: "clipboard-check" } : { tone: "warn" });
    }
    if (action === "import") {
      const text = draftResponse.trim();
      if (!text) return ctx.toast(I18n.t("review.empty"), { tone: "warn" });
      button.disabled = true;
      try {
        const result = await api.importResponse(text);
        selectedId = result.id;
        selection = null;
        draftResponse = "";
        ctx.toast(I18n.t("review.imported"));
      } catch (error) {
        button.disabled = false;
        return ctx.toast(error.message, { tone: "bad" });
      }
      await rerender();
      root.querySelector(".detail-title")?.focus();
      return;
    }
    if (action === "apply") {
      button.disabled = true;
      try {
        const result = await api.applyCheckin(detail.id, [...selection.keys]);
        await ctx.refreshPlan();
        ctx.toast(I18n.t("review.applied_toast", { version: result.version }));
      } catch (error) {
        button.disabled = false;
        root.querySelector(".form-error").innerHTML = `${icon("octagon-alert")}<span>${esc(error.message)}</span>`;
        return;
      }
      await rerender();
      root.querySelector(".detail-title")?.focus();
      return;
    }
    if (action === "reject") {
      if (!armedReject) {
        armedReject = true;
        button.classList.replace("btn-ghost", "btn-danger");
        button.textContent = I18n.t("review.reject_confirm");
        return;
      }
      armedReject = false;
      try {
        await api.rejectCheckin(detail.id);
        ctx.toast(I18n.t("review.rejected_toast"));
      } catch (error) {
        return ctx.toast(error.message, { tone: "bad" });
      }
      await rerender();
      root.querySelector(".detail-title")?.focus();
    }
  });

  if (detail?.state === "ready" && selection.keys.size && !impact) refreshImpact();
}
