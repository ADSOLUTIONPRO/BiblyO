// SPDX-License-Identifier: EUPL-1.2
// Navigation de tome en tome (complément L11-N1, N2, N7).
// - Touches « < » et « > » (hors d'un champ) : tome précédent, tome suivant — les mêmes liens que la barre, donc la
//   même protection de la saisie en cours. Une touche simple, sans AltGr, sur les claviers français.
// - Frise d'une série : flèches qui la font défiler.
// - Visionneuse : parcourir les couvertures dans l'ordre, ouvrir la fiche du tome, flèches du clavier.
(function () {
  "use strict";

  function typing(event) {
    var element = event.target;
    return element.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].indexOf(element.tagName) !== -1;
  }

  function shortcuts() {
    if (!document.querySelector("[data-tomes]")) return;
    document.addEventListener("keydown", function (event) {
      if (event.metaKey || event.ctrlKey || event.altKey || typing(event)) return;
      if (document.querySelector("dialog[open]")) return;
      var direction = event.key === "<" ? "prev" : event.key === ">" ? "next" : "";
      if (!direction) return;
      var link = document.querySelector('[data-tomes] [data-tome-nav="' + direction + '"]');
      if (!link) return;
      event.preventDefault();
      link.click(); // un lien : la saisie protégée s'en mêle ; un choix (plusieurs notices) : il s'ouvre
      if (link.tagName === "SUMMARY") link.focus();
    });
  }

  function strips() {
    document.querySelectorAll("[data-defile]").forEach(function (button) {
      var target = document.getElementById(button.getAttribute("aria-controls") || "");
      if (!target) return;
      function update() {
        var max = target.scrollWidth - target.clientWidth - 2;
        var prev = button.getAttribute("data-defile") === "-1";
        button.disabled = prev ? target.scrollLeft <= 2 : target.scrollLeft >= max;
      }
      button.addEventListener("click", function () {
        var step = Math.max(target.clientWidth * 0.8, 120) * Number(button.getAttribute("data-defile"));
        target.scrollBy({ left: step, behavior: "smooth" });
      });
      target.addEventListener("scroll", update, { passive: true });
      window.addEventListener("resize", update);
      update();
    });
  }

  function viewer() {
    var dialog = document.getElementById("visionneuse");
    var opener = document.querySelector("[data-visionneuse]");
    if (!dialog || !opener) return;
    var items = Array.prototype.slice.call(document.querySelectorAll("[data-v-titre]"));
    if (!items.length) {
      opener.hidden = true;
      return;
    }
    var image = dialog.querySelector("[data-v-image]");
    var placeholder = dialog.querySelector("[data-v-vide]");
    var title = dialog.querySelector("[data-v-legende]");
    var position = dialog.querySelector("[data-v-position]");
    var open = dialog.querySelector("[data-v-ouvrir]");
    var prev = dialog.querySelector("[data-v-prec]");
    var next = dialog.querySelector("[data-v-suiv]");
    var index = 0;

    function show(at) {
      index = Math.max(0, Math.min(items.length - 1, at));
      var item = items[index];
      var source = item.getAttribute("data-v-src");
      if (source) {
        image.src = source;
        image.alt = item.getAttribute("data-v-titre");
        image.hidden = false;
        placeholder.hidden = true;
      } else {
        image.hidden = true;
        image.removeAttribute("src");
        placeholder.hidden = false;
        placeholder.textContent = item.getAttribute("data-v-titre");
      }
      title.textContent = item.getAttribute("data-v-titre");
      position.textContent = (index + 1) + " / " + items.length;
      open.href = item.getAttribute("data-v-href");
      prev.disabled = index === 0;
      next.disabled = index === items.length - 1;
    }

    opener.addEventListener("click", function () {
      var start = items.indexOf(document.activeElement && document.activeElement.closest("[data-v-titre]"));
      show(start > 0 ? start : 0);
      dialog.showModal();
      next.focus();
    });
    prev.addEventListener("click", function () { show(index - 1); });
    next.addEventListener("click", function () { show(index + 1); });
    dialog.addEventListener("keydown", function (event) {
      if (event.key === "ArrowLeft") {
        event.preventDefault();
        show(index - 1);
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        show(index + 1);
      }
    });
    // Revenir à la série exactement au tome regardé : la fermeture amène son ancre à l'écran.
    dialog.addEventListener("close", function () {
      var item = items[index];
      if (item && item.id) item.scrollIntoView({ block: "center" });
    });
  }

  function init() {
    shortcuts();
    strips();
    viewer();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
