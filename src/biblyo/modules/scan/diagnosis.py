# SPDX-License-Identifier: EUPL-1.2
"""Assistant « Configurer ma douchette » : ce que la douchette a réellement envoyé, et ce qu'il faut régler.

Une douchette USB ou Bluetooth se comporte comme un clavier (HID) : aucun pilote, aucune permission du navigateur. Ce
qu'on peut mesurer depuis la page : le texte reçu, la ou les touches finales (Entrée, Tab, les deux, ou rien) et la
cadence de frappe (écart moyen et plus grand écart entre deux caractères). Les réglages se font avec les codes de
configuration du manuel de **votre** modèle : deux douchettes de la même marque ne se règlent pas forcément pareil, rien
ici ne le suppose.

Lot L9 : une douchette qui envoie deux touches finales (Tab puis Entrée, ou CR+LF) empêchait la fiche de s'afficher ;
biblyO n'en garde désormais qu'une, et l'assistant le dit. Un code d'essai de clavier vérifie lettres, chiffres et
tiret.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from biblyo.core.barcodes import ean13_check_digit
from biblyo.core.i18n import _
from biblyo.core.identifiers import clean, from_qwerty
from biblyo.core.security.sessions import AuthContext
from biblyo.modules.labels.layout import TEST_CODE128, TEST_EAN13, TEST_UNKNOWN
from biblyo.modules.scan import resolver

#: Code d'essai du clavier : les lettres que QWERTY et AZERTY échangent (A, Q, Z, W, M), le tiret et tous les chiffres.
TEST_KEYS = "AZQWM-0123456789"

READY = "pret"
NO_SUFFIX = "suffixe"
UNREADABLE = "non_reconnu"
UNKNOWN = "inconnu"
KNOWN = "reconnu"
TITLES: dict[str, str] = {
    READY: _("Douchette prête"),
    NO_SUFFIX: _("Suffixe non détecté"),
    UNREADABLE: _("Code non reconnu"),
    UNKNOWN: _("Code inconnu"),
    KNOWN: _("Code reconnu"),
}
BADGES = {READY: "ok", KNOWN: "ok", NO_SUFFIX: "due", UNREADABLE: "late", UNKNOWN: "due"}
SUFFIXES = {"enter": _("Entrée"), "tab": _("Tabulation")}
SLOW_TYPING_MS = 80  # au-delà, entre deux caractères, c'est une main sur un clavier, pas une douchette
#: Seuils de la lecture partout, les mêmes que dans `static/js/components/scanner.js` (un test le vérifie) :
#: plus grand écart entre deux caractères, écart moyen, en millisecondes.
BURST_STANDARD = (60, 45)
BURST_SLOW = (120, 80)  # « douchette lente », réglage du poste


def suffix_keys(suffix: str) -> tuple[str, ...]:
    """Les touches finales reçues, dans l'ordre : « tab+enter » donne (« tab », « enter »). Vide si aucune."""
    keys = tuple(suffix.split("+")) if suffix else ()
    return keys if 1 <= len(keys) <= 2 and all(key in SUFFIXES for key in keys) else ()


def valid_suffix(value: str) -> str:
    """La valeur reçue du formulaire, ou « » si elle n'est pas une touche finale connue."""
    return value if value == "none" or suffix_keys(value) else ""


#: La liste de mise en service d'une douchette (arbitrage du 18 novembre 2026), dans l'ordre où on la parcourt.
CHECKS: dict[str, str] = {
    "code128": _("Code 128 d’essai (« BIBLYO-TEST ») lu sans erreur"),
    "isbn": _("ISBN-13 lu sans erreur (le code d’essai, ou le dos d’un livre)"),
    "interne": _("Étiquette d’un livre (code interne) : la bonne fiche s’ouvre"),
    "inventaire": _("Numéro d’inventaire : la bonne fiche s’ouvre (lu ou tapé)"),
    "inconnu": _("Code inconnu (« BIBLYO-INCONNU ») : biblyO le dit, sans rien ouvrir"),
    "serie": _("Trois lectures réussies de suite, sans attendre entre elles"),
    "suffixe": _("Touche finale Entrée ou Tab reçue après chaque code"),
    "clavier": _("Clavier : les lettres, les chiffres et le tiret arrivent tels quels (AZERTY bien réglé)"),
}
SERIES_TARGET = 3
SERIES_WINDOW = 20  # secondes au plus entre deux lectures d'une même série


