"""Aan tafel: what talk shows say about the news (Story 14.46).

The programmes stand in ``backend/app/data/talkshows.yaml``. Every run reads their YouTube channel
feeds. A video of the last 24 hours gets its automatic Dutch captions, and one LLM call (step
``talkshow``) splits them into topics and writes per topic a short piece: a headline with the
strongest statement, 120–250 words, and the statements with who said them and when. A video
about one subject gives one topic; one that moves to other news is split (owner 2026-11-30:
"als het toch meerdere onderwerpen blijken te zijn in 1 video toch splitten").

Each topic then gets the news items near it in the shared vector index (as Foreign Feeds does)
and one short verdict (step ``talkshow_match``): is this talk about the news of one of them?

- Yes: the piece joins that item as an article of the programme (``source_metadata.talkshow``).
  It gets entities (names are tappable) but no embedding: it does not move the item's centroid,
  its ``last_updated_at`` or the clustering, like a foreign article.
- No item, and the switch ``talkshow_start_items`` is on, and the LLM says the topic is news: the
  piece goes the normal way (enrichment, event assignment) and may start its own item; newspapers
  that bring the statement later join it.
- Otherwise the topic waits: it is asked again for 72 hours when a new item comes near it (a
  talk show at 23:00, the newspapers the next morning).

Whether the analysis reads the pieces is the switch ``talkshow_reanalyse`` (``talkshow_flags``).

Repeats: a channel puts a whole episode online and clips of it the next day. The captions are
compared word for word with those of the channel's videos read in the week around it
(``repeated_spans``): what was said before is left out of what the LLM reads, and a video with
too little left to be one by itself is not read at all (status ``repeat``).

Names: the captions say nothing about who speaks. A statement gets a name only when the title or
description of the video names that person, or when the captions address the speaker by name
just before; the code checks the LLM's names against that (``allowed_speaker``) and leaves out a
quote that does not stand in the captions around its time (``quote_in_captions``). The
programme's spoken announcement of a topic and a message the host reads out are nobody's at the
table: they are stored under no name (``kind``: ``announcement``, ``read_out``).
"""

# ruff: noqa: E501  (prompt texts are kept on one line each)

from __future__ import annotations

import asyncio
import json
import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.core.config import Settings, get_settings
from backend.app.core.logging import get_logger
from backend.app.db.models import Article, Event, EventArticle, TalkshowVideo
from backend.app.db.session import get_sessionmaker
from backend.app.feeds.base import FeedItem, FeedReaderError
from backend.app.feeds.talkshows import (
    DUTCH_WINDOW,
    GEMINI_TIMEOUT_SECONDS,
    REPEAT_DAYS,
    CaptionLine,
    GeminiLimitError,
    Talkshow,
    TalkshowFeedReader,
    TranscriptBlockedError,
    TranscriptUnavailableError,
    clock,
    duration_of,
    fetch_transcript,
    gemini_transcript,
    load_talkshows,
    marked_text,
    parse_clock,
    repeated_share,
    repeated_spans,
    sections,
    text_between,
    video_url,
    without_spans,
)
from backend.app.llm.client import BaseLLMClient
from backend.app.services.foreign_feeds import Candidate, _reason, parse_verdict
from backend.app.services.talkshow_flags import (
    TALKSHOW_MEDIA_TYPE,
    not_talkshow_clause,
    start_items_on,
)

logger = get_logger(__name__)

# Only current talk: videos of the last 24 hours (as the Dutch feeds, CURRENT_NEWS_HOURS)
CURRENT = timedelta(hours=24)
# A topic without an item is asked again while a new item can still come near it
REJUDGE_WINDOW = timedelta(hours=72)
# A video whose captions were not there yet (YouTube makes them after the upload) or whose split
# failed is tried again after this long, while it is current
RETRY_AFTER = timedelta(hours=1)
# The captions stay this long (the storage rule): of a linked video for the measurement and a
# re-split, of the rest only while their topics may still be asked again
TRANSCRIPT_KEEP_LINKED = timedelta(days=30)
TRANSCRIPT_KEEP_OTHER = REJUDGE_WINDOW
# Candidates as Foreign Feeds picks them: at 0.50 the embedding finds nearly all of the same news
MIN_SIMILARITY = 0.50
QUERY_TOP_K = 30
LLM_TOP_N = 3
# A talk is an opinion about the news, a newspaper article reports it: the embeddings of the two
# lie further apart than those of two articles. On 2026-12-01 (41 videos, two blind judges) 6 of 25
# topics without an item had one that was not among the nearest three ("Van Baarle snauwt
# 'Wegwezen!' naar Keijzer" for a table talking about it). An item with a newspaper headline that
# shares this many distinctive words with the topic is a candidate too, as in the event assignment
# (LLM_ASK_TITLE_WORDS_ALONE): with at most three of them the right item was a candidate for 42 of
# 44 topics instead of 39, at 3.4 candidates a question
TITLE_MIN_SHARED = 3
TITLE_TOP_N = 3
# A candidate must be current Dutch news: DUTCH_WINDOW (72 hours) or the programme's own
# ``news_days`` (Talkshow.news_window, backend/app/feeds/talkshows.py)
# Between two captions: YouTube refused after ~80 quick requests (2026-11-30)
FETCH_PAUSE_SECONDS = 2.0
FETCH_TIMEOUT_SECONDS = 45
# Gemini writes the spoken text when YouTube refuses or the captions are off (gemini_transcript):
# how many it wrote today is kept here, so a restart does not hand out the free day again
GEMINI_STATE_FILE = Path("data") / "talkshows_gemini_state.json"
GEMINI_DAY = ZoneInfo("America/Los_Angeles")  # the free tier's day starts at midnight Pacific
# YouTube's reason when a channel switched its captions off (Eva: 3 of 5 videos)
CAPTIONS_OFF = "TranscriptsDisabled"
# 30 minutes of talk is about 6,000 words (36,000 characters); a longer text is cut
TRANSCRIPT_PROMPT_CHARS = 60_000
MAX_TOPICS = 6
MAX_QUOTES = 5
QUOTE_MAX_WORDS = 20
# A quote stands in the captions when this share of its word pairs is said within QUOTE_WINDOW
# (one misheard word breaks two pairs: "volk verstand" for "volle verstand")
QUOTE_MIN_SHARE = 0.6
QUOTE_WINDOW = 60
# A first name in the captions counts as addressing the speaker when it is said this long before
ADDRESS_WINDOW = 90
# What the verdict reads of the piece
PIECE_CHARS = 1500
# The model's "soort" of a statement that is no one's own word at the table, and the role it is
# stored under. Item 12088 (the Krimbrug, 2026-12-09): Lighthouse TV's spoken announcement of the
# topic and a LinkedIn post the host read out stood as statements of "een gast"
QUOTE_KINDS = {"aankondiging": "announcement", "voorgelezen": "read_out"}
KIND_ROLES = {"announcement": "het programma", "read_out": "de presentator"}


# --- The LLM's answers ----------------------------------------------------------------------


class TalkshowQuoteOut(BaseModel):
    soort: str | None = None
    spreker: str | None = None
    rol: str | None = None
    kern: str = ""
    citaat: str | None = None
    tijd: int | str | None = None


class TalkshowTopicOut(BaseModel):
    van: int | str | None = None
    tot: int | str | None = None
    onderwerp: str = ""
    nieuws: bool = False
    kop: str = ""
    tekst: str = ""
    uitspraken: list[TalkshowQuoteOut] = Field(default_factory=list)


class TalkshowSplit(BaseModel):
    onderwerpen: list[TalkshowTopicOut] = Field(default_factory=list)


# --- Checks on names and quotes -------------------------------------------------------------

_WORD = re.compile(r"[\wÀ-ÿ'-]+", re.UNICODE)


def _words(text: str | None) -> list[str]:
    return [w.casefold() for w in _WORD.findall(text or "")]


def _name_parts(name: str) -> list[str]:
    """The parts of a name that identify a person: the surname with its particles left out
    ("Dilan Yeşilgöz" → yeşilgöz, dilan; "Jeroen van der Berg" → berg, jeroen)."""

    particles = {
        "van",
        "de",
        "der",
        "den",
        "het",
        "ten",
        "ter",
        "te",
        "la",
        "le",
        "du",
        "di",
        "da",
        "el",
        "al",
    }
    words = [w for w in _words(name) if len(w) > 1]
    surname = [w for w in words[1:] if w not in particles]
    return [*(surname[-1:] if surname else words[-1:]), *words[:1]]


