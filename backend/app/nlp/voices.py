"""Wie komt waar aan het woord? (Story 14.49): read from the article texts, without AI.

The analysis hangs every speaker on one article, so it cannot say that someone speaks at one outlet
and is only named at another. This module reads it from the texts: first the pattern (a verb of
speaking next to a name, "volgens X", "aldus X", ``X: "…"``), then the name. A name that stands in
a text without such a pattern is "named".

Pure: no database, no spaCy. The caller gives per article the text and the names the enrichment
found (``articles.entities``), which only tell what kind a name is (a place never speaks here).

Per speaking mention the verb is kept ("zegt", "beweert", "erkent"): the same statement brought
with another verb is a difference in how outlets bring it. And the place in the text (0 = start,
1 = end): who speaks only in the last paragraph.
"""

from __future__ import annotations

import html
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

# --- Verbs of speaking -----------------------------------------------------------------------------

# lemma -> forms (present and past, singular and plural)
_VERBS: dict[str, tuple[str, ...]] = {
    "zeggen": ("zegt", "zeggen", "zei", "zeiden", "zeg"),
    "stellen": ("stelt", "stelde", "stelden"),
    "noemen": ("noemt", "noemde", "noemden"),
    "vinden": ("vindt", "vond", "vonden"),
    "melden": ("meldt", "meldde", "meldden"),
    "schrijven": ("schrijft", "schreef", "schreven"),
    "vertellen": ("vertelt", "vertelde", "vertelden"),
    "verklaren": ("verklaart", "verklaarde", "verklaarden"),
    "benadrukken": ("benadrukt", "benadrukte", "benadrukten"),
    "waarschuwen": ("waarschuwt", "waarschuwde", "waarschuwden"),
    "erkennen": ("erkent", "erkende", "erkenden"),
    "toegeven": ("geeft toe", "gaf toe"),
    "ontkennen": ("ontkent", "ontkende", "ontkenden"),
    "beweren": ("beweert", "beweerde", "beweerden"),
    "claimen": ("claimt", "claimde", "claimden"),
    "reageren": ("reageert", "reageerde", "reageerden"),
    "antwoorden": ("antwoordt", "antwoordde", "antwoordden"),
    "betogen": ("betoogt", "betoogde", "betoogden"),
    "concluderen": ("concludeert", "concludeerde", "concludeerden"),
    "vrezen": ("vreest", "vreesde", "vreesden"),
    "eisen": ("eist", "eiste", "eisten"),
    "bevestigen": ("bevestigt", "bevestigde", "bevestigden"),
    "beloven": ("belooft", "beloofde", "beloofden"),
    "bekritiseren": ("bekritiseert", "bekritiseerde", "bekritiseerden"),
    "hekelen": ("hekelt", "hekelde", "hekelden"),
    "betwijfelen": ("betwijfelt", "betwijfelde", "betwijfelden"),
    "pleiten": ("pleit", "pleitte", "pleitten"),
    "verwijten": ("verweet",),
    "beschuldigen": ("beschuldigt", "beschuldigde", "beschuldigden"),
    "verdedigen": ("verdedigt", "verdedigde", "verdedigden"),
    "twitteren": ("twittert", "twitterde", "tweet", "tweette"),
    "spreken van": ("spreekt", "sprak", "spraken"),
    "aldus": ("aldus",),
    "volgens": ("volgens",),
}
# Verbs that only count with their particle later in the sentence: "kondigt … aan", "laat … weten"
_SPLIT: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "aankondigen": (("kondigt", "kondigde", "kondigden"), ("aan",)),
    "aangeven": (("geeft", "gaf", "gaven"), ("aan",)),
    "laten weten": (("laat", "liet", "lieten"), ("weten",)),
    "oproepen": (("roept", "riep", "riepen"), ("op",)),
    "wijzen op": (("wijst", "wees", "wezen"), ("op", "erop")),
    "uitleggen": (("legt", "legde", "legden"), ("uit",)),
    "toelichten": (("licht", "lichtte"), ("toe",)),
    "uithalen": (("haalt", "haalde", "haalden"), ("uit",)),
    "aandringen": (("dringt", "drong", "drongen"), ("aan",)),
}
_FORM_LEMMA: dict[str, str] = {}
for _lemma, _forms in _VERBS.items():
    for _form in _forms:
        if " " not in _form:
            _FORM_LEMMA[_form] = _lemma
_SPLIT_FORM: dict[str, tuple[str, tuple[str, ...]]] = {
    form: (lemma, particles) for lemma, (forms, particles) in _SPLIT.items() for form in forms
}
_PREPOSED = {"volgens", "aldus"}
# "spreekt" counts only as "spreekt van" / "spreekt over … als"
_NEEDS_NEXT = {"spreekt": {"van"}, "sprak": {"van"}, "spraken": {"van"}}

