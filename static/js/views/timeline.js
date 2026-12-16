// Timeline: the baseline against what happened and what is projected, month
// by month, as two charts plus the table they are drawn from.
import { api } from "../api.js";
import { esc, money, monthLabel, monthLong, seriesColor, signedMoney } from "../format.js";
import { icon } from "../icons.js";

let charts = [];
let chartLib = null;

// Chart.js is vendored (static/vendor) and loaded only when this screen opens.
function loadChartJs() {
  chartLib ??= new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "/static/vendor/chart.umd.min.js";
    script.onload = () => resolve(window.Chart);
    script.onerror = () => { chartLib = null; reject(new Error(I18n.t("timeline.chart_error"))); };
    document.head.append(script);
  });
  return chartLib;
}

function css(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function compactMoney(cents, plan) {
  return new Intl.NumberFormat(plan.locale, { style: "currency", currency: plan.currency, notation: "compact", maximumFractionDigits: 1 })
    .format(cents / 100);
}

// A vertical dashed rule on the current month, labelled "today".
const todayMarker = {
  id: "todayMarker",
  afterDatasetsDraw(chart, _args, options) {
    const index = options.index;
    if (index === undefined || index < 0) return;
    const x = chart.scales.x.getPixelForValue(index);
    const { top, bottom, left, right } = chart.chartArea;
    const g = chart.ctx;
    g.save();
    g.strokeStyle = options.color;
    g.setLineDash([3, 4]);
    g.lineWidth = 1;
    g.beginPath();
    g.moveTo(x, top);
    g.lineTo(x, bottom);
    g.stroke();
    g.setLineDash([]);
    g.fillStyle = options.textColor;
    g.font = `600 11px ${options.font}`;
    // Near an edge, anchor the label inwards so it does not run off the plot.
    g.textAlign = x - left < 30 ? "left" : right - x < 30 ? "right" : "center";
    g.fillText(options.label.toUpperCase(), x + (g.textAlign === "left" ? 4 : g.textAlign === "right" ? -4 : 0), top - 8);
    g.restore();
  },
};

// The debt-free point: an accent dot on the axis with "Free!" above it.
const freeMarker = {
  id: "freeMarker",
  afterDatasetsDraw(chart, _args, options) {
    const index = options.index;
    if (index === undefined || index < 0) return;
    const x = chart.scales.x.getPixelForValue(index);
    const y = chart.scales.y.getPixelForValue(0);
    const g = chart.ctx;
    g.save();
    g.fillStyle = options.surface;
    g.beginPath();
    g.arc(x, y, 8, 0, Math.PI * 2);
    g.fill();
    g.strokeStyle = options.color;
    g.lineWidth = 3;
    g.beginPath();
    g.arc(x, y, 5.5, -Math.PI * 0.35, Math.PI * 1.55);
    g.stroke();
    g.fillStyle = options.color;
    g.font = `600 12px ${options.font}`;
    const right = chart.chartArea.right;
    g.textAlign = right - x < 40 ? "right" : "center";
    g.fillText(options.label, x + (g.textAlign === "right" ? 6 : 0), y - 16);
    g.restore();
  },
};

function kindLabel(kind) {
  return I18n.t(`timeline.kinds.${kind}`);
}

function headline(data, plan) {
  const late = data.payoff_month && data.baseline_payoff && data.payoff_month > data.baseline_payoff;
  const early = data.payoff_month && data.baseline_payoff && data.payoff_month < data.baseline_payoff;
  const now = data.months.find((m) => m.month === data.current_month);
  return `
    <div class="stats" style="margin-bottom:16px">
      <div class="stat"><span class="stat-label">${I18n.t("timeline.projected_payoff")}</span>
        <span class="stat-value">${data.payoff_month ? monthLabel(data.payoff_month) : I18n.t("dashboard.never")}</span>
        ${late ? `<span class="stat-note"><span class="tag tag-warn">${icon("hourglass")}${I18n.t("timeline.behind")}</span></span>`
          : early ? `<span class="stat-note"><span class="tag tag-good">${icon("rocket")}${I18n.t("timeline.ahead")}</span></span>` : ""}</div>
      <div class="stat"><span class="stat-label">${I18n.t("timeline.baseline_payoff")}</span>
        <span class="stat-value">${monthLabel(data.baseline_payoff)}</span></div>
      <div class="stat"><span class="stat-label">${I18n.t("timeline.debt_now")}</span>
        <span class="stat-value">${money(now?.remaining ?? 0, plan)}</span></div>
    </div>`;
}

function differenceOf(m) {
  return m.baseline_remaining === null ? null : m.baseline_remaining - m.remaining;
}

function table(data, plan) {
  const debts = data.debts;
  return `
    <div class="table-wrap timeline-table-wrap" tabindex="0" role="region" aria-label="${esc(I18n.t("timeline.table"))}">
      <table class="table timeline-table">
        <thead><tr>
          <th>${I18n.t("common.month")}</th>
          ${debts.map((d, i) => `<th class="num"><span class="swatch" style="--c:${seriesColor(i)}"></span>${esc(d.name)}</th>`).join("")}
          <th class="num">${I18n.t("timeline.paid")}</th>
          <th class="num">${I18n.t("timeline.planned_paid")}</th>
          <th class="num">${I18n.t("timeline.remaining")}</th>
          <th class="num">${I18n.t("timeline.baseline_remaining")}</th>
          <th class="num">${I18n.t("timeline.difference")}</th>
        </tr></thead>
        <tbody>
          ${data.months.map((m) => {
            const diff = differenceOf(m);
            return `<tr class="row-${m.kind}">
              <td>${monthLabel(m.month)} ${m.kind === "current" ? `<span class="tag tag-accent">${kindLabel(m.kind)}</span>` : ""}
                ${m.deficit ? `<span class="tag tag-warn" title="${esc(I18n.t("timeline.deficit_of", { value: money(m.deficit, plan) }))}">${I18n.t("timeline.deficit")}</span>` : ""}</td>
              ${debts.map((d) => `<td class="num">${m.paid_by_debt[d.id] ? money(m.paid_by_debt[d.id], plan) : `<span class="faint">—</span>`}</td>`).join("")}
              <td class="num">${money(m.paid, plan)}</td>
              <td class="num faint">${m.baseline_remaining === null ? "—" : money(m.baseline_paid, plan)}</td>
              <td class="num">${money(m.remaining, plan)}</td>
              <td class="num faint">${m.baseline_remaining === null ? "—" : money(m.baseline_remaining, plan)}</td>
              <td class="num ${diff > 0 ? "positive" : diff < 0 ? "negative" : ""}">${diff === null ? "—" : signedMoney(diff, plan)}</td>
            </tr>`;
          }).join("")}
        </tbody>
      </table>
    </div>
    <div class="month-cards">
      ${data.months.map((m) => {
        const diff = differenceOf(m);
        return `
          <details class="month-card">
            <summary>
              <span>${monthLabel(m.month)} ${m.kind === "current" ? `<span class="tag tag-accent">${kindLabel(m.kind)}</span>` : m.kind === "projected" ? `<span class="tag">${kindLabel(m.kind)}</span>` : ""}</span>
              <span class="row-end"><span class="row-amount">${money(m.remaining, plan)}</span>${icon("chevron-down")}</span>
            </summary>
            <dl>
              ${data.debts.map((d, i) => `<dt><span class="swatch" style="--c:${seriesColor(i)}"></span>${esc(d.name)}</dt><dd>${m.paid_by_debt[d.id] ? money(m.paid_by_debt[d.id], plan) : "—"}</dd>`).join("")}
              <dt>${I18n.t("timeline.paid")}</dt><dd>${money(m.paid, plan)}</dd>
              <dt>${I18n.t("timeline.baseline_remaining")}</dt><dd>${m.baseline_remaining === null ? "—" : money(m.baseline_remaining, plan)}</dd>
              <dt>${I18n.t("timeline.difference")}</dt><dd class="${diff > 0 ? "positive" : diff < 0 ? "negative" : ""}">${diff === null ? "—" : signedMoney(diff, plan)}</dd>
            </dl>
          </details>`;
      }).join("")}
    </div>
    <p class="hint" style="margin-top:14px">${I18n.t("timeline.difference_hint")}</p>`;
}

function drawCharts(Chart, root, data, plan) {
  charts.forEach((c) => c.destroy());
  charts = [];
  const labels = data.months.map((m) => monthLabel(m.month));
  const currentIndex = data.months.findIndex((m) => m.month === data.current_month);
  const freeIndex = data.payoff_month ? data.months.findIndex((m) => m.month === data.payoff_month) : -1;
  const text = css("--text");
  const muted = css("--text-3");
  const grid = css("--border");
  const surface = css("--surface");
  const accent = css("--accent");
  const font = getComputedStyle(document.body).fontFamily;
  const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;

  Chart.defaults.color = muted;
  Chart.defaults.font.family = font;
  Chart.defaults.font.size = 12;
  Chart.defaults.borderColor = grid;

  const tooltip = {
    backgroundColor: css("--elevated"),
    borderColor: css("--border-strong"),
    borderWidth: 1,
    titleColor: text,
    bodyColor: css("--text-2"),
    titleFont: { weight: "600" },
    padding: 12,
    cornerRadius: 10,
    boxPadding: 4,
    usePointStyle: true,
    callbacks: { label: (item) => ` ${item.dataset.label}: ${money(item.raw ?? 0, plan)}` },
  };
  const yAxis = {
    beginAtZero: true,
    grid: { color: grid, drawTicks: false },
    border: { display: false },
    ticks: { callback: (value) => compactMoney(value, plan), maxTicksLimit: 5, padding: 10 },
  };
  const xAxis = { grid: { display: false }, border: { color: grid }, ticks: { maxRotation: 0, autoSkipPadding: 16, padding: 8 } };
  const marker = { index: currentIndex, color: css("--border-strong"), textColor: muted, label: I18n.t("timeline.today"), font };
  const animation = reduceMotion ? false : { duration: 700, easing: "easeOutQuart" };

  // 1. Remaining debt: the baseline against actual + projected. The line is
  // dashed from the current month on, where it is a projection.
  const canvas = root.querySelector("#chart-remaining");
  const fill = (context) => {
    const { chart } = context;
    if (!chart.chartArea) return "transparent";
    const g = chart.ctx.createLinearGradient(0, chart.chartArea.top, 0, chart.chartArea.bottom);
    g.addColorStop(0, `${accent}3d`);
    g.addColorStop(1, `${accent}00`);
    return g;
  };
  charts.push(new Chart(canvas, {
    type: "line",
    data: {
      labels,
      datasets: [
        {
          label: I18n.t("timeline.series_real"),
          data: data.months.map((m) => m.remaining),
          borderColor: accent,
          backgroundColor: fill,
          fill: "origin",
          borderWidth: 2.5,
          pointRadius: 0,
          pointHoverRadius: 6,
          pointHoverBackgroundColor: accent,
          pointHoverBorderColor: surface,
          pointHoverBorderWidth: 3,
          tension: 0.3,
          segment: { borderDash: (ctx) => (ctx.p0DataIndex >= currentIndex ? [6, 5] : undefined) },
        },
        {
          label: I18n.t("timeline.series_baseline"),
          data: data.months.map((m) => m.baseline_remaining),
          borderColor: muted,
          backgroundColor: muted,
          borderWidth: 1.5,
          borderDash: [2, 4],
          pointRadius: 0,
          pointHoverRadius: 5,
          pointHoverBorderColor: surface,
          pointHoverBorderWidth: 2,
          tension: 0.3,
          spanGaps: false,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation,
      interaction: { mode: "index", intersect: false },
      layout: { padding: { top: 26, right: 8 } },
      scales: { x: xAxis, y: yAxis },
      plugins: {
        legend: { display: false },
        tooltip,
        todayMarker: marker,
        freeMarker: { index: freeIndex, color: accent, surface, label: I18n.t("timeline.free_marker"), font },
      },
    },
    plugins: [todayMarker, freeMarker],
  }));

  // 2. Payments per month, stacked by debt. Each debt keeps its colour (by
  // its place in the plan); projected months are drawn lighter.
  const alpha = (hex, projected) => (projected ? `${hex}66` : hex);
  charts.push(new Chart(root.querySelector("#chart-payments"), {
    type: "bar",
    data: {
      labels,
      datasets: data.debts.map((d, i) => {
        const color = seriesColor(i);
        return {
          label: d.name,
          data: data.months.map((m) => m.paid_by_debt[d.id] || 0),
          backgroundColor: data.months.map((m) => alpha(color, m.kind === "projected")),
          hoverBackgroundColor: color,
          borderColor: surface,
          borderWidth: { top: 2 },
          borderSkipped: "bottom",
          borderRadius: 4,
          maxBarThickness: 34,
        };
      }),
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation,
      interaction: { mode: "index", intersect: false },
      layout: { padding: { top: 26 } },
      scales: { x: { ...xAxis, stacked: true }, y: { ...yAxis, stacked: true } },
      plugins: {
        legend: { display: false },
        tooltip: { ...tooltip, filter: (item) => item.raw > 0 },
        todayMarker: marker,
      },
    },
    plugins: [todayMarker],
  }));
}

export async function render(root, ctx) {
  const plan = ctx.info.plan;
  const [data, Chart] = await Promise.all([api.timeline(), loadChartJs()]);
  const accent = "var(--accent)";
  root.innerHTML = `
    <header class="page-head">
      <div>
        <p class="overline">${esc(plan.name)}</p>
        <h1 class="page-title">${I18n.t("timeline.title")}</h1>
        <p class="page-lead">${I18n.t("timeline.lead")}</p>
      </div>
    </header>
    ${data.debts.length ? `
      ${headline(data, plan)}
      <section class="card chart-card">
        <div class="card-head">
          <div>
            <h2 class="card-title">${I18n.t("timeline.remaining_title")}</h2>
            <p class="card-sub">${data.payoff_month ? esc(I18n.t("timeline.remaining_sub", { month: monthLong(data.payoff_month) })) : I18n.t("dashboard.never")}</p>
          </div>
          <div class="chart-legend" aria-hidden="true">
            <span class="legend-item"><span class="legend-line" style="--c:${accent}"></span>${I18n.t("timeline.legend_real")}</span>
            <span class="legend-item"><span class="legend-line dashed" style="--c:${accent}"></span>${I18n.t("timeline.legend_projected")}</span>
            <span class="legend-item"><span class="legend-line dotted" style="--c:var(--text-3)"></span>${I18n.t("timeline.series_baseline")}</span>
          </div>
        </div>
        <div class="chart-box"><canvas id="chart-remaining" role="img" aria-label="${esc(I18n.t("timeline.remaining_aria", { month: monthLabel(data.payoff_month) }))}"></canvas></div>
      </section>
      <section class="card chart-card">
        <div class="card-head">
          <div>
            <h2 class="card-title">${I18n.t("timeline.payments_title")}</h2>
            <p class="card-sub">${I18n.t("timeline.payments_hint")}</p>
          </div>
          <div class="chart-legend" aria-hidden="true">
            ${data.debts.map((d, i) => `<span class="legend-item"><span class="legend-swatch" style="--c:${seriesColor(i)}"></span>${esc(d.name)}</span>`).join("")}
          </div>
        </div>
        <div class="chart-box"><canvas id="chart-payments" role="img" aria-label="${esc(I18n.t("timeline.payments_title"))}"></canvas></div>
      </section>
      <section class="card">
        <div class="card-head"><h2 class="card-title">${icon("calendar")}${I18n.t("timeline.table")}</h2></div>
        ${table(data, plan)}
        ${data.truncated ? `<div class="notice notice-warn" style="margin-top:14px">${icon("info")}<span>${I18n.t("timeline.truncated")}</span></div>` : ""}
      </section>` : `
      <section class="card"><div class="empty">
        <span class="empty-icon">${icon("party-popper")}</span>
        <p class="empty-title">${I18n.t("wizard.r_no_debts")}</p>
        <p class="empty-text">${I18n.t("timeline.empty_hint")}</p>
        <a class="btn" href="#/plan-edit">${icon("pencil")}${I18n.t("plan.edit")}</a>
      </div></section>`}`;
  if (data.debts.length) drawCharts(Chart, root, data, plan);
}
