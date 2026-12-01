# SPDX-License-Identifier: EUPL-1.2
"""Lot L10 : règles pures des dates bibliographiques, des identifiants et de la complétude contextuelle."""

from __future__ import annotations

import pytest

from biblyo.modules.catalogue import bibliodates, completeness, documents
from biblyo.modules.catalogue.bibliodates import InvalidDate, build, from_legacy, to_legacy


# --- Dates -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("precision", "parts", "display", "start", "end"),
    [
        ("year", {"year": "2003"}, "2003", "2003-01-01", "2003-12-31"),
        ("month", {"year": "2003", "month": "2"}, "février 2003", "2003-02-01", "2003-02-28"),
        ("month", {"year": "2004", "month": "2"}, "février 2004", "2004-02-01", "2004-02-29"),
        ("day", {"year": "2003", "month": "5", "day": "1"}, "1er mai 2003", "2003-05-01", "2003-05-01"),
        ("quarter", {"year": "1999", "quarter": "4"}, "4e trimestre 1999", "1999-10-01", "1999-12-31"),
        ("decade", {"year": "1962"}, "années 1960", "1960-01-01", "1969-12-31"),
        ("century", {"year": "1850"}, "19e siècle", "1801-01-01", "1900-12-31"),
        ("period", {"year": "1890", "end_year": "1910"}, "1890-1910", "1890-01-01", "1910-12-31"),
    ],
)
def test_structured_dates(precision, parts, display, start, end):
    value = build(precision, **parts)
    assert (value.display, value.start, value.end) == (display, start, end)


def test_qualifier_is_shown_and_makes_the_date_uncertain():
    value = build("year", year="1890", qualifier="circa")
    assert value.display == "vers 1890" and value.is_uncertain
    assert build("year", year="1890", qualifier="before").display == "avant 1890"
    assert not build("year", year="1890").is_uncertain


def test_free_text_is_kept_as_written_and_sorted_by_its_year():
    value = build("text", text="  printemps   1950 ")
    assert value.display == "printemps 1950" and value.start == "1950-01-01" and value.is_uncertain
    assert build("text", text="s. d.").start is None


@pytest.mark.parametrize(
    ("precision", "parts"),
    [
        ("year", {"year": "99"}),
        ("year", {"year": "3000"}),
        ("month", {"year": "2003", "month": "13"}),
        ("day", {"year": "2003", "month": "2", "day": "30"}),
        ("period", {"year": "1910", "end_year": "1890"}),
        ("quarter", {"year": "1999", "quarter": "5"}),
        ("text", {"text": "   "}),
        ("week", {"year": "2003"}),
    ],
)
def test_impossible_dates_are_refused_never_completed(precision, parts):
    with pytest.raises(InvalidDate):
        build(precision, **parts)


@pytest.mark.parametrize(
    ("year", "text", "display", "precision"),
    [
        (2003, None, "2003", "year"),
        (2003, "05/2003", "mai 2003", "month"),
        (None, "2003-05-14", "14 mai 2003", "day"),
        (None, "14/05/2003", "14 mai 2003", "day"),
        (1950, "printemps", "printemps", "text"),
        (None, "vers 1890", "vers 1890", "text"),
    ],
)
def test_legacy_fields_are_read_without_inventing(year, text, display, precision):
    value = from_legacy(year, text)
    assert value is not None and (value.display, value.precision) == (display, precision)


def test_legacy_round_trip_shows_the_same_thing_in_both_interfaces():
    assert to_legacy(build("year", year="2003")) == (2003, None)
    assert to_legacy(build("month", year="2003", month="5")) == (2003, "mai 2003")
    assert to_legacy(build("year", year="1890", qualifier="circa")) == (1890, "vers 1890")
    assert from_legacy(None, None) is None


def test_acquisition_mirror_keeps_the_iso_precision_of_the_old_field():
    assert bibliodates.acquisition_to_legacy(build("day", year="2020", month="3", day="15")) == "2020-03-15"
    assert bibliodates.acquisition_to_legacy(build("month", year="2020", month="3")) == "2020-03"
    assert bibliodates.acquisition_to_legacy(build("year", year="2020")) == "2020"
    assert bibliodates.acquisition_to_legacy(build("year", year="2020", qualifier="circa")) is None
    assert bibliodates.acquisition_from_legacy("2020-03").display == "mars 2020"


def test_each_kind_belongs_to_one_entity():
    assert bibliodates.scope_of("acquisition") == "copy"
    assert bibliodates.scope_of("printing") == "edition"
    assert bibliodates.scope_of("first_publication") == "work"
    assert "acquisition" not in bibliodates.kinds_for("edition") and "other" in bibliodates.kinds_for("copy")


