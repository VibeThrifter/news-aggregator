"""Story 14.59: what an article names as its source, read without AI from real sentences."""

from __future__ import annotations

from backend.app.nlp.sourcing import SourcingReader, canonical, item_sourcing

READER = SourcingReader(["NOS", "De Telegraaf", "NU.nl", "Trouw", "GeenStijl", "RTL Nieuws"])


def kinds(text: str, outlet: str = "De Dagelijkse Standaard", item=()) -> list[tuple]:
    return [
        (r["kind"], r.get("name"), r.get("outlet"), bool(r.get("earlier")))
        for r in READER.read(text, outlet, item)
    ]


def test_another_medium_as_the_source() -> None:
    text = "Minister Tom Berendsen van Buitenlandse Zaken gaat in zijn plaats, meldt de NOS."
    assert kinds(text, item=["NOS", "De Dagelijkse Standaard"]) == [("medium", "NOS", "NOS", False)]


def test_a_medium_without_our_feed() -> None:
    text = "De verdachte werd aangevallen door een nabestaande van het slachtoffer, meldt stadszender AT5."
    assert kinds(text, outlet="NOS") == [("medium", "AT5", None, False)]
    text = (
        "Dat heeft zijn dochter bevestigd aan het ANP na berichtgeving van de website Spreekbuis."
    )
    assert kinds(text, outlet="AD") == [
        ("persbureau", "ANP", None, False),
        ("medium", "Spreekbuis", None, False),
    ]


def test_confirmed_to_a_paper_and_a_capitalised_article() -> None:
    text = (
        "De Rijksvoorlichtingsdienst (RVD) bevestigt aan De Telegraaf dat Willem-Alexander in 1988 een "
        "van de concerten in Rotterdam heeft bezocht."
    )
    # Told now about 1988: no older reporting
    assert kinds(text, outlet="RTL Nieuws", item=["De Telegraaf"]) == [
        ("medium", "De Telegraaf", "De Telegraaf", False)
    ]


def test_older_reporting_is_background() -> None:
    text = (
        "In september mikten de vijf landen op een akkoord tegen begin volgend jaar, meldde de VRT."
    )
    assert kinds(text) == [("medium", "VRT", None, True)]


def test_dateline_and_agency() -> None:
    text = "Kop\nMADRID (ANP/AFP) - De Spaanse premier Pedro Sánchez heeft zich uitgesproken tegen de deal."
    readings = READER.read(text, "De Dagelijkse Standaard")
    assert [(r["kind"], r["name"], r.get("whole")) for r in readings] == [
        ("persbureau", "ANP", True),
        ("persbureau", "AFP", True),
    ]
    text = "Als eerste, zo vertellen betrokken diplomaten aan persbureau AFP, moet een groep worden uitgezet."
    assert kinds(text, outlet="Trouw") == [
        ("persbureau", "AFP", None, False),
        ("anoniem", "betrokken diplomaten", None, False),
    ]


def test_own_contact() -> None:
    text = "Berendsen, die namens Nederland aanwezig was in Wenen, zegt tegen NU.nl te snappen dat zij bezorgd zijn."
    assert kinds(text, outlet="NU.nl", item=["NU.nl"]) == [("eigen", "NU.nl", "NU.nl", False)]
    text = "Een woordvoerder laat tegenover deze krant weten dat het onderzoek loopt."
    assert kinds(text, outlet="AD") == [("eigen", "AD", None, False)]


def test_anonymous_sources() -> None:
    text = "Voor de vijf EU-landen samen gaat het om maximaal enkele tientallen vreemdelingen, zo schatten ingewijden."
    assert kinds(text, outlet="AD") == [("anoniem", "ingewijden", None, False)]


def test_unnamed_media() -> None:
    text = (
        "Anne Hathaway is bevallen van haar derde kind, schrijven Amerikaanse entertainmentbladen."
    )
    assert kinds(text, outlet="AD") == [("medium", "Amerikaanse entertainmentbladen", None, False)]


def test_no_source() -> None:
    assert kinds("Hij werkt bij de NOS en presenteert het journaal.") == []
    assert kinds("Joost is presentator van Nieuwsuur.") == []
    assert kinds("Dit is belangrijk voor ons asielsysteem, zegt de minister.", outlet="NOS") == []
    # "de krant" names the paper, the capital after it is the object
    text = "Medewerkers hielpen volgens de krant Oekraïne bij het jagen op Russische drones."
    assert kinds(text, outlet="Het Parool") == []
    assert kinds("Maak RTL je Google-favoriet en meldt de NOS.", outlet="RTL Nieuws") == []


def test_canonical_names() -> None:
    assert canonical("de NOS") == "NOS"
    assert canonical("Volkskrant") == "de Volkskrant"
    assert canonical("het AD", ["AD"]) == "AD"
    assert canonical("The Kyiv Independent") == "Kyiv Independent"


def test_item_sourcing_marks_outlets_of_the_item() -> None:
    articles = [
        {
            "id": 1,
            "source_name": "De Dagelijkse Standaard",
            "content": "Hij gaat naar Wenen, meldt de NOS.",
        },
        {"id": 2, "source_name": "NOS", "content": "De minister gaat naar Wenen."},
    ]
    result = item_sourcing(articles)
    assert list(result) == [1]
    assert result[1][0]["outlet"] == "NOS"
    assert result[1][0]["at"] == 0


def test_own_contact_earlier_is_background() -> None:
    text = "Vluchtelingenwerk zei eerder tegen RTL Nieuws dat toezichthouders hebben aangegeven dat het misgaat."
    assert kinds(text, outlet="RTL Nieuws") == [("eigen", "RTL Nieuws", None, True)]
    text = "Een deal kan het ook legitimeren, zei Europarlementariër Tineke Strik in september tegen Trouw."
    assert kinds(text, outlet="Trouw") == [("eigen", "Trouw", None, True)]
