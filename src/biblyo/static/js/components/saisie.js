// SPDX-License-Identifier: EUPL-1.2
// Saisie protégée (complément L11-N3 et N7). Une fiche modifiée et non enregistrée ne se quitte pas en silence : trois
// choix, « Mettre de côté et continuer » (le brouillon de l'assistant, rien n'est appliqué à la notice), « Abandonner
// mes modifications », « Rester sur la fiche ». Aucun enregistrement implicite. Pendant l'envoi : indicateur, et pas de
// second envoi. Ctrl + Entrée : enregistrer et passer au suivant. Les textes viennent du gabarit (data-*).
(function () {
  "use strict";

  function serialize(form) {
    var parts = [];
    new FormData(form).forEach(function (value, key) {
      if (key !== "zone" && key !== "_csrf" && typeof value === "string") parts.push(key + "=" + value);
    });
    return parts.join("&");
  }

  function localPath(href) {
    try {
      var url = new URL(href, window.location.href);
      if (url.origin !== window.location.origin) return "";
      return url.pathname + url.search + url.hash;
    } catch (error) {
      return "";
    }
  }

  function init() {
    var form = document.querySelector("form[data-garde]");
    if (!form) return;
    var initial = serialize(form);
    var dirty = false;
    var sending = false;
    var pending = "";
    var dialog = document.getElementById("garde-saisie");
    var state = form.querySelector("[data-etat-saisie]");
    var zoneInput = form.querySelector("[data-zone-courante]");

    function check() {
      dirty = serialize(form) !== initial;
      form.classList.toggle("is-dirty", dirty);
    }
    form.addEventListener("input", check);
    form.addEventListener("change", check);
    // Les lignes de contributeurs ajoutées par htmx comptent aussi
    document.body.addEventListener("htmx:afterSwap", check);

    // La rubrique où l'on travaille : « Enregistrer et suivant » rouvre la même au tome suivant.
    form.addEventListener("focusin", function (event) {
      var zone = event.target.closest("[data-zone-code]");
      if (zone && zoneInput) zoneInput.value = zone.getAttribute("data-zone-code");
    });

    // Pendant l'envoi, plus de suggestions : une requête lancée alors serait coupée par le changement de page (WebKit
    // le signale comme une erreur). Celles en attente sont annulées, celles en cours interrompues.
    document.body.addEventListener("htmx:beforeRequest", function (event) {
      if (sending && form.contains(event.target)) event.preventDefault();
    });

    form.addEventListener("submit", function (event) {
      if (sending) {
        event.preventDefault();
        return;
      }
      sending = true;
      if (window.htmx) {
        form.querySelectorAll("[hx-get]").forEach(function (element) { window.htmx.trigger(element, "htmx:abort"); });
      }
      var button = event.submitter;
      form.setAttribute("aria-busy", "true");
      form.classList.add("is-saving");
      if (button) button.classList.add("is-busy");
      if (state) {
        state.textContent = button && button.name === "action"
          ? form.getAttribute("data-msg-brouillon") || ""
          : form.getAttribute("data-msg-envoi") || "";
        state.classList.remove("sr");
      }
      // Après l'envoi (la valeur du bouton choisi part avec le formulaire) : plus de double clic possible.
      window.setTimeout(function () {
        form.querySelectorAll("button[type=submit]").forEach(function (item) { item.disabled = true; });
      }, 0);
    });
    // Retour arrière du navigateur sur une page gardée en mémoire : boutons de nouveau utilisables.
    window.addEventListener("pageshow", function (event) {
      if (!event.persisted) return;
      sending = false;
      form.removeAttribute("aria-busy");
      form.classList.remove("is-saving");
      form.querySelectorAll("button[type=submit]").forEach(function (item) {
        item.disabled = false;
        item.classList.remove("is-busy");
      });
    });

    window.addEventListener("beforeunload", function (event) {
      if (dirty && !sending) {
        event.preventDefault();
        event.returnValue = "";
      }
    });

    // Un lien quitte la fiche : si la saisie a changé, on demande d'abord.
    document.addEventListener("click", function (event) {
      if (!dirty || sending || event.defaultPrevented || event.button !== 0) return;
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      var link = event.target.closest("a[href]");
      if (!link || link.target === "_blank" || link.hasAttribute("download")) return;
      var href = link.getAttribute("href") || "";
      if (href.charAt(0) === "#") return;
      var path = localPath(link.href);
      if (!path) return;
      event.preventDefault();
      pending = path;
      if (dialog && typeof dialog.showModal === "function") {
        dialog.showModal();
      } else if (window.confirm(form.getAttribute("data-msg-quitter") || "")) {
        dirty = false;
        window.location.assign(pending);
      }
    }, true);

    if (dialog) {
      dialog.addEventListener("click", function (event) {
        var target = event.target.closest("button");
        if (!target) return;
        if (target.hasAttribute("data-garde-rester")) {
          dialog.close();
        } else if (target.hasAttribute("data-garde-quitter")) {
          dirty = false;
          dialog.close();
          window.location.assign(pending);
        } else if (target.hasAttribute("data-garde-brouillon")) {
          var draft = form.querySelector("[data-draft]");
          var after = form.querySelector("input[name=apres]");
          if (!after) {
            after = document.createElement("input");
            after.type = "hidden";
            after.name = "apres";
            form.appendChild(after);
          }
          after.value = pending;
          dialog.close();
          if (draft && typeof form.requestSubmit === "function") form.requestSubmit(draft);
          else if (draft) draft.click();
        }
      });
    }

    // Ctrl (ou Cmd) + Entrée : enregistrer et passer au suivant ; sinon, enregistrer.
    form.addEventListener("keydown", function (event) {
      if (event.key !== "Enter" || !(event.ctrlKey || event.metaKey)) return;
      var next = form.querySelector("[data-save-next]") || form.querySelector("[data-save]");
      if (!next) return;
      event.preventDefault();
      if (typeof form.requestSubmit === "function") form.requestSubmit(next);
      else next.click();
    });

    // Un lien « À compléter en priorité » ouvre sa rubrique repliée, puis donne le focus au champ.
    form.addEventListener("click", function (event) {
      var link = event.target.closest("a[data-zone-lien]");
      if (!link) return;
      var target = document.getElementById((link.getAttribute("href") || "").slice(1));
      if (!target) return;
      var folded = target.closest("details");
      while (folded) {
        folded.open = true;
        folded = folded.parentElement ? folded.parentElement.closest("details") : null;
      }
      var field = target.querySelector("input:not([type=hidden]), select, textarea, a.btn");
      if (field) {
        event.preventDefault();
        target.scrollIntoView({ block: "center" });
        field.focus({ preventScroll: true });
      }
    });

    // Focus à l'arrivée : les erreurs d'abord ; sinon la rubrique demandée ; sinon le titre (changement de tome).
    var errors = document.getElementById("erreurs");
    var zone = form.getAttribute("data-zone");
    if (errors) {
      errors.setAttribute("tabindex", "-1");
      errors.focus();
    } else if (zone && zone !== "essentiel" && !window.location.hash) {
      var section = document.getElementById("zone-" + zone);
      if (section) {
        var fold = section.querySelector("details.fz-fold");
        if (fold) fold.open = true;
        section.scrollIntoView({ block: "start" });
        var first = section.querySelector("input:not([type=hidden]), select, textarea");
        if (first) first.focus({ preventScroll: true });
      }
    } else if (!window.location.hash) {
      var title = document.getElementById("titre-page");
      if (title) title.focus({ preventScroll: true });
    }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
