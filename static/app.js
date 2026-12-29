(function () {
  "use strict";

  var lastHubTotal = null;
  var hasPlayedInitial = false;
  var resizeTimer = null;
  var pendingAnimateFlows = false;
  var savedOpenCats = [];
  var savedFocusId = null;
  var savedFreeNotes = null;
  var SVG_NS = "http://www.w3.org/2000/svg";
  var PRIVACY_KEY = "nossas_financas_privacy";

  function prefersReduced() {
    return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  function hasGsap() {
    return typeof window.gsap !== "undefined" && !prefersReduced();
  }

  function formatBrl(val) {
    var sign = val < -0.004 ? "-" : "";
    var abs = Math.abs(val);
    var parts = abs.toFixed(2).split(".");
    parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ".");
    return sign + "R$ " + parts[0] + "," + parts[1];
  }

  function showGlobalError(message) {
    var box = document.getElementById("global-error");
    var msg = document.getElementById("global-error-text");
    if (!box || !msg) return;
    msg.textContent = message || "Não foi possível completar a ação. Verifique a conexão e tente novamente.";
    box.hidden = false;
  }

  function hideGlobalError() {
    var box = document.getElementById("global-error");
    if (box) box.hidden = true;
  }

  window.hideGlobalError = hideGlobalError;

  function isFreeNotesDirty() {
    var el = document.getElementById("free-notes-area");
    if (!el) return false;
    var pad = document.getElementById("notes-pad-card");
    if (pad && window.Alpine && typeof window.Alpine.$data === "function") {
      try {
        if (window.Alpine.$data(pad).dirty) return true;
      } catch (e) {}
    }
    return el.value !== el.defaultValue;
  }

  function applyPrivacyState(enabled) {
    document.body.classList.toggle("privacy-mode", !!enabled);
    document.querySelectorAll("[data-privacy-toggle]").forEach(function (btn) {
      btn.setAttribute("aria-pressed", enabled ? "true" : "false");
      btn.setAttribute("title", enabled ? "Mostrar valores (p)" : "Esconder valores (p)");
    });
    document.querySelectorAll("svg title").forEach(function (el) {
      var raw = el.getAttribute("data-raw-title");
      if (raw === null) {
        var current = el.textContent || "";
        if (current.indexOf("R$") !== -1) {
          raw = current;
          el.setAttribute("data-raw-title", raw);
        }
      }
      if (raw !== null && raw.indexOf("R$") !== -1) {
        el.textContent = enabled ? "Valor oculto" : raw;
      }
    });
    document.querySelectorAll("[title]").forEach(function (el) {
      var raw = el.getAttribute("data-raw-title");
      if (raw === null) {
        var current = el.getAttribute("title") || "";
        if (current.indexOf("R$") !== -1) {
          raw = current;
          el.setAttribute("data-raw-title", raw);
        }
      }
      if (raw !== null && raw.indexOf("R$") !== -1) {
        el.setAttribute("title", enabled ? "Valor oculto" : raw);
      }
    });
  }

  function togglePrivacyMode() {
    var next = !document.body.classList.contains("privacy-mode");
    applyPrivacyState(next);
    try {
      window.localStorage.setItem(PRIVACY_KEY, next ? "1" : "0");
    } catch (e) {}
  }

  window.togglePrivacyMode = togglePrivacyMode;

  function selectCalendarCell(btn) {
    document.querySelectorAll("[data-cal-day]").forEach(function (b) {
      b.classList.remove("is-selected");
      b.setAttribute("aria-pressed", "false");
    });
    btn.classList.add("is-selected");
    btn.setAttribute("aria-pressed", "true");
  }

  window.selectCalendarCell = selectCalendarCell;

  function openDialog() {
    var dlg = document.getElementById("app-dialog");
    if (!dlg) return;
    if (!dlg.open) {
      dlg.showModal();
    }
    if (hasGsap()) {
      window.gsap.fromTo(
        dlg,
        { y: 12, scale: 0.98, opacity: 0 },
        { y: 0, scale: 1, opacity: 1, duration: 0.18, ease: "power2.out", clearProps: "transform,opacity" }
      );
    }
    var first = dlg.querySelector("input:not([type='hidden']):not([type='radio']):not([type='file']), select, textarea");
    if (first) {
      window.requestAnimationFrame(function () { first.focus(); });
    }
  }

  function closeDialog() {
    var dlg = document.getElementById("app-dialog");
    if (dlg && dlg.open) {
      dlg.close();
    }
  }

  window.closeAppDialog = closeDialog;

  function snapshotWorkspaceUiState() {
    savedOpenCats = [];
    document.querySelectorAll("details.cat-node[open][data-cat-key]").forEach(function (el) {
      savedOpenCats.push(el.getAttribute("data-cat-key"));
    });
    var active = document.activeElement;
    savedFocusId = active && active.id ? active.id : null;
    var freeNotesEl = document.getElementById("free-notes-area");
    if (freeNotesEl && isFreeNotesDirty()) {
      savedFreeNotes = { value: freeNotesEl.value, dirty: true };
    } else {
      savedFreeNotes = null;
    }
  }

  function restoreWorkspaceUiState() {
    if (savedOpenCats.length) {
      var openSet = {};
      savedOpenCats.forEach(function (k) { openSet[k] = true; });
      document.querySelectorAll("details.cat-node[data-cat-key]").forEach(function (el) {
        if (openSet[el.getAttribute("data-cat-key")]) {
          el.setAttribute("open", "");
        }
      });
    }
    if (savedFreeNotes && savedFreeNotes.dirty) {
      var newFreeNotes = document.getElementById("free-notes-area");
      var newPadForm = document.getElementById("notes-pad-card");
      if (newFreeNotes) {
        newFreeNotes.value = savedFreeNotes.value;
        newFreeNotes.dispatchEvent(new Event("input", { bubbles: true }));
      }
      if (newPadForm && window.Alpine && typeof window.Alpine.$data === "function") {
        try {
          window.Alpine.$data(newPadForm).dirty = true;
        } catch (e) {}
      }
    }
    if (savedFocusId) {
      var target = document.getElementById(savedFocusId);
      if (target && typeof target.focus === "function") {
        window.requestAnimationFrame(function () {
          try { target.focus({ preventScroll: true }); } catch (e) {}
        });
      }
    }
    savedOpenCats = [];
    savedFocusId = null;
    savedFreeNotes = null;
  }

  function drawCanvasFlows(shouldAnimate) {
    var hub = document.querySelector("[data-flow-hub]");
    var leftSvg = document.getElementById("flow-svg-left");
    var leftSlot = document.getElementById("flow-slot-left");
    var rightSvg = document.getElementById("flow-svg-right");
    var rightSlot = document.getElementById("flow-slot-right");
    if (!hub || !leftSlot || !rightSlot || !leftSvg || !rightSvg) return;

    var leftHidden = window.getComputedStyle(leftSlot).display === "none";
    var rightHidden = window.getComputedStyle(rightSlot).display === "none";
    if (leftHidden && rightHidden) {
      leftSvg.textContent = "";
      rightSvg.textContent = "";
      return;
    }

    var leftNodes = Array.prototype.slice.call(document.querySelectorAll("[data-flow-left]"));
    var rightNodes = Array.prototype.slice.call(document.querySelectorAll("[data-flow-right]"));

    var hubRect = hub.getBoundingClientRect();
    var lSlotRect = leftSlot.getBoundingClientRect();
    var rSlotRect = rightSlot.getBoundingClientRect();
    var lRects = leftNodes.map(function (el) {
      return {
        rect: el.getBoundingClientRect(),
        w: el.getAttribute("data-flow-width") || "3",
        empty: el.getAttribute("data-flow-empty") === "1",
        color: el.getAttribute("data-flow-color") || "#2b8a65"
      };
    });
    var rRects = rightNodes.map(function (el) {
      return {
        rect: el.getBoundingClientRect(),
        w: el.getAttribute("data-flow-width") || "3",
        empty: el.getAttribute("data-flow-empty") === "1",
        color: el.getAttribute("data-flow-color") || "#ce4254"
      };
    });

    var animatedPaths = [];

    var lw = Math.max(lSlotRect.width, 1);
    var lh = Math.max(lSlotRect.height, 1);
    leftSvg.setAttribute("viewBox", "0 0 " + lw + " " + lh);
    leftSvg.setAttribute("width", String(lw));
    leftSvg.setAttribute("height", String(lh));
    var lFrag = document.createDocumentFragment();
    var lHubY = hubRect.top - lSlotRect.top + hubRect.height * 0.45;
    var lCount = lRects.length;
    lRects.forEach(function (info, idx) {
      var y1 = info.rect.top - lSlotRect.top + Math.min(info.rect.height * 0.45, 58);
      var spread = lCount > 1 ? ((idx / (lCount - 1)) - 0.5) * 44 : 0;
      var y2 = lHubY + spread;
      var path = document.createElementNS(SVG_NS, "path");
      path.setAttribute("d", "M 0 " + y1.toFixed(1) + " C " + (lw * 0.52).toFixed(1) + " " + y1.toFixed(1) + ", " + (lw * 0.48).toFixed(1) + " " + y2.toFixed(1) + ", " + lw.toFixed(1) + " " + y2.toFixed(1));
      path.setAttribute("fill", "none");
      path.setAttribute("stroke", info.empty ? "#cdb4b2" : info.color);
      path.setAttribute("stroke-width", info.empty ? "2" : info.w);
      path.setAttribute("stroke-linecap", "round");
      path.setAttribute("stroke-opacity", info.empty ? "0.78" : "0.56");
      if (info.empty) path.setAttribute("stroke-dasharray", "5 5");
      lFrag.appendChild(path);
      if (!info.empty && shouldAnimate) animatedPaths.push(path);
    });
    leftSvg.replaceChildren(lFrag);

    var rw = Math.max(rSlotRect.width, 1);
    var rh = Math.max(rSlotRect.height, 1);
    rightSvg.setAttribute("viewBox", "0 0 " + rw + " " + rh);
    rightSvg.setAttribute("width", String(rw));
    rightSvg.setAttribute("height", String(rh));
    var rFrag = document.createDocumentFragment();
    var rHubY = hubRect.top - rSlotRect.top + hubRect.height * 0.45;
    var rCount = rRects.length;
    rRects.forEach(function (info, idx) {
      var spread = rCount > 1 ? ((idx / (rCount - 1)) - 0.5) * Math.min(82, hubRect.height * 0.48) : 0;
      var y1 = rHubY + spread;
      var y2 = info.rect.top - rSlotRect.top + Math.min(info.rect.height * 0.5, 42);
      var path = document.createElementNS(SVG_NS, "path");
      path.setAttribute("d", "M 0 " + y1.toFixed(1) + " C " + (rw * 0.52).toFixed(1) + " " + y1.toFixed(1) + ", " + (rw * 0.48).toFixed(1) + " " + y2.toFixed(1) + ", " + rw.toFixed(1) + " " + y2.toFixed(1));
      path.setAttribute("fill", "none");
      path.setAttribute("stroke", info.empty ? "#cdb4b2" : info.color);
      path.setAttribute("stroke-width", info.empty ? "2" : info.w);
      path.setAttribute("stroke-linecap", "round");
      path.setAttribute("stroke-opacity", info.empty ? "0.78" : "0.56");
      if (info.empty) path.setAttribute("stroke-dasharray", "5 5");
      rFrag.appendChild(path);
      if (!info.empty && shouldAnimate) animatedPaths.push(path);
    });
    rightSvg.replaceChildren(rFrag);

    if (shouldAnimate && hasGsap() && animatedPaths.length) {
      animatedPaths.forEach(function (path, idx) {
        try {
          var len = path.getTotalLength();
          window.gsap.fromTo(
            path,
            { strokeDasharray: len, strokeDashoffset: len },
            {
              strokeDashoffset: 0,
              duration: 0.48,
              delay: idx * 0.03,
              ease: "power2.out",
              onComplete: function () {
                path.removeAttribute("stroke-dasharray");
                path.style.strokeDashoffset = "";
                path.style.strokeDasharray = "";
              }
            }
          );
        } catch (e) {}
      });
    }
  }

  function animateBars(scope) {
    if (!hasGsap()) return;
    var root = scope || document;
    var bars = root.querySelectorAll(
      ".ratio-seg-green, .ratio-seg-rose, .ratio-seg-red, .cat-bar-fill, .goal-track-saved, .goal-track-planned"
    );
    if (!bars.length) return;
    window.gsap.fromTo(
      bars,
      { scaleX: 0, transformOrigin: "left center" },
      { scaleX: 1, duration: 0.42, ease: "power3.out", clearProps: "transform" }
    );
  }

  function animateHubTotal(popCard) {
    var totalEl = document.querySelector("[data-hub-total]");
    if (!totalEl) return;
    var targetVal = parseFloat(totalEl.getAttribute("data-hub-total") || "0");
    if (!hasGsap()) {
      lastHubTotal = targetVal;
      return;
    }
    var fromVal = lastHubTotal === null ? targetVal : lastHubTotal;
    if (Math.abs(targetVal - fromVal) > 0.01) {
      var counter = { v: fromVal };
      window.gsap.to(counter, {
        v: targetVal,
        duration: 0.34,
        ease: "power2.out",
        onUpdate: function () {
          totalEl.textContent = formatBrl(counter.v);
        },
        onComplete: function () {
          totalEl.textContent = formatBrl(targetVal);
        }
      });
      if (popCard) {
        var hubCard = document.querySelector("[data-flow-hub]");
        if (hubCard) {
          window.gsap.fromTo(
            hubCard,
            { scale: 1 },
            { scale: 1.012, duration: 0.11, yoyo: true, repeat: 1, ease: "power2.out", clearProps: "transform" }
          );
        }
      }
    }
    lastHubTotal = targetVal;
  }

  function bindCherrySway() {
    var cherries = document.querySelectorAll(".cherry-sway");
    cherries.forEach(function (el) {
      if (el.dataset.swayBound === "1") return;
      el.dataset.swayBound = "1";
      el.addEventListener("mouseenter", function () {
        if (!hasGsap()) return;
        window.gsap.fromTo(
          el,
          { rotation: 0 },
          {
            rotation: 9,
            duration: 0.14,
            ease: "power1.out",
            onComplete: function () {
              window.gsap.to(el, { rotation: 0, duration: 0.6, ease: "elastic.out(1, 0.38)" });
            }
          }
        );
      });
    });
  }

  function initScrollRevealsOnce() {
    if (!hasGsap() || typeof window.ScrollTrigger === "undefined") return;
    window.gsap.registerPlugin(window.ScrollTrigger);

    ["#objetivos", "#historico", "#calendario"].forEach(function (selector) {
      var section = document.querySelector(selector);
      if (!section) return;
      var targets = section.querySelectorAll(".goals-alloc-card, .goal-card, .goals-empty-card, .history-card, .calendar-frame, .side-stack > *");
      if (!targets.length) return;
      window.gsap.from(targets, {
        y: 16,
        opacity: 0,
        duration: 0.4,
        stagger: 0.05,
        ease: "power2.out",
        clearProps: "transform,opacity",
        scrollTrigger: {
          trigger: section,
          start: "top 90%",
          once: true
        }
      });
    });
  }

  function runInitialChoreography() {
    try {
      applyPrivacyState(window.localStorage.getItem(PRIVACY_KEY) === "1");
    } catch (e) {}

    bindCherrySway();
    drawCanvasFlows(true);
    var totalEl = document.querySelector("[data-hub-total]");
    if (totalEl) lastHubTotal = parseFloat(totalEl.getAttribute("data-hub-total") || "0");

    if (!hasGsap() || hasPlayedInitial) return;
    hasPlayedInitial = true;

    var brand = document.querySelector(".brand-mark");
    if (brand) {
      window.gsap.from(brand, {
        scale: 0.72,
        rotation: -12,
        duration: 0.42,
        ease: "back.out(1.7)",
        clearProps: "transform"
      });
    }

    var cols = document.querySelectorAll(".canvas-col");
    if (cols.length) {
      window.gsap.from(cols, {
        y: 12,
        opacity: 0,
        duration: 0.36,
        stagger: 0.05,
        ease: "power2.out",
        clearProps: "transform,opacity"
      });
    }

    animateBars(document.querySelector("#canvas"));
    initScrollRevealsOnce();
  }

  var rafPending = false;
  function scheduleFlows(animate) {
    if (animate) pendingAnimateFlows = true;
    if (rafPending) return;
    rafPending = true;
    window.requestAnimationFrame(function () {
      rafPending = false;
      var anim = pendingAnimateFlows;
      pendingAnimateFlows = false;
      drawCanvasFlows(anim);
    });
  }

  window.addEventListener("DOMContentLoaded", function () {
    runInitialChoreography();
    var dlg = document.getElementById("app-dialog");
    if (dlg) {
      dlg.addEventListener("click", function (ev) {
        if (ev.target === dlg) closeDialog();
      });
    }
  });

  window.addEventListener("beforeunload", function (ev) {
    if (isFreeNotesDirty()) {
      ev.preventDefault();
      ev.returnValue = "";
    }
  });

  window.addEventListener("resize", function () {
    window.clearTimeout(resizeTimer);
    resizeTimer = window.setTimeout(function () {
      scheduleFlows(false);
    }, 100);
  });

  document.addEventListener("toggle", function (ev) {
    if (ev.target && ev.target.classList && ev.target.classList.contains("cat-node")) {
      scheduleFlows(false);
    }
  }, true);

  document.addEventListener("keydown", function (ev) {
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    var dlg = document.getElementById("app-dialog");
    if (dlg && dlg.open) return;
    var tag = (ev.target && ev.target.tagName || "").toLowerCase();
    if (tag === "input" || tag === "textarea" || tag === "select" || (ev.target && ev.target.isContentEditable)) {
      return;
    }
    var key = ev.key;
    if (key === "n" || key === "N") {
      var btn = document.querySelector("[data-new-entry-trigger]");
      if (btn) { ev.preventDefault(); btn.click(); }
    } else if (key === "/") {
      var sbtn = document.querySelector("[data-search-trigger]");
      if (sbtn) { ev.preventDefault(); sbtn.click(); }
    } else if (key === "p" || key === "P") {
      ev.preventDefault();
      togglePrivacyMode();
    } else if (key === "[") {
      var prevBtn = document.querySelector("[data-nav-prev-month]");
      if (prevBtn) { ev.preventDefault(); prevBtn.click(); }
    } else if (key === "]") {
      var nextBtn = document.querySelector("[data-nav-next-month]");
      if (nextBtn) { ev.preventDefault(); nextBtn.click(); }
    } else if (key === "?") {
      if (window.htmx) {
        ev.preventDefault();
        window.htmx.ajax("GET", "/modal/shortcuts", { target: "#dialog-content", swap: "innerHTML" });
      }
    }
  });

  document.body.addEventListener("htmx:beforeRequest", function () {
    hideGlobalError();
  });

  document.body.addEventListener("htmx:beforeSwap", function (evt) {
    var xhr = evt.detail.xhr;
    if (xhr && xhr.status === 422) {
      evt.detail.shouldSwap = true;
      evt.detail.isError = false;
    }
    if (evt.detail.target && evt.detail.target.id === "workspace") {
      if (window.ScrollTrigger && typeof window.ScrollTrigger.getAll === "function") {
        window.ScrollTrigger.getAll().forEach(function (t) { t.kill(); });
      }
      snapshotWorkspaceUiState();
    }
  });

  document.body.addEventListener("htmx:afterSwap", function (evt) {
    var target = evt.detail.target;
    if (!target) return;
    if (target.id === "dialog-content") {
      openDialog();
      return;
    }
    if (target.id === "day-panel") {
      if (hasGsap()) {
        window.gsap.fromTo(
          target,
          { y: 5, opacity: 0.72 },
          { y: 0, opacity: 1, duration: 0.16, ease: "power2.out", clearProps: "transform,opacity" }
        );
      }
      return;
    }
    if (target.id === "workspace") {
      restoreWorkspaceUiState();
      try {
        applyPrivacyState(window.localStorage.getItem(PRIVACY_KEY) === "1");
      } catch (e) {}
      bindCherrySway();
      scheduleFlows(false);
      animateHubTotal(true);
      initScrollRevealsOnce();
    }
  });

  document.body.addEventListener("closeModal", function () {
    closeDialog();
  });

  document.body.addEventListener("htmx:responseError", function (evt) {
    var status = evt.detail.xhr ? evt.detail.xhr.status : 0;
    if (status === 422) return;
    showGlobalError("Não foi possível salvar ou carregar os dados (erro " + status + "). Tente novamente.");
  });

  document.body.addEventListener("htmx:sendError", function () {
    showGlobalError("Sem conexão com o servidor local. Confirme se o app ainda está rodando e tente de novo.");
  });
})();
