(function () {
  var key = "investment-signals-theme";
  var root = document.documentElement;
  var button = document.getElementById("theme-toggle");

  function current() {
    return root.getAttribute("data-theme") === "light" ? "light" : "dark";
  }

  function apply(theme) {
    root.setAttribute("data-theme", theme);
    if (!button) {
      return;
    }
    var next = theme === "dark" ? "light" : "dark";
    button.textContent = next === "light" ? "Light" : "Dark";
    button.setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
    button.setAttribute("aria-label", "Switch to " + next + " theme");
  }

  apply(current());
  if (!button) {
    return;
  }
  button.addEventListener("click", function () {
    var next = current() === "dark" ? "light" : "dark";
    try {
      localStorage.setItem(key, next);
    } catch (error) {
      /* The theme still changes for this page when storage is blocked. */
    }
    apply(next);
  });
})();