@dataclass
class Diagnosis:
    status: str
    received: str
    details: list[str] = field(default_factory=list)
    fixes: list[str] = field(default_factory=list)
    identification: resolver.Identification | None = None
    passed: frozenset[str] = frozenset()  # points de la liste que cette lecture établit
    layout_problem: bool = False

    @property
    def title(self) -> str:
        return TITLES[self.status]

    @property
    def badge(self) -> str:
        return BADGES[self.status]


def _suffix_line(suffix: str) -> str:
    keys = suffix_keys(suffix)
    if len(keys) == 1:
        return _("Touche finale reçue : {key}. biblyO valide le code tout seul.").format(key=SUFFIXES[keys[0]])
    if len(keys) == 2:
        return _(
            "Deux touches finales reçues : {first} puis {second}. biblyO n’en garde qu’une et ne valide le code "
            "qu’une fois."
        ).format(first=SUFFIXES[keys[0]], second=SUFFIXES[keys[1]].lower())
    if suffix == "none":
        return _("Aucune touche finale reçue après le code.")
    return _("Touche finale non mesurée (JavaScript désactivé).")


def _suffix_fixes(suffix: str) -> list[str]:
    if suffix == "none":
        return [NO_SUFFIX_FIX]
    if len(suffix_keys(suffix)) == 2:
        return [DOUBLE_SUFFIX_FIX]
    return []


@dataclass(frozen=True)
class Cadence:
    """La cadence mesurée d'une lecture, en millisecondes. Zéro : non mesurée (collage, JavaScript désactivé)."""

    average: int = 0
    longest: int = 0
    total: int = 0
    slow_setting: bool = False  # « douchette lente » cochée sur ce poste

    @property
    def measured(self) -> bool:
        return self.average > 0 or self.longest > 0

    def fits(self, limits: tuple[int, int]) -> bool:
        return self.longest <= limits[0] and self.average <= limits[1]


def _cadence(cadence: Cadence) -> tuple[list[str], list[str]]:
    """Ce que la cadence dit de la lecture partout : une ligne de mesure, et un réglage à faire s'il le faut."""
    if not cadence.measured:
        return [], []
    lines = [
        _("Cadence : {a} ms en moyenne entre deux caractères, {m} ms au plus ; code reçu en {t} ms.").format(
            a=cadence.average, m=cadence.longest, t=cadence.total
        )
    ]
    if cadence.fits(BURST_STANDARD):
        lines.append(_("Assez rapide pour la lecture partout de ce poste."))
        return lines, []
    if cadence.fits(BURST_SLOW):
        if cadence.slow_setting:
            lines.append(_("Assez rapide pour la lecture partout, avec le réglage « douchette lente » de ce poste."))
            return lines, []
        lines.append(_("Un peu lente pour la lecture partout : dans un champ de scan, elle fonctionne normalement."))
        return lines, [SLOW_FIX]
    lines.append(
        _("Trop lente pour la lecture partout (saisie au clavier ?) : dans un champ de scan, le code passe quand même.")
    )
    return lines, []


