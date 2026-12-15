// Timeline: the baseline against what happened and what is projected, month
// by month, as two charts plus the table they are drawn from.
import { api } from "../api.js";
import { esc, money, monthLabel, SERIES } from "../format.js";

const BASELINE_COLOR = "#8b8b98"; // neutral reference line (the --muted ink)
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

// A vertical line marking the current month.
const todayMarker = {
  id: "todayMarker",
  afterDatasetsDraw(chart, _args, options) {
    const index = options.index;
    if (index === undefined || index < 0) return;
    const x = chart.scales.x.getPixelForValue(index);
    const { top, bottom } = chart.chartArea;
    const g = chart.ctx;
    g.save();
    g.strokeStyle = options.color;
    g.setLineDash([3, 3]);
    g.lineWidth = 1;
    g.beginPath();
    g.moveTo(x, top);
    g.lineTo(x, bottom);
    g.stroke();
    g.setLineDash([]);
    g.fillStyle = options.textColor;
    g.font = "12px system-ui, sans-serif";
    // Near an edge, anchor the label inwards so it does not run off the plot.
    const { left, right } = chart.chartArea;
    g.textAlign = x - left < 24 ? "left" : right - x < 24 ? "right" : "center";
    g.fillText(options.label, x + (g.textAlign === "left" ? 4 : g.textAlign === "right" ? -4 : 0), top - 6);
    g.restore();
  },
};

function kindLabel(kind) {
  return I18n.t(`timeline.kinds.${kind}`);
}

function headline(data, plan) {
  const late = data.payoff_month && data.baseline_payoff && data.payoff_month > data.baseline_payoff;
  const early = data.payoff_month && data.baseline_payoff && data.payoff_month < data.baseline_payoff;
  return `
    <div class="stats stats-3">
      <div class="stat"><span class="stat-label">${I18n.t("timeline.projected_payoff")}</span>
        <strong>${data.payoff_month ? monthLabel(data.payoff_month) : I18n.t("dashboard.never")}</strong></div>
      <div class="stat"><span class="stat-label">${I18n.t("timeline.baseline_payoff")}</span>
        <strong>${monthLabel(data.baseline_payoff)}</strong></div>
      <div class="stat"><span class="stat-label">${I18n.t("timeline.debt_now")}</span>
        <strong>${money(data.months.find((m) => m.month === data.current_month)?.remaining ?? 0, plan)}</strong>
        ${late ? `<span class="hint">${I18n.t("timeline.behind")}</span>` : early ? `<span class="hint">${I18n.t("timeline.ahead")}</span>` : ""}</div>
    </div>`;
}

function table(data, plan) {
  const debts = data.debts;
  return `
    <div class="table-wrap" tabindex="0" role="region" aria-label="${esc(I18n.t("timeline.table"))}">
      <table class="table timeline-table">
        <thead><tr>
          <th>${I18n.t("common.month")}</th>
          ${debts.map((d, i) => `<th class="num"><span class="swatch" style="background:${SERIES[i % SERIES.length]}"></span>${esc(d.name)}</th>`).join("")}
          <th class="num">${I18n.t("timeline.paid")}</th>
          <th class="num">${I18n.t("timeline.planned_paid")}</th>
          <th class="num">${I18n.t("timeline.remaining")}</th>
          <th class="num">${I18n.t("timeline.baseline_remaining")}</th>
          <th class="num">${I18n.t("timeline.difference")}</th>
        </tr></thead>
        <tbody>
          ${data.months.map((m) => {
            const diff = m.baseline_remaining === null ? null : m.baseline_remaining - m.remaining;
            return `<tr class="row-${m.kind}">
              <td>${monthLabel(m.month)} <span class="tag ${m.kind === "current" ? "tag-accent" : ""}">${kindLabel(m.kind)}</span>
                ${m.deficit ? `<span class="tag tag-warn" title="${esc(I18n.t("timeline.deficit_of", { value: money(m.deficit, plan) }))}">${I18n.t("timeline.deficit")}</span>` : ""}</td>
              ${debts.map((d) => `<td class="num">${m.paid_by_debt[d.id] ? money(m.paid_by_debt[d.id], plan) : `<span class="muted">—</span>`}</td>`).join("")}
              <td class="num">${money(m.paid, plan)}</td>
              <td class="num muted">${m.baseline_remaining === null ? "—" : money(m.baseline_paid, plan)}</td>
              <td class="num">${money(m.remaining, plan)}</td>
              <td class="num muted">${m.baseline_remaining === null ? "—" : money(m.baseline_remaining, plan)}</td>
              <td class="num ${diff > 0 ? "positive" : diff < 0 ? "negative" : ""}">${diff === null ? "—" : diff === 0 ? money(0, plan) : `${diff > 0 ? "+" : "−"}${money(Math.abs(diff), plan)}`}</td>
            </tr>`;
          }).join("")}
        </tbody>
      </table>
    </div>
    <p class="muted small">${I18n.t("timeline.difference_hint")}</p>`;
}