#: How an outlet brings a statement, by the verb it chooses. Everything else is neutral.
VERB_COLOUR: dict[str, str] = {
    "beweren": "twijfel",
    "claimen": "twijfel",
    "erkennen": "toegeven",
    "toegeven": "toegeven",
    "ontkennen": "ontkennen",
    "waarschuwen": "nadruk",
    "benadrukken": "nadruk",
    "eisen": "aanval",
    "hekelen": "aanval",
    "verwijten": "aanval",
    "beschuldigen": "aanval",
    "bekritiseren": "aanval",
    "uithalen": "aanval",
}

# --- Tokens and names -----------------------------------------------------------------------------

_TOKEN = re.compile(r"[^\W\d_]\w*(?:[’'\-]\w+)*|\d[\d.,]*\w*(?:-\w+)*|[^\w\s]", re.UNICODE)
_SENTENCE_END = re.compile(r"(?<=[.!?])[\"'’”»]?\s+(?=(?:[\"'‘“«„(]|,,)?[A-ZÀ-Ý0-9])")
_PARTICLES = {
    "van", "de", "der", "den", "ter", "ten", "het", "'t", "te", "el", "al", "bin", "von", "du", "la",
    "le", "di", "da", "dos", "del", "des",
}  # fmt: skip
#: Institutions that speak without a name of their own ("volgens de politie")
GENERIC_VOICES = {
    "politie", "brandweer", "gemeente", "kabinet", "rechtbank", "rechter", "marechaussee",
    "veiligheidsregio", "ministerie", "provincie", "regering",
}  # fmt: skip
_QUOTES = "\"'‘’“”«»„"
# Between a verb and the name that follows it only the role may stand: "zegt minister Tom Berendsen"
_BLOCK_AFTER_VERB = {
    "dat", "over", "tegen", "aan", "in", "op", "te", "om", "of", "niet", "dan", "als", "wat", "hoe",
    "waarom", "wie", "met", "bij", "na", "tot", "uit", "naar", "door", "er", "ook", "nog", "wel",
    "geen", "zich", "hij", "zij", "ze", "we", "wij", "ik", "je", "men", "dit", "die", "deze", "nu",
    "toe", "weten", "aldus", "volgens", "maar", "want", "omdat", "terwijl", "waar", "zo", "al",
    "hen", "hem", "haar", "hun", "mij", "ons", "jullie", "eigen", "heeft", "hebben", "had", "is",
    "zijn", "was", "waren", "wordt", "worden", "werd", "zal", "zullen", "zou", "kan", "kunnen",
    ",", ";", "(", ")", "–", "-", ":", "\"", "'", "‘", "’", "“", "”", "«", "»", "„",
}  # fmt: skip
# Capitalised words that are no name
_NO_NAME = {
    "de", "het", "een", "in", "op", "en", "maar", "ook", "dat", "die", "dit", "deze", "hij", "zij",
    "ze", "we", "wij", "ik", "je", "u", "er", "als", "volgens", "aldus", "bij", "na", "voor", "met",
    "om", "door", "uit", "naar", "over", "tegen", "toch", "nu", "zo", "daar", "hier", "wat", "wie",
    "hoe", "waarom", "wanneer", "want", "omdat", "terwijl", "sinds", "tot", "daarom", "daarmee",
    "daarnaast", "eerder", "later", "gisteren", "vandaag", "morgen", "maandag", "dinsdag", "woensdag",
    "donderdag", "vrijdag", "zaterdag", "zondag", "januari", "februari", "maart", "april", "mei",
    "juni", "juli", "augustus", "september", "oktober", "november", "december", "ja", "nee", "niet",
    "geen", "dan", "of", "aan", "van", "te", "is", "was", "wordt", "werd", "zijn", "haar", "hun",
    "ons", "onze", "mijn", "veel", "meer", "alle", "elke", "sommige", "andere", "ander", "volgende",
    "afgelopen", "vorig", "vorige", "tijdens", "onder", "zonder", "binnen", "buiten", "lees", "bekijk",
    "foto", "beeld", "video", "bron", "update", "live", "nieuws", "zie", "meneer", "mevrouw", "dhr",
    "mr", "dr", "prof", "premier", "minister", "staatssecretaris", "president", "burgemeester",
    "wethouder", "kamerlid", "europarlementariër", "hoogleraar", "advocaat", "woordvoerder",
    "directeur", "voorzitter", "koning", "koningin", "paus", "alleen", "inmiddels",
    "eerst", "daarna", "vervolgens", "uiteindelijk", "wel", "nog", "al", "zoals", "dus", "echter",
    "bovendien", "tegelijk", "ondertussen", "opvallend", "duidelijk", "onduidelijk", "mogelijk",
    "waarschijnlijk", "volgend", "twee", "drie", "vier", "vijf", "zes", "zeven", "acht", "negen",
    "tien", "beide", "iedereen", "niemand", "iemand", "iets", "niets", "alles",
    "vooral", "juist", "zelfs", "pas", "ruim", "bijna", "ongeveer", "zeker", "kritiek", "experts",
    "critici", "deskundigen", "tegenstanders", "voorstanders", "bronnen", "ingewijden", "toen",
    "fin", "rus", "brit", "duitser", "belg", "fransman", "française", "amerikaan", "nederlander",
    "spanjaard", "italiaan", "noor", "zweed", "deen", "pool", "turk", "oekraïner", "chinees",
    "japanner", "australiër", "oostenrijker", "zwitser", "braziliaan", "argentijn", "marokkaan",
    "limburger", "amsterdammer", "rotterdammer", "fries", "brabander", "oké", "mama", "papa",
    "coalitie", "oppositie", "kamer", "commissie", "organisaties", "landen", "partijen", "ceo",
    "diezelfde", "dezelfde", "ontmoeting", "topman",
}  # fmt: skip
_PERSON_LABELS = {"PERSON", "PER"}
_ORG_LABELS = {"ORG"}
_PLACE_LABELS = {"GPE", "LOC", "FAC"}
_NON_VOICE_LABELS = _PLACE_LABELS | {
    "NORP",
    "DATE", "TIME", "MONEY", "CARDINAL", "ORDINAL", "PERCENT", "QUANTITY", "LANGUAGE", "EVENT",
    "WORK_OF_ART", "LAW", "PRODUCT",
}  # fmt: skip
_PRONOUNS = {"hij", "zij", "ze"}


