// First run: create a plan or try the app with sample data.
import { api } from "../api.js";

export async function render(root, ctx) {
  root.innerHTML = `
    <section class="welcome">
      <h1>${I18n.t("welcome.title")}</h1>
      <p class="lead">${I18n.t("welcome.lead")}</p>
      <div class="welcome-actions">
        <a class="btn btn-primary btn-large" href="#/setup">${I18n.t("welcome.create")}</a>
        <button type="button" class="btn btn-large" id="load-demo">${I18n.t("welcome.demo")}</button>
      </div>
      <p class="muted small">${I18n.t("welcome.demo_hint")}</p>
      <p class="muted small">${I18n.t("welcome.privacy")}</p>
      <p class="muted small"><a href="#/settings">${I18n.t("welcome.restore")}</a></p>
    </section>`;

  root.querySelector("#load-demo").addEventListener("click", async (event) => {
    event.currentTarget.disabled = true;
    await api.loadDemo(I18n.language);
    await ctx.refreshPlan();
    ctx.toast(I18n.t("demo.loaded"));
    ctx.go("dashboard");
  });
}
