(function () {
  "use strict";
  var statusEl = document.getElementById("wake-status");
  var attempts = 0;

  function poll() {
    attempts += 1;
    if (statusEl) statusEl.textContent = "Checking readiness (attempt " + attempts + ")…";
    fetch("/readyz", { cache: "no-store" })
      .then(function (resp) {
        if (resp.ok) {
          window.location.reload();
        } else {
          setTimeout(poll, 2500);
        }
      })
      .catch(function () {
        setTimeout(poll, 2500);
      });
  }

  setTimeout(poll, 1500);
})();