# A word that says what someone is, not who: "Europarlementariër", "Mensenrechtenorganisatie"
_ROLE = re.compile(
    r"(minister|premier|president|secretaris|lid|leider|voorzitter|woordvoerder|woordvoerster|directeur|"
    r"hoogleraar|advocaat|burgemeester|wethouder|parlementari[eë]r|deskundige|onderzoeker|econoom|"
    r"analist|journalist|expert|commissaris|ambassadeur|generaal|organisatie|partij|bedrijf|club|"
    r"krant|zender|omroep|bond|vereniging|stichting|ministerie|officier|rechter|kanselier|koning|"
    r"prins|bestuurder|topman|topvrouw|baas|chef|coach|trainer|schrijver|historicus|jurist|arts|"
    r"politicus|correspondent|verslaggever|columnist|presentator|oprichter|eigenaar|kamerlid)$"
)


def fold(text: str) -> str:
    """Lower case without accents: the key of a name."""

    plain = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in plain if not unicodedata.combining(ch)).lower().strip()


def _is_cap(token: str) -> bool:
    return bool(token) and token[0].isalpha() and token[0].isupper()


def _is_role_word(word: str) -> bool:
    """ "Eurocommissaris", "RTL-verslaggever", "NAVO-bronnen": what someone is, no name."""

    low = word.lower()
    if low.endswith(("'er", "’er", "'ers", "’ers")):
        return True
    # "CDA-bewindsman", "RTL-verslaggever", "NAVO-bronnen", "Ruta-raketten": a compound noun
    if "-" in word and word.rsplit("-", 1)[1][:1].islower():
        return True
    return bool(_ROLE.search(low))


@dataclass(frozen=True)
class NameRun:
    text: str
    start: int  # token index
    end: int  # token index after the last token
    sentence_start: bool


def split_sentences(text: str) -> list[tuple[int, str]]:
    """(character offset, sentence) of ``text``; paragraphs end a sentence too."""

    sentences: list[tuple[int, str]] = []
    offset = 0
    for block in re.split(r"(\n+)", text):
        if not block.strip():
            offset += len(block)
            continue
        position = 0
        for part in _SENTENCE_END.split(block):
            index = block.find(part, position)
            if part.strip():
                sentences.append((offset + max(index, 0), part.strip()))
            position = max(index, 0) + len(part)
        offset += len(block)
    return sentences


