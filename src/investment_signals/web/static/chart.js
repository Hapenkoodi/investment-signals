(function () {
  document.querySelectorAll(".value-plot").forEach(function (plot) {
    var tip = plot.querySelector(".chart-tip");
    var points = Array.prototype.slice.call(plot.querySelectorAll(".chart-point"));
    if (!tip || !points.length) {
      return;
    }
    function show(event) {
      var rect = plot.getBoundingClientRect();
      var x = ((event.clientX - rect.left) / rect.width) * 100;
      var best = points[0];
      var bestDist = Math.abs(parseFloat(best.getAttribute("cx")) - x);
      points.forEach(function (point) {
        var dist = Math.abs(parseFloat(point.getAttribute("cx")) - x);
        if (dist < bestDist) {
          best = point;
          bestDist = dist;
        }
      });
      tip.hidden = false;
      tip.textContent = best.getAttribute("data-tip") || "";
    }
    plot.addEventListener("mousemove", show);
    plot.addEventListener("mouseleave", function () {
      tip.hidden = true;
    });
  });
})();
