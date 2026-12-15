# ruff: noqa: E501 - long name lists and regular expressions read best on one line
"""Waar heeft het artikel het van? (Story 14.59): what an article names as the source of its news.

An article often says in one sentence how it got what it reports: a dateline ("WENEN (ANP) -"), a
press agency ("zo vertellen betrokken diplomaten aan persbureau AFP"), another medium ("Berendsen
gaat in zijn plaats, meldt de NOS", "bevestigde aan De Telegraaf"), its own contact ("zegt tegen
NU.nl" in NU.nl, "tegenover deze krant") or anonymous sources ("melden ingewijden"). Measured on
2026-12-15: of 132 news items with three or more Dutch outlets, 57 % name an agency, 36 % another
medium and 17 % anonymous sources; 24 of 24 sentences a simple pattern found named the medium as the
source of what they say, 7 of them about older reporting.

Per article at most ``MAX_READINGS`` readings, each with its kind, the name as the article gives it,
the outlet of the news item it is (when it is one), the sentence, its place and ``earlier`` when the
sentence points back in time ("meldde de NOS in juni"): that is background, no step of this news.
No AI. The chain on the website (``frontend/lib/explore/chain.ts``) puts these together.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from typing import Any

from backend.app.nlp.voices import split_sentences

MAX_READINGS = 6
SENTENCE_CHARS = 300
# A dateline stands in the first characters of the text (after the headline)
DATELINE_WINDOW = 400

KINDS = ("persbureau", "medium", "eigen", "anoniem")

# Press agencies by their names in Dutch texts; "AP" only in a dateline or as "persbureau AP"
AGENCIES = {
    "anp": "ANP", "afp": "AFP", "reuters": "Reuters", "associated press": "AP", "ap": "AP",
    "dpa": "DPA", "belga": "Belga", "bloomberg": "Bloomberg", "efe": "EFE", "tass": "TASS",
    "interfax": "Interfax", "xinhua": "Xinhua", "anadolu": "Anadolu", "ansa": "ANSA",
    "novum": "Novum", "kyodo": "Kyodo", "yonhap": "Yonhap", "pa": "PA", "ria novosti": "RIA Novosti",
    "rtr": "Reuters",
}  # fmt: skip
_AGENCY_NAMES = sorted(
    (name for name in AGENCIES if name not in {"ap", "pa"}), key=len, reverse=True
)

# Media a Dutch article names as a source that are not (all) among the news_sources. Matched on
# whole words, with or without a leading article.
KNOWN_MEDIA = [
    "NOS", "NOS Jeugdjournaal", "Nieuwsuur", "EenVandaag", "Pointer", "Zembla", "Argos", "Op1", "WNL",
    "Buitenhof", "Pauw & De Wit", "Pauw", "Vandaag Inside", "Eva", "Jinek", "Humberto", "Beau", "Khalid & Sophie",
    "RTL Nieuws", "RTL Z", "RTL Boulevard", "Shownieuws", "Hart van Nederland", "SBS6", "BNR", "BNR Nieuwsradio",
    "NPO Radio 1", "NPO 1", "Radio 1", "De Telegraaf", "Algemeen Dagblad", "AD", "de Volkskrant", "Trouw",
    "Het Parool", "NRC", "NRC Handelsblad", "NU.nl", "Het Financieele Dagblad", "FD", "Nederlands Dagblad",
    "Reformatorisch Dagblad", "Follow the Money", "De Correspondent", "De Groene Amsterdammer", "Vrij Nederland",
    "EW", "Elsevier Weekblad", "HP/De Tijd", "Quote", "Tweakers", "Metro", "GeenStijl", "PowNed",
    "De Dagelijkse Standaard", "NieuwRechts", "Joop", "ThePostOnline", "Investico", "Omroep West", "Omroep Brabant",
    "Omroep Gelderland", "Omroep Zeeland", "Omroep Flevoland", "Omroep Friesland", "Omrop Fryslân", "RTV Noord",
    "RTV Oost", "RTV Drenthe", "RTV Utrecht", "RTV Rijnmond", "Rijnmond", "NH Nieuws", "AT5", "L1", "1Limburg",
    "Dagblad van het Noorden", "Leeuwarder Courant", "De Gelderlander", "Brabants Dagblad", "Eindhovens Dagblad",
    "BN DeStem", "PZC", "Tubantia", "De Stentor", "De Limburger", "Noordhollands Dagblad", "Haarlems Dagblad",
    "Leidsch Dagblad", "Het Nieuwsblad", "De Standaard", "De Morgen", "Het Laatste Nieuws", "HLN", "VRT",
    "VRT NWS", "De Tijd", "Gazet van Antwerpen", "Het Belang van Limburg", "Voetbal International", "VI",
    "ESPN", "BBC", "CNN", "Fox News", "Sky News", "NBC News", "CBS News", "ABC News", "Al Jazeera",
    "The Guardian", "The Times", "The Telegraph", "Daily Mail", "The Sun", "The Independent", "Financial Times",
    "The Economist", "The New York Times", "New York Times", "The Washington Post", "Washington Post",
    "The Wall Street Journal", "Wall Street Journal", "Politico", "Axios", "The Atlantic", "The New Yorker",
    "Bloomberg", "CNBC", "Variety", "Deadline", "The Hollywood Reporter", "People", "TMZ", "Page Six", "Billboard",
    "Rolling Stone", "Der Spiegel", "Spiegel", "Bild", "Die Welt", "Die Zeit", "Süddeutsche Zeitung",
    "Frankfurter Allgemeine", "FAZ", "Handelsblatt", "Tagesspiegel", "ARD", "ZDF", "Der Standard", "Kronen Zeitung",
    "Le Monde", "Le Figaro", "Libération", "Le Parisien", "L'Équipe", "El País", "El Mundo", "Marca", "AS",
    "Corriere della Sera", "La Repubblica", "La Gazzetta dello Sport", "Gazzetta dello Sport", "Haaretz",
    "The Times of Israel", "Kyiv Independent", "Meduza", "Novaja Gazeta", "Kommersant", "The Athletic",
]  # fmt: skip

# How an outlet is named in a text, to the name it has in the news (source_name)
ALIASES = {
    "nos": "NOS", "rtl": "RTL Nieuws", "rtl nieuws": "RTL Nieuws", "telegraaf": "De Telegraaf",
    "de telegraaf": "De Telegraaf", "volkskrant": "de Volkskrant", "de volkskrant": "de Volkskrant",
    "ad": "AD", "algemeen dagblad": "AD", "parool": "Het Parool", "het parool": "Het Parool",
    "nrc handelsblad": "NRC", "nu.nl": "NU.nl", "nu": "NU.nl", "fd": "Het Financieele Dagblad",
    "financieele dagblad": "Het Financieele Dagblad", "nd": "Nederlands Dagblad", "dds": "De Dagelijkse Standaard",
    "pauw": "Pauw & De Wit", "elsevier weekblad": "EW", "new york times": "The New York Times",
    "washington post": "The Washington Post", "wall street journal": "The Wall Street Journal",
    "spiegel": "Der Spiegel", "guardian": "The Guardian", "rijnmond": "RTV Rijnmond",
}  # fmt: skip

# A word for a medium before its name: "stadszender AT5", "de website Spreekbuis", "het Duitse Bild"
_MEDIUM_WORD = (
    r"(?:(?:stads|regionale |lokale |landelijke |publieke |commerciële |Duitse |Britse |Amerikaanse |Belgische |"
    r"Vlaamse |Franse |Spaanse |Italiaanse |Russische |Oekraïense |Israëlische |Turkse |Poolse |Deense |Zweedse |"
    r"Noorse |Oostenrijkse |Zwitserse |Canadese |Australische |Japanse |Chinese )?"
    r"(?:zender|omroep|krant|dagblad|ochtendkrant|avondkrant|zakenkrant|nieuwssite|nieuwswebsite|website|site|"
    r"weekblad|opinieblad|tijdschrift|vakblad|blad|roddelblad|tabloid|programma|actualiteitenprogramma|"
    r"tv-programma|radioprogramma|talkshow|podcast|nieuwsdienst|televisiezender|tv-zender|radiozender|"
    r"onderzoeksplatform|platform))"
)
_CAP_NAME = (
    r"(?:[A-ZÀ-Ý0-9][\w&.'’-]*(?:\s+(?:[A-ZÀ-Ý0-9&][\w&.'’-]*|van|de|der|het|of|the|du|di|del))*)"
)

# Media without a name: still a medium, never an outlet of the item
_UNNAMED_MEDIA = re.compile(
    r"\b(?:meerdere|verschillende|diverse|andere|lokale|regionale|internationale|buitenlandse|Amerikaanse|Britse|"
    r"Duitse|Belgische|Vlaamse|Franse|Spaanse|Italiaanse|Russische|Oekraïense|Israëlische|Turkse|Arabische)\s+"
    r"(?:media|kranten|nieuwsmedia|entertainmentbladen|roddelbladen|nieuwssites|tv-zenders|zenders)\b"
)

# Telling verbs before the name (", meldt de NOS") and after it ("De NOS meldt")
_VERB_BEFORE = (
    r"(?:meldt|melden|meldde|meldden|schrijft|schrijven|schreef|schreven|bericht|berichten|berichtte|"
    r"berichtten|onthult|onthullen|onthulde|onthulden|weet|wist|aldus|volgens|na berichtgeving (?:van|door|in)|"
    r"op basis van berichtgeving (?:van|in)|blijkt uit (?:onderzoek|berichtgeving) van|meldt dat|"
    r"(?:bevestigt|bevestigde|bevestigen|bevestigden|bevestigd) (?:dat )?(?:aan|tegenover)|"
    r"(?:gezegd|verteld|laten weten|gemeld) (?:aan|tegen|tegenover)|"
    r"zegt (?:dat )?tegen|zei (?:dat )?tegen|zeggen tegen|zeiden tegen|vertelt (?:aan|tegen)|vertelde (?:aan|tegen)|"
    r"vertellen (?:aan|tegen)|vertelden (?:aan|tegen)|zegt (?:dat )?tegenover|zei tegenover|verklaarde tegenover|"
    r"verklaart tegenover|tegenover|in gesprek met|in een gesprek met|in een interview met|"
    r"in een vraaggesprek met|liet (?:aan|tegenover)|laat (?:aan|tegenover)|laten (?:aan|tegenover)|"
    r"lieten (?:aan|tegenover)|heeft gezegd tegen|hebben gezegd tegen|stelt tegenover|stelde tegenover)"
)
_VERB_AFTER = (
    r"(?:meldt|meldde|melden|meldden|schrijft|schreef|schrijven|schreven|bericht|berichtte|berichten|"
    r"onthult|onthulde|onthullen|achterhaalde|achterhaalt|ontdekte|ontdekt|sprak met|spreekt met|"
    r"heeft gesproken met|kreeg (?:in handen|inzage)|heeft (?:in handen|ingezien|inzage)|kon inzien|"
    r"zag stukken|berekende|becijferde|deed onderzoek|bracht (?:het nieuws|naar buiten)|bracht als eerste)"
)
# "zei Dijksma bij Nieuwsuur", "schreef hij in NRC": a statement made in a medium
_SAID_IN = (
    r"(?:zei|zegt|zeggen|zeiden|vertelde|vertelt|stelde|stelt|verklaarde|verklaart|schreef|schrijft|"
    r"liet weten|laat weten|reageerde|reageert|was te gast)\b[^.;:]{0,60}?\b(?:bij|in|tegen|tegenover)"
)

# A medium's work as the source: "In een aflevering van Zembla", "Op beelden van … Cadena SER"
_WORK_OF = (
    r"(?i:(?:aflevering|uitzending|reportage|onderzoek|onthulling|publicatie|berichtgeving|beelden|"
    r"documentaire|interview|podcast|artikel|stuk|verhaal|primeur)\s+(?:van|in|door|bij))"
)
# Only after these words a name the app does not know counts, and only an English one with "The":
# "meldt The Tico Times" (after "volgens" a capital is a person far more often)
_STRONG_TELLING = (
    r"(?i:meldt|meldde|schrijft|schreef|bericht|berichtte|onthult|onthulde|aldus|volgens)"
)
# Contact words: "zegt tegen NU.nl" in NU.nl is its own contact, "schreef Het Parool" in Het Parool
# is its own older reporting and no reading
_CONTACT = re.compile(
    r"(?i:tegen|tegenover|\baan\b|gesprek|interview|sprak met|gesproken met|in handen|ingezien|inzage|"
    r"achterhaal|ontdek|bereken|becijfer|onderzoek|zag stukken)"
)

# The outlet itself, in a text of that outlet
_SELF_WORDS = (
    r"(?:deze krant|deze site|deze nieuwssite|deze website|deze redactie|deze omroep|dit programma|"
    r"dit medium|onze redactie|onze krant)"
)

_ANONYMOUS = re.compile(
    r"\b(?:ingewijden|insiders|(?:anonieme|ingewijde|goed ?ingevoerde|goedingelichte|goed geïnformeerde|Haagse|"
    r"diplomatieke|politieke|westerse|Europese|Amerikaanse|Israëlische|Oekraïense|Russische|militaire|"
    r"betrokken|welingelichte|niet bij naam genoemde|meerdere|verschillende|eigen)\s+bronnen|"
    r"betrokken (?:diplomaten|ambtenaren|functionarissen)(?= (?:zeggen|melden|vertellen|bevestigen|aan|tegen))|"
    r"(?:zo |volgens )?(?:vertellen|zeggen|melden) betrokken (?:diplomaten|ambtenaren|functionarissen)|anonieme (?:bron|ambtenaar|functionaris|"
    r"medewerker|insider)|bronnen (?:rond|rondom|bij|binnen|in|dicht bij|uit de omgeving van|op het)\b|"
    r"volgens bronnen|zeggen bronnen|melden bronnen|bronnen (?:hebben )?(?:bevestigd|bevestigen|melden|zeggen))",
    re.IGNORECASE,
)

# The sentence points back: what it reports came earlier, it is background
_EARLIER = re.compile(
    r"\b(?:eerder|eerdere|destijds|vorige (?:week|maand)|vorig jaar|afgelopen (?:week|maand|jaar|zomer|winter|"
    r"voorjaar|najaar)|in (?:januari|februari|maart|april|mei|juni|juli|augustus|september|oktober|"
    r"november|december)|een (?:paar|aantal) (?:weken|maanden|jaar) geleden|"
    r"(?:weken|maanden|jaren) geleden|al langer|eind (?:vorig|vorige)|begin dit jaar|eerder dit jaar|"
    r"(?:eind|begin|half|medio|midden) (?:januari|februari|maart|april|mei|juni|juli|augustus|september|"
    r"oktober|november|december))\b",
    re.IGNORECASE,
)

# Only a medium that told it in the past points back: "bevestigt aan De Telegraaf dat … in 1988"
# is told now, about then
_PAST_TELLING = re.compile(
    r"\b(?:meldde|meldden|schreef|schreven|berichtte|berichtten|onthulde|onthulden|zei|zeiden|vertelde|"
    r"vertelden|bevestigde|bevestigden|liet|lieten|verklaarde|stelde|bracht|maakte)\b",
    re.IGNORECASE,
)

# A job at a medium is no source: "presentator van Nieuwsuur", "werkt bij de NOS"
_JOB = re.compile(
    r"\b(?:werkt|werkte|werkzaam|in dienst|presentator|presentatrice|presenteert|presenteerde|verslaggever|"
    r"verslaggeefster|correspondent|hoofdredacteur|columnist|journalist|redacteur|eindredacteur|directeur|"
    r"oprichter|medewerker|commentator|analist|chef)\s+(?:van|bij|voor)\b",
    re.IGNORECASE,
)
# Page furniture that names the outlet
_FURNITURE = re.compile(
    r"Google-favoriet|Lees ook|Ga verder met lezen|Dit vind je misschien|Volg (?:de|het) laatste|NUjij|"
    r"Meld je aan|Download de app|Abonneer|nieuwsbrief|Bekijk ook|Kijk ook|Luister ook|cookies",
    re.IGNORECASE,
)
_DATELINE = re.compile(
    r"\b[A-ZÀ-Ý][A-ZÀ-Ý .'’-]{1,40}\s*\(\s*((?:ANP|AFP|Reuters|RTR|AP|DPA|Belga|Bloomberg|EFE|Novum|ANSA|PA)"
    r"(?:\s*/\s*(?:ANP|AFP|Reuters|RTR|AP|DPA|Belga|Bloomberg|EFE|Novum|ANSA|PA))*)\s*\)\s*[-–—]"
)
_BY_AGENCY = re.compile(r"\bdoor\s?(ANP|AFP|Reuters|Novum)\b")


def fold(text: str) -> str:
    """Lower case without accents, one space."""

    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(text.lower().split())


def _strip_article(name: str) -> str:
    return re.sub(r"^(?:de|het|the|een)\s+", "", name.strip(), flags=re.IGNORECASE)


def canonical(name: str, outlets: Iterable[str] = ()) -> str:
    """The name a medium has in the news ("de NOS" → "NOS", "Volkskrant" → "de Volkskrant")."""

    bare = _strip_article(name).strip(" ,.;:'’\"")
    key = fold(bare)
    for outlet in outlets:
        if fold(_strip_article(outlet)) == key:
            return outlet
    if key in ALIASES:
        return ALIASES[key]
    for known in KNOWN_MEDIA:
        if fold(_strip_article(known)) == key:
            return known
    return bare


def _names_pattern(names: Iterable[str]) -> str:
    # Only names that start with a capital or digit: the aliases' keys ("nu", "ad") are lower case,
    # and "meldt nu dat …" names nobody
    bare = {
        _strip_article(name)
        for name in names
        if name and len(_strip_article(name)) >= 2 and not _strip_article(name)[0].islower()
    }
    alternatives = sorted(bare, key=len, reverse=True)
    return "|".join(re.escape(name) for name in alternatives)


def _clip(sentence: str) -> str:
    sentence = " ".join(sentence.split())
    return (
        sentence
        if len(sentence) <= SENTENCE_CHARS
        else sentence[: SENTENCE_CHARS - 1].rstrip() + "…"
    )


class SourcingReader:
    """Reads, without AI, what the articles of a news item name as their source."""

    def __init__(self, media_names: Iterable[str] = ()) -> None:
        self.media = sorted(set(KNOWN_MEDIA) | {str(name) for name in media_names if name}, key=len)
        names = _names_pattern([*self.media, *ALIASES.keys(), *ALIASES.values()])
        lead = r"(?:(?i:de|het|the)\s+)?"
        medium = rf"(?:{_MEDIUM_WORD}\s+)?"
        # A named medium: a known name (case kept), or a word for a medium and a capitalised name
        # A name after a word for a medium must end the clause ("meldt stadszender AT5."): in
        # "volgens de krant Oekraïne bij …" the capital is the next word, not the medium's name
        generic = rf"{lead}{_MEDIUM_WORD}\s+{_CAP_NAME}(?=\s*[,.;:)\"”’]|\s*$|\s+{_VERB_AFTER}\b)"
        self._name = rf"(?P<name>{lead}{medium}(?:{names})\b|{generic})"
        self._before = re.compile(rf"\b(?i:{_VERB_BEFORE})\s+(?:(?i:het|de)\s+)?{self._name}")
        self._after = re.compile(rf"{self._name}\s+(?:heeft\s+|had\s+)?{_VERB_AFTER}\b")
        self._said_in = re.compile(rf"\b(?i:{_SAID_IN})\s+{self._name}")
        self._in_hands = re.compile(rf"\b(?i:in handen van)\s+{self._name}")
        self._work_of = re.compile(rf"\b{_WORK_OF}\s+{self._name}")
        self._the_name = re.compile(
            rf"\b{_STRONG_TELLING}\s+(?P<name>The\s+[A-Z][\w&'’.-]*(?:\s+[A-Z][\w&'’.-]*){{0,3}})"
        )
        agency_names = "|".join(re.escape(AGENCIES[n]) for n in _AGENCY_NAMES)
        self._agency = re.compile(
            rf"\b(?i:persbureau|nieuwsagentschap|persagentschap)\s+(?P<agency>[A-ZÀ-Ý][\w-]+)|"
            rf"\b(?i:{_VERB_BEFORE})\s+(?:(?i:het|de)\s+)?(?P<agency2>{agency_names}|Associated Press)\b|"
            rf"\b(?P<agency3>ANP|AFP|Reuters|DPA|Bloomberg)\s+(?i:meldt|meldde|bericht|berichtte|schrijft|schreef)\b"
        )

    # --- names -------------------------------------------------------------------------------

    def _medium_name(self, raw: str) -> str:
        whole = _strip_article(raw.strip())
        if any(fold(_strip_article(known)) == fold(whole) for known in self.media):
            return whole  # "Omroep West" is the name, not "West"
        name = re.sub(
            rf"^(?:(?:de|het|the)\s+)?{_MEDIUM_WORD}\s+", "", raw.strip(), flags=re.IGNORECASE
        )
        return name.strip() or raw.strip()

    def _is_self(self, name: str, outlet: str) -> bool:
        own = canonical(outlet)
        return canonical(name, [outlet]) == own or fold(_strip_article(name)) == fold(
            _strip_article(own)
        )

    # --- one article -------------------------------------------------------------------------

    def read(
        self, text: str | None, outlet: str, item_outlets: Iterable[str] = ()
    ) -> list[dict[str, Any]]:
        """The sources the text names, in text order, at most ``MAX_READINGS``."""

        text = (text or "").replace("\\n", "\n")
        if not text.strip():
            return []
        item = [str(o) for o in item_outlets if o]
        readings: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()

        def add(kind: str, name: str | None, sentence: str, at: int, **extra: Any) -> None:
            key = (kind, fold(name or ""))
            if key in seen or len(readings) >= MAX_READINGS:
                return
            seen.add(key)
            reading: dict[str, Any] = {"kind": kind, "sentence": _clip(sentence), "at": at}
            if name:
                reading["name"] = name
            if kind in ("medium", "eigen") and name:
                match = next((o for o in item if canonical(name, item) == o), None)
                if match:
                    reading["outlet"] = match
            if _EARLIER.search(sentence) and _PAST_TELLING.search(sentence):
                reading["earlier"] = True
            reading.update(extra)
            readings.append(reading)

        # The whole text is the agency's: a dateline or "door ANP" at its end
        dateline = _DATELINE.search(text[:DATELINE_WINDOW])
        if dateline:
            for agency in re.split(r"\s*/\s*", dateline.group(1)):
                add(
                    "persbureau",
                    AGENCIES.get(agency.lower(), agency),
                    dateline.group(0).strip(),
                    0,
                    whole=True,
                )
        tail = _BY_AGENCY.search(text[-400:])
        if tail and not dateline:
            add("persbureau", tail.group(1), "door " + tail.group(1), -1, whole=True)

        for at, (_offset, sentence) in enumerate(split_sentences(text)):
            if len(readings) >= MAX_READINGS:
                break
            if _FURNITURE.search(sentence):
                continue
            plain = " ".join(sentence.split())
            for match in self._agency.finditer(plain):
                raw = (
                    match.group("agency") or match.group("agency2") or match.group("agency3") or ""
                )
                if _JOB.search(plain[max(0, match.start() - 40) : match.end() + 5]):
                    continue  # "een medewerker van het Franse persbureau AFP"
                if re.search(
                    r"\b(?:medewerker|journalist|fotograaf|verslaggever|correspondent)s?\b",
                    plain[max(0, match.start() - 60) : match.start()],
                ):
                    continue
                add("persbureau", AGENCIES.get(fold(raw), raw), plain, at)
            own_words = re.search(
                rf"\b(?:tegen|tegenover|aan|met|in handen van)\s+{_SELF_WORDS}\b", plain
            )
            if own_words:
                add("eigen", outlet, plain, at)
            for pattern in (
                self._before,
                self._after,
                self._said_in,
                self._in_hands,
                self._work_of,
                self._the_name,
            ):
                for match in pattern.finditer(plain):
                    raw = match.group("name")
                    name = self._medium_name(raw)
                    if fold(name) in AGENCIES:
                        continue  # an agency named like a medium ("volgens Reuters") is read above
                    if _JOB.search(plain[max(0, match.start() - 40) : match.end() + 10]):
                        continue
                    if self._is_self(name, outlet):
                        # Its own contact; "meldde Het Parool eerder" in Het Parool is no source
                        if _CONTACT.search(match.group(0)):
                            add("eigen", outlet, plain, at)
                    else:
                        add("medium", canonical(name, item), plain, at)
            unnamed = _UNNAMED_MEDIA.search(plain)
            if unnamed and re.search(rf"\b(?:{_VERB_BEFORE}|melden|schrijven|berichten)\b", plain):
                add("medium", unnamed.group(0), plain, at, unnamed=True)
            anonymous = _ANONYMOUS.search(plain)
            if anonymous:
                name = re.sub(
                    r"^(?:zo |volgens )?(?:vertellen|zeggen|melden) ",
                    "",
                    anonymous.group(0),
                    flags=re.I,
                )
                add("anoniem", name, plain, at)
        return readings


def item_sourcing(
    articles: Iterable[dict[str, Any]], media_names: Iterable[str] = ()
) -> dict[int, list[dict[str, Any]]]:
    """Article id → its readings, for the Dutch written articles of one news item."""

    rows = list(articles)
    reader = SourcingReader(media_names)
    outlets = sorted({str(a.get("source_name") or "") for a in rows if a.get("source_name")})
    result: dict[int, list[dict[str, Any]]] = {}
    for article in rows:
        readings = reader.read(
            str(article.get("content") or ""), str(article.get("source_name") or ""), outlets
        )
        if readings:
            result[int(article["id"])] = readings
    return result