def allowed_speaker(
    name: str | None,
    *,
    title: str,
    description: str | None,
    lines: Sequence[CaptionLine],
    at: int,
) -> bool:
    """A name with a statement only when the video's title or description names that person, or
    the captions say the name just before the statement (the host addresses the speaker)."""

    if not name or not name.strip():
        return False
    parts = _name_parts(name)
    if not parts:
        return False
    surname = parts[0]
    known = set(_words(title)) | set(_words(description))
    if surname in known:
        return True
    return addressed(parts, lines, at)


# Words with which a host turns to a guest; a name in a sentence ABOUT someone has none of them
ADDRESS_CUES = frozenset(
    {
        "welkom",
        "u",
        "jij",
        "je",
        "jou",
        "jouw",
        "uw",
        "dank",
        "bedankt",
        "vindt",
        "denkt",
        "zeg",
        "vertel",
        "hoor",
    }
)


def addressed(parts: Sequence[str], lines: Sequence[CaptionLine], at: int) -> bool:
    """The host addresses the speaker just before ``at``: a caption line with the first name
    alone (not with the surname: then the talk is about that person) and an address word, or a
    question ("Wilma, hartelijk welkom"; "Guus, wat vindt u?")."""

    if len(parts) < 2:
        return False
    surname, first = parts[0], parts[-1]
    for line in lines:
        if not (at - ADDRESS_WINDOW <= line.start <= at):
            continue
        words = _words(line.text)
        if (
            first in words
            and surname not in words
            and (ADDRESS_CUES.intersection(words) or line.text.rstrip().endswith("?"))
        ):
            return True
    return False


def quote_in_captions(quote: str | None, lines: Sequence[CaptionLine], at: int) -> bool:
    """The quote's words are said around its time (captions have recognition errors: most of
    the words, not all)."""

    words = _words(quote)
    pairs = list(zip(words, words[1:], strict=False))
    if not pairs:
        return False
    said_words = _words(text_between(list(lines), max(at - QUOTE_WINDOW, 0), at + QUOTE_WINDOW))
    said = set(zip(said_words, said_words[1:], strict=False))
    # Word pairs in their order: common words alone ("moet", "dat") say nothing
    return sum(pair in said for pair in pairs) / len(pairs) >= QUOTE_MIN_SHARE


def _plain(text: str | None, limit: int) -> str:
    """One-line text: the model sometimes writes a literal backslash-n (prompt-json-escapes)."""

    return re.sub(r"\s+", " ", (text or "").replace("\\n", " ")).strip()[:limit]


def _paragraphs(text: str | None) -> str:
    cleaned = (text or "").replace("\\n", "\n").replace("\r", "")
    blocks = [re.sub(r"[ \t]+", " ", b).strip() for b in re.split(r"\n\s*\n|\n", cleaned)]
    return "\n\n".join(b for b in blocks if b)


@dataclass
class Part:
    """One topic of a video, as stored in ``talkshow_videos.parts``."""

    index: int
    start: int
    end: int
    topic: str
    news: bool
    headline: str
    text: str
    quotes: list[dict[str, Any]] = field(default_factory=list)
    article_id: int | None = None
    event_id: int | None = None
    judged: list[int] = field(default_factory=list)
    # waiting | linked | started | not_news | gone
    status: str = "waiting"
    reason: str | None = None

    def as_json(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "start": self.start,
            "end": self.end,
            "topic": self.topic,
            "news": self.news,
            "headline": self.headline,
            "text": self.text,
            "quotes": self.quotes,
            "article_id": self.article_id,
            "event_id": self.event_id,
            "judged": sorted(set(self.judged)),
            "status": self.status,
            "reason": self.reason,
        }

    @classmethod
    def from_json(cls, raw: dict[str, Any]) -> Part:
        return cls(
            index=int(raw.get("index") or 0),
            start=int(raw.get("start") or 0),
            end=int(raw.get("end") or 0),
            topic=str(raw.get("topic") or ""),
            news=bool(raw.get("news")),
            headline=str(raw.get("headline") or ""),
            text=str(raw.get("text") or ""),
            quotes=list(raw.get("quotes") or []),
            article_id=raw.get("article_id"),
            event_id=raw.get("event_id"),
            judged=[int(i) for i in raw.get("judged") or []],
            status=str(raw.get("status") or "waiting"),
            reason=raw.get("reason"),
        )

    @property
    def embedding_text(self) -> str:
        return f"{self.headline}. {self.topic} {self.text[:400]}".strip()

    @property
    def search_words(self) -> frozenset[str]:
        return search_words(self.headline, self.topic)


def search_words(headline: str | None, topic: str | None) -> frozenset[str]:
    """The distinctive words of a topic to find newspaper headlines with: its description and
    what the headline says, not who says it at which programme."""

    from backend.app.services.event_service import _title_words

    said = (headline or "").split(":", 1)[-1]
    return frozenset(_title_words(f"{said} {topic or ''}"))


_ANONYMOUS = frozenset(
    {"gast", "een gast", "de gast", "presentator", "de presentator", "tafelgast"}
)


def _checked_headline(
    headline: str, *, show: Talkshow, title: str, description: str | None, speakers: Sequence[str]
) -> str:
    """ "<Naam> bij <programma>: …" says that person was there. A name the video does not give
    (not in title or description, no statement under it) becomes "<programma>: …": a clip of a
    politician shown at the table is no guest."""

    found = re.match(
        r"^\s*(?P<who>[^:]{2,80}?)\s+bij\s+" + re.escape(show.name) + r"\s*:\s*(?P<rest>.+)$",
        headline,
        re.IGNORECASE,
    )
    if not found:
        return headline
    who = found.group("who").strip()
    if who.casefold() in _ANONYMOUS:
        return headline
    parts = _name_parts(who)
    known = set(_words(title)) | set(_words(description))
    allowed = {_name_parts(s)[0] for s in speakers if _name_parts(s)}
    if parts and (parts[0] in known or parts[0] in allowed):
        return headline
    logger.info("talkshow_headline_name_dropped", show=show.id, name=who, headline=headline)
    return f"{show.name}: {found.group('rest').strip()}"


def build_parts(
    split: TalkshowSplit,
    *,
    show: Talkshow,
    title: str,
    description: str | None,
    lines: Sequence[CaptionLine],
    duration: int,
    span: tuple[int, int] | None = None,
) -> list[Part]:
    """The LLM's topics as parts, with times clamped to the video (or to ``span``, the section
    of a whole episode the LLM read) and the name and quote rules applied: a name the video does
    not give becomes "een gast", a quote that is not in the captions goes, and the programme's
    announcement or a message the host reads out stands under no name ("kind")."""

    low, high = span if span is not None else (0, duration)
    parts: list[Part] = []
    for topic in split.onderwerpen[:MAX_TOPICS]:
        text = _paragraphs(topic.tekst)
        headline = _plain(topic.kop, 160)
        if not text or not headline:
            continue
        start = parse_clock(topic.van)
        end = parse_clock(topic.tot)
        start = min(max(start if start is not None else low, low), high)
        end = min(end if end is not None and end > start else high, high)
        quotes: list[dict[str, Any]] = []
        for quote in topic.uitspraken[:MAX_QUOTES]:
            gist = _plain(quote.kern, 400)
            if not gist:
                continue
            at = parse_clock(quote.tijd)
            at = min(max(at if at is not None else start, low), high)
            speaker = _plain(quote.spreker, 120) or None
            role = _plain(quote.rol, 120) or None
            kind = QUOTE_KINDS.get((quote.soort or "").strip().casefold())
            if kind is not None:
                # The programme's own text or someone else's message never stands under a name
                # at the table, whatever name or role the model gave it
                speaker = None
                role = KIND_ROLES[kind]
            elif speaker and not allowed_speaker(
                speaker, title=title, description=description, lines=lines, at=at
            ):
                logger.info(
                    "talkshow_speaker_dropped", show=show.id, speaker=speaker, at=at, title=title
                )
                speaker = None
                role = role or "een gast"
            citation = _plain(quote.citaat, 300) or None
            if citation and (
                len(citation.split()) > QUOTE_MAX_WORDS + 5
                or not quote_in_captions(citation, lines, at)
            ):
                citation = None
            stored: dict[str, Any] = {
                "speaker": speaker,
                "role": role,
                "gist": gist,
                "quote": citation,
                "t": at,
            }
            # Own statements carry no "kind": the shape of the pieces stored before 2026-12-09
            if kind is not None:
                stored["kind"] = kind
            quotes.append(stored)
        headline = _checked_headline(
            headline,
            show=show,
            title=title,
            description=description,
            speakers=[q["speaker"] for q in quotes if q["speaker"]],
        )
        parts.append(
            Part(
                index=len(parts),
                start=start,
                end=end,
                topic=_plain(topic.onderwerp, 400),
                news=bool(topic.nieuws),
                headline=headline,
                text=text,
                quotes=quotes,
            )
        )
    return parts


