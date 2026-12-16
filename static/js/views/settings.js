// Settings: language, the active plan's currency / number format / status
// limits, JSON backup (export and import) and the sample data. Works without
// a plan too, so a fresh install can restore a backup.
import { api } from "../api.js";
import { esc, money } from "../format.js";

const CURRENCIES = ["BRL", "USD", "EUR"];
const LOCALES = [["pt-BR", "1.234,56"], ["en-US", "1,234.56"]];

let pending = null; // { name, data, summary } backup file chosen, waiting for confirmation
let pendingError = "";
let armed = null; // "import" | "demo": destructive button waiting for its second click

function dateTime(iso) {
  return new Intl.DateTimeFormat(I18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(iso));
}

function languageCard() {
  return `
    <section class="card">
      <h2 class="card-title">${I18n.t("settings.language")}</h2>
      <label class="field"><span class="field-label">${I18n.t("settings.language_label")}</span>
        <select data-setting="language">
          <option value="pt-BR" ${I18n.language === "pt-BR" ? "selected" : ""}>Português (Brasil)</option>
          <option value="en" ${I18n.language === "en" ? "selected" : ""}>English</option>
        </select>
      </label>
      <p class="hint">${I18n.t("settings.language_hint")}</p>
    </section>`;
}

function planCard(info) {
  const p = info.plan;
  const currencies = CURRENCIES.includes(p.currency) ? CURRENCIES : [...CURRENCIES, p.currency];
  const sample = money(123456, p);
  return `
    <section class="card">
      <h2 class="card-title">${I18n.t("settings.plan_title", { name: p.name })}</h2>
      <p class="muted small">${I18n.t("settings.plan_hint")}</p>
      <form class="settings-form" novalidate>
        <div class="grid-2">
          <label class="field"><span class="field-label">${I18n.t("wizard.currency")}</span>
            <select name="currency">${currencies.map((c) => `<option ${c === p.currency ? "selected" : ""}>${esc(c)}</option>`).join("")}</select>
          </label>
          <label class="field"><span class="field-label">${I18n.t("wizard.number_format")}</span>
            <select name="locale">${LOCALES.map(([value, label]) => `<option value="${value}" ${value === p.locale ? "selected" : ""}>${label}</option>`).join("")}</select>
          </label>
        </div>
        <p class="hint settings-sample">${I18n.t("settings.sample", { value: esc(sample) })}</p>
        <h3 class="sub-title">${I18n.t("settings.thresholds")}</h3>
        <div class="grid-2">
          <label class="field"><span class="field-label">${I18n.t("settings.red_delay")}</span>
            <input type="number" name="red_delay_months" min="0" max="24" step="1" value="${p.thresholds.red_delay_months}">
            <span class="hint">${I18n.t("settings.red_delay_hint")}</span>
          </label>
          <label class="field"><span class="field-label">${I18n.t("settings.pace_tolerance")}</span>
            <input type="number" name="pace_tolerance_pct" min="0" max="100" step="1" value="${p.thresholds.pace_tolerance_pct}">
            <span class="hint">${I18n.t("settings.pace_tolerance_hint")}</span>
          </label>
        </div>
        <p class="form-error" role="alert"></p>
        <button type="submit" class="btn btn-primary">${I18n.t("settings.save")}</button>
      </form>
    </section>`;
}

function backupCard() {
  const s = pending?.summary;
  return `
    <section class="card">
      <h2 class="card-title">${I18n.t("settings.backup")}</h2>
      <p class="muted small">${I18n.t("settings.backup_hint")}</p>
      <a class="btn" href="/api/backup" download>${I18n.t("settings.export")}</a>
      <h3 class="sub-title">${I18n.t("settings.import")}</h3>
      <p class="muted small">${I18n.t("settings.import_hint")}</p>
      <label class="file-pick">
        <span class="btn btn-small">${I18n.t("settings.choose_file")}</span>
        <span class="muted small">${esc(pending?.name || I18n.t("settings.no_file"))}</span>
        <input type="file" accept=".json,application/json" data-setting="file" class="sr-only">
      </label>
      ${pendingError ? `<p class="form-error" role="alert">${esc(pendingError)}</p>` : ""}
      ${s ? `
        <div class="notice notice-warn backup-summary" role="status">
          <p><strong>${esc(I18n.t("settings.file_summary", { date: s.date, plans: s.plans, transactions: s.transactions }))}</strong></p>
          <p class="small">${esc(s.names)}</p>
          <p class="small">${I18n.t("settings.import_warning")}</p>
        </div>
        <div class="row-actions">
          <button type="button" class="btn ${armed === "import" ? "btn-danger" : "btn-primary"}" data-do="import">
            ${I18n.t(armed === "import" ? "settings.import_confirm" : "settings.import_button")}</button>
          <button type="button" class="btn btn-ghost" data-do="cancel-import">${I18n.t("common.cancel")}</button>
        </div>` : ""}
    </section>`;
}

