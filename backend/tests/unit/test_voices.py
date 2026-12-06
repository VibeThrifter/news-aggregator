"""Who speaks where, read from the text without AI (Story 14.49)."""

from backend.app.nlp.details import read_details
from backend.app.nlp.voices import VoiceArticle, event_voices, read_article
from backend.app.services.event_coverage import build_coverage


def speakers(text: str) -> dict[str, str | None]:
    return {key: m.verb for key, m in read_article(text).mentions.items() if m.speaks}


def test_name_before_and_after_the_verb():
    found = speakers(
        '"Dat is echt idioot veel", zegt Hilde Stroot, klimaatexpert bij Oxfam Novib. '
        "Paternotte zei dat het niet de bedoeling is. Volgens het CBS is dat zo."
    )
    assert found["hilde stroot"] == "zeggen"
    assert found["paternotte"] == "zeggen"
    assert found["cbs"] == "volgens"
    assert "oxfam novib" not in found


def test_who_is_named_does_not_speak():
    found = speakers(
        "Tegenover Zembla bevestigde hij dat hij er was. "
        "Een bondgenoot van Huang vertelde dat aan de krant. "
        "De oudste dochter van Marlous schreef een brief. "
        "Zo stelt klimaatminister Stientje van Veldhoven haar reis naar de top uit."
    )
    assert found == {}


def test_office_and_role_are_no_names():
    found = speakers(
        "Dat zegt de CDA-bewindsman. De minister van VWS zegt dat het kan. "
        "Minister Van den Brink zei eerder: ‘Terugkeer is cruciaal.’"
    )
    assert list(found) == ["van den brink"]


def test_surname_joins_the_full_name_across_outlets():
    voices = event_voices(
        [
            VoiceArticle(1, "NOS", "Dat zegt minister Tom Berendsen van Buitenlandse Zaken."),
            VoiceArticle(
                2,
                "Trouw",
                "Het plan komt van minister Tom Berendsen. Later reist Berendsen naar Kigali.",
            ),
        ],
        media_names=["NOS", "Trouw"],
    )
    berendsen = next(v for v in voices if v.name == "Tom Berendsen")
    assert {o.outlet: o.speaks for o in berendsen.outlets} == {"NOS": True, "Trouw": False}


def test_numbers_with_their_unit():
    joined = " | ".join(
        sorted(
            str(d)
            for d in read_details(
                "Het gaat om 68.000 mensen, minder dan 3 procent. De lening is 45 miljard euro. In 2024 was dat anders."
            )
        )
    )
    assert "3 procent" in joined and "45 miljard" in joined and "2024" not in joined


def test_coverage_of_a_news_item():
    filler = " ".join(["woord"] * 130)
    coverage = build_coverage(
        [
            {
                "id": 1,
                "source_name": "NOS",
                "title": "Kop",
                "url": "https://nos.nl/artikel/1",
                "content": f"Volgens Amnesty International gaat het om 45 miljard euro. {filler}",
            },
            {
                "id": 2,
                "source_name": "Trouw",
                "title": "Kop",
                "url": "https://trouw.nl/opinie/x",
                "content": f"Amnesty International wordt genoemd. {filler}",
            },
        ],
        ["NOS", "Trouw"],
    )
    amnesty = next(v for v in coverage["voices"] if v["name"] == "Amnesty International")
    assert [(o["outlet"], o["speaks"]) for o in amnesty["outlets"]] == [
        ("NOS", True),
        ("Trouw", False),
    ]
    assert coverage["details"] and coverage["details"][0]["without"] == ["Trouw"]
    assert coverage["articles"]["2"]["kind"] == "opinie"