def join_at_cuts(parts: list[Part], firsts: set[int]) -> list[Part]:
    """A topic that runs over the cut between two sections of a whole episode comes back as the
    last topic of the one and the first of the next (``firsts``: the index of every part that
    opens a section after the first). When both went to the same news item they are one piece."""

    joined: list[Part] = []
    for part in parts:
        last = joined[-1] if joined else None
        if (
            last is not None
            and part.index in firsts
            and last.status == part.status == "linked"
            and last.event_id == part.event_id
        ):
            last.end = max(last.end, part.end)
            last.news = last.news or part.news
            last.text = f"{last.text}\n\n{part.text}"
            last.quotes = [*last.quotes, *part.quotes]
            last.judged = sorted(set(last.judged) | set(part.judged))
            continue
        joined.append(part)
    for number, part in enumerate(joined):
        part.index = number
    return joined


# --- Prompts --------------------------------------------------------------------------------


def split_prompt(
    *,
    show: Talkshow,
    title: str,
    description: str | None,
    published_at: datetime,
    lines: Sequence[CaptionLine],
    section: tuple[int, int, int] | None = None,
) -> str:
    """The question that splits a video into topics. ``section`` (number, count, length of the
    whole video): ``lines`` are one section of a whole episode; their times are those of the
    whole video."""

    duration = duration_of(list(lines))
    captions = marked_text(list(lines))
    if len(captions) > TRANSCRIPT_PROMPT_CHARS:
        captions = captions[:TRANSCRIPT_PROMPT_CHARS] + " […]"
    broadcaster = f" ({show.broadcaster})" if show.broadcaster else ""
    length = clock(duration)
    first = (
        "Split the video into its topics. Most videos have ONE topic. Split only when the talk "
        "clearly moves to OTHER news"
    )
    if section is not None:
        number, count, total = section
        start = int(lines[0].start) if lines else 0
        length = (
            f"{clock(total)}, a whole episode; you read part {number} of {count}: the captions "
            f"from {clock(start)} to {clock(duration)}"
        )
        first = (
            f"Split this part ({number} of {count}) of the episode into its topics. A whole "
            "episode discusses several news topics, one after the other. A topic that began "
            "before this part or goes on after it is a topic here too, with the times of this "
            "part. Split when the talk moves to OTHER news"
        )
    return f"""You read the automatic Dutch captions of one video of the Dutch talk show {show.name}{broadcaster}. The captions have no speaker names, no reliable punctuation and recognition errors (a wrong word that sounds alike).

VIDEO
Title: {title}
Description: {(description or '(none)').strip()[:1500]}
Published: {published_at:%Y-%m-%d %H:%M} UTC
Length: {length}
Captions (a time mark [m:ss] about every 30 seconds):
{captions}

TASK
1. {first}: another matter with other people. One affair, crisis, documentary or investigation discussed from several sides is ONE topic, however long. Small talk, the introduction of guests and thanks are no topic. At most {MAX_TOPICS} topics.
2. Write per topic, in Dutch:
- "onderwerp": one sentence: which news this part discusses (the occurrence, who, where), so it can be matched to news items.
- "nieuws": true only when someone with a name says something a newspaper could report as news (a decision, a plan, an accusation, an admission, a new fact), or reacts to a concrete occurrence of the last days. false for background explanation by an expert, a book, opinions about a theme in general, anecdotes, the promotion of a book or show, sport talk without news, personal stories, quizzes and jokes.
- "kop": the strongest statement someone at the table makes THEMSELVES, as a Dutch newspaper headline: "<Naam> bij {show.name}: <wat die zegt>". Never the programme's announcement of the topic and never a message the host reads out: those are the news, not what the table says about it. Use a name only as the name rule below allows, else "Gast bij {show.name}: …", or "Presentator bij {show.name}: …" for the host's own view. At most 110 characters. Paraphrase; use quotation marks only for words that literally stand in the captions.
- "tekst": 120 to 250 words: who said what about the news, in the order of the talk. Say with every claim who makes it, as WHO SPEAKS below tells: the programme's announcement, the host, a message the host reads out, a guest by name, or "een gast". Never "in de talk wordt besproken dat", "aan tafel wordt gezegd" or "de gasten zeggen" for what one voice says. Paraphrase. Only what is said: no judgement in your own voice, no background that is not in the captions. Two or three paragraphs, with an empty line between them.
- "uitspraken": the 1 to 5 most important statements, each with "soort" ("eigen": someone's own statement; "aankondiging": the programme's announcement of the topic; "voorgelezen": a message of someone else that the host reads out), "spreker" (the name, or null; always null for "aankondiging" and "voorgelezen"), "rol" (what the title, the description or the host calls the speaker: "onderzoeksjournalist", "minister van Financiën", "politiek verslaggever NOS"; "de presentator" for the host; null when unknown), "kern" (one sentence that paraphrases it; for "voorgelezen" it names whose message it is: "Het bedrijf schrijft op LinkedIn dat …"), "citaat" (at most 20 words that literally stand in the captions, with only obvious recognition errors corrected; null when none fits) and "tijd" (the [m:ss] mark where it is said).
- "van" and "tot": the time marks where the topic starts and ends.

WHO SPEAKS (the captions give no speaker names: work it out from the talk)
- The announcement. Many programmes open a topic with a spoken introduction or voice-over that tells the news before the talk starts ("Drie dagen lag de haven stil. Volgens de vakbond …"). That is the programme's own text, never a guest's. Write it in "tekst" as what it is ("Het programma kondigt het onderwerp aan met de mededeling dat …") and say so when it gives no source for a number or a fact.
- Reading out. When the host reads a post, a statement, a letter or a newspaper line of someone who is not at the table, it is that sender's message, read by the host ("De presentator leest een bericht van het bedrijf op LinkedIn voor: …"). Never a guest's statement.
- The host asks the questions, turns to the guests and thanks them. After the host turns to a guest by first name ("Wilma, waarom is dat zo belangrijk?", "Guus, ik kijk even naar jou"), the answer that follows is that guest's, until the host turns to someone else. The host may also say who just spoke ("Guus legt wel een stevige stelling op tafel"): that statement was that person's.
- When the title or the description names one guest, the answers are that guest's.
- With several guests and none of these signs you do not know who speaks: "een gast". A wrong name is worse than no name.
- Say of a named guest what the title, the description or the host calls that person ("onderzoeksjournalist", "oud-minister"): the first time in "tekst" and as "rol". Never a function you only know yourself.

NAME RULE (most important: a statement under the wrong name is an error about a real person):
- A speaker gets a name only when the title or the description names that person as a guest or host of this video, or when the host addresses the speaker by name just before the statement ("Wilma, hartelijk welkom").
- Someone the talk is ABOUT is no speaker: a politician who is discussed, an absent person who is quoted.
- When you are not sure who speaks: "spreker" null and "rol" "een gast" or "de presentator".
- Never put an accusation, a crime or a scandal with a name you are not sure of.
- Spell names as the title and the description spell them.

Answer with JSON only:
{{"onderwerpen": [{{"van": "0:00", "tot": "4:30", "onderwerp": "...", "nieuws": true, "kop": "...", "tekst": "...", "uitspraken": [{{"soort": "eigen", "spreker": "...", "rol": "...", "kern": "...", "citaat": "...", "tijd": "1:15"}}]}}]}}
Give every topic, also those that are no news ("nieuws" false). An empty list only when the captions cannot be read."""