def name_runs(tokens: Sequence[str]) -> list[NameRun]:
    """Runs of capitalised words in a sentence, joined by particles ("Bart van den Brink")."""

    runs: list[NameRun] = []
    i, n = 0, len(tokens)
    first_word = next((k for k, tok in enumerate(tokens) if tok[0].isalnum()), 0)
    while i < n:
        token = tokens[i]
        nxt = tokens[i + 1] if i + 1 < n else ""
        if token.lower() in GENERIC_VOICES and (
            token[0].islower() or (i == first_word and nxt[:1].islower())
        ):
            runs.append(NameRun(token.lower(), i, i + 1, False))
            i += 1
            continue
        if not _is_cap(token):
            i += 1
            continue
        j = i + 1
        while j < n:
            if _is_cap(tokens[j]):
                j += 1
                continue
            # particles between two capitalised words
            k = j
            while k < n and tokens[k].lower() in _PARTICLES and k - j < 3:
                k += 1
            if k > j and k < n and _is_cap(tokens[k]):
                j = k + 1
                continue
            break
        words = list(tokens[i:j])
        # A sentence opens with a capital: "Volgens Berendsen", "De Europese Commissie"
        start = i
        opens = start == first_word
        while opens and len(words) > 1 and words[0].lower() in _NO_NAME:
            # "Van den Brink zegt": a surname opens the sentence
            if words[0] in {"Van", "Ter", "Ten"} and (
                words[1].lower() in _PARTICLES or _is_cap(words[1])
            ):
                break
            words, start = words[1:], start + 1
        while (
            len(words) > 1
            and _ROLE.search(words[0].lower())
            and "-" in words[0] + "-"
            and (words[0].lower() not in _PARTICLES and (opens or "-" in words[0]))
        ):
            words, start = words[1:], start + 1
        if (
            len(words) >= 3
            and i >= 2
            and tokens[i - 1].lower() in {"van", "voor"}
            and _ROLE.search(tokens[i - 2].lower())
        ):
            words, start = words[1:], start + 1
        if words and not (
            len(words) == 1 and (words[0].lower() in _NO_NAME or _is_role_word(words[0]))
        ):
            if max(len(word) for word in words) <= 30:
                runs.append(NameRun(" ".join(words), start, j, opens and start == i))
        i = j
    return runs


@dataclass
class Mention:
    """One name in one article."""

    speaks: bool = False
    verb: str | None = None  # lemma of the first verb of speaking
    position: float | None = None  # where it first speaks, 0..1
    first_named: float = 1.0
    sentence: str | None = None  # the sentence it speaks in: for measuring, never stored


@dataclass
class ArticleVoices:
    """key -> mention, and how each key was written."""

    mentions: dict[str, Mention] = field(default_factory=dict)
    spellings: dict[str, Counter[str]] = field(default_factory=lambda: defaultdict(Counter))
    #: keys seen as a name for sure: inside a sentence, or of more than one word
    certain: set[str] = field(default_factory=set)


_AUX = {
    "heeft", "hebben", "had", "hadden", "is", "zijn", "was", "waren", "wordt", "worden", "werd",
    "werden", "zal", "zullen", "zou", "zouden", "kan", "kunnen", "naar", "eigen",
}  # fmt: skip
_CLAUSE_END = {",", ".", ":", ";", "!", "?", "dat", "om", "en", "maar", ")"}


def _verb_at(tokens: Sequence[str], index: int) -> str | None:
    """The lemma when the token at ``index`` is a verb of speaking in this sentence."""

    low = tokens[index].lower()
    if low not in _FORM_LEMMA and low not in _SPLIT_FORM:
        return None
    # "hebben benadrukt", "is gemeld", "naar eigen zeggen": no one speaks here
    if low not in _PREPOSED and index >= 1:
        one = tokens[index - 1].lower()
        two = tokens[index - 2].lower() if index >= 2 else ""
        if one in _AUX or (two in _AUX and one.isalpha() and tokens[index - 1].islower()):
            return None
    rest = [tok.lower() for tok in tokens[index + 1 :]]
    if low in _NEEDS_NEXT:
        return _FORM_LEMMA[low] if set(rest[:3]) & _NEEDS_NEXT[low] else None
    if low in _FORM_LEMMA:
        lemma = _FORM_LEMMA[low]
        if lemma == "vinden" and "plaats" in rest:
            return None
        if lemma == "schrijven" and "voor" in rest[:12]:
            return None
        if lemma == "melden" and rest[:1] == ["zich"]:
            return None
        if lemma == "zeggen" and any(
            tok in {"af", "op"} and (k + 1 == len(rest) or rest[k + 1] in _CLAUSE_END)
            for k, tok in enumerate(rest)
        ):
            return None
        if lemma == "stellen" and set(rest) & {"vast", "teleur", "uit", "samen", "beschikbaar"}:
            return None
        return lemma
    lemma, particles = _SPLIT_FORM[low]
    for k, token in enumerate(rest):
        if token in particles and (
            k + 1 == len(rest) or rest[k + 1] in _CLAUSE_END or rest[k + 1] in _QUOTES
        ):
            return lemma
    return None


# "Van den Brink van Asiel", "Tom Berendsen van Buitenlandse": a name of two words, then a ministry
_AFFILIATED = re.compile(r"^\S+ .*\S (?:van|voor) [A-ZÀ-Ý][\w\-]*(?: [A-ZÀ-Ý][\w\-]*)?$")
_PREPOSITIONS = {
    "aan", "tegen", "bij", "in", "op", "met", "over", "naar", "uit", "door", "na", "tot", "om",
    "onder", "tussen", "zonder", "sinds", "tijdens", "rond", "via", "per", "tegenover",
}  # fmt: skip
_DETERMINERS = {"de", "het", "een", "zijn", "haar", "hun", "deze", "die", "dit", "dat"}


