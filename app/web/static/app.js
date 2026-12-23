(function () {
  "use strict";

  // Register PWA service worker
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/sw.js").catch(function () {});
    });
  }

  // Attach CSRF header to HTMX requests
  document.addEventListener("htmx:configRequest", function (evt) {
    var csrf = document.body.getAttribute("data-csrf");
    if (csrf) {
      evt.detail.headers["X-CSRF-Token"] = csrf;
    }
  });

  // Disable submit buttons during POST to reduce accidental double taps
  document.querySelectorAll("form[data-prevent-double-submit]").forEach(function (form) {
    form.addEventListener("submit", function () {
      var btn = form.querySelector("button[type='submit']");
      if (btn) {
        btn.disabled = true;
        btn.textContent = "Saving...";
      }
    });
  });

  // Confirm destructive/irreversible actions (reversals, archives, stops)
  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (evt) {
      var msg = form.getAttribute("data-confirm");
      if (msg && !window.confirm(msg)) {
        evt.preventDefault();
      }
    });
  });

  // Render Chart.js visualizations on Dashboard
  function initCharts() {
    if (typeof window.Chart === "undefined") return;

    var catEl = document.getElementById("categoryChart");
    var catDataEl = document.getElementById("category-chart-data");
    if (catEl && catDataEl) {
      var catData = JSON.parse(catDataEl.textContent || "{}");
      if (catData.labels && catData.labels.length > 0) {
        new window.Chart(catEl, {
          type: "doughnut",
          data: {
            labels: catData.labels,
            datasets: [
              {
                data: catData.values,
                backgroundColor: [
                  "#0f766e", "#0284c7", "#d97706", "#dc2626",
                  "#7c3aed", "#059669", "#db2777", "#475569"
                ]
              }
            ]
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { position: "bottom" } }
          }
        });
      }
    }

    var monthEl = document.getElementById("monthlyChart");
    var monthDataEl = document.getElementById("monthly-chart-data");
    if (monthEl && monthDataEl) {
      var mData = JSON.parse(monthDataEl.textContent || "{}");
      new window.Chart(monthEl, {
        type: "bar",
        data: {
          labels: mData.labels || [],
          datasets: [
            { label: "Expense (₹)", data: mData.expenses || [], backgroundColor: "#dc2626" },
            { label: "Income (₹)", data: mData.income || [], backgroundColor: "#15803d" }
          ]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          scales: { y: { beginAtZero: true } }
        }
      });
    }
  }

  window.addEventListener("load", initCharts);
})();
