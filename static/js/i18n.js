// Minimal i18n: every visible text comes from /locales/<lang>.json.
// Elements declare their text with data-i18n="dotted.key".
const I18n = (() => {
  const SUPPORTED = ["pt-BR", "en"];
  const STORAGE_KEY = "fmw.language";
  let messages = {};
  let language = "pt-BR";

  function detect() {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (SUPPORTED.includes(saved)) return saved;
    return navigator.language && navigator.language.toLowerCase().startsWith("pt") ? "pt-BR" : "en";
  }

  async function load(lang) {
    const response = await fetch(`/locales/${lang}.json`);
    messages = await response.json();
    language = lang;
    localStorage.setItem(STORAGE_KEY, lang);
    document.documentElement.lang = lang;
    apply();
  }

  function t(key, params = {}) {
    const value = key.split(".").reduce((node, part) => (node ? node[part] : undefined), messages);
    if (typeof value !== "string") return key;
    return value.replace(/\{(\w+)\}/g, (_, name) => (name in params ? params[name] : `{${name}}`));
  }

  function apply(root = document) {
    root.querySelectorAll("[data-i18n]").forEach((el) => {
      el.textContent = t(el.dataset.i18n);
    });
    // Icon-only controls: the text becomes their accessible name and tooltip.
    root.querySelectorAll("[data-i18n-label]").forEach((el) => {
      el.setAttribute("aria-label", t(el.dataset.i18nLabel));
      el.title = t(el.dataset.i18nLabel);
    });
  }

  return { load, t, apply, detect, get language() { return language; } };
})();