_STOP_BEFORE_VERB = {
    "dat", "die", "omdat", "terwijl", "als", ";", ":", "hij", "zij", "ze", "we", "wij", "ik", "en",
    "maar", "of", "wat", "waarin", "waarop", "waarmee",
}  # fmt: skip
_RELATIVE = {"wat", "die", "dat", "waarin", "waarop"}
_SUBJECT_PRONOUNS = {"hij", "zij", "ze", "we", "wij", "ik", "men", "je"}


def _genitive(text: str) -> bool:
    return text.endswith(("’s", "'s"))


def _run_ending_at(runs: Sequence[NameRun], index: int) -> int | None:
    return next((k for k, r in enumerate(runs) if r.end == index), None)


def _chain_back(tokens: Sequence[str], runs: Sequence[NameRun], run: int) -> list[int]:
    """The runs that speak when ``run`` stands right before the verb.

    "Human Rights Watch en VluchtelingenWerk zeggen": both. "Van den Brink van Asiel en Migratie
    zegt", "Tom van der Meer van de Universiteit van Amsterdam wijst", "Okamura van regeringspartij
    SPD zei": only the first name, the rest is where that person belongs. "De minister van VWS
    zegt", "Aan Shownieuws vertelt hij": nobody with a name.
    """

    chain = [run]
    current = run
    while True:
        start = runs[current].start
        # lower-case words between "van" and the name: "van de", "van radicaal-rechtse regeringspartij"
        k = start - 1
        skipped = 0
        while (
            k >= 0
            and skipped < 3
            and tokens[k].lower() not in {"van", "voor", "en"}
            and tokens[k][:1].islower()
        ):
            if tokens[k].lower() in _PREPOSITIONS or _verb_at(tokens, k):
                break
            k -= 1
            skipped += 1
        link = tokens[k].lower() if k >= 0 else ""
        if link in {"van", "voor"}:
            previous = _run_ending_at(runs, k)
            if previous is None:
                if k >= 1 and (_ROLE.search(tokens[k - 1].lower()) or tokens[k - 1][:1].islower()):
                    return []  # "de minister van VWS zegt", "een bondgenoot van Huang vertelde"
                break
            chain = [previous]
            current = previous
            continue
        if skipped == 0 and link == "en":
            previous = _run_ending_at(runs, k)
            if previous is None:
                break
            if _AFFILIATED.search(runs[previous].text):
                chain = [previous]
            else:
                chain.append(previous)
            current = previous
            continue
        if (
            start >= 1
            and tokens[start - 1].lower() in _PREPOSITIONS
            and len(chain) == 1
            and chain[0] == run
        ):
            return []  # "Aan Shownieuws vertelt hij"
        break
    return chain


