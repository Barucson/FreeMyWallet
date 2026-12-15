// Single-page app: a tiny hash router that renders one view at a time.
import { api } from "./api.js";
import * as dashboard from "./views/dashboard.js";
import * as add from "./views/add.js";
import * as plan from "./views/plan.js";
import * as planEdit from "./views/planedit.js";
import * as review from "./views/review.js";
import * as settings from "./views/settings.js";
import * as timeline from "./views/timeline.js";
import * as welcome from "./views/welcome.js";
import * as wizard from "./views/wizard.js";

const VIEWS = { dashboard, add, timeline, review, plan, "plan-edit": planEdit, settings, welcome, setup: wizard };
const NEEDS_PLAN = new Set(["dashboard", "add", "timeline", "review", "plan", "plan-edit"]);
// Sub-pages highlight their parent in the menu.
const NAV_PARENT = { "plan-edit": "plan" };

const root = document.getElementById("view");
const nav = document.getElementById("nav");
const banner = document.getElementById("demo-banner");
const toastEl = document.getElementById("toast");
let toastTimer;

const ctx = {
  info: null, // active plan info from /api/plan, or null when there is none
  go(route) {
    if (location.hash === `#/${route}`) render();
    else location.hash = `#/${route}`;
  },
  toast(message) {
    toastEl.textContent = message;
    toastEl.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.remove("show"), 2600);
  },
  async refreshPlan() {
    try {
      ctx.info = await api.plan();
    } catch (error) {
      if (error.status !== 404) throw error;
      ctx.info = null;
    }
    nav.hidden = !ctx.info;
    banner.hidden = !ctx.info?.is_demo;
  },
};

async function render() {
  let route = location.hash.replace(/^#\/?/, "") || "dashboard";
  if (!VIEWS[route]) route = "dashboard";
  if (NEEDS_PLAN.has(route) && !ctx.info) route = "welcome";
  nav.querySelectorAll("a").forEach((a) => {
    a.toggleAttribute("aria-current", a.dataset.route === (NAV_PARENT[route] || route));
  });
  root.className = `view view-${route}`;
  try {
    await VIEWS[route].render(root, ctx);
  } catch (error) {
    root.innerHTML = `<div class="card error-card"><p>${I18n.t("errors.load")}</p><p class="muted"></p></div>`;
    root.querySelector(".muted").textContent = error.message;
  }
}

async function start() {
  const select = document.getElementById("language");
  const lang = I18n.detect();
  select.value = lang;
  await I18n.load(lang);
  select.addEventListener("change", async () => {
    await I18n.load(select.value);
    render();
  });

  document.getElementById("demo-delete").addEventListener("click", async () => {
    await api.deleteDemo();
    await ctx.refreshPlan();
    ctx.toast(I18n.t("demo.deleted"));
    ctx.go(ctx.info ? "dashboard" : "welcome");
  });

  await ctx.refreshPlan();
  window.addEventListener("hashchange", render);
  render();
}

start();
