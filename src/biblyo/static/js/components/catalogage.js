// SPDX-License-Identifier: EUPL-1.2
// Lot L10 : l'assistant de saisie dans une grande fenêtre, et la protection contre la perte d'une saisie.
// Sans ce script, tout fonctionne en pages complètes : chaque lien et chaque formulaire ont une adresse.
(function () {
  "use strict";

  function dialog() { return document.getElementById("assistant-dialogue"); }

  // Une saisie modifiée et non enregistrée : une fenêtre ou une page ne se ferme pas sans le dire.
  function dirtyForms(root) {
    return Array.prototype.filter.call((root || document).querySelectorAll("form[data-guard]"), function (form) {
      return form.dataset.dirty === "1";
    });
  }

  document.addEventListener("input", function (event) {
    var form = event.target.closest && event.target.closest("form[data-guard]");
    if (form) form.dataset.dirty = "1";
  });
  document.addEventListener("change", function (event) {
    var form = event.target.closest && event.target.closest("form[data-guard]");
    if (form) form.dataset.dirty = "1";
  });
  document.addEventListener("submit", function (event) {
    var form = event.target.closest && event.target.closest("form[data-guard]");
    if (form) delete form.dataset.dirty;
  }, true);

  var MESSAGE = "Des modifications ne sont pas enregistrées. Les abandonner ?";

  window.addEventListener("beforeunload", function (event) {
    if (dirtyForms().length) {
      event.preventDefault();
      event.returnValue = MESSAGE;
    }
  });

  // Quitter une étape (lien de navigation de l'assistant) avec une saisie non enregistrée : on demande.
  document.addEventListener("click", function (event) {
    var link = event.target.closest && event.target.closest("[data-wiz-nav],[data-wiz-classic],[data-wiz-finish],[data-wiz-close]");
    if (!link) return;
    var root = link.closest("[data-wiz]");
    if (root && dirtyForms(root).length && !window.confirm(MESSAGE)) {
      event.preventDefault();
      event.stopPropagation();
      return;
    }
    if (root) dirtyForms(root).forEach(function (form) { delete form.dataset.dirty; });
    if (link.hasAttribute("data-wiz-close")) {
      var box = dialog();
      if (box && box.open) box.close();
    }
  }, true);

  // Échap ou clic sur le fond : une fenêtre ne se ferme pas sur une saisie en cours sans confirmation. Capturé avant
  // app.js, qui ferme la fenêtre du dessus sur Échap et sur un clic hors de son cadre.
  function guardTop(event) {
    var open = document.querySelectorAll("dialog[open]");
    var top = open.length ? open[open.length - 1] : null;
    if (!top || !dirtyForms(top).length) return;
    if (window.confirm(MESSAGE)) {
      dirtyForms(top).forEach(function (form) { delete form.dataset.dirty; });
      return;
    }
    event.preventDefault();
    event.stopPropagation();
  }
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") guardTop(event);
  }, true);
  document.addEventListener("click", function (event) {
    if (event.target.tagName !== "DIALOG") return;
    var box = event.target.getBoundingClientRect();
    var inside = event.clientX >= box.left && event.clientX <= box.right &&
      event.clientY >= box.top && event.clientY <= box.bottom;
    if (!inside) guardTop(event);
  }, true);
  document.addEventListener("cancel", function (event) {
    if (event.target.tagName === "DIALOG" && dirtyForms(event.target).length) event.preventDefault();
  }, true);

  // L'étape arrive dans la fenêtre : on l'ouvre, et le focus va au titre de l'étape.
  document.addEventListener("htmx:afterSwap", function (event) {
    var box = dialog();
    if (!box || event.detail.target.id !== "assistant-corps") return;
    if (!box.open) box.showModal();
    var heading = box.querySelector("#wiz-etape-titre") || box.querySelector("#assistant-titre");
    if (heading) { heading.tabIndex = -1; heading.focus(); }
  });

  // En fermant l'assistant, la fiche se recharge : la complétude et les sections reflètent ce qui a été enregistré.
  document.addEventListener("close", function (event) {
    if (event.target.id === "assistant-dialogue") window.location.reload();
  }, true);

  // Une saisie refusée par le serveur rouvre la fenêtre de son formulaire (dates, identifiants).
  document.addEventListener("DOMContentLoaded", function () {
    var box = document.querySelector("dialog[data-open-on-load]");
    if (box && !box.open) box.showModal();
  });
})();