function drawCharts(Chart, root, data, plan) {
  charts.forEach((c) => c.destroy());
  charts = [];
  const labels = data.months.map((m) => monthLabel(m.month));
  const currentIndex = data.months.findIndex((m) => m.month === data.current_month);
  const text = css("--text");
  const muted = css("--muted");
  const grid = css("--border");
  const surface = css("--surface");
  const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;

  Chart.defaults.color = muted;
  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.borderColor = grid;

  const tooltip = {
    backgroundColor: css("--surface-2"),
    borderColor: css("--border-strong"),
    borderWidth: 1,
    titleColor: text,
    bodyColor: text,
    padding: 10,
    usePointStyle: true,
    callbacks: { label: (item) => ` ${item.dataset.label}: ${money(item.raw ?? 0, plan)}` },
  };
  const yAxis = {
    beginAtZero: true,
    grid: { color: grid },
    border: { display: false },
    ticks: { callback: (value) => compactMoney(value, plan), maxTicksLimit: 6 },
  };
  const xAxis = { grid: { display: false }, ticks: { maxRotation: 0, autoSkipPadding: 12 } };
  const marker = { index: currentIndex, color: css("--border-strong"), textColor: muted, label: I18n.t("timeline.today") };
  const legend = { labels: { color: text, usePointStyle: true, pointStyle: "rectRounded", boxWidth: 10, boxHeight: 10 } };

  // 1. Remaining debt: the baseline against actual + projected. The line is
  // dashed from the current month on, where it is a projection.
  charts.push(new Chart(root.querySelector("#chart-remaining"), {
    type: "line",
    data: {
      labels,
      datasets: [
        {
          label: I18n.t("timeline.series_real"),
          data: data.months.map((m) => m.remaining),
          borderColor: SERIES[0],
          backgroundColor: SERIES[0],
          borderWidth: 2,
          pointRadius: 0,
          pointHoverRadius: 5,
          pointHoverBorderColor: surface,
          pointHoverBorderWidth: 2,
          tension: 0.25,
          segment: { borderDash: (ctx) => (ctx.p0DataIndex >= currentIndex ? [6, 4] : undefined) },
        },
        {
          label: I18n.t("timeline.series_baseline"),
          data: data.months.map((m) => m.baseline_remaining),
          borderColor: BASELINE_COLOR,
          backgroundColor: BASELINE_COLOR,
          borderWidth: 2,
          borderDash: [2, 3],
          pointRadius: 0,
          pointHoverRadius: 5,
          pointHoverBorderColor: surface,
          pointHoverBorderWidth: 2,
          tension: 0.25,
          spanGaps: false,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: reduceMotion ? false : { duration: 500 },
      interaction: { mode: "index", intersect: false },
      layout: { padding: { top: 18 } },
      scales: { x: xAxis, y: yAxis },
      plugins: { legend, tooltip, todayMarker: marker },
    },
    plugins: [todayMarker],
  }));

  // 2. Payments per month, stacked by debt. Each debt keeps its colour (by
  // its place in the plan); projected months are drawn lighter.
  const alpha = (hex, projected) => (projected ? `${hex}73` : hex);
  charts.push(new Chart(root.querySelector("#chart-payments"), {
    type: "bar",
    data: {
      labels,
      datasets: data.debts.map((d, i) => {
        const color = SERIES[i % SERIES.length];
        return {
          label: d.name,
          data: data.months.map((m) => m.paid_by_debt[d.id] || 0),
          backgroundColor: data.months.map((m) => alpha(color, m.kind === "projected")),
          hoverBackgroundColor: color,
          borderColor: surface,
          borderWidth: { top: 2 },
          borderSkipped: "bottom",
          borderRadius: 4,
          maxBarThickness: 36,
        };
      }),
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: reduceMotion ? false : { duration: 500 },
      interaction: { mode: "index", intersect: false },
      layout: { padding: { top: 18 } },
      scales: { x: { ...xAxis, stacked: true }, y: { ...yAxis, stacked: true } },
      plugins: {
        legend: { ...legend, display: data.debts.length > 1 },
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
  root.innerHTML = `
    <div class="page-head">
      <h1>${I18n.t("timeline.title")}</h1>
      <p class="muted">${I18n.t("timeline.lead")}</p>
    </div>
    ${headline(data, plan)}
    ${data.debts.length ? `
      <section class="card chart-card">
        <h2 class="card-title">${I18n.t("timeline.remaining_title")}</h2>
        <p class="muted small">${I18n.t("timeline.remaining_hint")}</p>
        <div class="chart-box"><canvas id="chart-remaining" role="img" aria-label="${esc(I18n.t("timeline.remaining_title"))}"></canvas></div>
      </section>
      <section class="card chart-card">
        <h2 class="card-title">${I18n.t("timeline.payments_title")}</h2>
        <p class="muted small">${I18n.t("timeline.payments_hint")}</p>
        <div class="chart-box"><canvas id="chart-payments" role="img" aria-label="${esc(I18n.t("timeline.payments_title"))}"></canvas></div>
      </section>
      <section class="card">
        <h2 class="card-title">${I18n.t("timeline.table")}</h2>
        ${table(data, plan)}
        ${data.truncated ? `<p class="notice notice-warn">${I18n.t("timeline.truncated")}</p>` : ""}
      </section>` : `<section class="card"><p class="muted">${I18n.t("wizard.r_no_debts")}</p></section>`}`;
  if (data.debts.length) drawCharts(Chart, root, data, plan);
}
