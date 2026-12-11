"""Story 14.58: the memory of the analysis keeps earlier claims without AI."""

from __future__ import annotations

from backend.app.services.findings_memory import (
    FINDINGS_CARRY_MAX,
    ArticleText,
    anchor,
    remember,
    url_key,
    words,
)

NOS = "https://nos.nl/artikel/1"
AD = "https://www.ad.nl/binnenland/2"
TELEGRAAF = "https://www.telegraaf.nl/nieuws/3"

NOS_TEXT = (
    "De politie heeft in Gorinchem drie verdachten aangehouden voor stemfraude. "
    "Volgens de burgemeester zijn honderden stempassen gekocht bij kwetsbare bewoners. "
    "Het Openbaar Ministerie onderzoekt of een lokale partij erachter zat. "
    "Een woordvoerder zegt dat de uitslag van de verkiezingen niet in gevaar is."
)
AD_TEXT = (
    "In Gorinchem zijn drie mensen opgepakt. De wethouder spreekt van een zwarte dag voor de "
    "democratie. Bewoners vertellen dat er aan de deur geld werd geboden voor hun stempas."
)
TELEGRAAF_TEXT = (
    "Honderden stempassen zouden zijn gekocht bij kwetsbare bewoners, maar de rechtbank vond "
    "daar geen bewijs voor in de stukken van het dossier."
)


def _articles(*extra: ArticleText) -> list[ArticleText]:
    return [ArticleText(1, NOS, NOS_TEXT), ArticleText(2, AD, AD_TEXT), *extra]


def _claim(text: str, url: str = NOS, **counters) -> dict:
    return {
        "claim": text,
        "article_url": url,
        "presented_as": "feit",
        "source_in_article": "de burgemeester",
        **counters,
    }


BOUGHT = _claim("Honderden stempassen zijn gekocht bij kwetsbare bewoners")
SAFE = _claim("De uitslag van de verkiezingen is niet in gevaar", source_in_article="woordvoerder")
ZWART = _claim("Het is een zwarte dag voor de democratie", AD)


def test_words_drop_stop_words_and_join_inflections() -> None:
    assert words("De verdachten en de verdachte") == words("verdacht")
    assert "zijn" not in words("Ze zijn opgepakt")


def test_anchor_finds_the_sentence_or_none() -> None:
    nos = ArticleText(1, NOS, NOS_TEXT)
    assert anchor(words(BOUGHT["claim"]), nos) == 1
    assert anchor(words("Een kat zat op de mat bij de buren thuis"), nos) is None
    # a claim over two sentences in a row is anchored at the one with most of its words
    two = ArticleText(
        9, NOS, "Het kabinet besluit vandaag. Minister noemt stikstofregels onhoudbaar en duur."
    )
    assert anchor(words("Kabinet besluit stikstofregels onhoudbaar duur"), two) == 1


def test_url_key_ignores_spelling() -> None:
    assert url_key("https://www.ad.nl/binnenland/2/") == url_key("http://ad.nl/binnenland/2")
    assert url_key("https://nos.nl/artikel/1#top") == url_key("https://nos.nl/artikel/1")
    assert url_key(None) == ""


def test_claim_in_both_analyses_gets_counted_and_is_not_kept_twice() -> None:
    new_wording = _claim("Er zijn honderden stempassen gekocht van kwetsbare bewoners")
    memory = remember(
        [BOUGHT],
        [new_wording],
        earlier_read=[1, 2],
        new_read=[1, 2],
        articles=_articles(),
    )
    assert len(memory.claims) == 1
    assert memory.claims[0]["claim"] == new_wording["claim"]
    assert (memory.claims[0]["seen"], memory.claims[0]["of"]) == (2, 2)
    assert "carried" not in memory.claims[0]
    assert memory.counts["again"] == 1
    assert memory.counts["kept"] == 0


def test_a_claim_in_the_next_sentence_is_another_claim_unless_it_shares_words() -> None:
    # sentence 1 (stempassen) and sentence 3 (uitslag) are no neighbours; sentence 2 and 3 are
    beside = _claim("Het Openbaar Ministerie onderzoekt een lokale partij")
    memory = remember([beside], [SAFE], earlier_read=[1], new_read=[1], articles=_articles())
    assert memory.counts["kept"] == 1
    # told over two sentences: the same claim in other words
    told = _claim("Het Openbaar Ministerie onderzoekt of lokale partij betrokken was bij ronselen")
    again = _claim("Lokale partij zat erachter volgens Openbaar Ministerie onderzoek")
    memory = remember([told], [again], earlier_read=[1], new_read=[1], articles=_articles())
    assert memory.counts["again"] == 1


