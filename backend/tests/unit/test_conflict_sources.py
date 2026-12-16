"""Conflicten (Story 14.61): Wikipedia's list and UCDP's deaths, without the network."""

from __future__ import annotations

import io
import zipfile
from datetime import date

import pytest

from backend.app.services.conflict_register import (
    ListRow,
    RegisterError,
    load_register,
    parse_register,
)
from backend.app.services.conflict_sources import (
    GW,
    UcdpRow,
    aggregate,
    candidate_url,
    csv_rows,
    deaths_by_conflict,
    ged_url,
    list_classes,
    source_line,
    unmapped,
    window,
)


def _entry(cid: str, **over):
    base = {
        "id": cid,
        "label": cid,
        "soort": "oorlog",
        "klasse": 1,
        "werelddeel": "Azië",
        "landen": [],
        "betrokken": [],
        "wikipedia": f"{cid} war",
        "rij": f"{cid} war",
        "woorden": rf"\b{cid}\b",
    }
    base.update(over)
    return base


def _register(*entries):
    return parse_register({"conflicten": list(entries)})


def _row(month, country, conflict, deaths, name="n"):
    return UcdpRow(month, GW[country], conflict, name, 1, deaths, 1)


def test_file_names_and_window():
    assert candidate_url(2026, 10).endswith("/candidateged/GEDEvent_v26_0_10.csv")
    assert ged_url(2026).endswith("/ged/ged261-csv.zip")
    months = window(date(2026, 12, 16))
    assert months[0] == "2025-01" and months[-1] == "2026-11" and len(months) == 23
    assert window(date(2027, 1, 3))[-1] == "2026-12"


def test_aggregate_keeps_the_months_asked_and_sums_best():
    rows = [
        {"date_end": "2026-10-03", "country_id": "369", "conflict_new_id": "13243",
         "conflict_name": "Russia - Ukraine", "type_of_violence": "1", "best": "12"},
        {"date_end": "2026-10-20", "country_id": "369", "conflict_new_id": "13243",
         "conflict_name": "Russia - Ukraine", "type_of_violence": "1", "best": "3"},
        {"date_end": "2026-11-01", "country_id": "369", "conflict_new_id": "13243",
         "conflict_name": "Russia - Ukraine", "type_of_violence": "1", "best": "99"},
        {"date_end": "2026-10-05", "country_id": "x"},
    ]  # fmt: skip
    out = aggregate(rows, {"2026-10"})
    assert out == {("2026-10", 369, 13243, "Russia - Ukraine", 1): [15, 2]}


def test_csv_rows_read_a_plain_file_and_a_zip():
    text = "date_end,best\n2026-10-01,4\n"
    assert list(csv_rows(text.encode())) == [{"date_end": "2026-10-01", "best": "4"}]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("GEDEvent_v26_1.csv", text)
    assert list(csv_rows(buffer.getvalue()))[0]["best"] == "4"


def test_deaths_by_number_count_only_in_the_conflicts_countries():
    register = _register(
        _entry("congo", landen=["CD"], ucdp=[506]),
        _entry("sahel", landen=["NE"], ucdp=[506]),
    )
    rows = [_row("2026-01", "CD", 506, 10), _row("2026-01", "NE", 506, 4)]
    per = deaths_by_conflict(rows, register)
    assert per["congo"]["months"] == {"2026-01": 10}
    assert per["sahel"]["months"] == {"2026-01": 4}


def test_land_takes_the_country_minus_what_a_number_claims():
    register = _register(
        _entry("pakistan", landen=["PK"], ucdp="land"),
        _entry("afpak", landen=["AF", "PK"], ucdp=[11639]),
        _entry("leeg", landen=["TW"]),
    )
    rows = [
        _row("2026-02", "PK", 404, 20, "Pakistan: Government"),
        _row("2026-02", "PK", 11639, 5, "Afghanistan - Pakistan"),
        _row("2026-02", "PK", 122, 7, "XXX770"),
    ]
    per = deaths_by_conflict(rows, register)
    assert per["pakistan"]["months"] == {"2026-02": 27}
    assert per["pakistan"]["names"] == ["Pakistan: Government", "XXX770"]
    assert per["afpak"]["months"] == {"2026-02": 5}
    assert "leeg" not in per


def test_two_land_conflicts_may_not_share_a_country():
    with pytest.raises(RegisterError, match="deelt PK"):
        _register(
            _entry("a", landen=["PK"], ucdp="land"),
            _entry("b", landen=["PK", "AF"], ucdp="land"),
        )
    with pytest.raises(RegisterError, match="ucdp moet"):
        _register(_entry("a", landen=["PK"], ucdp="alles"))


def test_unmapped_reports_violence_no_label_counts():
    register = _register(_entry("iran", landen=["IR"], ucdp=[16905]))
    rows = [
        _row("2026-01", "IR", 709, 19000, "Government of Iran - Civilians"),
        _row("2026-01", "IR", 16905, 6000),
        _row("2026-01", "IR", 1, 3, "small"),
        _row("2026-01", "UA", 13243, 9000),
    ]
    out = unmapped(rows, register)
    assert [u["ucdp"] for u in out] == [709]
    assert out[0]["country"] == "IR" and out[0]["deaths"] == 19000


def test_list_classes_take_the_class_of_the_named_row():
    register = _register(
        _entry("a", rij="A war", wikipedia="A war"),
        _entry("b", rij="Big crisis", wikipedia="B war", klasse=2),
        _entry("c", bron="hand", klasse=None),
    )
    rows = [
        ListRow(2, 2014, "A war", "A war", ["A war"], "Europe", []),
        ListRow(1, 2011, "Big crisis", "Big crisis", ["Big crisis", "B war"], "Asia", []),
    ]
    assert list_classes(rows, register) == {"a": 2, "b": 1}


def test_source_line():
    files = [
        "ged261-csv.zip",
        "GEDEvent_v26_0_10.csv",
        "GEDEvent_v26_0_1.csv",
        "GEDEvent_v26_0_2.csv",
    ]
    assert source_line(files) == "UCDP GED 26.1, Candidate 26.0.1–26.0.10"
    assert source_line([]) == "UCDP"


def test_the_register_in_git_counts_every_ucdp_row_once():
    register = load_register()
    land = [c for c in register if c.ucdp_land]
    assert {"sudan", "nigeria", "haiti", "mexico"} <= {c.id for c in land}
    assert register["oekraine"].ucdp == (13243, 453)
    # A conflict that spans countries never takes their violence wholesale
    assert not any(c.ucdp_land for c in register if c.id in ("taiwan", "korea", "kosovo"))
    assert all(code in GW for c in register for code in (*c.countries, *c.involved))
