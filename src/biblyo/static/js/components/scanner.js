// SPDX-License-Identifier: EUPL-1.2
// Scanner universel (lots L8 et L9). Une douchette USB ou Bluetooth est un clavier (HID) : elle tape le code très vite,
// puis Entrée ou Tab, parfois les deux (Tab puis Entrée, ou CR+LF : deux Entrée). Ce fichier :
// - ouvre la fenêtre « Scanner » depuis le bouton permanent ;
// - envoie un code dès sa touche finale, Entrée comme Tab. Le code est pris **à ce moment-là** et part tel quel ; le
//   champ est vidé tout de suite pour la lecture suivante. Une seconde touche finale arrive donc sur un champ vide :
//   elle est ignorée, au lieu de relancer l'envoi avec un champ vide (défaut L9 : la fiche ne s'affichait pas) ;
// - n'efface jamais un code en silence : pendant l'envoi, « Recherche de « … » » ; en cas d'échec (réseau, serveur,
//   session, délai), le code reste à l'écran avec l'explication et un bouton « Réessayer » ;
// - sur un poste de prêt où elle est activée (désactivée par défaut), capte hors de tout champ une frappe **rapide**
//   terminée par Entrée ou Tab, et l'envoie au bon endroit : au champ de scan de la page (comptoir, retours, rangement,
//   inventaire), sinon à la fenêtre « Scanner ». Jamais pendant la saisie d'un formulaire ou d'un mot de passe, jamais
//   quand une autre fenêtre est ouverte ;
// - mesure, dans l'assistant « Configurer ma douchette », la touche finale (simple ou double) et la cadence de frappe.
// Le serveur ne fait qu'identifier : rien n'est écrit parce qu'un code a été lu.
(function () {
  "use strict";

  // Seuils de la lecture partout. Les mêmes valeurs sont dans `modules/scan/diagnosis.py` (un test le vérifie).
  var STANDARD = { gap: 60, average: 45, length: 3 }; // ms au plus entre deux caractères, ms en moyenne, caractères
  var SLOW = { gap: 120, average: 80, length: 6 }; // « douchette lente » (Bluetooth) : plus tolérant, codes plus longs
  var SETTLE_MS = 300; // une seconde touche finale dans ce délai appartient à la même lecture
  var DOUBLE_SCAN_MS = 1500; // le même code relu aussitôt (douchette qui rebondit, mode continu) est ignoré
  var TEST_IDLE_MS = 600; // assistant : sans touche finale, la lecture est jugée finie après ce silence
  var PREFERENCE = "biblyo.scanner.partout";
  var SLOW_PREFERENCE = "biblyo.scanner.lente";

  function stored(name) {
    try { return window.localStorage.getItem(name) === "oui"; } catch (error) { return false; }
  }

  function store(name, enabled) {
    try { window.localStorage.setItem(name, enabled ? "oui" : "non"); } catch (error) { /* stockage indisponible */ }
  }

  function thresholds() { return stored(SLOW_PREFERENCE) ? SLOW : STANDARD; }

  function editable(element) {
    if (!element || element === document.body) return false;
    if (element.isContentEditable) return true;
    return ["INPUT", "TEXTAREA", "SELECT"].indexOf(element.tagName) !== -1;
  }

  function fill(template, code) { return (template || "").split("{code}").join(code); }

  // --- Message d'état d'un scan : en cours, échec expliqué, code conservé ------------------------------------------
  // `[data-scan-status]` porte ses textes (traduits par le serveur) dans ses attributs `data-msg-*`.
  var Status = {
    show: function (zone, kind, code, retry) {
      if (!zone) return;
      zone.replaceChildren();
      zone.hidden = false;
      zone.className = "scan-status scan-status-" + (kind === "pending" ? "pending" : kind === "double" ? "info" : "error");
      zone.setAttribute("role", kind === "pending" || kind === "double" ? "status" : "alert");
      var text = document.createElement("span");
      text.textContent = fill(zone.getAttribute("data-msg-" + kind) || zone.getAttribute("data-msg-server"), code);
      zone.appendChild(text);
      if (kind === "expired") {
        // Reconnexion, puis retour à cette même page : le code reste écrit ici en attendant.
        var login = document.createElement("a");
        login.className = "btn btn-s btn-sm";
        login.href = "/connexion?suivant=" + encodeURIComponent(window.location.pathname);
        login.textContent = zone.getAttribute("data-msg-login");
        zone.appendChild(login);
      } else if (kind === "denied") {
        // Session expirée ou page trop ancienne : réessayer ne servirait à rien, recharger rétablit la session (ou
        // mène à la connexion). Le code reste écrit dans le message jusque-là.
        var reload = document.createElement("button");
        reload.type = "button";
        reload.className = "btn btn-s btn-sm";
        reload.textContent = zone.getAttribute("data-msg-reload");
        reload.addEventListener("click", function () { window.location.reload(); });
        zone.appendChild(reload);
      } else if (retry) {
        var button = document.createElement("button");
        button.type = "button";
        button.className = "btn btn-s btn-sm";
        button.textContent = zone.getAttribute("data-msg-retry");
        button.addEventListener("click", function () { retry(); });
        zone.appendChild(button);
      }
    },
    clear: function (zone) {
      if (!zone) return;
      zone.replaceChildren();
      zone.hidden = true;
    },
    // Ce qu'une réponse en échec veut dire pour la personne au comptoir.
    kind: function (event) {
      if (event.type === "htmx:timeout") return "timeout";
      if (event.type === "htmx:sendError") return "network";
      var status = event.detail && event.detail.xhr ? event.detail.xhr.status : 0;
      if (status === 0) return "network";
      if (status === 401 || status === 403) return "denied";
      if (status === 413 || status === 422 || status === 400) return "refused";
      if (status === 503) return "maintenance";
      return "server";
    },
  };
  window.biblyoScanStatus = Status;

  // Une session expirée répond « va à la page de connexion » (HX-Redirect). Pour un scan, on ne part pas en silence :
  // le code reste à l'écran avec « Session expirée » et un bouton pour se reconnecter.
  function expired(event) {
    var xhr = event.detail && event.detail.xhr;
    var target = xhr && xhr.getResponseHeader && xhr.getResponseHeader("HX-Redirect");
    return Boolean(target) && target.indexOf("/connexion") === 0;
  }
  Status.expired = expired;
  var FAILURES = ["htmx:responseError", "htmx:sendError", "htmx:timeout"];

  // --- Lecture rapide dans un champ de scan -------------------------------------------------------------------------
  // Une touche finale qui suit une frappe rapide (une douchette) marque la fin d'une lecture. Une seconde touche finale
  // dans les 300 ms (Tab puis Entrée, CR+LF) appartient à la même lecture : elle ne doit ni renvoyer le formulaire ni
  // emmener le focus ailleurs. Une main qui tape Tab ensuite, plus lentement, garde le Tab normal.
  var typing = new WeakMap();

  document.addEventListener("keydown", function (event) {
    var field = event.target;
    if (!field.matches || !field.matches("[data-scan-field]")) return;
    var track = typing.get(field) || { times: [], finished: -Infinity };
    if (event.key === "Enter" || event.key === "Tab") {
      var count = track.times.length;
      var average = count > 1 ? (track.times[count - 1] - track.times[0]) / (count - 1) : Infinity;
      if (count >= STANDARD.length && average <= SLOW.average) track.finished = event.timeStamp;
      track.times = [];
    } else if (event.key.length === 1) {
      track.times.push(event.timeStamp);
    }
    typing.set(field, track);
  }, true);

  // Vrai si `event` est une touche finale en trop, juste après une lecture rapide terminée dans ce champ.
  function strayTerminator(field, event) {
    var track = typing.get(field);
    return Boolean(track) && !track.times.length && event.timeStamp - track.finished < SETTLE_MS
      && event.timeStamp !== track.finished;
  }

  // --- La fenêtre « Scanner » -----------------------------------------------------------------------------------
  function dialog() { return document.getElementById("scanner"); }

  function openScanner() {
    var box = dialog();
    if (!box) return null;
    if (!box.open) box.showModal();
    var field = box.querySelector("[data-scan-field]");
    if (field) field.focus();
    return field;
  }

  // Page des codes d'essai : le bouton « Imprimer ».
  document.addEventListener("click", function (event) {
    if (event.target.closest && event.target.closest("[data-print]")) window.print();
  });

  document.addEventListener("click", function (event) {
    var opener = event.target.closest && event.target.closest("[data-scan-open]");
    if (!opener || !dialog()) return;
    event.preventDefault();
    openScanner();
  });

  // --- Formulaires de scan (fenêtre, page « Scanner », inventaire, rangement) --------------------------------------
  // Un formulaire `[data-scan-form]` envoie par `htmx.ajax` le code pris à la touche finale, vers `data-scan-target`.
  // Sans `data-scan-target` (rangement), c'est un envoi classique de la page, protégé contre un second envoi.
  var states = new WeakMap();
  // Page rendue par le bouton « Précédent » depuis le cache du navigateur : un envoi d'avant ne bloque rien.
  window.addEventListener("pageshow", function (event) { if (event.persisted) states = new WeakMap(); });

  function stateOf(form) {
    var state = states.get(form);
    if (!state) { state = { code: "", at: 0, terminator: 0, sent: false, pending: false }; states.set(form, state); }
    return state;
  }

  function statusOf(form) {
    var id = form.getAttribute("data-scan-status");
    return id ? document.getElementById(id) : form.querySelector("[data-scan-status]");
  }

  function send(form, code) {
    var state = stateOf(form);
    var zone = statusOf(form);
    var target = document.querySelector(form.getAttribute("data-scan-target"));
    var values = {};
    values[form.querySelector("[data-scan-field]").name] = code;
    state.code = code;
    state.at = Date.now();
    state.pending = true;
    Status.show(zone, "pending", code);
    if (target) target.setAttribute("aria-busy", "true");
    window.htmx.ajax("POST", form.getAttribute("action"), {
      source: form, target: target, swap: "innerHTML", values: values,
    });
  }

  // La touche finale (ou l'envoi du formulaire) : `true` si l'événement est pris en charge ici.
  function scan(form) {
    var field = form.querySelector("[data-scan-field]");
    if (!field) return false;
    var state = stateOf(form);
    var now = Date.now();
    var code = field.value.trim();
    field.value = "";
    if (!code) return true; // seconde touche finale, ou Entrée sur un champ vide : rien ne part
    state.terminator = now;
    if (!form.hasAttribute("data-scan-target")) {
      // Envoi classique (rangement) : une seule fois, même si la douchette envoie Tab puis Entrée.
      field.value = code;
      if (state.sent) return true;
      if (!form.checkValidity()) { form.reportValidity(); return true; }
      state.sent = true;
      form.submit();
      return true;
    }
    if (!window.htmx) { field.value = code; return false; }
    if (code === state.code && now - state.at < DOUBLE_SCAN_MS) {
      Status.show(statusOf(form), "double", code);
      return true;
    }
    send(form, code);
    return true;
  }

  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (!form.matches || !form.matches("[data-scan-form]")) return;
    if (scan(form)) event.preventDefault();
  }, true);

  document.addEventListener("keydown", function (event) {
    var field = event.target;
    if (!field.matches || !field.matches("[data-scan-field]:not([data-scan-enter])") || !field.form) return;
    if (event.key !== "Tab" || event.shiftKey) return;
    var state = stateOf(field.form);
    if (field.value.trim()) {
      event.preventDefault();
      scan(field.form);
    } else if (strayTerminator(field, event) || (state.pending && Date.now() - state.terminator < SETTLE_MS)) {
      // Entrée puis Tab d'une même lecture : le Tab ne doit pas emmener le focus hors du champ. Un Tab tapé à la main
      // ensuite garde son rôle.
      event.preventDefault();
    }
  });

  document.addEventListener("htmx:beforeOnLoad", function (event) {
    var form = event.detail.elt;
    if (!form || !form.matches || !form.matches("[data-scan-form], [data-scan-test]") || !expired(event)) return;
    event.preventDefault();
    var code = form.matches("[data-scan-form]") ? stateOf(form).code : "";
    Status.show(statusOf(form), "expired", code);
  });

  FAILURES.forEach(function (name) {
    document.addEventListener(name, function (event) {
      var form = event.detail.elt;
      if (!form || !form.matches || !form.matches("[data-scan-form]")) return;
      var state = stateOf(form);
      var code = state.code;
      state.code = ""; // un nouvel essai du même code n'est pas une double lecture
      Status.show(statusOf(form), Status.kind(event), code, function () { send(form, code); });
    });
  });

  document.addEventListener("htmx:afterRequest", function (event) {
    var form = event.detail.elt;
    if (!form || !form.matches || !form.matches("[data-scan-form]")) return;
    stateOf(form).pending = false;
    var target = document.querySelector(form.getAttribute("data-scan-target"));
    if (target) target.removeAttribute("aria-busy");
    if (event.detail.successful) Status.clear(statusOf(form));
    var field = form.querySelector("[data-scan-field]");
    // Le focus revient au champ s'il s'est perdu (fenêtre, page) ; il n'est jamais arraché à un autre champ.
    var active = document.activeElement;
    if (field && (!active || active === document.body || !active.isConnected)) field.focus();
  });

  // --- Capture globale : une lecture hors de tout champ ----------------------------------------------------------
  var burst = { text: "", first: 0, previous: 0 };
  var delivered = -Infinity; // instant (event.timeStamp) de la dernière lecture remise : aucune au chargement

  function reset() { burst = { text: "", first: 0, previous: 0 }; }

  function deliver(code) {
    var zone = document.querySelector("main [data-scan-field]");
    var field = zone || openScanner();
    if (!field) return;
    field.focus();
    field.value = code;
    if (field.hasAttribute("data-scan-enter")) {
      // Comptoir et retours : leur composant reçoit la touche Entrée et gère sa file de codes.
      field.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
    } else if (field.form && !scan(field.form)) {
      field.form.requestSubmit();
    }
  }

  document.addEventListener("keydown", function (event) {
    if (!stored(PREFERENCE) || event.ctrlKey || event.metaKey || event.altKey) { reset(); return; }
    var now = event.timeStamp;
    var terminator = event.key === "Enter" || event.key === "Tab";
    // Seconde touche finale d'une lecture tout juste remise (Tab puis Entrée), sans aucune autre touche entre les deux :
    // sans effet, où que soit le focus (la lecture vient d'être remise à un champ, qui a donc le focus).
    if (terminator && !burst.text && now - delivered < SETTLE_MS) {
      event.preventDefault();
      event.stopImmediatePropagation();
      return;
    }
    if (!terminator) delivered = -Infinity;
    if (editable(event.target) || document.querySelector("dialog[open]")) { reset(); return; }
    var limits = thresholds();
    if (terminator) {
      var count = burst.text.length;
      var average = count > 1 ? (burst.previous - burst.first) / (count - 1) : Infinity;
      if (count >= limits.length && now - burst.previous <= limits.gap * 2 && average <= limits.average) {
        event.preventDefault();
        event.stopImmediatePropagation();
        window.biblyoScanBurstAt = now;
        delivered = now;
        deliver(burst.text);
      }
      reset();
      return;
    }
    if (event.key.length !== 1) { reset(); return; }
    if (!burst.text || now - burst.previous > limits.gap) burst = { text: "", first: now, previous: now };
    burst.text += event.key;
    burst.previous = now;
    // Les raccourcis d'une lettre (P, R, N, G…) attendent un instant et se taisent pendant une lecture : à partir
    // de trois caractères rapides, c'en est une. Deux touches rapides (« G » puis « U ») restent un raccourci.
    if (burst.text.length >= STANDARD.length) window.biblyoScanBurstAt = now;
  }, true);

  // --- Assistant « Configurer ma douchette » ---------------------------------------------------------------------
  // Mesure ce que la douchette envoie vraiment : le texte, la ou les touches finales, la cadence (écart moyen et plus
  // grand écart entre deux caractères, durée de la lecture). Le code est pris à la touche finale ; le champ est vidé
  // aussitôt, pour qu'une lecture suivante, même immédiate, arrive entière.
  function setupTest(form) {
    var field = form.querySelector("[name=essai]");
    var zone = statusOf(form);
    var target = document.querySelector(form.getAttribute("data-scan-target"));
    var times = [];
    var keys = [];
    var text = "";
    var idle = null;
    var settle = null;

    function measure() {
      var gaps = [];
      for (var index = 1; index < times.length; index += 1) gaps.push(times[index] - times[index - 1]);
      var total = times.length > 1 ? times[times.length - 1] - times[0] : 0;
      return {
        average: gaps.length ? Math.round(total / gaps.length) : 0,
        longest: gaps.length ? Math.round(Math.max.apply(null, gaps)) : 0,
        total: Math.round(total),
      };
    }

    function submit() {
      window.clearTimeout(idle);
      window.clearTimeout(settle);
      var code = text;
      var suffix = keys.length ? keys.join("+") : "none";
      var cadence = measure();
      times = []; keys = []; text = "";
      if (!code) return;
      var values = { essai: code, suffixe: suffix, intervalle: String(cadence.average),
                     ecart_max: String(cadence.longest), duree: String(cadence.total),
                     lente: stored(SLOW_PREFERENCE) ? "oui" : "non" };
      var go = function () {
        Status.show(zone, "pending", code);
        window.htmx.ajax("POST", form.getAttribute("action"), { source: form, target: target, swap: "innerHTML", values: values });
      };
      form._retry = go;
      go();
    }

    field.addEventListener("keydown", function (event) {
      if (event.key === "Enter" || event.key === "Tab") {
        if (!text && !keys.length) {
          if (event.key === "Tab" && !field.value) return; // Tab sur un champ vide : on quitte le champ normalement
          event.preventDefault();
          return;
        }
        event.preventDefault();
        if (!text) text = field.value; // texte collé ou tapé lentement, sans mesure
        keys.push(event.key === "Enter" ? "enter" : "tab");
        field.value = "";
        window.clearTimeout(idle);
        window.clearTimeout(settle);
        // Une deuxième touche finale peut suivre (Tab puis Entrée, CR+LF) : on l'attend un instant.
        settle = window.setTimeout(submit, keys.length >= 2 ? 0 : SETTLE_MS);
        return;
      }
      if (event.key.length !== 1 || event.ctrlKey || event.metaKey) return;
      if (keys.length) submit(); // une nouvelle lecture commence : la précédente part sans attendre
      if (!text) field.value = "";
      text += event.key;
      times.push(event.timeStamp);
      window.clearTimeout(idle);
      idle = window.setTimeout(function () { field.value = ""; submit(); }, TEST_IDLE_MS);
    });
    // Sans touche lue (collage, saisie assistée), le texte reste celui du champ.
    field.addEventListener("input", function () { if (!times.length && !keys.length) text = field.value; });
    form.addEventListener("submit", function (event) {
      if (!window.htmx) return;
      event.preventDefault();
      if (!text) text = field.value;
      if (!keys.length) keys.push("enter");
      field.value = "";
      submit();
    });
    FAILURES.forEach(function (name) {
      form.addEventListener(name, function (event) { Status.show(zone, Status.kind(event), "", form._retry); });
    });
    form.addEventListener("htmx:afterRequest", function (event) {
      if (event.detail.successful) Status.clear(zone);
      field.focus();
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("form[data-scan-test]").forEach(setupTest);
    function showState() {
      document.querySelectorAll("[data-scan-global-state]").forEach(function (zone) {
        zone.textContent = zone.getAttribute(stored(PREFERENCE) ? "data-on" : "data-off");
      });
      document.querySelectorAll("[data-scan-slow-state]").forEach(function (zone) {
        zone.textContent = zone.getAttribute(stored(SLOW_PREFERENCE) ? "data-on" : "data-off");
      });
    }
    document.querySelectorAll("[data-scan-global-toggle]").forEach(function (toggle) {
      toggle.checked = stored(PREFERENCE);
      toggle.addEventListener("change", function () { store(PREFERENCE, toggle.checked); showState(); });
    });
    document.querySelectorAll("[data-scan-slow-toggle]").forEach(function (toggle) {
      toggle.checked = stored(SLOW_PREFERENCE);
      toggle.addEventListener("change", function () { store(SLOW_PREFERENCE, toggle.checked); showState(); });
    });
    showState();
  });
})();