def test_claim_only_in_the_earlier_analysis_is_kept_after_the_own_ones() -> None:
    memory = remember(
        [BOUGHT, SAFE],
        [ZWART],
        earlier_read=[1, 2],
        new_read=[1, 2],
        articles=_articles(),
    )
    assert [claim["claim"] for claim in memory.claims] == [
        ZWART["claim"],
        BOUGHT["claim"],
        SAFE["claim"],
    ]
    kept = memory.claims[1]
    assert kept["carried"] is True
    # the new analysis read its article and left it out: one more reader, not one more listing
    assert (kept["seen"], kept["of"]) == (1, 2)
    assert memory.claims[0]["seen"] == 1 and "carried" not in memory.claims[0]
    assert memory.counts == {
        "own": 1,
        "again": 0,
        "kept": 2,
        "article_gone": 0,
        "no_anchor": 0,
        "new_source": 0,
        "left_out": 0,
        "over_cap": 0,
    }


def test_article_not_read_by_the_new_analysis_does_not_count_as_left_out() -> None:
    memory = remember([BOUGHT], [ZWART], earlier_read=[1, 2], new_read=[2], articles=_articles())
    assert (memory.claims[1]["seen"], memory.claims[1]["of"]) == (1, 1)


def test_claim_whose_article_left_the_item_goes() -> None:
    memory = remember(
        [BOUGHT],
        [],
        earlier_read=[1, 2],
        new_read=[2],
        articles=[ArticleText(2, AD, AD_TEXT)],
    )
    assert memory.claims == []
    assert memory.counts["article_gone"] == 1


def test_claim_without_an_anchor_sentence_goes() -> None:
    invented = _claim("De minister kondigt nieuwe wetgeving tegen ronselen aan")
    memory = remember([invented], [], earlier_read=[1], new_read=[1], articles=_articles())
    assert memory.claims == []
    assert memory.counts["no_anchor"] == 1


def test_claim_a_newly_read_source_speaks_about_goes() -> None:
    telegraaf = ArticleText(3, TELEGRAAF, TELEGRAAF_TEXT)
    memory = remember(
        [BOUGHT],
        [ZWART],
        earlier_read=[1, 2],
        new_read=[1, 2, 3],
        articles=_articles(telegraaf),
    )
    assert [claim["claim"] for claim in memory.claims] == [ZWART["claim"]]
    assert memory.counts["new_source"] == 1
    # a source the earlier analysis already read was in view then: no reason to drop
    memory = remember(
        [BOUGHT],
        [ZWART],
        earlier_read=[1, 2, 3],
        new_read=[1, 2, 3],
        articles=_articles(telegraaf),
    )
    assert memory.counts["kept"] == 1


def test_claim_left_out_by_three_readers_goes() -> None:
    twice_missed = {**BOUGHT, "seen": 1, "of": 3, "carried": True}
    memory = remember([twice_missed], [], earlier_read=[1], new_read=[1], articles=_articles())
    assert memory.claims == []
    assert memory.counts["left_out"] == 1
    # not read this time: no new miss, so it stays
    memory = remember([twice_missed], [], earlier_read=[1], new_read=[2], articles=_articles())
    assert memory.counts["kept"] == 1


def test_cap_keeps_the_most_seen() -> None:
    sentences = [
        "Burgemeester Vermeulen wist maandenlang van ronselpraktijken",
        "Stembureauleden telden donderdag opvallend veel volmachten",
        "Gemeenteraadslid Yilmaz ontkent iedere betrokkenheid stellig",
        "Rechercheurs vonden ruim tachtig stempassen tijdens huiszoeking",
        "Bewoners kregen vijftig euro aangeboden aan hun voordeur",
        "Provincie overweegt herstemming wegens grootschalige manipulatie",
        "Ambtenaren waarschuwden vorig voorjaar tevergeefs schriftelijk",
        "Landelijke partijleiding schorste lokale fractievoorzitter onmiddellijk",
    ]
    text = ". ".join(sentences) + "."
    claims = [
        _claim(sentence, NOS, seen=seen, of=seen)
        for sentence, seen in zip(sentences, (1, 1, 2, 1, 3, 1, 1, 2), strict=True)
    ]
    memory = remember(
        claims,
        [],
        earlier_read=[1],
        new_read=[],
        articles=[ArticleText(1, NOS, text)],
    )
    kept = memory.claims
    assert len(kept) == FINDINGS_CARRY_MAX
    assert [claim["seen"] for claim in kept] == [3, 2, 2, 1, 1, 1]
    assert memory.counts["over_cap"] == 2


def test_counters_of_the_model_are_not_trusted_and_no_earlier_analysis_is_fine() -> None:
    memory = remember(
        None,
        [{**ZWART, "seen": 9, "of": 9, "carried": True}],
        earlier_read=[],
        new_read=[2],
        articles=_articles(),
    )
    assert memory.claims == [{**ZWART, "seen": 1, "of": 1}]
