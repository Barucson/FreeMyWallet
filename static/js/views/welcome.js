// First run: create a plan or try the app with sample data.
import { api } from "../api.js";
import { esc, monthLongHtml, addMonths, todayIso } from "../format.js";
import { icon } from "../icons.js";

// A still picture of what the dashboard will say, for the right-hand side.
function preview() {
  const month = addMonths(todayIso().slice(0, 7), 14);
  const rows = [["#4F82E8", 72], ["#D95A85", 38], ["#7E8E24", 100]];
  return `
    <div class="welcome-art" aria-hidden="true">
      <div class="preview-card">
        <span class="pill tone-good">${icon("circle-check")}${I18n.t("status.green")}</span>
        <p class="overline" style="margin-top:22px">${I18n.t("dashboard.free_in")}</p>
        <p class="preview-date">${monthLongHtml(month)}</p>
        <div class="progress"><span style="--p:46%"></span></div>
        <div class="preview-rows">
          ${rows.map(([c, p], i) => `
            <div class="preview-row"><span class="legend-swatch" style="--c:${c}"></span>
              <span style="width:110px" class="muted">${esc(I18n.t(`welcome.sample_debt_${i + 1}`))}</span>
              <div class="progress progress-thin"><span style="--p:${p}%;--bar:${c}"></span></div></div>`).join("")}
        </div>
      </div>
      <div class="preview-card">
        <div style="display:flex;align-items:center;gap:12px">
          <span class="row-icon tone-good">${icon("wallet")}</span>
          <span class="row-main"><span class="row-title">${I18n.t("dashboard.today_title")}</span>
            <span class="row-meta">${I18n.t("welcome.sample_today")}</span></span>
        </div>
      </div>
    </div>`;
}

export async function render(root, ctx) {
  root.innerHTML = `
    <section class="welcome">
      <div class="welcome-copy">
        <p class="overline">${icon("lock", { className: "icon-sm" })}${I18n.t("welcome.kicker")}</p>
        <h1 class="welcome-title">${I18n.t("welcome.title_html")}</h1>
        <p class="welcome-lead">${I18n.t("welcome.lead")}</p>
        <div class="welcome-actions">
          <a class="btn btn-primary btn-large" href="#/setup">${I18n.t("welcome.create")}${icon("arrow-right")}</a>
          <button type="button" class="btn btn-large" id="load-demo">${icon("sparkles")}${I18n.t("welcome.demo")}</button>
        </div>
        <a class="welcome-import" href="#/import">
          <span class="row-icon tone-good">${icon("bot")}</span>
          <span class="row-main"><span class="row-title">${I18n.t("welcome.import")}</span>
            <span class="row-meta">${I18n.t("welcome.import_hint")}</span></span>
          ${icon("arrow-right")}
        </a>
        <ul class="welcome-points">
          <li>${icon("mountain")}${I18n.t("welcome.point_date")}</li>
          <li>${icon("wallet")}${I18n.t("welcome.point_daily")}</li>
          <li>${icon("bot")}${I18n.t("welcome.point_ai")}</li>
          <li>${icon("shield-check")}${I18n.t("welcome.privacy")}</li>
        </ul>
        <p class="welcome-foot muted">${I18n.t("welcome.restore_lead")} <a href="#/settings">${I18n.t("welcome.restore")}</a></p>
      </div>
      ${preview()}
    </section>`;

  root.querySelector("#load-demo").addEventListener("click", async (event) => {
    event.currentTarget.disabled = true;
    await api.loadDemo(I18n.language);
    await ctx.refreshPlan();
    ctx.toast(I18n.t("demo.loaded"), { icon: "sparkles" });
    ctx.go("dashboard");
  });
}