def verdict_format(count: int) -> str:
    choices = " or ".join(f'"ITEM_{number}"' for number in range(1, count + 1))
    return (
        "Answer in exactly two lines:\n"
        "REASON: one short sentence: what the talk is about, and whether a candidate item reports "
        "that news.\n"
        f'VERDICT: {choices} or "NONE"'
    )


def match_prompt(
    *, show: Talkshow, part: Part, published_at: datetime, candidates: Sequence[Candidate]
) -> str:
    """The question for the LLM: is this talk show topic about the news of one of these items?"""

    from backend.app.services.event_service import _sample_articles

    probe = Article(title=part.headline, published_at=published_at)
    blocks = []
    for number, candidate in enumerate(candidates, 1):
        lines = [f"ITEM {number}:", f"  Headline: {candidate.event.title or 'unknown'}"]
        samples = _sample_articles(probe, candidate.articles)
        if samples:
            lines.append("  Articles:")
            for article in samples:
                snippet = (
                    (article.content or article.summary or "")[:150].replace("\n", " ").strip()
                )
                lines.append(
                    f"    - {article.source_name}: '{article.title}'"
                    + (f" ({snippet}...)" if snippet else "")
                )
        newest = max(
            (
                a.published_at or a.fetched_at
                for a in candidate.articles
                if a.published_at or a.fetched_at
            ),
            default=None,
        )
        if newest is not None:
            lines.append(f"  Newest article: {newest:%Y-%m-%d}")
        blocks.append("\n".join(lines))
    return f"""You match one topic of a Dutch talk show to Dutch news items. A news item is ONE piece of news that several outlets report. A talk show usually discusses the news after it happened: it reacts, explains, gives opinions. Decide: is this talk about the news of one of the candidate items, or of none of them?

TALK SHOW TOPIC ({show.name}, {published_at:%Y-%m-%d}):
Topic: {part.topic}
Headline: {part.headline}
Text: {part.text[:PIECE_CHARS]}

CANDIDATE ITEMS:
{chr(10).join(blocks)}

DECISION RULES:

SAME NEWS = the talk and the item are about the same matter: the same affair, crisis, negotiation, decision, measure, verdict, documentary or investigation, attack, accident, election or announcement. The talk may come before or after the item's articles and discuss an earlier or later step of that same matter (talks that were still going on, and their outcome; a documentary, and the reactions to it), give background, reactions or opinions.

NONE = another matter, even inside the same theme: another case, another incident, another decision or measure; talk about a theme in general (crime, migration, China) while the item is one concrete occurrence; or only the same person in another matter.

WHICH ITEM = several candidates can belong to the same affair (a crisis and one politician's statement about it; a documentary and one party's reaction). Choose the item about what the talk discusses. An item about one person's statement or one side event fits only when the talk is about that statement or event; talk about the affair as a whole goes to the item about the affair itself. When only such a side item is a candidate and the talk does not discuss it: NONE.

{verdict_format(len(candidates))}"""


# --- The service ----------------------------------------------------------------------------


def _as_aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _lines_json(lines: Sequence[CaptionLine]) -> list[list[Any]]:
    return [[round(line.start, 2), round(line.duration, 2), line.text] for line in lines]


def _lines_from_json(raw: Sequence[Any] | None) -> list[CaptionLine]:
    lines = []
    for row in raw or []:
        try:
            lines.append(CaptionLine(start=float(row[0]), duration=float(row[1]), text=str(row[2])))
        except (IndexError, TypeError, ValueError):
            continue
    return lines


@dataclass
class VideoResult:
    """What happened to one video in a run (the dry run returns these)."""

    show: str
    video_id: str
    title: str
    status: str
    parts: list[dict[str, Any]] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {
            "show": self.show,
            "video_id": self.video_id,
            "title": self.title,
            "status": self.status,
            "parts": self.parts,
        }


