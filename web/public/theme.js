// Runs before the first paint, so a theme chosen in Models & memory never flashes the other
// one at a reload. Its own file, not inline in index.html: the CSP runs scripts from Lectern's
// own address only. System stores nothing; the stylesheet then follows the device by itself.
// The key is THEME_KEY in src/theme.ts.
(function () {
  try {
    var theme = window.localStorage.getItem("lectern.theme");
    if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
  } catch (e) {
    // storage refused (a private window, blocked site data): follow the device
  }
})();
