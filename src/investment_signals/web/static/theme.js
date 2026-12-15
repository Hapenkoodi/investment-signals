(function () {
  var key = "investment-signals-theme";
  var root = document.documentElement;
  var button = document.getElementById("theme-toggle");

  function systemTheme() {
    if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) {
      return "dark";
    }
    return "light";
  }

  function chosen() {
    try {
      var stored = localStorage.getItem(key);
      if (stored === "light" || stored === "dark") {
        return stored;
      }
    } catch (error) {
      /* Fall through to the system theme when storage is blocked. */
    }
    return systemTheme();
  }

  function apply(theme) {
    root.setAttribute("data-theme", theme);
    if (!button) {
      return;
    }
    var next = theme === "dark" ? "light" : "dark";
    button.setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
    button.setAttribute("aria-label", "Switch to " + next + " theme");
  }

  apply(chosen());
  if (!button) {
    return;
  }
  button.addEventListener("click", function () {
    var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    try {
      localStorage.setItem(key, next);
    } catch (error) {
      /* The theme still changes for this page when storage is blocked. */
    }
    apply(next);
  });
})();
