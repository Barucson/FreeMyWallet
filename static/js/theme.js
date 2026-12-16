// Theme: "system" (default), "light" or "dark". Runs in <head>, before the
// first paint, so the page never flashes the wrong colours.
const Theme = (() => {
  const KEY = "fmw.theme";
  const CHOICES = ["system", "light", "dark"];
  const media = matchMedia("(prefers-color-scheme: light)");

  const choice = () => (CHOICES.includes(localStorage.getItem(KEY)) ? localStorage.getItem(KEY) : "system");
  const resolved = () => (choice() === "system" ? (media.matches ? "light" : "dark") : choice());

  function apply() {
    const theme = resolved();
    if (document.documentElement.dataset.theme === theme) return;
    document.documentElement.dataset.theme = theme;
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", theme === "light" ? "#F5F7F6" : "#0B0F0E");
    document.dispatchEvent(new CustomEvent("themechange", { detail: theme }));
  }

  function set(value) {
    localStorage.setItem(KEY, CHOICES.includes(value) ? value : "system");
    apply();
  }

  // system -> light -> dark -> system
  const next = () => CHOICES[(CHOICES.indexOf(choice()) + 1) % CHOICES.length];

  media.addEventListener("change", apply);
  apply();
  return { choice, resolved, set, next };
})();
