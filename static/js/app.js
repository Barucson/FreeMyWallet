// Single-page app: a tiny hash router that renders one view at a time, plus
// the shell around it (menu, theme, language, toasts, keyboard shortcuts).
import { api } from "./api.js";
import { icon } from "./icons.js";
import * as dashboard from "./views/dashboard.js";
import * as add from "./views/add.js";
import * as plan from "./views/plan.js";
import * as planEdit from "./views/planedit.js";
import * as planImport from "./views/planimport.js";
import * as review from "./views/review.js";
import * as settings from "./views/settings.js";
import * as timeline from "./views/timeline.js";
import * as welcome from "./views/welcome.js";
import * as wizard from "./views/wizard.js";

const VIEWS = { dashboard, add, timeline, review, plan, "plan-edit": planEdit, settings, welcome, setup: wizard, import: planImport };
const NEEDS_PLAN = new Set(["dashboard", "add", "timeline", "review", "plan", "plan-edit"]);
// Sub-pages highlight their parent in the menu.
const NAV_PARENT = { "plan-edit": "plan", setup: "plan", import: "plan" };
// "g" then a letter jumps to a screen.
const GO_KEYS = { d: "dashboard", a: "add", t: "timeline", r: "review", p: "plan", s: "settings" };
const THEME_ICON = { system: "monitor", light: "sun", dark: "moon" };

const root = document.getElementById("view");
const banner = document.getElementById("demo-banner");
const toastsEl = document.getElementById("toasts");
let route = null;
let renderRun = 0;

const ctx = {
  info: null, // active plan info from /api/plan, or null when there is none
  get route() { return route; },
  go(target) {
    if (location.hash === `#/${target}`) render();
    else location.hash = `#/${target}`;
  },
  // toast("Saved") or toast("Saved", { tone: "good", action: { label, run } }).
  toast(message, { tone = "good", icon: glyph, action = null, duration } = {}) {
    const el = document.createElement("div");
    el.className = `toast tone-${tone}`;
    const glyphName = glyph || { good: "circle-check", warn: "triangle-alert", bad: "octagon-alert" }[tone] || "info";
    el.innerHTML = `${icon(glyphName)}<span class="toast-text"></span>`;
    el.querySelector(".toast-text").textContent = message;
    let timer;
    const close = () => {
      clearTimeout(timer);
      el.classList.add("leaving");
      setTimeout(() => el.remove(), 220);
    };
    if (action) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn btn-small btn-ghost";
      button.innerHTML = `${icon("undo-2")}<span></span>`;
      button.querySelector("span").textContent = action.label;
      button.addEventListener("click", async () => {
        button.disabled = true;
        close();
        await action.run();
      });
      el.append(button);
      // Hovering or focusing the toast keeps it open.
      el.addEventListener("mouseenter", () => clearTimeout(timer));
      el.addEventListener("focusin", () => clearTimeout(timer));
      el.addEventListener("mouseleave", () => { timer = setTimeout(close, 2500); });
    }
    while (toastsEl.children.length >= 3) toastsEl.firstElementChild.remove();
    toastsEl.append(el);
    timer = setTimeout(close, duration ?? (action ? 6000 : 3200));
  },
  async refreshPlan() {
    try {
      ctx.info = await api.plan();
    } catch (error) {
      if (error.status !== 404) throw error;
      ctx.info = null;
    }
    document.body.classList.toggle("no-plan", !ctx.info);
    banner.hidden = !ctx.info?.is_demo;
  },
};

function skeleton() {
  return `<div class="skeleton" aria-hidden="true">
    <div class="skeleton-block" style="height:56px;max-width:420px;border:0;background:transparent"></div>
    <div class="skeleton-block" style="height:240px"></div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:16px">
      <div class="skeleton-block" style="height:200px"></div><div class="skeleton-block" style="height:200px"></div>
    </div></div>`;
}

