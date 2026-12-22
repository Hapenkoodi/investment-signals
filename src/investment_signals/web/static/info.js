(function () {
  // The name button opens its card without this file too. This adds hovering and the place.
  document.querySelectorAll(".info-name[popovertarget]").forEach(function (button) {
    var card = document.getElementById(button.getAttribute("popovertarget"));
    if (!card || !card.showPopover) {
      return;
    }
    var timer = 0;
    var hovered = false;

    function isOpen() {
      return card.matches(":popover-open");
    }
    function place() {
      var gap = 8;
      var name = button.getBoundingClientRect();
      var left = Math.min(name.left, document.documentElement.clientWidth - card.offsetWidth - gap);
      var top = name.bottom + 4;
      if (top + card.offsetHeight > window.innerHeight - gap) {
        top = name.top - card.offsetHeight - 4;
      }
      top = Math.min(top, window.innerHeight - card.offsetHeight - gap);
      card.style.left = Math.max(gap, left) + "px";
      card.style.top = Math.max(gap, top) + "px";
    }
    function later(action, delay) {
      clearTimeout(timer);
      timer = setTimeout(action, delay);
    }
    function enter(event) {
      if (event.pointerType !== "mouse") {
        return;
      }
      later(function () {
        if (!isOpen()) {
          hovered = true;
          card.showPopover();
        }
      }, 200);
    }
    function leave(event) {
      if (event.pointerType !== "mouse") {
        return;
      }
      later(function () {
        if (hovered && isOpen()) {
          card.hidePopover();
        }
      }, 300);
    }

    [button, card].forEach(function (part) {
      part.addEventListener("pointerenter", enter);
      part.addEventListener("pointerleave", leave);
    });
    button.addEventListener("click", function (event) {
      clearTimeout(timer);
      if (hovered && isOpen()) {
        // A click on a name that is already open by hovering keeps the card open.
        hovered = false;
        event.preventDefault();
      }
    });
    card.addEventListener("toggle", function (event) {
      if (event.newState === "open") {
        place();
        window.addEventListener("scroll", place, true);
        window.addEventListener("resize", place);
      } else {
        hovered = false;
        window.removeEventListener("scroll", place, true);
        window.removeEventListener("resize", place);
      }
    });
  });
})();