@pytest.mark.parametrize("precision", ["year", "month", "day", "quarter", "decade", "century", "period", "text"])
def test_parts_give_back_the_same_date(precision):
    parts = {"year": "1953", "month": "7", "day": "14", "quarter": "3", "end_year": "1960", "text": "été 1953"}
    value = build(precision, **parts)
    form = bibliodates.parts_of(value)
    again = build(
        form["precision"],
        year=form["annee"],
        month=form["mois"],
        day=form["jour"],
        quarter=form["trimestre"],
        end_year=form["annee_fin"],
        text=form["texte"],
    )
    assert again == value


# --- Identifiants ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("family", "raw", "stored"),
    [
        ("isbn", "978-2-07-040850-4", (("isbn13", "9782070408504"), ("isbn10", "2070408507"))),
        ("issn", "0395-2037", (("issn", "0395-2037"),)),
        ("issn", "2049-3630", (("issn", "2049-3630"),)),
        ("issn", "0000-006x", (("issn", "0000-006X"),)),
        ("ean", "3 770 018 520 100", (("ean", "3770018520100"),)),
        ("ismn", "979-0-2600-0043-8", (("ismn", "9790260000438"),)),
        ("ark_bnf", "https://catalogue.bnf.fr/ark:/12148/cb40096539h", (("ark_bnf", "ark:/12148/cb40096539h"),)),
        ("ppn_sudoc", "02795564X", (("ppn_sudoc", "02795564X"),)),
        ("bib_reference", "Brunet, I, 1234", (("bib_reference", "Brunet, I, 1234"),)),
    ],
)
def test_identifiers_are_normalised(family, raw, stored):
    assert documents.parse(family, raw).values == stored


@pytest.mark.parametrize(
    ("family", "raw"),
    [
        ("isbn", "978-2-07-040850-5"),
        ("issn", "0395-2038"),
        ("ean", "3770018520101"),
        ("ismn", "9780260000438"),
        ("ark_bnf", "ark:/99999/x"),
        ("ppn_sudoc", "1234"),
        ("unknown", "x"),
        ("issn", ""),
    ],
)
def test_wrong_check_digits_are_refused_never_corrected(family, raw):
    with pytest.raises(documents.InvalidIdentifier):
        documents.parse(family, raw)


def test_absence_states_are_distinct_and_profile_dependent():
    assert documents.family_state("isbn", "periodical", False, None) == "not_applicable"  # jamais « ISBN manquant »
    assert documents.family_state("isbn", "book", False, None) == "unknown"
    assert documents.family_state("isbn", "book", False, "to_search") == "to_search"
    assert documents.family_state("isbn", "book", False, "none_assigned") == "none_assigned"
    assert documents.family_state("isbn", "rare_book", True, "not_applicable") == "present"  # une valeur l'emporte
    assert len(set(documents.STATUSES)) == 4


# --- Complétude ------------------------------------------------------------------------------------------------------
def test_not_applicable_fields_leave_the_denominator_unknown_ones_stay():
    full = completeness.evaluate("book", dict.fromkeys(completeness.FIELDS_BY_KEY, "filled"))
    assert full.score == 100 and full.is_complete
    without_isbn = completeness.evaluate(
        "book", {**dict.fromkeys(completeness.FIELDS_BY_KEY, "filled"), "identifier": "na"}
    )
    assert without_isbn.score == 100
    missing_isbn = completeness.evaluate(
        "book", {**dict.fromkeys(completeness.FIELDS_BY_KEY, "filled"), "identifier": "missing"}
    )
    assert missing_isbn.score < 100 and [item.label for item in missing_isbn.missing] == ["ISBN"]


def test_uncertain_counts_for_half_never_as_verified():
    states = dict.fromkeys(completeness.FIELDS_BY_KEY, "filled") | {"publication_date": "uncertain"}
    result = completeness.evaluate("book", states)
    assert 90 < result.score < 100 and not result.is_complete and result.step_state("publication") == "to_check"


def test_profile_decides_what_applies():
    periodical = completeness.evaluate("periodical", {})
    keys = {item.key for item in periodical.applicable}
    assert "issue" in keys and "contributors" not in keys and "pages" not in keys
    assert next(item for item in periodical.items if item.key == "identifier").label == "ISSN"
    rare = completeness.evaluate("rare_book", {})
    assert {"place", "notes"} <= {item.key for item in rare.applicable}
    assert next(item for item in rare.items if item.key == "identifier").label.startswith("Référence")


def test_weights_and_first_step_follow_the_heaviest_gap():
    result = completeness.evaluate(
        "book", dict.fromkeys(completeness.FIELDS_BY_KEY, "filled") | {"cover": "missing", "identifier": "missing"}
    )
    assert result.missing[0].key == "identifier" and result.first_step == "identifiers"
    assert result.to_fill == 2
    assert completeness.evaluate("book", dict.fromkeys(completeness.FIELDS_BY_KEY, "filled")).first_step == "review"


def test_every_profile_has_its_steps_and_labels():
    assert dict(completeness.steps_for("periodical"))["people"] == "Périodique et numéro"
    assert [code for code, _label in completeness.steps_for("book")] == list(completeness.STEPS)
