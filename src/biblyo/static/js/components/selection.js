// SPDX-License-Identifier: EUPL-1.2
// Sélection multiple (complément L11-K1). Les cases cochées d'une liste sont gardées d'une page à l'autre (dans cet
// onglet seulement) ; « tous les résultats du filtre » est un autre mode, dit comme tel, jamais confondu avec « les
// éléments de cette page ». Sans script, les cases de la page et les boutons de la barre fonctionnent quand même.
// Le navigateur ne fait que proposer : le serveur revérifie chaque élément et recalcule le filtre.
(function () {
  "use strict";

  function read(key) {
    try {
      var raw = window.sessionStorage.getItem(key);
      var data = raw ? JSON.parse(raw) : null;
      if (data && Array.isArray(data.ids)) return data;
    } catch (error) {
      /* stockage indisponible : la sélection se limite à la page */
    }
    return { ids: [], all: false, criteria: "" };
  }

  function write(key, state) {
    try {
      window.sessionStorage.setItem(key, JSON.stringify(state));
    } catch (error) {
      /* idem */
    }
  }

  function format(template, values) {
    return (template || "").replace(/%\((\w+)\)s/g, function (_match, name) {
      return values[name] === undefined ? "" : String(values[name]);
    });
  }

  function init() {
    document.querySelectorAll("[data-sel-reset]").forEach(function (marker) {
      write("biblyo.selection." + marker.getAttribute("data-sel-reset"), { ids: [], all: false, criteria: "" });
    });
    var bar = document.querySelector("form[data-selbar]:not(.is-live)");
    if (!bar) return;
    var key = "biblyo.selection." + bar.getAttribute("data-page");
    var criteria = bar.getAttribute("data-criteria") || "";
    var total = Number(bar.getAttribute("data-total") || "0");
    var state = read(key);
    if (state.all && state.criteria !== criteria) state.all = false; // « tous les résultats » vaut pour un filtre
    var selected = new Set(state.ids.map(String));
    var boxes = Array.prototype.slice.call(document.querySelectorAll('input[data-sel][form="' + bar.id + '"]'));
    var count = bar.querySelector("[data-sel-count]");
    // Le mode « tous les résultats » part dans un champ caché ; le bouton, lui, ne fait que basculer de mode.
    var allInput = document.createElement("input");
    allInput.type = "hidden";
    allInput.name = "tous";
    bar.insertBefore(allInput, bar.firstChild);
    bar.querySelectorAll("[data-js]").forEach(function (element) { element.hidden = false; });
    bar.classList.add("is-live");

    function save() {
      state = { ids: Array.from(selected), all: state.all, criteria: criteria };
      write(key, state);
    }

    function render() {
      var onPage = boxes.filter(function (box) { return box.checked; }).length;
      var size = state.all ? total : selected.size;
      bar.classList.toggle("has-sel", size > 0);
      bar.classList.toggle("is-all", state.all);
      allInput.value = state.all ? "1" : "";
      boxes.forEach(function (box) {
        box.disabled = state.all;
        var card = box.closest("[data-sel-item]");
        if (card) card.classList.toggle("is-selected", state.all || box.checked);
      });
      var text;
      if (state.all) text = format(bar.getAttribute("data-msg-all"), { t: total });
      else if (!size) text = bar.getAttribute("data-msg-none");
      else if (size > onPage) text = format(bar.getAttribute("data-msg-some-pages"), { n: size, m: onPage });
      else if (size === 1) text = bar.getAttribute("data-msg-one");
      else text = format(bar.getAttribute("data-msg-some"), { n: size });
      count.textContent = text;
      bar.querySelectorAll("[data-sel-needs]").forEach(function (button) {
        button.disabled = size === 0;
      });
      var pageButton = bar.querySelector("[data-sel-page]");
      if (pageButton) {
        var full = boxes.length > 0 && boxes.every(function (box) { return box.checked; });
        pageButton.setAttribute("aria-pressed", full ? "true" : "false");
        pageButton.textContent = full ? pageButton.getAttribute("data-off") : pageButton.getAttribute("data-on");
        pageButton.disabled = state.all || !boxes.length;
      }
      var allButton = bar.querySelector("[data-sel-all]");
      if (allButton) allButton.setAttribute("aria-pressed", state.all ? "true" : "false");
    }

    boxes.forEach(function (box) {
      box.checked = selected.has(box.value);
      box.addEventListener("change", function (event) {
        // Une case de sélection n'est pas un filtre : la liste ne doit pas se recharger (htmx écoute « change »).
        event.stopPropagation();
        if (box.checked) selected.add(box.value);
        else selected.delete(box.value);
        save();
        render();
      });
    });

    bar.addEventListener("click", function (event) {
      var button = event.target.closest("button");
      if (!button) return;
      if (button.hasAttribute("data-sel-page")) {
        var check = !boxes.every(function (box) { return box.checked; });
        boxes.forEach(function (box) {
          box.checked = check;
          if (check) selected.add(box.value);
          else selected.delete(box.value);
        });
        save();
        render();
      } else if (button.hasAttribute("data-sel-all")) {
        event.preventDefault();
        state.all = !state.all;
        save();
        render();
      } else if (button.hasAttribute("data-sel-clear")) {
        selected.clear();
        state.all = false;
        boxes.forEach(function (box) { box.checked = false; });
        save();
        render();
      }
    });

    // À l'envoi : les éléments cochés sur d'autres pages rejoignent ceux de la page (le serveur les revérifie).
    bar.addEventListener("submit", function () {
      bar.querySelectorAll("input[data-sel-hors-page]").forEach(function (input) { input.remove(); });
      if (state.all) return;
      var here = new Set(boxes.map(function (box) { return box.value; }));
      var others = Array.from(selected).filter(function (id) { return !here.has(id); });
      if (!others.length) return;
      // Un seul champ pour tous les éléments des autres pages : un formulaire est limité à 1 000 champs.
      var input = document.createElement("input");
      input.type = "hidden";
      input.name = "ids";
      input.value = others.join(",");
      input.setAttribute("data-sel-hors-page", "");
      bar.appendChild(input);
    });

    render();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
  // Une nouvelle page de résultats arrive par htmx (filtre, tri) : sa barre et ses cases reprennent la sélection.
  document.addEventListener("htmx:afterSettle", init);
})();