function demoCard(plans) {
  const demo = plans.filter((p) => p.is_demo);
  return `
    <section class="card">
      <h2 class="card-title">${I18n.t("settings.demo")}</h2>
      ${demo.length ? `
        <p class="muted small">${I18n.t("settings.demo_hint")}</p>
        <button type="button" class="btn ${armed === "demo" ? "btn-danger" : "btn-ghost danger-text"}" data-do="demo">
          ${I18n.t(armed === "demo" ? "common.confirm_delete" : "demo.delete")}</button>`
        : `<p class="muted small">${I18n.t("settings.no_demo")}</p>`}
    </section>`;
}

function summarize(data) {
  if (data?.format !== "freemywallet-backup" || !Array.isArray(data.plans)) return null;
  return {
    date: data.exported_at ? dateTime(data.exported_at) : "?",
    plans: data.plans.length,
    transactions: Array.isArray(data.transactions) ? data.transactions.length : 0,
    names: data.plans.map((p) => p.name).join(", "),
  };
}

export async function render(root, ctx) {
  const plans = await api.plans();
  root.innerHTML = `
    <div class="page-head"><h1>${I18n.t("settings.title")}</h1></div>
    <div class="plan-layout settings-layout">
      <div class="plan-side">
        ${ctx.info ? planCard(ctx.info) : ""}
        ${backupCard()}
      </div>
      <div class="plan-side">
        ${languageCard()}
        ${demoCard(plans)}
      </div>
    </div>`;

  const rerender = () => render(root, ctx);
  const layout = root.querySelector(".settings-layout");

  layout.addEventListener("change", async (event) => {
    const setting = event.target.dataset.setting;
    if (setting === "language") {
      // The header select owns the language switch; keep both in step.
      const header = document.getElementById("language");
      header.value = event.target.value;
      header.dispatchEvent(new Event("change"));
      return;
    }
    if (setting === "file") {
      const file = event.target.files[0];
      armed = null;
      pending = null;
      pendingError = "";
      if (file) {
        try {
          const data = JSON.parse(await file.text());
          const summary = summarize(data);
          if (!summary) throw new Error();
          pending = { name: file.name, data, summary };
        } catch {
          pendingError = I18n.t("settings.not_a_backup");
        }
      }
      await rerender();
      root.querySelector('[data-do="import"]')?.focus();
    }
    if (["locale", "currency"].includes(event.target.name)) {
      const plan = { locale: layout.querySelector('[name="locale"]').value, currency: layout.querySelector('[name="currency"]').value };
      layout.querySelector(".settings-sample").innerHTML = I18n.t("settings.sample", { value: esc(money(123456, plan)) });
    }
  });

  layout.querySelector(".settings-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const f = event.target;
    const errorEl = f.querySelector(".form-error");
    const red = Number(f.red_delay_months.value);
    const pace = Number(f.pace_tolerance_pct.value);
    if (!Number.isInteger(red) || red < 0 || red > 24 || f.red_delay_months.value === "") {
      errorEl.textContent = I18n.t("settings.errors.red_delay");
      return f.red_delay_months.focus();
    }
    if (!Number.isInteger(pace) || pace < 0 || pace > 100 || f.pace_tolerance_pct.value === "") {
      errorEl.textContent = I18n.t("settings.errors.pace");
      return f.pace_tolerance_pct.focus();
    }
    try {
      const result = await api.saveSettings({
        currency: f.currency.value, locale: f.locale.value, red_delay_months: red, pace_tolerance_pct: pace,
        base_version: ctx.info.version,
      });
      await ctx.refreshPlan();
      ctx.toast(I18n.t(result.changed ? "settings.saved" : "settings.unchanged", { version: result.version }));
    } catch (error) {
      errorEl.textContent = error.message;
      return;
    }
    rerender();
  });

  layout.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-do]");
    if (!button) return;
    const action = button.dataset.do;
    if (action === "cancel-import") {
      pending = null; armed = null;
      return rerender();
    }
    if (armed !== action) {
      armed = action;
      await rerender();
      return root.querySelector(`[data-do="${action}"]`)?.focus();
    }
    armed = null;
    if (action === "import") {
      try {
        const result = await api.importBackup(pending.data);
        pending = null;
        await ctx.refreshPlan();
        ctx.toast(I18n.t("settings.imported", { plans: result.plans, transactions: result.transactions }));
        return ctx.go(result.has_plan ? "dashboard" : "welcome");
      } catch (error) {
        pendingError = error.message;
        return rerender();
      }
    }
    if (action === "demo") {
      await api.deleteDemo();
      await ctx.refreshPlan();
      ctx.toast(I18n.t("demo.deleted"));
      return ctx.info ? rerender() : ctx.go("welcome");
    }
  });
}
