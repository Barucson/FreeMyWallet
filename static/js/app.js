// Stage 1 placeholder: proves the server, static files and i18n work.
(async () => {
  const select = document.getElementById("language");
  const lang = I18n.detect();
  select.value = lang;
  await I18n.load(lang);
  select.addEventListener("change", () => I18n.load(select.value).then(showHealth));

  async function showHealth() {
    const el = document.getElementById("health");
    try {
      const response = await fetch("/api/health");
      const data = await response.json();
      el.textContent = I18n.t("foundation.ok", { version: data.version });
    } catch {
      el.textContent = I18n.t("foundation.offline");
    }
  }
  showHealth();
})();