def _speakers_in(tokens: Sequence[str], runs: Sequence[NameRun]) -> dict[int, str]:
    """Index of a run in ``runs`` -> verb lemma, for the names that speak in this sentence."""

    found: dict[int, str] = {}
    by_start = {run.start: k for k, run in enumerate(runs)}
    n = len(tokens)
    for index in range(n):
        lemma = _verb_at(tokens, index)
        if lemma is None:
            continue
        preposed = tokens[index].lower() in _PREPOSED

        # 1. NAME right before the verb: "Berendsen zegt", "Berendsen (CDA) zegt",
        #    "Berendsen, die in Wenen was, zegt"
        before: list[int] = []
        after_verb = tokens[index + 1].lower() if index + 1 < n else ""
        # "… vond hij", "Tegenover Zembla bevestigde hij": the one who speaks is "hij"
        if not preposed and after_verb not in _SUBJECT_PRONOUNS:
            j = index - 1
            steps = 0
            depth = 0
            while j >= 0 and steps <= 2:
                token = tokens[j]
                if token == ")":
                    depth += 1
                elif token == "(":
                    depth = max(0, depth - 1)
                elif depth == 0:
                    if token in _QUOTES:
                        break
                    if token == ",":
                        # only a clause between two commas right before the verb
                        opening = next(
                            (k for k in range(j - 1, max(j - 16, -1), -1) if tokens[k] == ","), None
                        )
                        if (
                            steps > 1
                            or opening is None
                            or any(t in _QUOTES for t in tokens[opening:j])
                        ):
                            break
                        if opening >= 1 and _run_ending_at(runs, opening) is not None:
                            before = _chain_back(tokens, runs, _run_ending_at(runs, opening) or 0)
                        break
                    run = next((k for k, r in enumerate(runs) if r.start <= j < r.end), None)
                    if run is not None:
                        first = runs[run].start
                        opener = tokens[first - 1].lower() if first >= 1 else ""
                        lead = {tok.lower() for tok in tokens[max(0, first - 4) : first]}
                        # "waarin ze een vernieuwde VVD beloofde": the name is what is promised
                        lead3 = {tok.lower() for tok in tokens[max(0, first - 3) : first]}
                        # "Op het sociale medium Bluesky benadrukt de PRO-leider": where, not who
                        inverted = first > 1 and bool(lead3 & _PREPOSITIONS)
                        if (
                            opener not in _RELATIVE
                            and not _genitive(runs[run].text)
                            and not lead & _SUBJECT_PRONOUNS
                            and not inverted
                        ):
                            before = _chain_back(tokens, runs, run)
                        break
                    if token.lower() in _STOP_BEFORE_VERB or _verb_at(tokens, j):
                        break
                    steps += 1
                j -= 1
        for k in before:
            found.setdefault(k, lemma)
        if before:
            continue

        # 2. verb (role) NAME: "zegt minister Tom Berendsen", "volgens de Europese Commissie".
        #    "zegt de minister", "noemt de minister de nadelen": a role speaks, no name.
        limit = 2 if preposed else 5
        j = index + 1
        steps = 0
        while j < n and steps <= limit:
            if j in by_start:
                k = by_start[j]
                run = runs[k]
                # "zei Poetins chefonderhandelaar Vladimir Medinsky": the name after the role
                if run.end < n and tokens[run.end][:1].islower() and run.end + 1 in by_start:
                    if run.text.endswith(("s", "’s", "'s")) and " " not in run.text:
                        k = by_start[run.end + 1]
                        run = runs[k]
                nxt = tokens[run.end] if run.end < n else ""
                if _genitive(run.text) or (
                    preposed
                    and " " not in run.text
                    and run.text.endswith("s")
                    and nxt[:1].islower()
                    and len(nxt) > 6
                ):
                    break  # "volgens Letscherts mediabegrotingsbrief"
                # "reageerde de Fin": what someone is, not a name
                lone = (
                    " " not in run.text
                    and not run.text.isupper()
                    and not any(ch.isupper() for ch in run.text[1:])
                )
                if lone and j >= 1 and tokens[j - 1].lower() in {"de", "een"} and steps >= 1:
                    break
                found.setdefault(k, lemma)
                # "zeggen Berendsen en Van den Brink"
                after = run.end
                if after + 1 < n and tokens[after].lower() == "en" and after + 1 in by_start:
                    found.setdefault(by_start[after + 1], lemma)
                break
            low = tokens[j].lower()
            if low in _BLOCK_AFTER_VERB or low in _PREPOSITIONS or _verb_at(tokens, j):
                break
            if low in {"van", "voor"} and not _ROLE.search(tokens[j - 1].lower()):
                break
            j += 1
            steps += 1
    # NAME: "…" at the start of a sentence
    for k, run in enumerate(runs):
        if run.end + 1 < n and tokens[run.end] == ":" and tokens[run.end + 1] in _QUOTES:
            if k == 0 and run.start <= 3:
                found.setdefault(k, "zeggen")
    return found


_BOILERPLATE = ("Maak RTL je Google-favoriet",)


def read_article(text: str, labels: Mapping[str, str] | None = None) -> ArticleVoices:
    """Who speaks and who is named in one text. ``labels``: folded name -> spaCy label."""

    labels = labels or {}
    result = ArticleVoices()
    # Some stored texts hold a written-out backslash-n and HTML entities
    text = html.unescape(text.replace("\\n", "\n"))
    for phrase in _BOILERPLATE:
        text = text.replace(phrase, ". ")
    length = max(len(text), 1)
    for offset, sentence in split_sentences(text):
        tokens = _TOKEN.findall(sentence)
        if not tokens:
            continue
        runs = name_runs(tokens)
        speaking = _speakers_in(tokens, runs)
        place = offset / length
        for k, run in enumerate(runs):
            key = fold(run.text)
            label = labels.get(key)
            if label in _NON_VOICE_LABELS:
                continue
            # A lone capitalised word that opens a sentence is a name only when the enrichment says so
            if run.sentence_start and " " not in run.text and label is None and k not in speaking:
                continue
            mention = result.mentions.setdefault(key, Mention(first_named=place))
            result.spellings[key][run.text] += 1
            if not run.sentence_start or " " in run.text or label is not None:
                result.certain.add(key)
            if k in speaking and not mention.speaks:
                mention.speaks, mention.verb, mention.position = True, speaking[k], round(place, 2)
                mention.sentence = sentence
    return result


# --- A news item: names over its articles ----------------------------------------------------------


@dataclass
class VoiceArticle:
    article_id: int
    outlet: str
    text: str
    #: (name, spaCy label) of the enrichment
    entities: Sequence[tuple[str, str]] = ()