async function render() {
  const run = ++renderRun;
  let next = location.hash.replace(/^#\/?/, "") || "dashboard";
  if (!VIEWS[next]) next = "dashboard";
  if (NEEDS_PLAN.has(next) && !ctx.info) next = "welcome";
  const changed = next !== route;
  route = next;
  document.querySelectorAll("[data-route]").forEach((a) => {
    a.toggleAttribute("aria-current", a.dataset.route === (NAV_PARENT[route] || route));
    if (a.hasAttribute("aria-current")) a.setAttribute("aria-current", "page");
  });
  document.title = route === "welcome" ? "FreeMyWallet" : `${I18n.t(`nav.${route}`)} · FreeMyWallet`;
  root.className = `view view-${route}`;
  // A slow screen shows a skeleton instead of a blank page.
  const slow = changed ? setTimeout(() => { if (run === renderRun) root.innerHTML = skeleton(); }, 180) : null;
  try {
    await VIEWS[route].render(root, ctx);
  } catch (error) {
    if (run !== renderRun) return;
    root.innerHTML = `
      <div class="card error-card"><div class="empty">
        <span class="empty-icon">${icon("octagon-alert")}</span>
        <p class="empty-title">${I18n.t("errors.load")}</p>
        <p class="empty-text"></p>
        <button type="button" class="btn" data-retry>${icon("rotate-ccw")}${I18n.t("common.retry")}</button>
      </div></div>`;
    root.querySelector(".empty-text").textContent = error.message;
    root.querySelector("[data-retry]").addEventListener("click", () => render());
  } finally {
    clearTimeout(slow);
  }
  if (changed && run === renderRun) {
    window.scrollTo(0, 0);
    // Move focus to the new screen for keyboard and screen reader users,
    // unless the view already put it on a field.
    if (!root.contains(document.activeElement) || document.activeElement === root) root.focus({ preventScroll: true });
  }
}

function paintThemeToggles() {
  const choice = Theme.choice();
  const label = I18n.t("theme.toggle", { theme: I18n.t(`theme.${choice}`) });
  document.querySelectorAll("[data-theme-toggle]").forEach((button) => {
    button.innerHTML = icon(THEME_ICON[choice]);
    button.setAttribute("aria-label", label);
    button.title = label;
  });
}

function typing(target) {
  return target.closest("input, textarea, select, [contenteditable]") !== null;
}

function shortcuts() {
  let pendingG = 0;
  document.addEventListener("keydown", (event) => {
    if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey || typing(event.target)) return;
    if (!ctx.info) return;
    const key = event.key.toLowerCase();
    if (Date.now() - pendingG < 1200 && GO_KEYS[key]) {
      pendingG = 0;
      event.preventDefault();
      return ctx.go(GO_KEYS[key]);
    }
    if (key === "g") {
      pendingG = Date.now();
      return;
    }
    if (key === "n" || key === "+") {
      event.preventDefault();
      ctx.go("add");
    }
  });
}

async function start() {
  const select = document.getElementById("language");
  const lang = I18n.detect();
  select.value = lang;
  await I18n.load(lang);
  paintThemeToggles();
  select.addEventListener("change", async () => {
    await I18n.load(select.value);
    paintThemeToggles();
    render();
  });

  document.querySelectorAll("[data-theme-toggle]").forEach((button) => {
    button.addEventListener("click", () => {
      Theme.set(Theme.next());
      paintThemeToggles();
      ctx.toast(I18n.t("theme.now", { theme: I18n.t(`theme.${Theme.choice()}`) }), { icon: THEME_ICON[Theme.choice()] });
    });
  });
  // Charts read their colours when drawn: redraw the screen on a theme switch.
  document.addEventListener("themechange", () => {
    paintThemeToggles();
    render();
  });

  document.getElementById("demo-delete").addEventListener("click", async () => {
    await api.deleteDemo();
    await ctx.refreshPlan();
    ctx.toast(I18n.t("demo.deleted"));
    ctx.go(ctx.info ? "dashboard" : "welcome");
  });

  shortcuts();
  await ctx.refreshPlan();
  window.addEventListener("hashchange", render);
  render();
}

start();
