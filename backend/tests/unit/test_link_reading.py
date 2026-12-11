"""Eén stap doorklikken (2026-12-10): what stands on the page a claim links to."""

from backend.app.services.link_reading import (
    LinkReading,
    claim_sentence,
    onward_links,
    passage,
    pick_links,
    readable,
    reading_line,
)

GEENSTIJL = (
    "Daar zijn twee zittende raadsleden en een familielid opgepakt voor STEMFRAUDE. Die verkiezingen "
    "moesten al opnieuw. Het ronselen van volmachten bleek toevallig een decennia oude traditie in "
    "de lokale Turkse gemeenschap. Nu zijn dus mannen van 26, 41 en 54 opgepakt."
)
EARLIER_TITLE = (
    "GeenStijl: 'Stemfraude Gorinchem blijkt decennia oude traditie in Turkse gemeenschap, Ilhan "
    "Tekir (D66) en Ali Kocak (Democraten Gorinchem) hoofdverdachten'"
)
EARLIER = (
    "'Stemfraude Gorinchem blijkt decennia oude traditie in Turkse gemeenschap, Ilhan Tekir (D66) en "
    "Ali Kocak (Democraten Gorinchem) hoofdverdachten'\nBananengemeente\nGoh toch best opvallend dat "
    "het vooral een paar Turkse kandidaten zijn met hoge aantallen voorkeursstemmen. Dat schrijft ook "
    "NRC in een reconstructie. Wat verder opvalt is dat het ronselen van stempassen in de Turkse "
    "gemeenschap kennelijk al ruim twee decennia aan de hand is. In 2014 zouden enquêteurs al groepen "
    "met volmachten hebben gezien. Afijn 29 april dus opnieuw stemmen."
)


def test_the_sentence_a_link_stands_in():
    sentence = claim_sentence(GEENSTIJL, "lokale Turkse gemeenschap")
    assert sentence == (
        "Het ronselen van volmachten bleek toevallig een decennia oude traditie in de lokale "
        "Turkse gemeenschap."
    )
    assert claim_sentence(GEENSTIJL, "niet in de tekst") == "niet in de tekst"


def test_the_passage_that_carries_the_claim_not_the_headline():
    claim = claim_sentence(GEENSTIJL, "lokale Turkse gemeenschap")
    piece, start_only = passage(EARLIER, claim, "lokale Turkse gemeenschap", title=EARLIER_TITLE)
    assert not start_only
    assert "twee decennia aan de hand" in piece
    assert "hoofdverdachten" not in piece  # the headline again
    assert len(piece) <= 350


def test_nothing_in_common_gives_the_start():
    piece, start_only = passage(
        EARLIER, "De kabinetsformatie loopt vast op de begroting.", "formatie"
    )
    assert start_only
    assert piece.startswith("'Stemfraude Gorinchem")


def test_links_on_a_phrase_and_own_pieces_first_no_posts():
    refs = [
        {"url": "https://d66.nl/gorinchem/ilhan-tekir/", "text": "Ilhan"},
        {"url": "https://x.com/iemand/status/1", "text": "zei hij op X vanavond"},
        {
            "url": "https://www.geenstijl.nl/5189419/a",
            "text": "lokale Turkse gemeenschap",
            "own": True,
        },
        {"url": "https://www.nrc.nl/nieuws/a", "text": "uit onderzoek van NRC"},
        {"url": "https://www.om.nl/actueel/nieuws/b", "text": ""},
    ]
    picked = [ref["url"] for _, ref in pick_links([(GEENSTIJL, refs)], limit=2)]
    assert picked == ["https://www.geenstijl.nl/5189419/a", "https://www.nrc.nl/nieuws/a"]


def test_every_page_once_over_articles():
    one = [{"url": "https://www.nrc.nl/nieuws/a", "text": "uit onderzoek van NRC"}]
    picked = pick_links([("a", one), ("b", one)])
    assert len(picked) == 1 and picked[0][0] == "a"


def test_what_is_readable():
    assert readable("https://www.nrc.nl/nieuws/a")
    assert not readable("https://www.youtube.com/watch?v=1")
    assert not readable("https://zoek.officielebekendmakingen.nl/kst-1.pdf")
    # a public body's page is read by the documents switch when that is on
    assert readable("https://www.om.nl/actueel/nieuws/b")
    assert not readable("https://www.om.nl/actueel/nieuws/b", with_documents=True)


def test_onward_links_other_sites_first_then_own_in_the_passage():
    refs = [
        {"url": "https://www.geenstijl.nl/1", "text": "gewraakte verkiezingen", "own": True},
        {"url": "https://www.nrc.nl/a", "text": "NRC"},
        {"url": "https://d66.nl/t", "text": "Ilhan Tekir"},
        {"url": "https://www.geenstijl.nl/2", "text": "onze vermoedens", "own": True},
        {"url": "https://www.youtube.com/watch?v=1", "text": "stoplicht"},
    ]
    piece = "Er zouden stempassen zijn geronseld voor Ilhan Tekir, over wie wij al onze vermoedens hadden."
    assert onward_links(refs, piece, limit=3) == [
        '"Ilhan Tekir" → https://d66.nl/t',
        '"NRC" → https://www.nrc.nl/a',
        '"onze vermoedens" → https://www.geenstijl.nl/2 (eigen eerder stuk)',
    ]


def test_reading_line():
    reading = LinkReading(
        url="https://www.nrc.nl/a",
        title="Stemmen ronselen al dertig jaar",
        passage="Binnen de Turkse gemeenschap worden al jaren stemmen geronseld.",
        onward=['"OM" → https://www.om.nl/b'],
    )
    assert reading_line(reading) == (
        'titel "Stemmen ronselen al dertig jaar"; daar staat: "Binnen de Turkse gemeenschap worden '
        'al jaren stemmen geronseld."; dat stuk linkt verder: "OM" → https://www.om.nl/b'
    )
    assert reading_line(LinkReading(url="u", passage="Begin.", start_only=True)) == (
        'begin van het stuk: "Begin."'
    )