NO_SUFFIX_FIX = _(
    "Dans le manuel de la douchette, scannez le code de configuration « Suffixe : Entrée » (parfois « Add CR » ou "
    "« Enter »). « Tabulation » convient aussi."
)
DOUBLE_SUFFIX_FIX = _(
    "Pour plus de netteté, scannez dans le manuel le code de configuration « Suffixe : Entrée » seul (souvent « Add "
    "CR » plutôt que « Add CR+LF »), ou « Tabulation » seule."
)
SLOW_FIX = _(
    "Sur ce poste, cochez « Douchette lente » plus bas : la lecture partout tolérera cette cadence. Les champs de "
    "formulaire restent toujours protégés."
)
QWERTY_FIX = _(
    "Dans le manuel de la douchette, scannez le code « Clavier français » ou « AZERTY » (parfois « Keyboard "
    "language : French »). Une douchette Bluetooth peut aussi demander le même réglage côté ordinateur."
)


def diagnose(
    session: Session, raw: str, suffix: str, interval_ms: int, auth: AuthContext, cadence: Cadence | None = None
) -> Diagnosis:
    found = _diagnose(session, raw, suffix, interval_ms, auth)
    lines, fixes = _cadence(cadence or Cadence(average=interval_ms))
    if found.status != UNREADABLE or found.layout_problem:
        found.details.extend(lines)
        found.fixes.extend(fix for fix in fixes if fix not in found.fixes)
    return found


