// SPDX-License-Identifier: EUPL-1.2
// Carnet d'état en 3D (lot L11-O, maquette validée). Le livre pivote (glisser, flèches), se zoome (boutons, + et −,
// Ctrl + molette), prend des vues prédéfinies et passe en plein écran. Choisir une partie, sur le livre, sur une vue 2D
// ou dans la liste, coche sa case dans la liste : la liste fait foi et part avec le formulaire, JavaScript ou non. Le
// récapitulatif dit avant l'envoi quelles anomalies iront sur quelles parties ; le serveur revérifie tout. Aucun style
// en ligne : des variables CSS et des positions posées par le CSSOM. Les textes viennent du gabarit (data-msg-*).
(function () {
  "use strict";

  var VIEWS = {
    "trois-quarts": { rx: -16, ry: 32, open: 0 },
    face: { rx: 0, ry: 0, open: 0 },
    quatrieme: { rx: 0, ry: 180, open: 0 },
    dos: { rx: -6, ry: 90, open: 0 },
    tranches: { rx: -30, ry: -58, open: 0 },
    ouvert: { rx: -14, ry: 16, open: -150 },
  };
  // La vue qui montre une face : quand le focus arrive sur une partie cachée, le livre se tourne vers elle.
  var FACE_VIEW = {
    front: VIEWS.face, back: VIEWS.quatrieme, spine: VIEWS.dos, fore: VIEWS.tranches, top: VIEWS.tranches,
    bottom: { rx: 36, ry: -30, open: 0 }, inside: VIEWS.ouvert, page: VIEWS.ouvert,
  };
  var NORMALS = {
    front: [0, 0, 1], inside: [0, 0, -1], page: [0, 0, 1], back: [0, 0, -1],
    spine: [-1, 0, 0], fore: [1, 0, 0], top: [0, -1, 0], bottom: [0, 1, 0],
  };
  var ZOOMS = [0.6, 0.75, 0.9, 1, 1.15, 1.3, 1.5, 1.75, 2];
  var MAX_PAIRS = 30;

  function rad(value) { return value * Math.PI / 180; }
  function rotY(v, a) { var c = Math.cos(a), s = Math.sin(a); return [v[0] * c + v[2] * s, v[1], -v[0] * s + v[2] * c]; }
  function rotX(v, a) { var c = Math.cos(a), s = Math.sin(a); return [v[0], v[1] * c - v[2] * s, v[1] * s + v[2] * c]; }
  function clamp(value, low, high) { return Math.max(low, Math.min(high, value)); }
  function wrap(value) { value = value % 360; if (value > 180) value -= 360; if (value <= -180) value += 360; return value; }
  function fill(text, values) {
    return String(text || "").replace(/\{(\w+)\}/g, function (all, key) { return key in values ? values[key] : all; });
  }

  // Une face regarde-t-elle la personne ? (transformation CSS : rotateX(rx) rotateY(ry), y vers le bas, z vers soi)
  function facing(state, face) {
    var normal = NORMALS[face];
    if (!normal) return false;
    if ((face === "page" || face === "inside") && state.open > -60) return false; // cachées sous la couverture
    if (face === "front" || face === "inside") normal = rotY(normal, rad(state.open));
    var seen = rotX(rotY(normal, rad(state.ry)), rad(state.rx));
    return seen[2] > 0.12;
  }

  function init(root) {
    if (root.classList.contains("is-live")) return;
    root.classList.add("is-live");
    var stage = root.querySelector("[data-b3-stage]");
    var panel3d = root.querySelector("[data-b3-pan='3d']");
    var tablist = root.querySelector("[data-b3-tabs]");
    var tabs = Array.prototype.slice.call(root.querySelectorAll("[data-b3-tab]"));
    var pct = root.querySelector("[data-b3-pct]");
    var callBox = root.querySelector("[data-b3-callouts]");
    var lines = root.querySelector("[data-b3-lines]");
    var form = root.closest("form[data-dz]");
    var state = { rx: VIEWS["trois-quarts"].rx, ry: VIEWS["trois-quarts"].ry, zoom: 1, open: 0 };
    var frame = 0;

    // --- Onglets : Vue interactive, Zones, Liste ------------------------------------------------------------------
    function select(name, focus) {
      tabs.forEach(function (tab) {
        var on = tab.getAttribute("data-b3-tab") === name;
        tab.setAttribute("aria-selected", on ? "true" : "false");
        tab.tabIndex = on ? 0 : -1;
        var pane = document.getElementById(tab.getAttribute("aria-controls"));
        if (pane) pane.hidden = !on;
        if (on && focus) tab.focus();
      });
      root.setAttribute("data-b3-current", name);
      schedule();
    }
    if (tablist && tabs.length) {
      tablist.hidden = false;
      var can3d = !!(window.CSS && window.CSS.supports && window.CSS.supports("transform-style", "preserve-3d"));
      if (!can3d) root.classList.add("no-3d");
      select(can3d ? "3d" : "2d", false);
      tablist.addEventListener("click", function (event) {
        var tab = event.target.closest("[data-b3-tab]");
        if (tab) select(tab.getAttribute("data-b3-tab"), false);
      });
      tablist.addEventListener("keydown", function (event) {
        var index = tabs.indexOf(document.activeElement);
        if (index < 0) return;
        var next = null;
        if (event.key === "ArrowRight") next = tabs[(index + 1) % tabs.length];
        if (event.key === "ArrowLeft") next = tabs[(index - 1 + tabs.length) % tabs.length];
        if (event.key === "Home") next = tabs[0];
        if (event.key === "End") next = tabs[tabs.length - 1];
        if (!next) return;
        event.preventDefault();
        select(next.getAttribute("data-b3-tab"), true);
      });
    }

    // --- Rotation, zoom, vues, plein écran ------------------------------------------------------------------------
    function apply() {
      root.style.setProperty("--rx", state.rx + "deg");
      root.style.setProperty("--ry", state.ry + "deg");
      root.style.setProperty("--zoom", String(state.zoom));
      root.style.setProperty("--open", state.open + "deg");
      root.classList.toggle("is-open", state.open < -60);
      if (pct) pct.textContent = Math.round(state.zoom * 100) + " %";
      root.querySelectorAll("[data-b3-view]").forEach(function (button) {
        var view = VIEWS[button.getAttribute("data-b3-view")];
        var on = !!view && view.rx === state.rx && view.ry === state.ry && view.open === state.open;
        button.setAttribute("aria-pressed", on ? "true" : "false");
      });
      root.querySelectorAll("[data-face]").forEach(function (face) {
        face.classList.toggle("is-away", !facing(state, face.getAttribute("data-face")));
      });
      schedule();
    }
    function view(target) {
      state.rx = target.rx;
      state.ry = target.ry;
      state.open = target.open;
      apply();
    }
    function zoomStep(step) {
      var index = 0;
      ZOOMS.forEach(function (value, i) { if (Math.abs(value - state.zoom) < Math.abs(ZOOMS[index] - state.zoom)) index = i; });
      state.zoom = ZOOMS[clamp(index + step, 0, ZOOMS.length - 1)];
      apply();
    }
    function reset() {
      state.zoom = 1;
      view(VIEWS["trois-quarts"]);
    }

    root.addEventListener("click", function (event) {
      var button = event.target.closest("[data-b3-view]");
      if (button) { view(VIEWS[button.getAttribute("data-b3-view")]); return; }
      button = event.target.closest("[data-b3-zoom]");
      if (button) { zoomStep(Number(button.getAttribute("data-b3-zoom"))); return; }
      if (event.target.closest("[data-b3-reset]")) { reset(); return; }
      if (event.target.closest("[data-b3-full]")) fullscreen();
    });

    var full = root.querySelector("[data-b3-full]");
    function fullscreen() {
      if (!panel3d) return;
      if (document.fullscreenElement === panel3d) document.exitFullscreen();
      else if (panel3d.requestFullscreen) panel3d.requestFullscreen().catch(function () { /* refusé : rien à faire */ });
    }
    if (full && panel3d && panel3d.requestFullscreen && document.fullscreenEnabled) {
      full.hidden = false;
      document.addEventListener("fullscreenchange", function () {
        var on = document.fullscreenElement === panel3d;
        full.setAttribute("aria-pressed", on ? "true" : "false");
        root.classList.toggle("is-full", on);
        schedule();
      });
    }

    // --- Gestes : souris, doigt, stylet ---------------------------------------------------------------------------
    // Sur le livre, les gestes manipulent le livre (touch-action: none) : un doigt le fait pivoter dans tous les sens,
    // deux doigts le zooment (pincer), deux tapes rapides sur le fond le recentrent (double clic à la souris). Un
    // toucher bref sur une partie la choisit ; un clic qui suit un geste ne choisit rien. Hors du livre, la page défile.
    var drag = null;
    var pinch = null;
    var pointers = {};
    var quietUntil = 0;
    var lastTap = null;
    function fingers() { return Object.keys(pointers); }
    function spread() {
      var ids = fingers();
      var a = pointers[ids[0]];
      var b = pointers[ids[1]];
      return Math.max(1, Math.hypot(a.x - b.x, a.y - b.y));
    }
    if (stage) {
      stage.addEventListener("pointerdown", function (event) {
        if (event.pointerType === "mouse" && event.button !== 0) return;
        pointers[event.pointerId] = { x: event.clientX, y: event.clientY };
        if (fingers().length === 2) {
          pinch = { spread: spread(), zoom: state.zoom };
          drag = null;
          root.classList.add("is-dragging");
        } else if (fingers().length === 1) {
          drag = { x: event.clientX, y: event.clientY, rx: state.rx, ry: state.ry, id: event.pointerId, moved: false };
        }
      });
      stage.addEventListener("pointermove", function (event) {
        if (!pointers[event.pointerId]) return;
        pointers[event.pointerId] = { x: event.clientX, y: event.clientY };
        if (pinch && fingers().length >= 2) {
          state.zoom = clamp(pinch.zoom * spread() / pinch.spread, ZOOMS[0], ZOOMS[ZOOMS.length - 1]);
          apply();
          return;
        }
        if (!drag || event.pointerId !== drag.id) return;
        var dx = event.clientX - drag.x;
        var dy = event.clientY - drag.y;
        if (!drag.moved && Math.abs(dx) + Math.abs(dy) < 6) return;
        if (!drag.moved) {
          drag.moved = true;
          root.classList.add("is-dragging");
          try { stage.setPointerCapture(event.pointerId); } catch (error) { /* pointeur déjà relâché */ }
        }
        state.ry = Math.round(wrap(drag.ry + dx * 0.5));
        state.rx = Math.round(clamp(drag.rx - dy * 0.4, -80, 80));
        apply();
      });
      var end = function (event) {
        if (!pointers[event.pointerId]) return;
        delete pointers[event.pointerId];
        if (pinch) {
          if (fingers().length < 2) {
            pinch = null;
            quietUntil = Date.now() + 400;
            var rest = fingers();
            if (rest.length === 1) { // le doigt qui reste reprend la rotation, sans saut
              var finger = pointers[rest[0]];
              drag = { x: finger.x, y: finger.y, rx: state.rx, ry: state.ry, id: Number(rest[0]), moved: true };
            } else {
              root.classList.remove("is-dragging");
            }
          }
          return;
        }
        if (!drag || event.pointerId !== drag.id) return;
        var moved = drag.moved;
        if (moved) quietUntil = Date.now() + 350; // le clic qui suit un glisser ne choisit rien
        drag = null;
        root.classList.remove("is-dragging");
        if (moved || event.type !== "pointerup" || event.pointerType === "mouse") return;
        // Deux tapes rapides sur le fond (jamais sur une partie à choisir) : le livre est recentré.
        var onPart = event.target && event.target.closest && event.target.closest("button.b3-part");
        var now = Date.now();
        if (!onPart && lastTap && now - lastTap.at < 350 &&
            Math.hypot(event.clientX - lastTap.x, event.clientY - lastTap.y) < 30) {
          lastTap = null;
          reset();
        } else {
          lastTap = onPart ? null : { at: now, x: event.clientX, y: event.clientY };
        }
      };
      stage.addEventListener("pointerup", end);
      stage.addEventListener("pointercancel", end);
      stage.addEventListener("click", function (event) {
        if (Date.now() < quietUntil) { event.preventDefault(); event.stopPropagation(); }
      }, true);
      stage.addEventListener("dblclick", function (event) {
        if (!(event.target.closest && event.target.closest("button.b3-part"))) reset();
      });
      stage.addEventListener("wheel", function (event) {
        if (!event.ctrlKey) return; // la molette seule fait défiler la page
        event.preventDefault();
        zoomStep(event.deltaY < 0 ? 1 : -1);
      }, { passive: false });
      stage.addEventListener("keydown", function (event) {
        var handled = true;
        if (event.key === "ArrowLeft") state.ry = wrap(state.ry - 15);
        else if (event.key === "ArrowRight") state.ry = wrap(state.ry + 15);
        else if (event.key === "ArrowUp") state.rx = clamp(state.rx - 10, -80, 80);
        else if (event.key === "ArrowDown") state.rx = clamp(state.rx + 10, -80, 80);
        else if (event.key === "+" || event.key === "=") { zoomStep(1); return event.preventDefault(); }
        else if (event.key === "-" || event.key === "_") { zoomStep(-1); return event.preventDefault(); }
        else if (event.key === "0" || event.key === "Home") { reset(); return event.preventDefault(); }
        else handled = false;
        if (handled) { event.preventDefault(); apply(); }
      });
      // Une partie cachée qui reçoit le focus (Tab) : le livre se tourne vers elle.
      stage.addEventListener("focusin", function (event) {
        var face = event.target.closest && event.target.closest("[data-face]");
        if (!face || drag) return;
        var name = face.getAttribute("data-face");
        if (!facing(state, name) && FACE_VIEW[name]) view(FACE_VIEW[name]);
      });
    }

    // --- Choix des parties (seulement dans le formulaire de déclaration) ----------------------------------------
    var boxes = {};
    var members = {};
    root.querySelectorAll("input[name='zones']").forEach(function (box) {
      boxes[box.value] = box;
      members[box.value] = (box.getAttribute("data-members") || "").split(" ").filter(Boolean);
    });
    function labelOf(code) {
      var box = boxes[code];
      var text = box && box.parentElement && box.parentElement.querySelector("span");
      return text ? text.textContent.trim() : code;
    }
    function selected() {
      return Object.keys(boxes).filter(function (code) { return boxes[code].checked; });
    }
    function positionInput(code, create) {
      var input = root.querySelector("input[data-b3-position='" + code + "']");
      if (!input && create) {
        input = document.createElement("input");
        input.type = "hidden";
        input.name = "position_" + code;
        input.setAttribute("data-b3-position", code);
        input.setAttribute("data-b3-new", "");
        var list = root.querySelector("[data-b3-pan='liste']");
        (list || root).appendChild(input);
      }
      return input;
    }
    function pick(code, position) {
      var box = boxes[code];
      if (!box) return;
      var current = positionInput(code, false);
      if (box.checked && position && current && current.value !== position) {
        current.value = position; // même partie, autre endroit : on précise, on ne retire pas
      } else {
        box.checked = !box.checked;
        if (position && box.checked) positionInput(code, true).value = position;
        else if (current && !box.checked) current.value = "";
      }
      sync();
    }

    function chips(chosen) {
      if (!form) return;
      var list = form.querySelector("[data-dz-chips]");
      var none = form.querySelector("[data-dz-none]");
      var clear = form.querySelector("[data-dz-clear]");
      if (list) {
        list.replaceChildren();
        chosen.forEach(function (code) {
          var item = document.createElement("li");
          item.className = "dz-chip";
          var text = document.createElement("span");
          text.textContent = labelOf(code);
          var remove = document.createElement("button");
          remove.type = "button";
          remove.className = "dz-x";
          remove.setAttribute("data-dz-unpick", code);
          remove.setAttribute("aria-label", fill(form.getAttribute("data-msg-unpick"), { z: labelOf(code) }));
          remove.textContent = "×";
          item.appendChild(text);
          item.appendChild(remove);
          list.appendChild(item);
        });
      }
      if (none) none.hidden = chosen.length > 0;
      if (clear) clear.hidden = chosen.length === 0;
    }

    function familiesOf(code) {
      return (boxes[code] ? boxes[code].getAttribute("data-families") || "" : "").split(" ").filter(Boolean);
    }
    function families(chosen) {
      var found = {};
      chosen.forEach(function (code) { familiesOf(code).forEach(function (family) { found[family] = true; }); });
      return found;
    }

    // Une carte par anomalie cochée (étape 3) : ses parties, ses pages, sa gravité, sa suite, sa note, sa photo. Une
    // carte décochée est cachée et ses champs désactivés (rien n'est envoyé), pour garder ce qui était saisi.
    var cardsBox = form ? form.querySelector("[data-dz-cards]") : null;
    var template = form ? form.querySelector("template[data-dz-card-template]") : null;
    function cardOf(code) {
      if (!cardsBox) return null;
      var found = null;
      cardsBox.querySelectorAll("[data-dz-card]").forEach(function (card) {
        if (card.getAttribute("data-dz-card") === code) found = card;
      });
      return found;
    }
    function tokens(node, values) {
      var walker = document.createTreeWalker(node, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
      var current = walker.currentNode;
      while (current) {
        if (current.nodeType === 3) {
          if (current.nodeValue.indexOf("__") >= 0) current.nodeValue = swap(current.nodeValue, values);
        } else {
          Array.prototype.slice.call(current.attributes || []).forEach(function (attribute) {
            if (attribute.value.indexOf("__") >= 0) current.setAttribute(attribute.name, swap(attribute.value, values));
          });
        }
        current = walker.nextNode();
      }
    }
    function swap(text, values) {
      return text.replace(/__(CODE|KEY|LABEL|FAMILYLABEL|FAMILY)__/g, function (all, name) { return values[name]; });
    }
    function makeCard(box) {
      var row = box.closest("[data-dz-defect]");
      var fragment = template.content.cloneNode(true);
      tokens(fragment, {
        CODE: box.value,
        KEY: box.value.replace(/\./g, "-"),
        LABEL: box.getAttribute("data-label") || box.value,
        FAMILY: row.getAttribute("data-family") || "",
        FAMILYLABEL: row.getAttribute("data-family-label") || "",
      });
      var card = fragment.querySelector("[data-dz-card]");
      if (row.getAttribute("data-pages") !== "1") {
        var block = card.querySelector("[data-dz-pages-block]");
        if (block) block.remove();
      }
      cardsBox.appendChild(card);
      return card;
    }
    function cards(chosen) {
      if (!cardsBox) return [];
      var shown = [];
      form.querySelectorAll("input[name='anomalies']").forEach(function (box) {
        var card = cardOf(box.value);
        if (box.checked && !card && template) card = makeCard(box);
        if (!card) return;
        card.hidden = !box.checked;
        card.querySelectorAll("input, select, textarea").forEach(function (field) { field.disabled = !box.checked; });
        if (box.checked) shown.push(card);
      });
      // Les parties de chaque carte : celles choisies qu'elle concerne ; une partie qu'on lui a retirée le reste.
      shown.forEach(function (card) {
        var family = card.getAttribute("data-family");
        var code = card.getAttribute("data-dz-card");
        var holder = card.querySelector("[data-dz-card-zones]");
        if (!holder) return;
        var present = {};
        holder.querySelectorAll("input").forEach(function (field) { present[field.value] = field; });
        var wanted = chosen.filter(function (zone) { return familiesOf(zone).indexOf(family) >= 0; });
        Object.keys(present).forEach(function (zone) {
          if (wanted.indexOf(zone) < 0) present[zone].closest("label").remove();
        });
        wanted.forEach(function (zone) {
          if (present[zone]) return;
          var label = document.createElement("label");
          label.className = "check";
          var field = document.createElement("input");
          field.type = "checkbox";
          field.name = "zones_" + code;
          field.value = zone;
          field.checked = true;
          var text = document.createElement("span");
          text.textContent = labelOf(zone);
          label.appendChild(field);
          label.appendChild(text);
          holder.appendChild(label);
        });
        var none = card.querySelector("[data-dz-card-none]");
        if (none) none.hidden = wanted.length > 0;
      });
      var empty = form.querySelector("[data-dz-cards-none]");
      if (empty) empty.hidden = shown.length > 0;
      return shown;
    }

    function defects(chosen) {
      if (!form) return;
      var known = families(chosen);
      form.querySelectorAll("[data-dz-defect]").forEach(function (row) {
        var box = row.querySelector("input[name='anomalies']");
        var fits = !chosen.length || !!known[row.getAttribute("data-family")];
        row.classList.toggle("is-off", !fits);
        row.classList.toggle("is-on", !!(box && box.checked));
        var note = row.querySelector("[data-dz-note]");
        if (!note) {
          note = document.createElement("span");
          note.className = "dz-note";
          note.setAttribute("data-dz-note", "");
          note.textContent = form.getAttribute("data-msg-not-here") || "";
          var label = row.querySelector(".dz-c > span");
          if (label) label.appendChild(note);
        }
        note.hidden = fits;
      });
    }

    function picked(card, name) {
      var field = card.querySelector("input[name='" + name + "']:checked");
      var label = field && field.closest("label");
      return field && field.value && label ? label.textContent.trim() : "";
    }

    function summary(chosen, shown) {
      if (!form) return;
      var box = form.querySelector("[data-dz-sum]");
      var submit = form.querySelector("[data-dz-submit] span") || form.querySelector("[data-dz-submit]");
      var pairs = [];
      var warnings = [];
      var used = {};
      shown.forEach(function (card) {
        var code = card.getAttribute("data-dz-card");
        var heading = card.querySelector("h4");
        var name = heading && heading.firstChild ? heading.firstChild.nodeValue.trim() : code;
        var pages = card.querySelector("input[name^='pages_']");
        var where = pages && pages.value.trim() ? fill(form.getAttribute("data-msg-pages"), { p: pages.value.trim() }) : "";
        var details = [picked(card, "gravite_" + code), picked(card, "suite_" + code), where].filter(Boolean).join(" · ");
        var kept = Array.prototype.slice.call(card.querySelectorAll("input[name='zones_" + code + "']:checked"));
        if (chosen.length && !kept.length) warnings.push(fill(form.getAttribute("data-msg-unmatched"), { d: name }));
        kept.forEach(function (field) {
          used[field.value] = true;
          pairs.push(name + " — " + labelOf(field.value) + (details ? " (" + details + ")" : ""));
        });
      });
      var idle = shown.length ? chosen.filter(function (code) { return !used[code]; }) : [];
      if (idle.length) warnings.push(fill(form.getAttribute("data-msg-idle"), { z: idle.map(labelOf).join(", ") }));
      if (pairs.length > MAX_PAIRS) warnings.push(form.getAttribute("data-msg-too-many") || "");
      if (submit) {
        submit.textContent = pairs.length > 1
          ? fill(form.getAttribute("data-msg-submit-many"), { n: pairs.length })
          : form.getAttribute("data-msg-submit-one");
      }
      if (!box) return;
      box.replaceChildren();
      box.hidden = !pairs.length && !warnings.length;
      if (pairs.length) {
        var head = document.createElement("p");
        head.className = "m0 b";
        head.textContent = pairs.length > 1
          ? fill(form.getAttribute("data-msg-count-many"), { n: pairs.length })
          : form.getAttribute("data-msg-count-one");
        box.appendChild(head);
        var list = document.createElement("ul");
        pairs.slice(0, 40).forEach(function (text) {
          var item = document.createElement("li");
          item.textContent = text;
          list.appendChild(item);
        });
        box.appendChild(list);
      }
      warnings.forEach(function (text) {
        var line = document.createElement("p");
        line.className = "m0 dz-warn";
        line.textContent = text;
        box.appendChild(line);
      });
    }

    function sync() {
      var chosen = selected();
      var covered = {};
      chosen.forEach(function (code) { (members[code] || []).forEach(function (part) { covered[part] = true; }); });
      root.querySelectorAll(".b3-part[data-zone]").forEach(function (part) {
        var code = part.getAttribute("data-zone");
        var on = chosen.indexOf(code) >= 0;
        part.classList.toggle("is-sel", on);
        part.classList.toggle("is-grp", !on && !!covered[code]);
        if (part.tagName === "BUTTON") part.setAttribute("aria-pressed", on ? "true" : "false");
      });
      root.querySelectorAll(".bz[data-zone]").forEach(function (hit) {
        var code = hit.getAttribute("data-zone");
        var on = chosen.indexOf(code) >= 0;
        // Une position précise choisie sur la vue 2D : seule elle est surlignée ; sinon toute la partie.
        var place = on ? positionInput(code, false) : null;
        var exact = !place || !place.value || place.value === hit.getAttribute("data-position");
        hit.classList.toggle("is-on", (on && exact) || (!on && !!covered[code]));
        if (hit.getAttribute("role") === "button") hit.setAttribute("aria-pressed", on && exact ? "true" : "false");
      });
      root.querySelectorAll("[data-b3-set]").forEach(function (button) {
        button.setAttribute("aria-pressed", chosen.indexOf(button.getAttribute("data-b3-set")) >= 0 ? "true" : "false");
      });
      chips(chosen);
      defects(chosen);
      summary(chosen, cards(chosen));
      schedule();
    }

    if (Object.keys(boxes).length) {
      root.addEventListener("click", function (event) {
        var part = event.target.closest(".b3-part[data-zone]");
        if (part && part.tagName === "BUTTON") { pick(part.getAttribute("data-zone"), ""); return; }
        var set = event.target.closest("[data-b3-set]");
        if (set) { pick(set.getAttribute("data-b3-set"), ""); return; }
        var hit = event.target.closest(".bz[data-zone]");
        if (hit) pick(hit.getAttribute("data-zone"), hit.getAttribute("data-position") || "");
      });
      root.addEventListener("keydown", function (event) {
        var hit = event.target.closest && event.target.closest(".bz[data-zone]");
        if (!hit || (event.key !== "Enter" && event.key !== " ")) return;
        event.preventDefault();
        pick(hit.getAttribute("data-zone"), hit.getAttribute("data-position") || "");
      });
      root.addEventListener("change", function (event) {
        if (event.target.name === "zones") sync();
      });
    }
    if (form && !form.classList.contains("is-live")) {
      form.classList.add("is-live");
      form.addEventListener("click", function (event) {
        var remove = event.target.closest("[data-dz-unpick]");
        if (remove) {
          var code = remove.getAttribute("data-dz-unpick");
          if (boxes[code]) { boxes[code].checked = false; sync(); }
          var next = form.querySelector("[data-dz-unpick]") || form.querySelector("[data-dz-none]");
          if (next && next.focus) next.focus();
          return;
        }
        var drop = event.target.closest("[data-dz-drop]");
        if (drop) { // « × » d'une carte : l'anomalie n'est plus déclarée (sa case est décochée)
          form.querySelectorAll("input[name='anomalies']").forEach(function (box) {
            if (box.value === drop.getAttribute("data-dz-drop")) box.checked = false;
          });
          sync();
          var title = form.querySelector("[data-dz-cards-title]");
          if (title) title.focus();
          return;
        }
        if (event.target.closest("[data-dz-clear]")) {
          Object.keys(boxes).forEach(function (code) { boxes[code].checked = false; });
          root.querySelectorAll("input[data-b3-position]").forEach(function (input) { input.value = ""; });
          sync();
          if (stage) stage.focus();
        }
      });
      form.addEventListener("change", function (event) {
        var name = event.target.name || "";
        if (name === "anomalies" || /^(zones|gravite|suite)_/.test(name)) sync();
      });
      form.addEventListener("input", function (event) {
        if (event.target.name && event.target.name.indexOf("pages_") === 0) sync();
      });
      form.addEventListener("reset", function () {
        root.querySelectorAll("input[data-b3-new]").forEach(function (input) { input.remove(); });
        form.querySelectorAll("[data-dz-card][data-dz-new]").forEach(function (card) { card.remove(); });
        window.setTimeout(sync, 0);
      });
      form.addEventListener("submit", function (event) {
        if (form.classList.contains("is-saving")) { event.preventDefault(); return; }
        form.classList.add("is-saving");
        form.setAttribute("aria-busy", "true");
        window.setTimeout(function () {
          form.querySelectorAll("button[type=submit]").forEach(function (button) { button.disabled = true; });
        }, 0);
      });
      window.addEventListener("pageshow", function (event) {
        if (!event.persisted) return;
        form.classList.remove("is-saving");
        form.removeAttribute("aria-busy");
        form.querySelectorAll("button[type=submit]").forEach(function (button) { button.disabled = false; });
      });
      var errors = form.querySelector("#erreurs");
      if (errors) {
        errors.scrollIntoView({ block: "start" });
        errors.focus({ preventScroll: true });
      }
    }

    // --- Étiquettes des parties choisies, reliées au livre ------------------------------------------------------
    function schedule() {
      if (frame) return;
      frame = window.requestAnimationFrame(function () { frame = 0; callouts(); });
    }
    function bestPart(code) {
      var candidates = Array.prototype.slice.call(root.querySelectorAll(".b3-part[data-zone='" + code + "']"));
      (members[code] || []).forEach(function (part) {
        root.querySelectorAll(".b3-part[data-zone='" + part + "']").forEach(function (item) { candidates.push(item); });
      });
      for (var i = 0; i < candidates.length; i += 1) {
        var face = candidates[i].closest("[data-face]");
        if (face && facing(state, face.getAttribute("data-face"))) return candidates[i];
      }
      return null;
    }
    function callouts() {
      if (!callBox || !lines || !stage) return;
      callBox.replaceChildren();
      lines.replaceChildren();
      if (!panel3d || panel3d.hidden || root.classList.contains("is-dragging")) return;
      var box = stage.getBoundingClientRect();
      if (!box.width) return;
      lines.setAttribute("viewBox", "0 0 " + Math.round(box.width) + " " + Math.round(box.height));
      var sides = { left: [], right: [] };
      selected().slice(0, 8).forEach(function (code) {
        var part = bestPart(code);
        if (!part) return;
        var rect = part.getBoundingClientRect();
        var x = rect.left + rect.width / 2 - box.left;
        var y = rect.top + rect.height / 2 - box.top;
        sides[x < box.width / 2 ? "left" : "right"].push({ code: code, x: x, y: y });
      });
      ["left", "right"].forEach(function (side) {
        var floor = 8;
        sides[side].sort(function (a, b) { return a.y - b.y; }).forEach(function (spot) {
          var label = document.createElement("span");
          label.className = "b3-call is-" + side;
          label.textContent = labelOf(spot.code);
          callBox.appendChild(label);
          var top = clamp(Math.max(spot.y - 13, floor), 4, box.height - 30);
          floor = top + 30;
          label.style.top = top + "px";
          var width = label.offsetWidth;
          var edge = side === "left" ? 8 + width : box.width - 8 - width;
          if (side === "left") label.style.left = "8px"; else label.style.right = "8px";
          var line = document.createElementNS("http://www.w3.org/2000/svg", "line");
          line.setAttribute("x1", String(edge));
          line.setAttribute("y1", String(top + 13));
          line.setAttribute("x2", String(spot.x));
          line.setAttribute("y2", String(spot.y));
          line.setAttribute("class", "b3-line");
          lines.appendChild(line);
          var dot = document.createElementNS("http://www.w3.org/2000/svg", "circle");
          dot.setAttribute("cx", String(spot.x));
          dot.setAttribute("cy", String(spot.y));
          dot.setAttribute("r", "4");
          dot.setAttribute("class", "b3-dot");
          lines.appendChild(dot);
        });
      });
    }
    window.addEventListener("resize", schedule);

    apply();
    if (Object.keys(boxes).length) sync();
  }

  function start(scope) {
    (scope || document).querySelectorAll("[data-b3]").forEach(init);
  }

  // « État vérifié, inchangé » : une confirmation (le contrôle sera validé au nom de la personne).
  document.addEventListener("submit", function (event) {
    var form = event.target.closest && event.target.closest("form[data-b3-confirm]");
    if (form && !window.confirm(form.getAttribute("data-b3-confirm"))) event.preventDefault();
  });
  // « Ajouter une anomalie » : le livre, prêt à choisir une partie.
  document.addEventListener("click", function (event) {
    var link = event.target.closest && event.target.closest("a[data-b3-goto]");
    if (!link) return;
    var target = document.querySelector("#declarer [data-b3-stage]");
    var tab = document.querySelector("#declarer [data-b3-tab='3d']");
    if (!target) return;
    event.preventDefault();
    if (tab && tab.getAttribute("aria-selected") !== "true") tab.click();
    var pane = target.closest("[data-b3-pan]");
    if (pane && pane.hidden) target = document.querySelector("#declarer input[name='zones']") || target;
    target.scrollIntoView({ block: "center" });
    target.focus({ preventScroll: true });
  });

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", function () { start(); });
  else start();
  document.addEventListener("htmx:afterSettle", function () { start(); });
})();
