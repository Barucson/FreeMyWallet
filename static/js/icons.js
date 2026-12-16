// Icons: Lucide (https://lucide.dev, ISC license), stored as <symbol>s in
// /static/icons.svg. icon("wallet") returns one 24×24 stroke icon that takes
// the text colour; it is decorative (aria-hidden) unless a label is given.
// To add an icon, copy the inner elements of its Lucide SVG into a new
// <symbol id="i-NAME" viewBox="0 0 24 24"> in icons.svg.
import { esc } from "./format.js";

const SPRITE = "/static/icons.svg";

export function icon(name, { label = "", className = "" } = {}) {
  const a11y = label ? `role="img" aria-label="${esc(label)}"` : 'aria-hidden="true"';
  return `<svg class="icon ${className}" ${a11y} focusable="false"><use href="${SPRITE}#i-${name}"></use></svg>`;
}

// Entry types, in the order the "Add" screen offers them.
export const TYPE_ICON = {
  allowance_expense: "shopping-cart",
  income: "banknote-arrow-down",
  fixed_expense_paid: "receipt-text",
  installment_paid: "calendar-check-2",
  lump_sum_payment: "hand-coins",
  prepayment: "badge-percent",
  new_card_purchase: "credit-card",
  balance_adjustment: "scale",
};

// Spending categories are free text; common names (pt-BR and English) get a
// matching icon, anything else the generic tag. Words match at the start of a
// word, so "gás" does not catch "gastos".
const CATEGORY_WORDS = [
  [["mercado", "supermercado", "grocer", "feira"], "shopping-basket"],
  [["aliment", "comida", "food", "restaur", "lanche", "ifood", "delivery", "refei", "meal"], "utensils"],
  [["café", "cafe", "coffee", "padaria", "bakery"], "coffee"],
  [["transport", "ônibus", "onibus", "bus", "metrô", "metro", "uber", "táxi", "taxi"], "bus"],
  [["carro", "combust", "gasolina", "fuel", "posto", "estacion", "parking"], "fuel"],
  [["lazer", "leisure", "diversão", "cinema", "movie", "entret"], "popcorn"],
  [["saúde", "saude", "health", "médic", "medic", "doctor", "consulta"], "stethoscope"],
  [["farmácia", "farmacia", "pharma", "remédio", "remedio"], "pill"],
  [["educa", "escola", "school", "curso", "course", "livro", "book", "faculdade"], "graduation-cap"],
  [["casa", "home", "house", "moradia", "aluguel", "rent", "condom"], "house"],
  [["pet", "cachorro", "dog", "gato", "ração"], "paw-print"],
  [["roupa", "vestu", "cloth", "shirt", "moda"], "shirt"],
  [["academia", "gym", "esporte", "sport", "fitness"], "dumbbell"],
  [["viagem", "travel", "trip", "férias", "ferias", "vacation"], "plane"],
  [["presente", "gift", "doação", "doacao", "igreja", "dízimo", "dizimo"], "gift"],
  [["filho", "criança", "crianca", "bebê", "bebe", "baby", "kid", "child"], "baby"],
  [["celular", "phone", "telefone", "internet", "streaming", "assinatura", "subscript"], "smartphone"],
  [["luz", "energia", "electric", "água", "agua", "water", "gás"], "zap"],
  [["bebida", "drink", "cerveja", "beer"], "beer"],
  [["jogo", "game"], "gamepad-2"],
  [["música", "musica", "music", "show"], "music"],
];

export function categoryIcon(name) {
  const text = ` ${String(name || "").toLowerCase()}`;
  for (const [words, glyph] of CATEGORY_WORDS) {
    if (words.some((w) => new RegExp(`[^\\p{L}]${w}`, "u").test(text))) return glyph;
  }
  return "tag";
}
