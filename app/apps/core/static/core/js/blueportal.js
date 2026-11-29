/* BluePortal progressive enhancements. Every page works without JavaScript
   (chart bars then stay empty, but every value is also shown as text). */
(function () {
  "use strict";

  /* ---- Chart sizes ----
     Bars and meters carry their size as data-fraction / data-share. Setting the
     CSS variable from script (instead of a style="" attribute) keeps the
     Content-Security-Policy strict: no inline styles are allowed. */
  Array.prototype.forEach.call(document.querySelectorAll("[data-fraction]"), function (el) {
    el.style.setProperty("--fraction", el.getAttribute("data-fraction"));
  });
  Array.prototype.forEach.call(document.querySelectorAll("[data-share]"), function (el) {
    el.style.setProperty("--share", el.getAttribute("data-share"));
  });

  /* ---- Mobile sidebar ---- */
  var toggle = document.querySelector("[data-sidebar-toggle]");
  var backdrop = document.querySelector("[data-sidebar-close]");
  function setSidebar(open) {
    document.body.classList.toggle("sidebar-open", open);
    if (toggle) toggle.setAttribute("aria-expanded", String(open));
    if (backdrop) backdrop.hidden = !open;
  }
  if (toggle) toggle.addEventListener("click", function () {
    setSidebar(!document.body.classList.contains("sidebar-open"));
  });
  if (backdrop) backdrop.addEventListener("click", function () { setSidebar(false); });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { setSidebar(false); hideTip(); }
  });

  /* ---- Theme toggle ---- */
  var themeButton = document.querySelector("[data-theme-toggle]");
  if (themeButton) themeButton.addEventListener("click", function () {
    var root = document.documentElement;
    var current = root.getAttribute("data-theme") ||
      (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    var next = current === "dark" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    try { localStorage.setItem("bp-theme", next); } catch (e) { /* ignore */ }
  });

  /* ---- Filter forms: apply select changes immediately ---- */
  document.querySelectorAll("form[data-autosubmit] select").forEach(function (select) {
    select.addEventListener("change", function () {
      var pageField = select.form.querySelector("input[name=page]");
      if (pageField) pageField.remove();
      select.form.submit();
    });
  });

  /* ---- Confirmation for destructive forms (data-confirm="...") ---- */
  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (e) {
      if (!window.confirm(form.getAttribute("data-confirm"))) e.preventDefault();
    });
  });

  /* ---- Chart tooltips (hover and keyboard focus) ---- */
  var tip = document.getElementById("bp-tooltip");
  function showTip(target) {
    if (!tip) return;
    tip.textContent = target.getAttribute("data-tip");
    var rect = target.getBoundingClientRect();
    var bar = target.querySelector(".chart__bar, .bar-list__bar") || target;
    var barRect = bar.getBoundingClientRect();
    var x = target.classList.contains("bar-list__track") ? barRect.right : rect.left + rect.width / 2;
    var y = target.classList.contains("chart__col") ? barRect.top : rect.top;
    tip.style.left = Math.max(80, Math.min(window.innerWidth - 80, x)) + "px";
    tip.style.top = Math.max(40, y) + "px";
    tip.hidden = false;
  }
  function hideTip() { if (tip) tip.hidden = true; }
  document.addEventListener("pointerover", function (e) {
    var target = e.target.closest && e.target.closest("[data-tip]");
    if (target) showTip(target);
  });
  document.addEventListener("pointerout", function (e) {
    var target = e.target.closest && e.target.closest("[data-tip]");
    if (target && !target.contains(e.relatedTarget)) hideTip();
  });
  document.addEventListener("focusin", function (e) {
    var target = e.target.closest && e.target.closest("[data-tip]");
    if (target) showTip(target); else hideTip();
  });
  window.addEventListener("scroll", hideTip, { passive: true });
})();