def _diagnose(session: Session, raw: str, suffix: str, interval_ms: int, auth: AuthContext) -> Diagnosis:
    received = raw.replace("\r", "").replace("\n", "").replace("\t", "")
    text = clean(raw)
    found = Diagnosis(UNREADABLE, received)
    if not text:
        found.details.append(_("Rien n’a été reçu. Le champ avait-il le curseur au moment du scan ?"))
        return found
    tests = {TEST_CODE128: _("Code 128"), TEST_EAN13: _("EAN-13"), TEST_KEYS: _("Code d’essai du clavier")}
    slow = interval_ms > SLOW_TYPING_MS
    if text in tests:
        found.status = NO_SUFFIX if suffix == "none" else READY
        found.passed = frozenset({{TEST_CODE128: "code128", TEST_EAN13: "isbn", TEST_KEYS: "clavier"}[text]})
        found.details.append(_("{kind} lu sans erreur : « {text} ».").format(kind=tests[text], text=text))
        if text == TEST_KEYS:
            found.details.append(_("Les lettres A, Q, Z, W, M, le tiret et les dix chiffres arrivent tels quels."))
        found.details.append(_suffix_line(suffix))
        found.fixes.extend(_suffix_fixes(suffix))
        if any(character.islower() for character in received):
            found.details.append(
                _(
                    "Les lettres arrivent en minuscules : le verrouillage des majuscules est peut-être "
                    "actif. biblyO les accepte quand même."
                )
            )
        if slow:
            found.details.append(_("Les caractères sont arrivés lentement : était-ce une saisie au clavier ?"))
        return found
    repaired = from_qwerty(raw)
    if repaired in tests:
        found.details.append(
            _(
                "La douchette a écrit « {got} » au lieu de « {want} » : elle est réglée en clavier américain (QWERTY), "
                "alors que l’ordinateur est en français (AZERTY)."
            ).format(got=received, want=repaired)
        )
        found.fixes.append(QWERTY_FIX)
        found.layout_problem = True
        return found
    if len(text) == len(TEST_KEYS) and text != TEST_KEYS and text[5:6] in ("-", ")", "_"):
        found.details.append(
            _(
                "Le code d’essai du clavier est arrivé sous la forme « {got} » au lieu de « {want} » : la disposition "
                "du clavier de la douchette ne correspond pas à celle de l’ordinateur."
            ).format(got=received, want=TEST_KEYS)
        )
        found.fixes.append(QWERTY_FIX)
        found.layout_problem = True
        return found
    digits = text.replace("-", "")
    if digits.isdigit() and len(digits) == 12 and digits + ean13_check_digit(digits) == TEST_EAN13:
        found.details.append(_("Le dernier chiffre (la clé de contrôle) de l’EAN-13 n’a pas été transmis."))
        found.fixes.append(_("Dans le manuel, activez « Transmettre le chiffre de contrôle » pour l’EAN-13."))
        return found
    for test in tests:
        if test in text and text != test:
            found.details.append(
                _(
                    "Le code est entouré d’autres caractères : « {got} ». La douchette ajoute un préfixe ou un "
                    "identifiant de symbologie."
                ).format(got=received)
            )
            found.fixes.append(_("Dans le manuel, désactivez le préfixe et l’identifiant de symbologie (« AIM ID »)."))
            return found
    identification = resolver.identify(session, raw, auth)
    found.identification = identification
    if identification.kind in (resolver.KIND_COPY, resolver.KIND_READER, resolver.KIND_AMBIGUOUS) or (
        identification.kind == resolver.KIND_ISBN and identification.editions
    ):
        found.status = NO_SUFFIX if suffix == "none" else KNOWN
        found.details.append(_suffix_line(suffix))
        found.fixes.extend(_suffix_fixes(suffix))
        copy = identification.copy
        if copy is not None and identification.kind == resolver.KIND_COPY:
            found.passed = frozenset({"interne" if copy.found_by == "barcode" else "inventaire"})
        elif identification.shape.isbn is not None:
            found.passed = frozenset({"isbn"})
        return found
    if identification.keyboard and identification.keyboard_found:
        found.details.append(
            _("« {got} » ressemble à « {want} », un code connu : la douchette écrit en clavier américain.").format(
                got=received, want=identification.keyboard
            )
        )
        found.fixes.append(QWERTY_FIX)
        found.layout_problem = True
        return found
    if identification.shape.reconstruction:
        found.status = UNKNOWN
        found.details.append(
            _("« {got} » est une étiquette de l’ancienne reconstruction (avec un tiret) : elle ne désigne aucun livre. "
              "La douchette l’a bien lue.").format(got=received)
        )
        found.details.append(_suffix_line(suffix))
        return found
    if identification.shape.internal or identification.shape.is_book_number:
        found.status = UNKNOWN
        found.passed = frozenset({"inconnu"} if text == TEST_UNKNOWN or identification.shape.internal else {"isbn"})
        if identification.kind == resolver.KIND_ISBN:
            found.details.append(_("ISBN valide, mais aucun livre du catalogue ne le porte."))
        else:
            found.details.append(_("Lu correctement, mais aucun exemplaire, ISBN ou lecteur ne porte ce code."))
        found.details.append(_suffix_line(suffix))
        return found
    found.details.append(_("« {got} » ne ressemble à aucun code de biblyO ni à un ISBN.").format(got=received))
    found.fixes.append(_("Essayez d’abord les deux codes d’essai de cette page ou de la feuille test."))
    return found


@dataclass(frozen=True)
class Progress:
    """Où en est la liste de mise en service sur ce poste. Elle voyage dans le formulaire : rien n'est gardé."""

    done: frozenset[str]
    series: int
    last: int  # instant (secondes) de la dernière lecture réussie de la série

    @property
    def complete(self) -> bool:
        return self.done >= frozenset(CHECKS)


def progress(previous: Progress, result: Diagnosis, suffix: str, now: int) -> Progress:
    """La liste après cette lecture. Une lecture propre (reçue entière, avec sa touche finale) prolonge la série."""
    done = set(previous.done) | set(result.passed)
    clean_read = result.status in (READY, KNOWN, UNKNOWN) and bool(suffix_keys(suffix))
    if clean_read:
        done.add("suffixe")
    if result.layout_problem:
        done.discard("clavier")
    elif {"code128", "isbn"} <= done:
        done.add("clavier")
    series = previous.series + 1 if clean_read and now - previous.last <= SERIES_WINDOW else (1 if clean_read else 0)
    if series >= SERIES_TARGET:
        done.add("serie")
    return Progress(frozenset(name for name in done if name in CHECKS), series, now if clean_read else previous.last)
