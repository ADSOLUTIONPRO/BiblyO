// SPDX-License-Identifier: EUPL-1.2
// Carnet d'état (lot L9-B, harmonisé en L11-O) : les onglets des vues 2D du livre ; la fenêtre du constat au comptoir
// et aux retours (le même éditeur que la page d'un constat : le choix des parties est dans carnet3d.js). Rien ne
// s'enregistre ici : chaque action passe par un formulaire du serveur, qui revérifie tout.
(function () {
  "use strict";

  // --- Onglets des vues : flèches gauche/droite, Début/Fin, comme un tablist standard ---------------------------
  function selectTab(tab) {
    var list = tab.closest("[role=tablist]");
    var book = tab.closest("[data-cond-book]");
    if (!list || !book) return;
    list.querySelectorAll("[role=tab]").forEach(function (item) {
      var on = item === tab;
      item.setAttribute("aria-selected", on ? "true" : "false");
      item.tabIndex = on ? 0 : -1;
      var panel = document.getElementById(item.getAttribute("aria-controls"));
      if (panel) panel.hidden = !on;
    });
  }

  document.addEventListener("click", function (event) {
    var tab = event.target.closest && event.target.closest("[data-cond-tab]");
    if (tab) selectTab(tab);
  });

  document.addEventListener("keydown", function (event) {
    var tab = event.target.closest && event.target.closest("[data-cond-tab]");
    if (!tab) return;
    var tabs = Array.prototype.slice.call(tab.closest("[role=tablist]").querySelectorAll("[role=tab]"));
    var index = tabs.indexOf(tab);
    var next = null;
    if (event.key === "ArrowRight") next = tabs[(index + 1) % tabs.length];
    if (event.key === "ArrowLeft") next = tabs[(index - 1 + tabs.length) % tabs.length];
    if (event.key === "Home") next = tabs[0];
    if (event.key === "End") next = tabs[tabs.length - 1];
    if (!next) return;
    event.preventDefault();
    selectTab(next);
    next.focus();
  });

  // --- L'éditeur de constat (page, fenêtres du comptoir et des retours) ------------------------------------------
  // Un refus (400, 409) renvoie l'éditeur ou le panneau du retour avec ses erreurs : il s'affiche à sa place (htmx 2
  // ne remplace rien sur une erreur, par défaut). Les autres requêtes en erreur gardent ce comportement.
  document.addEventListener("htmx:beforeSwap", function (event) {
    var target = event.detail.target;
    var status = event.detail.xhr ? event.detail.xhr.status : 0;
    if ((status === 400 || status === 409) && target && target.id &&
        (target.id.indexOf("cond-editeur-") === 0 || target.id.indexOf("cond-retour-") === 0)) {
      event.detail.shouldSwap = true;
      event.detail.isError = false;
    }
  });

  // Après une déclaration : le message « N anomalies ajoutées » reçoit le focus, pour un lecteur d'écran comme au
  // clavier (les erreurs, elles, sont prises par carnet3d.js).
  document.addEventListener("htmx:afterSettle", function () {
    var notice = document.querySelector("[data-cond-notice]:not(.is-seen)");
    if (!notice || document.getElementById("erreurs")) return;
    notice.classList.add("is-seen");
    notice.focus();
  });

  // --- La fenêtre du comptoir et des retours -------------------------------------------------------------------
  function dialog() { return document.getElementById("etat-dialogue"); }

  document.addEventListener("htmx:afterSwap", function (event) {
    var box = dialog();
    if (!box || event.detail.target.id !== "etat-dialogue-corps") return;
    if (!box.open) box.showModal();
    var heading = box.querySelector("h2[id^=cond-titre]");
    if (heading) { heading.tabIndex = -1; heading.focus(); }
  });

  function closeDialog() {
    var box = dialog();
    if (box && box.open) box.close();
    var body = document.getElementById("etat-dialogue-corps");
    if (body) body.replaceChildren();
  }

  // Une confirmation avant « Nécessite une réparation » (le serveur ne fait rien d'autre que ce qui est annoncé).
  document.addEventListener("htmx:confirm", function (event) {
    var form = event.detail.elt && event.detail.elt.closest && event.detail.elt.closest("[data-cond-confirm]");
    if (!form) return;
    event.preventDefault();
    if (window.confirm(form.getAttribute("data-cond-confirm"))) event.detail.issueRequest(true);
  });

  // « Garder ce constat pour le prêt » : la décision rejoint le formulaire du comptoir, qui se met à jour.
  document.addEventListener("etat-comptoir", function (event) {
    var detail = event.detail || {};
    var form = document.getElementById("f-comptoir");
    closeDialog();
    if (!form || !detail.copy || !window.htmx) return;
    var name = "etat_" + detail.copy;
    var input = form.querySelector("input[name='" + name + "']");
    if (!input) {
      input = document.createElement("input");
      input.type = "hidden";
      input.name = name;
      form.appendChild(input);
    }
    input.value = detail.decision;
    window.htmx.ajax("POST", "/comptoir/etat", { source: form, target: "#comptoir-etat", swap: "innerHTML" });
  });
  document.addEventListener("etat-rendu", onReturned);
  document.addEventListener("etat-ferme", closeDialog);

  // Un retour enregistré avec son constat (depuis la fenêtre) : le panneau de ce livre se met à jour.
  function onReturned(event) {
    var detail = event.detail || {};
    closeDialog();
    var panel = document.querySelector("[data-cond-retour='" + detail.copy + "']");
    if (panel && window.htmx) {
      var query = detail.loan ? "?pret=" + encodeURIComponent(detail.loan) : "";
      window.htmx.ajax("GET", "/etat/retour/" + detail.copy + query, { source: panel, target: panel, swap: "outerHTML" });
    }
  }
})();
