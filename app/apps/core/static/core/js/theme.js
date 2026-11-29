/* Apply the saved light/dark choice before the page paints (no flash). */
(function () {
  try {
    var theme = localStorage.getItem("bp-theme");
    if (theme === "light" || theme === "dark") {
      document.documentElement.setAttribute("data-theme", theme);
    }
  } catch (e) { /* storage unavailable: follow the OS setting */ }
})();
