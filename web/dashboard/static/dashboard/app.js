(function () {
  "use strict";

  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const charts = [];
  let loadingTimer = null;

  if (window.htmx && window.htmx.config) {
    window.htmx.config.globalViewTransitions = true;
  }

  function cssVar(name, fallback) {
    const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return value || fallback;
  }

  function parseJson(id) {
    const node = document.getElementById(id);
    if (!node) return null;
    try {
      return JSON.parse(node.textContent);
    } catch (error) {
      return null;
    }
  }

  function initToasts() {
    document.querySelectorAll(".notice.success").forEach(function (notice) {
      if (notice.dataset.dismissed) return;
      notice.dataset.dismissed = "1";
      window.setTimeout(function () {
        notice.classList.add("notice-out");
        window.setTimeout(function () {
          notice.remove();
        }, 320);
      }, 4500);
    });
  }

  function initForms() {
    document.querySelectorAll("form[method='post']").forEach(function (form) {
      if (form.dataset.bound) return;
      form.dataset.bound = "1";
      form.addEventListener("submit", function (event) {
        if (event.defaultPrevented) return;
        const button = event.submitter || form.querySelector("button[type='submit']");
        if (!button) return;
        button.disabled = true;
        button.textContent = button.dataset.loadingLabel || "Saving…";
        button.setAttribute("aria-busy", "true");
      });
    });
  }

  let stripFrame = null;

  function stopSignalStrip() {
    if (stripFrame) cancelAnimationFrame(stripFrame);
    stripFrame = null;
  }

  function drawSignalStrip() {
    stopSignalStrip();
    const svg = document.querySelector("svg[data-wave='overview']");
    const data = parseJson("chart-data");
    if (!svg || !data) return;
    const values = data.period.values || [];
    if (!values.length) return;

    const ns = "http://www.w3.org/2000/svg";
    const width = 600;
    const height = 44;
    const mid = height / 2;
    const max = Math.max(1, ...values);
    const step = width / Math.max(1, values.length - 1);
    const phases = [Math.random() * Math.PI * 2, Math.random() * Math.PI * 2, Math.random() * Math.PI * 2];
    const speeds = [1.35 + Math.random() * 0.5, 0.85 + Math.random() * 0.35];

    const base = document.createElementNS(ns, "line");
    base.setAttribute("x1", "0");
    base.setAttribute("y1", String(mid));
    base.setAttribute("x2", String(width));
    base.setAttribute("y2", String(mid));
    base.setAttribute("class", "wave-baseline");

    const ghost = document.createElementNS(ns, "polyline");
    ghost.setAttribute("class", "wave-ghost");

    const line = document.createElementNS(ns, "polyline");
    line.setAttribute("class", "wave-line");
    line.setAttribute("pathLength", "1");

    function points(scale, isGhost, time) {
      const out = [];
      const phaseShift = isGhost ? 1.7 : 0;
      for (let index = 0; index < values.length; index += 1) {
        const magnitude = values[index] / max;
        const x = index * step;
        const signal = (3 + magnitude * (height / 2 - 6)) * scale;
        const ripple =
          (Math.sin(index * 0.58 + time * speeds[0] + phases[0] + phaseShift) * 3.1 +
            Math.sin(index * 0.23 - time * speeds[1] + phases[1] + phaseShift) * 2.1) *
          (0.55 + magnitude * 0.75);
        const direction = (index + (isGhost ? 1 : 0)) % 2 === 0 ? 1 : -1;
        const y = mid - direction * (signal + ripple);
        out.push(x.toFixed(1) + "," + Math.max(2, Math.min(height - 2, y)).toFixed(1));
      }
      return out.join(" ");
    }

    ghost.setAttribute("points", points(0.55, true, 0));
    line.setAttribute("points", points(1, false, 0));
    svg.replaceChildren(base, ghost, line);

    if (!reduceMotion) {
      const start = performance.now();
      const render = function (now) {
        const time = (now - start) / 1000;
        line.setAttribute("points", points(1, false, time));
        ghost.setAttribute("points", points(0.55, true, time + 1.3));
        stripFrame = requestAnimationFrame(render);
      };
      stripFrame = requestAnimationFrame(render);
    }
  }

  function drawSignalField() {
    const holder = document.querySelector("[data-signal-field]");
    if (!holder || holder.dataset.drawn) return;
    holder.dataset.drawn = "1";

    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 1200 360");
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("aria-hidden", "true");

    const palette = ["#d93a5c", "#6c9bd2", "#a27de0", "#4fa87a"];
    const layers = Array.from({ length: 4 }, function (_, index) {
      return {
        amplitude: 42 + Math.random() * 34,
        cycles: index % 2 === 0 ? 1 + Math.floor(Math.random() * 2) : 2 + Math.floor(Math.random() * 2),
        cycles2: 3 + Math.floor(Math.random() * 4),
        phase: Math.random() * Math.PI * 2,
        phase2: Math.random() * Math.PI * 2,
        duration: 20 + Math.random() * 26,
        reverse: Math.random() > 0.5,
        opacity: 0.22 + Math.random() * 0.16,
        color: palette[Math.floor(Math.random() * palette.length)],
      };
    });

    layers.forEach(function (layer, index) {
      const wave = document.createElementNS(ns, "g");
      wave.setAttribute("class", "field-wave field-wave-" + (index + 1));
      wave.style.opacity = String(layer.opacity);
      wave.style.animationDuration = layer.duration + "s";
      wave.style.animationDirection = layer.reverse ? "reverse" : "normal";
      const points = [];
      // Two identical periods so a -1200px loop is seamless.
      for (let x = 0; x <= 2400; x += 20) {
        const u = ((x % 1200) / 1200) * Math.PI * 2;
        const y =
          180 +
          Math.sin(u * layer.cycles + layer.phase) * layer.amplitude +
          Math.sin(u * layer.cycles2 + layer.phase2) * (layer.amplitude * 0.32);
        points.push(x + "," + y.toFixed(1));
      }
      const line = document.createElementNS(ns, "polyline");
      line.setAttribute("points", points.join(" "));
      line.style.stroke = layer.color;
      wave.appendChild(line);
      svg.appendChild(wave);
    });

    holder.replaceChildren(svg);
  }

  function chartOptions(horizontal) {
    const text = cssVar("--muted", "#a9a1bb");
    const grid = "rgba(255, 255, 255, 0.08)";
    const category = {
      grid: { display: false },
      ticks: { color: text, maxRotation: 0, autoSkip: !horizontal },
    };
    const value = {
      beginAtZero: true,
      grid: { color: grid },
      ticks: { color: text, precision: 0 },
    };
    return {
      responsive: true,
      maintainAspectRatio: false,
      indexAxis: horizontal ? "y" : "x",
      animation: reduceMotion ? false : { duration: 420, easing: "easeOutCubic" },
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: "#1d1730",
          borderColor: "#2c2440",
          borderWidth: 1,
          titleColor: "#ede9f2",
          bodyColor: "#ede9f2",
          padding: 10,
          cornerRadius: 4,
        },
      },
      interaction: { mode: "index", intersect: false },
      scales: horizontal ? { x: value, y: category } : { x: category, y: value },
    };
  }

  function lineGradient(context, hex, alpha) {
    const gradient = context.createLinearGradient(0, 0, 0, 260);
    gradient.addColorStop(0, hexToRgba(hex, alpha));
    gradient.addColorStop(1, hexToRgba(hex, 0));
    return gradient;
  }

  function hexToRgba(hex, alpha) {
    const value = hex.replace("#", "");
    const r = parseInt(value.slice(0, 2), 16);
    const g = parseInt(value.slice(2, 4), 16);
    const b = parseInt(value.slice(4, 6), 16);
    return "rgba(" + r + "," + g + "," + b + "," + alpha + ")";
  }

  function initCharts() {
    if (!window.Chart) return;
    const data = parseJson("chart-data");
    const signal = cssVar("--signal", "#d93a5c");
    const cyan = cssVar("--cyan", "#6c9bd2");

    const matchesCanvas = document.getElementById("matches-chart");
    if (matchesCanvas && data) {
      const context = matchesCanvas.getContext("2d");
      charts.push(
        new Chart(matchesCanvas, {
          type: "line",
          data: {
            labels: data.period.labels,
            datasets: [
              {
                label: "Matches",
                data: data.period.values,
                borderColor: signal,
                backgroundColor: lineGradient(context, signal, 0.28),
                borderWidth: 2,
                fill: true,
                tension: 0.35,
                pointRadius: 2,
                pointHoverRadius: 5,
                pointBackgroundColor: signal,
              },
            ],
          },
          options: chartOptions(false),
        })
      );
    }

    const kindsCanvas = document.getElementById("kinds-chart");
    if (kindsCanvas && data && data.kinds.labels.length) {
      const horizontal = data.kinds.labels.length > 6;
      if (horizontal) {
        const box = kindsCanvas.parentElement;
        box.style.height = Math.max(240, data.kinds.labels.length * 28) + "px";
      }
      const colors = data.kinds.colors || data.kinds.labels.map(function () {
        return cyan;
      });
      charts.push(
        new Chart(kindsCanvas, {
          type: "bar",
          data: {
            labels: data.kinds.labels,
            datasets: [
              {
                label: "Matches",
                data: data.kinds.values,
                backgroundColor: colors,
                hoverBackgroundColor: colors,
                borderRadius: 3,
                barPercentage: 0.72,
              },
            ],
          },
          options: chartOptions(horizontal),
        })
      );
    }

    const chatData = parseJson("chat-chart-data");
    const chatCanvas = document.getElementById("chat-chart");
    if (chatCanvas && chatData) {
      const context = chatCanvas.getContext("2d");
      charts.push(
        new Chart(chatCanvas, {
          type: "line",
          data: {
            labels: chatData.labels,
            datasets: [
              {
                label: "Messages",
                data: chatData.values,
                borderColor: cyan,
                backgroundColor: lineGradient(context, cyan, 0.25),
                borderWidth: 2,
                fill: true,
                tension: 0.35,
                pointRadius: 2,
                pointHoverRadius: 5,
                pointBackgroundColor: cyan,
              },
            ],
          },
          options: chartOptions(false),
        })
      );
    }
  }

  function destroyCharts() {
    stopSignalStrip();
    while (charts.length) {
      const chart = charts.pop();
      try {
        chart.destroy();
      } catch (error) {
        // Canvas was already swapped out.
      }
    }
  }

  function initPage() {
    initToasts();
    initForms();
    drawSignalStrip();
    drawSignalField();
    initCharts();
  }

  function skeletonForPath(rawPath) {
    let path = String(rawPath || "").split("?")[0].split("#")[0];
    try {
      path = new URL(path, window.location.origin).pathname;
    } catch (error) {
      // Keep the raw path.
    }
    if (/^\/guilds\/\d+\/settings\/?$/.test(path)) return "skeleton-settings";
    if (/^\/guilds\/\d+\/?$/.test(path)) return "skeleton-overview";
    if (/^\/guilds\/?$/.test(path)) return "skeleton-guild-list";
    if (/^\/me\/memory\//.test(path)) return "skeleton-form";
    if (/^\/me\/?$/.test(path)) return "skeleton-me";
    return "skeleton-default";
  }

  function prepareSkeleton(detail) {
    const el = detail && detail.elt;
    let path = detail && detail.requestConfig && detail.requestConfig.path;
    if (!path && el && el.getAttribute) {
      path = el.getAttribute("href") || el.getAttribute("action") || "";
    }
    const template = document.getElementById(skeletonForPath(path));
    const skeleton = document.querySelector(".page-skeleton");
    if (template && skeleton) skeleton.innerHTML = template.innerHTML;
  }

  function setLoading(active) {
    const body = document.body;
    if (active) {
      loadingTimer = window.setTimeout(function () {
        body.classList.add("htmx-loading");
        const content = document.querySelector(".page-content");
        if (content) content.setAttribute("aria-busy", "true");
      }, 140);
    } else {
      if (loadingTimer) window.clearTimeout(loadingTimer);
      loadingTimer = null;
      body.classList.remove("htmx-loading");
      const content = document.querySelector(".page-content");
      if (content) content.removeAttribute("aria-busy");
    }
  }

  document.addEventListener("htmx:beforeRequest", function (event) {
    prepareSkeleton(event.detail);
    setLoading(true);
  });
  document.addEventListener("htmx:afterRequest", function () {
    setLoading(false);
  });
  document.addEventListener("htmx:sendError", function () {
    setLoading(false);
  });
  document.addEventListener("htmx:beforeSwap", function () {
    destroyCharts();
  });
  document.addEventListener("htmx:afterSwap", function (event) {
    setLoading(false);
    const xhr = event.detail && event.detail.xhr;
    if (xhr && xhr.responseText) {
      const match = xhr.responseText.match(/<title>([^<]*)<\/title>/i);
      if (match) document.title = match[1];
    }
    initPage();
  });
  document.addEventListener("htmx:historyRestore", function () {
    setLoading(false);
    initPage();
  });

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initPage);
  } else {
    initPage();
  }
})();