class TalkshowService:
    """Reads the talk shows' captions and puts what they say about the news with the news."""

    def __init__(
        self,
        *,
        shows: Sequence[Talkshow] | None = None,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        vector_index: Any | None = None,
        embedder: Any | None = None,
        split_client: BaseLLMClient | None = None,
        match_client: BaseLLMClient | None = None,
        settings: Settings | None = None,
        transcript_fetcher: Callable[[str], list[CaptionLine]] = fetch_transcript,
        reader_factory: Callable[[Talkshow], Any] = TalkshowFeedReader,
        entity_extractor: Any | None = None,
        start_items: Callable[[], Any] = start_items_on,
        pause_seconds: float = FETCH_PAUSE_SECONDS,
        refresh_entities: bool = True,
        gemini_fetcher: Callable[[str, int], list[CaptionLine]] | None = None,
        gemini_state_path: Path = GEMINI_STATE_FILE,
    ) -> None:
        self.settings = settings or get_settings()
        if gemini_fetcher is None and self.settings.gemini_api_key:
            key, model = self.settings.gemini_api_key, self.settings.talkshows_gemini_model

            def gemini_fetcher(video_id: str, max_seconds: int) -> list[CaptionLine]:
                return gemini_transcript(
                    video_id, api_key=key, model=model, max_seconds=max_seconds
                )

        self.gemini_fetcher = gemini_fetcher
        self.gemini_state_path = gemini_state_path
        # Per round: YouTube refused (ask Gemini, not YouTube again), Gemini could not
        self._youtube_blocked = False
        self._gemini_off = False
        self._shows = list(shows) if shows is not None else None
        self.session_factory = session_factory or get_sessionmaker()
        self._vector_index = vector_index
        self._embedder = embedder
        self._split_client = split_client
        self._match_client = match_client
        self.transcript_fetcher = transcript_fetcher
        self.reader_factory = reader_factory
        self._entity_extractor = entity_extractor
        self._start_items = start_items
        self.pause_seconds = pause_seconds
        self.refresh_entities = refresh_entities
        self._event_service: Any | None = None
        self._enrichment: Any | None = None
        self.log = logger.bind(component="TalkshowService")

    async def _shows_on(self) -> dict[str, bool]:
        """Programme id -> on or off as Beheer has it (INFRA-4); a programme without a row there
        follows the yaml. Injected shows (tests) follow their own flag."""

        if self._shows is not None:
            return {}
        from backend.app.services.source_list import SourceListService

        switches = await SourceListService(self.session_factory).switches("talkshow")
        return {show_id: row["enabled"] for show_id, row in switches.items()}

    # Built when first needed: the index, the models and the clients are heavy or read the config
    @property
    def shows(self) -> list[Talkshow]:
        return self._shows if self._shows is not None else load_talkshows()

    @property
    def vector_index(self) -> Any:
        if self._vector_index is None:
            from backend.app.services.vector_index import shared_vector_index

            self._vector_index = shared_vector_index()
        return self._vector_index

    @property
    def embedder(self) -> Any:
        if self._embedder is None:
            from backend.app.nlp.embeddings import shared_embedding_service

            self._embedder = shared_embedding_service()
        return self._embedder

    @property
    def entity_extractor(self) -> Any:
        if self._entity_extractor is None:
            from backend.app.nlp.ner import NamedEntityExtractor

            self._entity_extractor = NamedEntityExtractor()
        return self._entity_extractor

    @property
    def split_client(self) -> BaseLLMClient:
        if self._split_client is None:
            from backend.app.llm.providers import StepLLMClient

            # Its own step in "AI-gebruik" and on /admin/llm-config; no priority: the Dutch news first
            self._split_client = StepLLMClient(
                "provider_talkshow",
                fallback_keys=("provider_event_assignment", "provider_factual"),
                settings=self.settings,
                step="talkshow",
            )
        return self._split_client

    @property
    def match_client(self) -> BaseLLMClient:
        if self._match_client is None:
            from backend.app.llm.providers import StepLLMClient

            self._match_client = StepLLMClient(
                "provider_talkshow_match",
                fallback_keys=("provider_event_assignment", "provider_factual"),
                settings=self.settings,
                step="talkshow_match",
            )
        return self._match_client

    async def _model_name(self) -> str:
        resolved = getattr(self.split_client, "resolved", None)
        if resolved is None:
            return getattr(self.split_client, "provider", "unknown")
        try:
            return await resolved()
        except Exception:  # pragma: no cover - the config is unreadable
            return "unknown"

    # --- The run --------------------------------------------------------------------------

    async def run_cycle(
        self,
        *,
        dry_run: bool = False,
        max_asks: int | None = None,
        max_transcripts: int | None = None,
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        """One round: topics of earlier videos that still wait are asked again when a new item
        came near, then new videos of every programme are read. ``dry_run`` asks the LLM but
        writes nothing (no article, no row)."""

        log = self.log.bind(correlation_id=correlation_id, dry_run=dry_run)
        now = datetime.now(timezone.utc)
        start_items = bool(await self._start_items())
        budget = {
            "asks": self.settings.talkshows_max_asks if max_asks is None else max_asks,
            "transcripts": (
                self.settings.talkshows_max_transcripts
                if max_transcripts is None
                else max_transcripts
            ),
        }
        stats: Counter[str] = Counter()
        errors: list[str] = []
        results: list[VideoResult] = []

        if not dry_run:
            await self._rejudge_waiting(now=now, budget=budget, stats=stats)

        self._youtube_blocked = False
        self._gemini_off = False
        blocked = False
        on = await self._shows_on()
        for show in self.shows:
            if not on.get(show.id, show.enabled):
                continue
            stats["shows"] += 1
            try:
                items = await self.reader_factory(show).fetch()
            except FeedReaderError as exc:
                errors.append(f"{show.id}: {exc}")
                log.warning("talkshow_feed_failed", show=show.id, error=str(exc))
                continue
            current = [
                item for item in items if now - (_as_aware(item.published_at) or now) <= CURRENT
            ]
            stats["videos"] += len(items)
            stats["current"] += len(current)
            known = await self._known_videos([item.source_metadata["video_id"] for item in current])
            for item in sorted(current, key=lambda i: i.published_at, reverse=True):
                video_id = item.source_metadata["video_id"]
                row = known.get(video_id)
                if row is not None and not self._retry(row, now):
                    stats["known"] += 1
                    continue
                if blocked or budget["transcripts"] <= 0 or budget["asks"] <= 0:
                    stats["waiting"] += 1
                    continue
                try:
                    result = await self.process_video(
                        show,
                        item,
                        now=now,
                        budget=budget,
                        start_items=start_items,
                        dry_run=dry_run,
                        previous=row,
                    )
                except TranscriptBlockedError as exc:
                    # YouTube refused and Gemini could not take this video; the next one goes to
                    # Gemini while it still can (a weekly table only waits for YouTube)
                    blocked = not self._gemini_free_left()
                    stats["blocked"] += 1
                    log.warning(
                        "talkshow_transcript_blocked",
                        show=show.id,
                        video_id=video_id,
                        error=str(exc),
                    )
                    continue
                results.append(result)
                stats[result.status] += 1
                for part in result.parts:
                    stats[f"parts_{part.get('status')}"] += 1

        if not dry_run:
            await self._prune(now)
        summary: dict[str, Any] = {
            **stats,
            "errors": errors,
            "asks_left": max(budget["asks"], 0),
            "start_items": start_items,
        }
        if dry_run:
            summary["videos_read"] = [r.summary() for r in results]
        log.info("talkshows_cycle", **{k: v for k, v in summary.items() if k != "videos_read"})
        return summary

    async def _fetch_lines(
        self, show: Talkshow, item: FeedItem, video_id: str
    ) -> list[CaptionLine]:
        """YouTube's captions; when YouTube refuses (then for the rest of the round) or the channel
        switched its captions off, the spoken text from Gemini while its free day lasts.

        Raises ``TranscriptBlockedError`` or ``TranscriptUnavailableError`` as YouTube did when
        Gemini cannot take the video."""

        if self._youtube_blocked:
            refused: Exception = TranscriptBlockedError("YouTube refused earlier this round")
        else:
            try:
                return await asyncio.wait_for(
                    asyncio.to_thread(self.transcript_fetcher, video_id),
                    timeout=FETCH_TIMEOUT_SECONDS,
                )
            except TranscriptBlockedError as exc:
                self._youtube_blocked = True
                refused = exc
            except TranscriptUnavailableError as exc:
                if str(exc) != CAPTIONS_OFF:
                    raise
                refused = exc
        default_minutes = self.settings.talkshows_max_minutes
        max_seconds = show.max_seconds(default_minutes, item.title, item.summary)
        # A whole episode (a weekly table of 100 minutes) is too big for the free tier's minute
        if max_seconds > default_minutes * 60 or not self._gemini_free_left():
            raise refused
        self._note_gemini_use()
        try:
            lines = await asyncio.wait_for(
                asyncio.to_thread(self.gemini_fetcher, video_id, max_seconds),
                timeout=GEMINI_TIMEOUT_SECONDS + 30,
            )
        except (GeminiLimitError, asyncio.TimeoutError) as exc:
            self._gemini_off = True
            self.log.warning(
                "talkshow_gemini_failed",
                show=show.id,
                video_id=video_id,
                error=str(exc) or "timeout",
            )
            raise refused from exc
        self.log.info(
            "talkshow_transcript_gemini",
            show=show.id,
            video_id=video_id,
            reason=type(refused).__name__ if self._youtube_blocked else CAPTIONS_OFF,
            lines=len(lines),
        )
        return lines

    def _gemini_day(self) -> str:
        return datetime.now(GEMINI_DAY).date().isoformat()

    def _gemini_used(self) -> int:
        try:
            state = json.loads(self.gemini_state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0
        return int(state.get("used", 0)) if state.get("day") == self._gemini_day() else 0

    def _gemini_free_left(self) -> bool:
        return (
            self.gemini_fetcher is not None
            and not self._gemini_off
            and self._gemini_used() < self.settings.talkshows_gemini_daily
        )

    def _note_gemini_use(self) -> None:
        """Counted before the call: a call that fails may still count at Google."""

        state = {"day": self._gemini_day(), "used": self._gemini_used() + 1}
        try:
            self.gemini_state_path.parent.mkdir(parents=True, exist_ok=True)
            self.gemini_state_path.write_text(json.dumps(state), encoding="utf-8")
        except OSError as exc:
            self.log.warning("talkshow_gemini_state_failed", error=str(exc))

    async def _read_before(
        self, show: Talkshow, video_id: str, published_at: datetime
    ) -> list[list[CaptionLine]]:
        """The kept captions of the other videos of this channel that were split, published
        within REPEAT_DAYS before or after this one: a clip comes after its episode, but a round
        reads a channel's videos newest first, so the clips may come before the episode."""

        window = timedelta(days=REPEAT_DAYS)
        try:
            async with self.session_factory() as session:
                transcripts = (
                    (
                        await session.execute(
                            select(TalkshowVideo.transcript).where(
                                TalkshowVideo.show == show.id,
                                TalkshowVideo.video_id != video_id,
                                TalkshowVideo.status == "split",
                                TalkshowVideo.transcript.is_not(None),
                                TalkshowVideo.published_at >= published_at - window,
                                TalkshowVideo.published_at <= published_at + window,
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
        except Exception as exc:  # reading goes on, as before this check
            self.log.warning(
                "talkshow_repeat_lookup_failed",
                show=show.id,
                video_id=video_id,
                error=str(exc) or type(exc).__name__,
            )
            return []
        return [lines for lines in map(_lines_from_json, transcripts) if lines]

    @staticmethod
    def _retry(row: TalkshowVideo, now: datetime) -> bool:
        """Captions that were not there yet, or a split that failed once, are tried again; a
        whole episode the last round had no room for goes on at once (its captions are kept). A
        repeat of a video read before stays one."""

        if row.status == "waiting_budget":
            return True
        if row.status not in {"no_captions", "failed"}:
            return False
        return now - (_as_aware(row.updated_at) or now) >= RETRY_AFTER

    async def process_video(
        self,
        show: Talkshow,
        item: FeedItem,
        *,
        now: datetime,
        budget: dict[str, int],
        start_items: bool,
        dry_run: bool = False,
        previous: TalkshowVideo | None = None,
        candidates_at: datetime | None = None,
    ) -> VideoResult:
        """Read one video: captions, topics, and per topic its news item.

        ``candidates_at``: the moment the candidates are picked for (the measurement script puts
        it at the video's publication; the run uses now).
        """

        show = show.for_video(item.title, item.summary)
        video_id = item.source_metadata["video_id"]
        published_at = _as_aware(item.published_at) or now
        result = VideoResult(show=show.id, video_id=video_id, title=item.title, status="")
        at = candidates_at or now

        # Without the switch a video without any item near its title costs nothing: no captions,
        # no LLM (it is looked at again next run, while it is current)
        if not start_items:
            near = await self.candidates(
                f"{item.title}. {item.summary or ''}",
                now=at,
                words=search_words(item.title, item.summary),
                window=show.news_window,
            )
            if not near:
                result.status = "no_candidates"
                return result

        # Captions kept from an earlier round (a split that failed, a whole episode that waited
        # for room) are not asked of YouTube again
        stored = _lines_from_json(previous.transcript) if previous is not None else []
        if stored:
            lines = stored
        else:
            budget["transcripts"] -= 1
            try:
                lines = await self._fetch_lines(show, item, video_id)
            except TranscriptUnavailableError as exc:
                result.status = "no_captions"
                self.log.info(
                    "talkshow_no_captions", show=show.id, video_id=video_id, error=str(exc)
                )
                if not dry_run:
                    await self._save_video(
                        show, item, status="no_captions", duration=None, lines=None, parts=None
                    )
                return result
            except asyncio.TimeoutError:
                result.status = "no_captions"
                return result
            finally:
                if self.pause_seconds:
                    await asyncio.sleep(self.pause_seconds)

        duration = duration_of(lines)
        default_minutes = self.settings.talkshows_max_minutes
        if duration < self.settings.talkshows_min_seconds:
            result.status = "too_short"
        elif duration > show.max_seconds(default_minutes, item.title, item.summary):
            result.status = "too_long"
        if result.status:
            if not dry_run:
                await self._save_video(
                    show, item, status=result.status, duration=duration, lines=None, parts=None
                )
            return result

        # What the channel put online before or after it is not read twice: a clip of an episode
        # read before, or the episode after its clips (Lighthouse TV, 18 and 19 November: the
        # same conversation stood twice in item 12088). What counts is what is left, not the
        # share: of the four clips 2 to 5 seconds were new, of the episode after its clips 84 %
        # was said before and its first 12 minutes (two topics no clip has) were not. Too little
        # left to be a video by itself: not read at all
        fresh = lines
        left = duration
        spans = repeated_spans(lines, await self._read_before(show, video_id, published_at))
        if spans:
            share = repeated_share(lines, spans)
            repeated = int(sum(end - start for start, end in spans))
            left = max(duration - repeated, 0)
            fresh = without_spans(lines, spans)
            if left < self.settings.talkshows_min_seconds or not fresh:
                result.status = "repeat"
                self.log.info(
                    "talkshow_video_repeat",
                    show=show.id,
                    video_id=video_id,
                    share=round(share, 2),
                    seconds=repeated,
                    seconds_left=left,
                )
                if not dry_run:
                    await self._save_video(
                        show, item, status="repeat", duration=duration, lines=None, parts=None
                    )
                return result
            # The LLM reads only what is new; the row keeps every line, so a later video is
            # compared with all this one holds
            self.log.info(
                "talkshow_repeat_left_out",
                show=show.id,
                video_id=video_id,
                spans=[[int(start), int(end)] for start, end in spans],
            )

        # A whole episode (longer than talkshows_max_minutes, allowed by its programme) goes to
        # the LLM in sections, all in this round: else the captions wait for the next one. What
        # is left of an episode after its clips counts, not its length: twelve new minutes are
        # one call, not four sections cut around a hole
        pieces = sections(fresh) if left > default_minutes * 60 else [fresh]
        if len(pieces) > budget["asks"]:
            result.status = "waiting_budget"
            if not dry_run:
                await self._save_video(
                    show, item, status=result.status, duration=duration, lines=lines, parts=None
                )
            return result

        model = await self._model_name()
        parts: list[Part] = []
        firsts: set[int] = set()
        for number, piece in enumerate(pieces, 1):
            budget["asks"] -= 1
            whole = len(pieces) == 1
            prompt = split_prompt(
                show=show,
                title=item.title,
                description=item.summary,
                published_at=published_at,
                lines=piece,
                section=None if whole else (number, len(pieces), duration),
            )
            try:
                answer = await self.split_client.generate_json(prompt, TalkshowSplit)
                split = answer.payload
            except Exception as exc:
                self.log.warning(
                    "talkshow_split_failed",
                    show=show.id,
                    video_id=video_id,
                    section=number,
                    error=str(exc) or type(exc).__name__,
                )
                status = (
                    "gave_up" if previous is not None and previous.status == "failed" else "failed"
                )
                result.status = status
                if not dry_run:
                    await self._save_video(
                        show, item, status=status, duration=duration, lines=lines, parts=None
                    )
                return result
            found = build_parts(
                split,
                show=show,
                title=item.title,
                description=item.summary,
                lines=fresh,
                duration=duration,
                span=None if whole else (int(piece[0].start), duration_of(piece)),
            )
            if parts and found:
                firsts.add(len(parts))
            parts.extend(found)
        for number, part in enumerate(parts):
            part.index = number
        if not parts:
            result.status = "no_topics"
            if not dry_run:
                await self._save_video(
                    show, item, status="no_topics", duration=duration, lines=lines, parts=[]
                )
            return result

        result.status = "split"
        # Every verdict first, then the writing: a topic over a cut between two sections is
        # one piece when both halves went to the same item
        chosen: dict[int, Candidate] = {}
        for part in parts:
            candidate = await self.decide_part(
                show, item, part, now=at, budget=budget, start_items=start_items
            )
            if candidate is not None:
                chosen[candidate.event.id] = candidate
        parts = join_at_cuts(parts, firsts)
        if not dry_run:
            for part in parts:
                await self.write_part(
                    show,
                    item,
                    part,
                    chosen.get(part.event_id) if part.event_id is not None else None,
                    model=model,
                    duration=duration,
                    now=at,
                    start_items=start_items,
                )
        result.parts = [part.as_json() for part in parts]
        if not dry_run:
            await self._save_video(
                show,
                item,
                status="split",
                duration=duration,
                lines=lines,
                parts=[p.as_json() for p in parts],
                model=model,
            )
        self.log.info(
            "talkshow_video_split",
            show=show.id,
            video_id=video_id,
            sections=len(pieces),
            parts=len(parts),
            linked=[p.event_id for p in parts if p.event_id],
            model=model,
        )
        return result

    async def place_part(
        self,
        show: Talkshow,
        item: FeedItem,
        part: Part,
        *,
        now: datetime,
        budget: dict[str, int],
        start_items: bool,
        dry_run: bool,
        model: str,
        duration: int,
    ) -> None:
        """Find the news item of one topic: link it, start one (with the switch), or let it wait."""

        candidate = await self.decide_part(
            show, item, part, now=now, budget=budget, start_items=start_items
        )
        if not dry_run:
            await self.write_part(
                show,
                item,
                part,
                candidate,
                model=model,
                duration=duration,
                now=now,
                start_items=start_items,
            )

    async def decide_part(
        self,
        show: Talkshow,
        item: FeedItem,
        part: Part,
        *,
        now: datetime,
        budget: dict[str, int],
        start_items: bool,
    ) -> Candidate | None:
        """The verdict for one topic, nothing written yet. ``part.status`` becomes "linked" (the
        chosen item is returned), "started" (news without an item, with the switch), "waiting"
        or "not_news"."""

        candidates = await self.candidates(
            part.embedding_text, now=now, words=part.search_words, window=show.news_window
        )
        fresh = [c for c in candidates if c.event.id not in set(part.judged)]
        if fresh and budget["asks"] <= 0:
            # Asked next run: starting an item now could put the same news in two items
            part.status = "waiting"
            return None
        if fresh:
            budget["asks"] -= 1
            choice, reason = await self.judge(
                show, part, published_at=_as_aware(item.published_at) or now, candidates=candidates
            )
            part.reason = reason
            if choice:
                chosen = candidates[choice - 1]
                part.event_id = chosen.event.id
                part.status = "linked"
                return chosen
            if choice == 0:
                part.judged = sorted(set(part.judged) | {c.event.id for c in candidates})
            else:
                # No verdict (the provider failed): wait instead of starting an item
                part.status = "waiting"
                return None

        if part.news and start_items:
            part.status = "started"
        elif not part.news and not candidates:
            part.status = "not_news"
        else:
            part.status = "waiting"
        return None

    async def write_part(
        self,
        show: Talkshow,
        item: FeedItem,
        part: Part,
        candidate: Candidate | None,
        *,
        model: str,
        duration: int,
        now: datetime,
        start_items: bool,
    ) -> None:
        """Store what ``decide_part`` decided: the piece in its item, or the normal route."""

        if part.status == "linked" and candidate is not None:
            article_id = await self._link(
                show, item, part, candidate, model=model, duration=duration, now=now
            )
            if article_id is not None:
                part.article_id = article_id
                return
            # The item is gone (archived meanwhile) or the piece was stored by an earlier run
            part.event_id = None
            part.status = "started" if part.news and start_items else "waiting"
        if part.status == "started":
            started = await self._start(show, item, part, model=model, duration=duration, now=now)
            if started is not None:
                part.article_id, part.event_id = started
                return
            part.status = "waiting"

    async def judge(
        self, show: Talkshow, part: Part, *, published_at: datetime, candidates: Sequence[Candidate]
    ) -> tuple[int | None, str | None]:
        """0 for none of the items, k for the k-th, None when the LLM gave no verdict."""

        prompt = match_prompt(
            show=show, part=part, published_at=published_at, candidates=candidates
        )
        try:
            response = await self.match_client.generate_text(
                prompt=prompt, temperature=0.1, max_tokens=200
            )
        except Exception as exc:
            self.log.warning(
                "talkshow_match_failed", show=show.id, error=str(exc) or type(exc).__name__
            )
            return None, None
        answer = response.content.strip()
        choice = parse_verdict(answer)
        reason = _reason(answer) or answer[:300]
        if choice is not None and choice > len(candidates):
            choice = None
        self.log.info(
            "talkshow_match_verdict",
            show=show.id,
            headline=part.headline,
            event_id=candidates[choice - 1].event.id if choice else None,
            candidates=[c.event.id for c in candidates],
            reason=reason,
        )
        return choice, reason

    # --- Candidates -----------------------------------------------------------------------

    async def candidates(
        self,
        text: str,
        *,
        now: datetime,
        words: frozenset[str] = frozenset(),
        window: timedelta = DUTCH_WINDOW,
    ) -> list[Candidate]:
        """The current Dutch news items this text may be about: the nearest by embedding (at most
        LLM_TOP_N), then those with a newspaper headline that shares ``words`` (at most
        TITLE_TOP_N, most shared words first). ``window``: how old their newest Dutch article may
        be (the programme's news_window)."""

        embedding = await self.embedder.embed(text)
        async with self.session_factory() as session:
            similar: dict[int, float] = {}
            if embedding:
                index = self.vector_index
                # The lock of the event assignment: the index is not read while an item is added
                async with index.assignment_lock:
                    await index.ensure_ready(session)
                    found = await index.query_candidates(embedding, top_k=QUERY_TOP_K, now=now)
                similar = {c.event_id: c.similarity for c in found}
            near = {e for e, similarity in similar.items() if similarity >= MIN_SIMILARITY}
            titled = await self._title_matches(session, words, now=now, window=window)
            wanted = near | set(titled)
            if not wanted:
                return []
            loaded = await self._load_candidates(
                session, {e: similar.get(e, 0.0) for e in wanted}, now=now, window=window
            )
        nearest = [c for c in loaded if c.event.id in near][:LLM_TOP_N]
        chosen = {c.event.id for c in nearest}
        by_title = sorted(
            (c for c in loaded if c.event.id in titled and c.event.id not in chosen),
            key=lambda c: (-titled[c.event.id], -c.similarity),
        )[:TITLE_TOP_N]
        return nearest + by_title

    async def _title_matches(
        self,
        session: AsyncSession,
        words: frozenset[str],
        *,
        now: datetime,
        window: timedelta = DUTCH_WINDOW,
    ) -> dict[int, int]:
        """Per news item the most words a current Dutch newspaper headline in it shares with
        ``words`` (TITLE_MIN_SHARED or more; talk show pieces do not count)."""

        from backend.app.services.event_service import _title_words

        if len(words) < TITLE_MIN_SHARED:
            return {}
        moment = func.coalesce(Article.published_at, Article.fetched_at)
        rows = await session.execute(
            select(EventArticle.event_id, Article.title)
            .join(Article, Article.id == EventArticle.article_id)
            .join(Event, Event.id == EventArticle.event_id)
            .where(Event.archived_at.is_(None), Article.is_international.is_(False))
            .where(not_talkshow_clause())
            .where(moment >= now - window, moment <= now + timedelta(hours=1))
        )
        best: dict[int, int] = {}
        for event_id, title in rows:
            shared = len(words & _title_words(title))
            if shared >= TITLE_MIN_SHARED and shared > best.get(event_id, 0):
                best[event_id] = shared
        return best

    async def _load_candidates(
        self,
        session: AsyncSession,
        near: dict[int, float],
        *,
        now: datetime,
        window: timedelta = DUTCH_WINDOW,
    ) -> list[Candidate]:
        """The items of ``near`` (item → similarity) that are current Dutch news, nearest first."""

        events = (
            (
                await session.execute(
                    select(Event).where(Event.id.in_(near), Event.archived_at.is_(None))
                )
            )
            .scalars()
            .all()
        )
        rows = await session.execute(
            select(EventArticle.event_id, Article)
            .join(Article, Article.id == EventArticle.article_id)
            .where(EventArticle.event_id.in_(near), Article.is_international.is_(False))
        )
        articles: dict[int, list[Article]] = {}
        for event_id, article in rows.all():
            articles.setdefault(event_id, []).append(article)
        since = now - window
        candidates = [
            Candidate(event=event, similarity=near[event.id], articles=articles.get(event.id, []))
            for event in events
            if any(
                since
                <= (_as_aware(a.published_at or a.fetched_at) or since)
                <= now + timedelta(hours=1)
                for a in articles.get(event.id, [])
            )
        ]
        candidates.sort(key=lambda c: c.similarity, reverse=True)
        return candidates

    # --- Writing --------------------------------------------------------------------------

    def _metadata(
        self, show: Talkshow, item: FeedItem, part: Part, *, model: str, duration: int
    ) -> dict[str, Any]:
        return {
            "name": show.name,
            "media_type": TALKSHOW_MEDIA_TYPE,
            "language": "nl",
            "talkshow": {
                "video_id": item.source_metadata["video_id"],
                "start": part.start,
                "end": part.end,
                "duration": duration,
                "programme": show.name,
                "broadcaster": show.broadcaster,
                "video_title": item.title,
                "topic": part.topic,
                "quotes": part.quotes,
                "ai": True,
                "model": model,
            },
        }

    def _article(
        self,
        show: Talkshow,
        item: FeedItem,
        part: Part,
        *,
        model: str,
        duration: int,
        now: datetime,
    ) -> Article:
        video_id = item.source_metadata["video_id"]
        return Article(
            guid=f"talkshow:{video_id}:{part.start}"[:255],
            url=video_url(video_id, part.start)[:1024],
            title=part.headline[:512],
            summary=part.text,
            content=part.text,
            source_name=show.name,
            source_metadata=self._metadata(show, item, part, model=model, duration=duration),
            published_at=_as_aware(item.published_at),
            fetched_at=now,
            is_international=False,
            source_country="NL",
        )

    def _entities(self, part: Part) -> list[dict[str, Any]]:
        speakers = ". ".join(q["speaker"] for q in part.quotes if q.get("speaker"))
        try:
            return self.entity_extractor.extract(f"{part.headline}. {speakers}. {part.text}")
        except Exception as exc:  # the piece stands without its names
            self.log.warning("talkshow_entities_failed", error=str(exc))
            return []

    async def _link(
        self,
        show: Talkshow,
        item: FeedItem,
        part: Part,
        candidate: Candidate,
        *,
        model: str,
        duration: int,
        now: datetime,
    ) -> int | None:
        """Store the piece and put it in the news item: no embedding, so the item's centroid,
        clustering and ``last_updated_at`` stay as they are."""

        entities = self._entities(part)
        async with self.session_factory() as session:
            event = await session.get(Event, candidate.event.id)
            if event is None or event.archived_at is not None:
                return None
            article = self._article(show, item, part, model=model, duration=duration, now=now)
            article.entities = entities
            article.event_type = event.event_type
            # Enriched as far as it goes: the catch-up must not take it into the normal route
            article.enriched_at = now
            session.add(article)
            try:
                await session.flush()
            except IntegrityError:  # stored meanwhile (an earlier run)
                await session.rollback()
                return None
            session.add(
                EventArticle(
                    event_id=event.id,
                    article_id=article.id,
                    similarity_score=round(candidate.similarity, 4),
                    scoring_breakdown={
                        "source": "talkshow",
                        "video_id": item.source_metadata["video_id"],
                        "similarity": round(candidate.similarity, 4),
                        "reason": part.reason,
                    },
                    linked_at=now,
                )
            )
            await session.execute(
                update(Event)
                .where(Event.id == event.id)
                .values(
                    article_count=Event.article_count + 1, last_updated_at=Event.last_updated_at
                )
            )
            await session.commit()
            article_id = article.id
        self.log.info(
            "talkshow_part_linked",
            show=show.id,
            event_id=candidate.event.id,
            article_id=article_id,
            headline=part.headline,
        )
        await self._refresh_entities(candidate.event.id)
        return article_id

    async def _refresh_entities(self, event_id: int) -> None:
        """The names of the piece become tappable on the event page ("Wie is dit?") now instead
        of after the daily exploration refresh."""

        if not self.refresh_entities:
            return
        try:
            from backend.app.services.exploration_service import get_exploration_service

            await asyncio.wait_for(
                get_exploration_service().refresh_for_event(event_id), timeout=120
            )
        except Exception as exc:  # the daily refresh does it
            self.log.info(
                "talkshow_entities_refresh_failed",
                event_id=event_id,
                error=str(exc) or type(exc).__name__,
            )

    async def _start(
        self,
        show: Talkshow,
        item: FeedItem,
        part: Part,
        *,
        model: str,
        duration: int,
        now: datetime,
    ) -> tuple[int, int | None] | None:
        """The normal route for a topic that is news without an item (switch talkshow_start_items):
        enrichment (embedding, entities, type) and the event assignment, which may still find an
        item or start one."""

        async with self.session_factory() as session:
            article = self._article(show, item, part, model=model, duration=duration, now=now)
            session.add(article)
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                return None
            article_id = article.id
        try:
            await self.enrichment.enrich_by_ids([article_id])
            result = await self.event_service.assign_article(article_id)
        except Exception as exc:  # the catch-up of the next poll takes it (Dutch, current)
            self.log.warning(
                "talkshow_start_failed", article_id=article_id, error=str(exc) or type(exc).__name__
            )
            return article_id, None
        event_id = result.event_id if result is not None else None
        self.log.info(
            "talkshow_part_started",
            show=show.id,
            article_id=article_id,
            event_id=event_id,
            created=bool(result and result.created),
            headline=part.headline,
        )
        return article_id, event_id

    @property
    def enrichment(self) -> Any:
        if self._enrichment is None:
            from backend.app.services.enrich_service import ArticleEnrichmentService

            self._enrichment = ArticleEnrichmentService(session_factory=self.session_factory)
        return self._enrichment

    @property
    def event_service(self) -> Any:
        if self._event_service is None:
            from backend.app.services.event_service import EventService

            self._event_service = EventService(session_factory=self.session_factory)
        return self._event_service

    # --- Stored videos --------------------------------------------------------------------

    async def _known_videos(self, video_ids: list[str]) -> dict[str, TalkshowVideo]:
        if not video_ids:
            return {}
        async with self.session_factory() as session:
            rows = await session.execute(
                select(TalkshowVideo).where(TalkshowVideo.video_id.in_(video_ids))
            )
            return {row.video_id: row for row in rows.scalars().all()}

    async def _save_video(
        self,
        show: Talkshow,
        item: FeedItem,
        *,
        status: str,
        duration: int | None,
        lines: Sequence[CaptionLine] | None,
        parts: list[dict[str, Any]] | None,
        model: str | None = None,
    ) -> None:
        video_id = item.source_metadata["video_id"]
        async with self.session_factory() as session:
            row = await session.get(TalkshowVideo, video_id)
            if row is None:
                row = TalkshowVideo(
                    video_id=video_id,
                    show=show.id,
                    title=item.title,
                    published_at=_as_aware(item.published_at),
                    status=status,
                )
                session.add(row)
            row.title = item.title
            row.description = item.summary
            row.status = status
            row.duration = duration
            row.transcript = _lines_json(lines) if lines else None
            row.parts = parts
            row.model = model
            row.updated_at = datetime.now(timezone.utc)
            await session.commit()

    async def _rejudge_waiting(
        self, *, now: datetime, budget: dict[str, int], stats: Counter[str]
    ) -> None:
        """Topics without an item are asked again when a new item came near them."""

        shows = {show.id: show for show in self.shows}
        async with self.session_factory() as session:
            rows = (
                (
                    await session.execute(
                        select(TalkshowVideo).where(
                            TalkshowVideo.status == "split",
                            TalkshowVideo.published_at >= now - REJUDGE_WINDOW,
                        )
                    )
                )
                .scalars()
                .all()
            )
        on = await self._shows_on()
        for row in rows:
            show = shows.get(row.show)
            if show is None or not on.get(show.id, show.enabled):
                continue
            show = show.for_video(row.title, row.description)
            parts = [Part.from_json(raw) for raw in row.parts or []]
            waiting = [p for p in parts if p.status == "waiting"]
            if not waiting:
                continue
            item = FeedItem(
                guid=f"youtube-{row.video_id}",
                url=video_url(row.video_id),
                title=row.title,
                summary=row.description,
                published_at=row.published_at,
                source_metadata={"video_id": row.video_id},
            )
            changed = False
            for part in waiting:
                if budget["asks"] <= 0:
                    break
                before = (part.status, part.article_id, tuple(part.judged))
                # Only verdicts here: a topic that may start an item did so the first time
                await self.place_part(
                    show,
                    item,
                    part,
                    now=now,
                    budget=budget,
                    start_items=False,
                    dry_run=False,
                    model=row.model or await self._model_name(),
                    duration=row.duration or 0,
                )
                if (part.status, part.article_id, tuple(part.judged)) != before:
                    changed = True
                    stats[f"rejudged_{part.status}"] += 1
            if changed:
                async with self.session_factory() as session:
                    stored = await session.get(TalkshowVideo, row.video_id)
                    if stored is not None:
                        stored.parts = [p.as_json() for p in parts]
                        stored.updated_at = now
                        await session.commit()

    async def _prune(self, now: datetime) -> None:
        """Captions go once nothing needs them (the storage rule)."""

        async with self.session_factory() as session:
            rows = (
                (
                    await session.execute(
                        select(TalkshowVideo).where(
                            TalkshowVideo.transcript.is_not(None),
                            TalkshowVideo.published_at < now - TRANSCRIPT_KEEP_OTHER,
                        )
                    )
                )
                .scalars()
                .all()
            )
            for row in rows:
                linked = any((p or {}).get("article_id") for p in row.parts or [])
                keep = TRANSCRIPT_KEEP_LINKED if linked else TRANSCRIPT_KEEP_OTHER
                if (_as_aware(row.published_at) or now) < now - keep:
                    row.transcript = None
            await session.commit()


_service: TalkshowService | None = None


def get_talkshow_service() -> TalkshowService:
    global _service
    if _service is None:
        _service = TalkshowService()
    return _service


__all__ = [
    "Part",
    "TalkshowService",
    "TalkshowSplit",
    "allowed_speaker",
    "build_parts",
    "get_talkshow_service",
    "match_prompt",
    "quote_in_captions",
    "split_prompt",
]