@dataclass
class OutletVoice:
    outlet: str
    speaks: bool
    verb: str | None
    position: float | None
    article_ids: list[int]
    sentence: str | None = None


@dataclass
class Voice:
    key: str
    name: str
    kind: str  # person | org
    outlets: list[OutletVoice]

    @property
    def speaking(self) -> int:
        return sum(1 for outlet in self.outlets if outlet.speaks)


def _surname(key: str) -> str:
    return key.split(" ")[-1]


def event_voices(
    articles: Iterable[VoiceArticle],
    *,
    media_names: Iterable[str] = (),
    min_named_outlets: int = 2,
) -> list[Voice]:
    """Per name the outlets where it speaks and where it is only named.

    A name counts when it speaks at one outlet at least, or when the enrichment knows it as a
    person or organisation and ``min_named_outlets`` outlets name it. Media are no voices (an
    outlet that leans on another medium is "via", not a speaker).
    """

    articles = list(articles)
    media = {fold(name) for name in media_names}
    media |= {name.split(" ", 1)[1] for name in media if name.startswith(("de ", "het "))}
    media |= {f"de {name}" for name in media}
    label_votes: dict[str, Counter[str]] = defaultdict(Counter)
    for article in articles:
        for name, label in article.entities:
            label_votes[fold(name)][label] += 1
    labels = {key: votes.most_common(1)[0][0] for key, votes in label_votes.items()}

    read = [(article, read_article(article.text, labels)) for article in articles]
    spellings: dict[str, Counter[str]] = defaultdict(Counter)
    for _article, voices in read:
        for key, counter in voices.spellings.items():
            spellings[key].update(counter)

    certain: set[str] = set()
    for _article, voices in read:
        certain |= voices.certain
    known = {key for key in spellings if labels.get(key) in _PERSON_LABELS | _ORG_LABELS}
    standalone = {key for key in certain if " " in key} | known

    def trim(key: str) -> str:
        """Without what the text put around the name: a role in front, a ministry behind."""

        parts = key.split(" ")
        # "tom berendsen van buitenlandse zaken" -> "tom berendsen"
        for cut in range(len(parts) - 1, 0, -1):
            if parts[cut] in {"van", "voor"} and cut >= 1:
                head = " ".join(parts[:cut])
                tail = " ".join(parts[cut + 1 :])
                # "joelle elvinger van de rekenkamer", "geert wilders van de pvv"
                belongs = (
                    cut >= 2
                    and parts[0] not in _PARTICLES
                    and (
                        parts[cut + 1 : cut + 2] in (["de"], ["het"])
                        and tail.split(" ", 1)[-1] in spellings
                        or any(spelling.isupper() for spelling in spellings.get(tail, {}))
                    )
                )
                acronym = any(spelling.isupper() for spelling in spellings.get(tail, {}))
                # "berendsen van buitenlandse zaken", never "john van den heuvel" or "jan van dijk"
                surname_then_office = (
                    cut == 1
                    and head in spellings
                    and parts[cut + 1] not in _PARTICLES
                    and (len(parts) - cut - 1 >= 2 or acronym)
                )
                if (
                    (cut >= 2 and (head in standalone or head in spellings))
                    or belongs
                    or surname_then_office
                ):
                    return trim(head)
        for cut in range(1, len(parts)):
            head, tail = " ".join(parts[:cut]), " ".join(parts[cut:])
            if (
                head in spellings
                and tail in spellings
                and (head in known or cut >= 2)
                and labels.get(tail) in _NON_VOICE_LABELS
            ):
                return trim(head)
        roles = [k for k, part in enumerate(parts[:-2]) if _is_role_word(part)]
        if roles:
            return trim(" ".join(parts[roles[-1] + 1 :]))
        if len(parts) > 1 and _is_role_word(parts[0]) and parts[0] not in spellings:
            return trim(" ".join(parts[1:]))
        # "nederlandse vluchtelingenwerk" -> "vluchtelingenwerk"
        if len(parts) > 1 and labels.get(parts[0]) in _NON_VOICE_LABELS and labels.get(key) is None:
            return trim(" ".join(parts[1:]))
        # "europarlementarier tineke strik" -> "tineke strik"
        for cut in range(1, len(parts) - 1):
            tail = " ".join(parts[cut:])
            if tail in known and parts[cut] not in _PARTICLES:
                return tail
        for cut in range(1, len(parts) - 1):
            tail = " ".join(parts[cut:])
            if tail in standalone and parts[cut] not in _PARTICLES and parts[0] not in _PARTICLES:
                return tail
        return key

    trimmed = {key: trim(key) for key in spellings}

    # "Berendsen" is "Tom Berendsen" when one full name in this news ends on it
    full_by_surname: dict[str, set[str]] = defaultdict(set)

    def compound(key: str) -> bool:
        return any(
            _is_role_word(word)
            for spelling in spellings.get(key, {})
            for word in spelling.split(" ")
        )

    for key in set(trimmed.values()):
        if (
            " " in key
            and labels.get(key) not in _ORG_LABELS | _NON_VOICE_LABELS
            and not compound(key)
        ):
            parts = key.split(" ")
            full_by_surname[parts[-1]].add(key)
            # "van den brink" -> "bart van den brink"
            for cut in range(1, len(parts) - 1):
                if parts[cut] in _PARTICLES:
                    full_by_surname[" ".join(parts[cut:])].add(key)
                    break

    multi = {key for key in set(trimmed.values()) if " " in key}

    def canonical(raw: str) -> str:
        key = trimmed.get(raw, raw)
        if " " not in key and any(spelling.isupper() for spelling in spellings.get(key, {})):
            return key
        if " " not in key:
            # "Amnesty" is "Amnesty International" when one name in this news starts with it
            longer = {other for other in multi if other.startswith(key + " ")}
            if len(longer) == 1 and labels.get(next(iter(longer))) not in _PERSON_LABELS:
                return next(iter(longer))
        candidates = full_by_surname.get(key, set()) - {key}
        if len(candidates) == 1:
            return next(iter(candidates))
        if len(candidates) > 1:
            shortest = min(candidates, key=len)
            if all(other.endswith(shortest) for other in candidates):
                return shortest
            counts = {
                other: sum(spellings.get(other, Counter()).values()) or 1 for other in candidates
            }
            best = max(counts, key=lambda other: counts[other])
            if counts[best] >= 0.6 * sum(counts.values()):
                return best
        if " " in key:
            # "bartje van den brink" is "bart van den brink": same surname, first names that start alike
            first, rest = key.split(" ", 1)
            for other in multi:
                if other != key and other.split(" ", 1)[1:] == [rest]:
                    other_first = other.split(" ", 1)[0]
                    shared = min(len(first), len(other_first), 4)
                    if shared >= 3 and first[:shared] == other_first[:shared]:
                        mine = sum(spellings.get(key, Counter()).values())
                        theirs = sum(spellings.get(other, Counter()).values())
                        if theirs > mine or (theirs == mine and other < key):
                            return other
        return key

    per_name: dict[str, dict[str, OutletVoice]] = defaultdict(dict)
    for article, voices in read:
        for key, mention in voices.mentions.items():
            name_key = canonical(key)
            if name_key in media or key in media:
                continue
            # "Groenewouds ploeg": the genitive of a name in this news
            if (
                " " not in key
                and key.endswith("s")
                and key not in known
                and (key[:-1] in spellings or key[:-1] in full_by_surname)
            ):
                name_key = canonical(key[:-1])
                mention = Mention(first_named=mention.first_named)
            if name_key not in certain and name_key not in GENERIC_VOICES and key not in certain:
                continue
            slot = per_name[name_key].get(article.outlet)
            if slot is None:
                slot = per_name[name_key][article.outlet] = OutletVoice(
                    article.outlet, False, None, None, []
                )
            if article.article_id not in slot.article_ids:
                slot.article_ids.append(article.article_id)
            if mention.speaks and not slot.speaks:
                slot.speaks, slot.verb, slot.position = True, mention.verb, mention.position
                slot.sentence = mention.sentence

    result: list[Voice] = []
    for key, outlets in per_name.items():
        label = labels.get(key)
        if label in _NON_VOICE_LABELS:
            continue
        speaking = sum(1 for outlet in outlets.values() if outlet.speaks)
        is_known = label in _PERSON_LABELS | _ORG_LABELS
        if speaking == 0 and not (is_known and len(outlets) >= min_named_outlets):
            continue
        if len(key) < 3:
            continue
        variants = Counter[str](spellings.get(key, {}))
        if not variants:
            for other, counter in spellings.items():
                if canonical(other) == key:
                    for spelling, count in counter.items():
                        words = spelling.split(" ")
                        if len(words) < len(key.split(" ")):
                            continue
                        variants[" ".join(words[len(words) - len(key.split(" ")) :])] += count
        name = variants.most_common(1)[0][0] if variants else key
        if key in GENERIC_VOICES:
            name, kind = key, "org"
        elif label in _PERSON_LABELS:
            kind = "person"
        elif label in _ORG_LABELS or " " not in key or name.isupper():
            kind = "org"
        else:
            kind = "person"
        result.append(
            Voice(
                key=key,
                name=name,
                kind=kind,
                outlets=sorted(outlets.values(), key=lambda o: (not o.speaks, o.outlet.lower())),
            )
        )
    result.sort(key=lambda voice: (-voice.speaking, -len(voice.outlets), voice.name.lower()))
    return result
