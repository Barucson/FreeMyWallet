// Display helpers. Money is stored in integer cents; it only becomes a
// formatted string here, at the edge, using the plan's currency and locale.

export function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[c]);
}

export function money(cents, plan) {
  const locale = plan?.locale || "pt-BR";
  const currency = plan?.currency || "BRL";
  return new Intl.NumberFormat(locale, { style: "currency", currency }).format((cents || 0) / 100);
}

export function monthLabel(month) {
  if (!month) return "—";
  const [year, mon] = month.split("-").map(Number);
  return new Intl.DateTimeFormat(I18n.language, { month: "short", year: "numeric" })
    .format(new Date(year, mon - 1, 1));
}

export function dateLabel(iso) {
  const [year, mon, day] = iso.slice(0, 10).split("-").map(Number);
  return new Intl.DateTimeFormat(I18n.language, { day: "2-digit", month: "short" })
    .format(new Date(year, mon - 1, day));
}

export function todayIso() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export function addMonths(month, count) {
  const [year, mon] = month.split("-").map(Number);
  const index = year * 12 + (mon - 1) + count;
  return `${Math.floor(index / 12)}-${String((index % 12) + 1).padStart(2, "0")}`;
}

// Accepts what people type: "1.234,56", "1234.56", "1,5", "R$ 30". The last
// "." or "," followed by one or two digits is the decimal separator; any other
// separator is a thousands separator. Returns cents, or null if unreadable.
export function parseMoney(text) {
  const raw = String(text ?? "").trim().replace(/[^\d.,-]/g, "");
  if (!raw || raw === "-") return null;
  const negative = raw.startsWith("-");
  const digits = raw.replace(/-/g, "");
  const last = Math.max(digits.lastIndexOf(","), digits.lastIndexOf("."));
  const decimals = last >= 0 ? digits.length - last - 1 : 0;
  let whole = digits;
  let fraction = "";
  if (last >= 0 && decimals >= 1 && decimals <= 2) {
    whole = digits.slice(0, last);
    fraction = digits.slice(last + 1);
  }
  whole = whole.replace(/[.,]/g, "");
  if (!/^\d*$/.test(whole) || !/^\d*$/.test(fraction)) return null;
  const cents = parseInt(whole || "0", 10) * 100 + parseInt((fraction + "00").slice(0, 2), 10);
  return negative ? -cents : cents;
}

// Placeholder for an empty money field, in the plan's decimal style.
export function moneyPlaceholder(plan) {
  return (plan?.locale || "pt-BR").startsWith("pt") ? "0,00" : "0.00";
}

// Cents -> text for an input field, using the plan locale's decimal separator.
export function moneyInput(cents, plan) {
  if (cents === null || cents === undefined) return "";
  const sep = (plan?.locale || "pt-BR").startsWith("pt") ? "," : ".";
  const abs = Math.abs(cents);
  const text = `${Math.floor(abs / 100)}${abs % 100 ? sep + String(abs % 100).padStart(2, "0") : ""}`;
  return cents < 0 ? `-${text}` : text;
}

export function pct(part, whole) {
  if (!whole || whole <= 0) return 0;
  return Math.max(0, Math.min(100, (part / whole) * 100));
}

// Categorical series colours (spending categories, debts), assigned in this
// fixed order and never cycled; a 7th+ series shares the neutral "other".
// Validated for colour-blind separation on both themes' surfaces.
export const SERIES = ["#4F82E8", "#D95A85", "#7E8E24", "#8E6FE0", "#B97A12", "#1E9E7E"];
export const SERIES_OTHER = "#7D8A86";
export const seriesColor = (index) => SERIES[index] ?? SERIES_OTHER;

// Money as markup: the currency and the cents are set smaller than the whole
// part (see .money in app.css). Screen readers get the plain text.
export function moneyHtml(cents, plan, { decimals = true, signed = false } = {}) {
  const locale = plan?.locale || "pt-BR";
  const currency = plan?.currency || "BRL";
  const value = (cents || 0) / 100;
  const options = { style: "currency", currency };
  if (!decimals) Object.assign(options, { minimumFractionDigits: 0, maximumFractionDigits: 0 });
  const parts = new Intl.NumberFormat(locale, options).formatToParts(Math.abs(value));
  let whole = "";
  let cur = "";
  let fraction = "";
  for (const part of parts) {
    if (part.type === "currency") cur = part.value;
    else if (part.type === "integer" || part.type === "group") whole += part.value;
    else if (part.type === "decimal" || part.type === "fraction") fraction += part.value;
  }
  const sign = cents < 0 ? "\u2212" : signed && cents > 0 ? "+" : "";
  const label = `${sign}${money(Math.abs(cents || 0), plan)}`;
  return `<span class="money"><span class="sr-only">${esc(label)}</span><span aria-hidden="true">${sign ? `<span class="sign">${sign}</span>` : ""}`
    + `<span class="cur">${esc(cur)}</span>${esc(whole)}${fraction ? `<span class="cents">${esc(fraction)}</span>` : ""}</span></span>`;
}

// Signed money as text with a true minus sign: "−R$ 50,00" / "+R$ 50,00".
export function signedMoney(cents, plan) {
  if (!cents) return money(0, plan);
  return `${cents < 0 ? "\u2212" : "+"}${money(Math.abs(cents), plan)}`;
}

// "março de 2027" with the month in <em> (the serif italic of the hero).
export function monthLongHtml(month) {
  if (!month) return "—";
  const [year, mon] = month.split("-").map(Number);
  const parts = new Intl.DateTimeFormat(I18n.language, { month: "long", year: "numeric" })
    .formatToParts(new Date(year, mon - 1, 1));
  return parts.map((p) => (p.type === "month" ? `<em>${esc(p.value)}</em>` : esc(p.value))).join("");
}

export function monthLong(month) {
  if (!month) return "—";
  const [year, mon] = month.split("-").map(Number);
  return new Intl.DateTimeFormat(I18n.language, { month: "long", year: "numeric" }).format(new Date(year, mon - 1, 1));
}

// Months between two "YYYY-MM" values (b - a).
export function monthsBetween(a, b) {
  const [ya, ma] = a.split("-").map(Number);
  const [yb, mb] = b.split("-").map(Number);
  return (yb - ya) * 12 + (mb - ma);
}

// Group label of a day for lists: "Hoje", "Ontem" or the date.
export function dayGroup(iso) {
  const today = todayIso();
  if (iso === today) return I18n.t("common.today");
  const d = new Date(`${today}T00:00:00`);
  d.setDate(d.getDate() - 1);
  const yesterday = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  if (iso === yesterday) return I18n.t("common.yesterday");
  const [year, mon, day] = iso.split("-").map(Number);
  return new Intl.DateTimeFormat(I18n.language, { weekday: "short", day: "2-digit", month: "short" })
    .format(new Date(year, mon - 1, day));
}
