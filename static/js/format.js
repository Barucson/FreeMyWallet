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

// Categorical series colors, assigned in this fixed order and never cycled
// (validated for colour-blind separation on the dark surface).
export const SERIES = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"];
