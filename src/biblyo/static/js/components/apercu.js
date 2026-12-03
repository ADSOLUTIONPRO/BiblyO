// SPDX-License-Identifier: EUPL-1.2
// Aperçu agrandi d'une couverture (lot L11) : miniatures des séries, dos des étagères, listes d'exemplaires.
// Tout élément portant `data-apercu` (l'adresse de la vignette rangée) l'ouvre : au survol de la souris, au focus du
// clavier (Échap le referme) et à l'appui long au toucher. Un appui court garde son effet ordinaire : le lien ouvre la
// fiche, rien n'est intercepté. Sans ce fichier, rien ne manque : l'aperçu est un confort, jamais le seul accès.
// Un seul élément flottant, posé dans <body> : hors des niveaux d'étagère qui défilent, il n'est jamais rogné.
(function () {
  "use strict";

  var LONG_PRESS = 450;
  var MOVE_TOLERANCE = 10;
  var panel = null;
  var image = null;
  var caption = null;
  var current = null;
  var timer = null;
  var press = null;
  var swallowClick = false;

  function ensurePanel() {
    if (panel && document.body.contains(panel)) return panel;
    panel = document.createElement("div");
    panel.className = "cover-preview";
    panel.setAttribute("aria-hidden", "true");
    panel.hidden = true;
    image = document.createElement("img");
    image.alt = "";
    image.decoding = "async";
    caption = document.createElement("span");
    caption.className = "cp-t";
    panel.appendChild(image);
    panel.appendChild(caption);
    document.body.appendChild(panel);
    return panel;
  }

  function source(node) {
    return node && node.closest ? node.closest("[data-apercu]") : null;
  }

  function place(target) {
    var box = target.getBoundingClientRect();
    var width = panel.offsetWidth || 180;
    var height = panel.offsetHeight || 290;
    var gap = 12;
    var left = box.right + gap;
    if (left + width > window.innerWidth - 8) left = box.left - width - gap;
    if (left < 8) left = Math.max(8, Math.min(window.innerWidth - width - 8, box.left));
    var top = box.top + box.height / 2 - height / 2;
    top = Math.max(8, Math.min(window.innerHeight - height - 8, top));
    panel.style.left = Math.round(left) + "px";
    panel.style.top = Math.round(top) + "px";
  }

  function show(target) {
    var url = target.getAttribute("data-apercu");
    if (!url) return;
    ensurePanel();
    current = target;
    if (image.getAttribute("src") !== url) image.setAttribute("src", url);
    caption.textContent = target.getAttribute("data-apercu-titre") || "";
    panel.hidden = false;
    place(target);
  }

  function hide() {
    clearTimeout(timer);
    timer = null;
    current = null;
    if (panel) panel.hidden = true;
  }

  function later(target) {
    clearTimeout(timer);
    timer = setTimeout(function () {
      show(target);
    }, 120);
  }

  // Souris
  document.addEventListener("mouseover", function (event) {
    var target = source(event.target);
    if (target && target !== current) later(target);
  });
  document.addEventListener("mouseout", function (event) {
    var target = source(event.target);
    if (target && !target.contains(event.relatedTarget)) hide();
  });

  // Clavier
  document.addEventListener("focusin", function (event) {
    var target = source(event.target);
    if (target) show(target);
    else if (current) hide();
  });
  document.addEventListener("focusout", function (event) {
    if (source(event.target) && !source(event.relatedTarget)) hide();
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && current) hide();
  });

  // Toucher : l'appui long ouvre l'aperçu ; le clic qui suit est alors ignoré (le doigt voulait voir, pas ouvrir).
  document.addEventListener("pointerdown", function (event) {
    if (event.pointerType !== "touch") return;
    var target = source(event.target);
    if (!target) {
      if (current) hide();
      return;
    }
    press = { target: target, x: event.clientX, y: event.clientY };
    clearTimeout(timer);
    timer = setTimeout(function () {
      if (!press) return;
      swallowClick = true;
      show(press.target);
      press = null;
    }, LONG_PRESS);
  });
  document.addEventListener("pointermove", function (event) {
    if (!press) return;
    if (Math.abs(event.clientX - press.x) > MOVE_TOLERANCE || Math.abs(event.clientY - press.y) > MOVE_TOLERANCE) {
      clearTimeout(timer);
      press = null;
    }
  });
  ["pointerup", "pointercancel"].forEach(function (name) {
    document.addEventListener(name, function () {
      if (press) {
        clearTimeout(timer);
        press = null;
      }
    });
  });
  document.addEventListener(
    "click",
    function (event) {
      if (!swallowClick) return;
      swallowClick = false;
      if (source(event.target)) {
        event.preventDefault();
        event.stopPropagation();
      }
    },
    true
  );
  document.addEventListener("contextmenu", function (event) {
    if (current && source(event.target)) event.preventDefault();
  });

  // Au défilement (de la page ou d'un niveau d'étagère) : l'aperçu suit sa cible, et se ferme si elle sort de l'écran.
  // Le focus clavier fait défiler jusqu'à l'élément : fermer ici refermerait l'aperçu qu'il vient d'ouvrir.
  var pending = false;
  function follow() {
    pending = false;
    if (!current) return;
    var box = current.getBoundingClientRect();
    var gone = box.bottom < 0 || box.top > window.innerHeight || box.right < 0 || box.left > window.innerWidth;
    if (gone) hide();
    else place(current);
  }
  document.addEventListener(
    "scroll",
    function () {
      if (!current || pending) return;
      pending = true;
      window.requestAnimationFrame(follow);
    },
    { capture: true, passive: true }
  );
  window.addEventListener("resize", hide);
  document.addEventListener("htmx:beforeSwap", hide);
})();
