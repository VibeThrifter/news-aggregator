"""Talk shows on YouTube (Story 14.46, "Aan tafel").

The programmes stand in ``backend/app/data/talkshows.yaml`` (name, channel). The channel feed gives
the 15 newest videos with title and description (the same route as Een Blik op de NOS). The
automatic Dutch captions come from ``youtube-transcript-api`` (no key): lines with their time, no
speakers, recognition errors ("volk verstand" for "volle verstand"). The talk show service splits
them into topics and links each topic to the news item it is about; nothing here enters the Dutch
pipeline by itself.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import feedparser
import httpx
import yaml
from pydantic import BaseModel, Field, field_validator

from .base import FeedItem, FeedReader, FeedReaderError, http_client

SHOWS_FILE = Path(__file__).resolve().parents[1] / "data" / "talkshows.yaml"
FEED_URL = "https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
# A time mark in the text for the LLM about every 30 seconds ("[12:30]")
MARK_EVERY_SECONDS = 30
# A candidate must be current Dutch news: an article of the last 72 hours (a talk show reacts,
# often a day later). A weekly table talks about the news of the week: its own ``news_days``,
# at most NEWS_DAYS_MAX (the shared vector index looks back 7 days; an item idle for 14 days is
# archived and is no candidate anyway)
DUTCH_WINDOW = timedelta(hours=72)
NEWS_DAYS_MAX = 7
# A whole episode (blckbx today, DNW Politiek: 90-105 minutes) goes to the LLM in sections of
# about this length, each cut where the captions are silent longest near the cut
SECTION_SECONDS = 25 * 60
SECTION_LOOK_SECONDS = 90


def _compiles(pattern: str) -> str:
    try:
        re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"Invalid pattern {pattern!r}: {exc}") from exc
    return pattern


class ProgrammeConfig(BaseModel):
    """Another programme on the same channel: videos whose title or description match."""

    name: str = Field(min_length=1)
    match: str = Field(min_length=1)

    _match_compiles = field_validator("match")(_compiles)


class TalkshowConfig(BaseModel):
    """One programme in talkshows.yaml."""

    name: str = Field(min_length=1)
    channel_id: str = Field(pattern=r"^UC[\w-]{22}$")
    broadcaster: str | None = None
    skip_titles: list[str] = Field(default_factory=list)
    programmes: list[ProgrammeConfig] = Field(default_factory=list)
    enabled: bool = True
    # Longer videos than talkshows_max_minutes, up to this, are read in sections; with
    # long_match only videos whose title or description match it (the weekly table, not the
    # channel's interviews and lectures)
    max_minutes: int | None = Field(default=None, ge=1, le=240)
    long_match: str | None = None
    news_days: int | None = Field(default=None, ge=1, le=NEWS_DAYS_MAX)

    @field_validator("long_match")
    @classmethod
    def _long_match_compiles(cls, pattern: str | None) -> str | None:
        return _compiles(pattern) if pattern is not None else None

    @field_validator("skip_titles")
    @classmethod
    def _patterns_compile(cls, patterns: list[str]) -> list[str]:
        return [_compiles(pattern) for pattern in patterns]


@dataclass(frozen=True)
class Talkshow:
    """A programme with its YouTube channel."""

    id: str
    name: str
    channel_id: str
    broadcaster: str | None = None
    skip_titles: tuple[str, ...] = field(default_factory=tuple)
    # (name, pattern): other programmes the channel puts online (De Oranjezondag on Vandaag Inside)
    programmes: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    enabled: bool = True
    max_minutes: int | None = None
    long_match: str | None = None
    news_days: int | None = None

    @property
    def feed_url(self) -> str:
        return FEED_URL.format(channel_id=self.channel_id)

    @property
    def news_window(self) -> timedelta:
        """How old the Dutch news may be that a topic of this programme joins."""

        return timedelta(days=self.news_days) if self.news_days else DUTCH_WINDOW

    def max_seconds(self, default_minutes: int, title: str | None, description: str | None) -> int:
        """The longest video of this programme that is read (longer than ``default_minutes``:
        in sections)."""

        if self.max_minutes is None or self.max_minutes <= default_minutes:
            return default_minutes * 60
        if self.long_match and not re.search(
            self.long_match, f"{title or ''}\n{description or ''}", re.IGNORECASE
        ):
            return default_minutes * 60
        return self.max_minutes * 60

    def for_video(self, title: str | None, description: str | None) -> Talkshow:
        """This programme under the name the video is of: a piece says "<Naam> bij <programma>",
        so a video of another programme on the channel gets that programme's name."""

        text = f"{title or ''}\n{description or ''}"
        for name, pattern in self.programmes:
            if re.search(pattern, text, re.IGNORECASE):
                return replace(self, name=name)
        return self

    def skips(self, title: str) -> bool:
        return any(re.search(pattern, title, re.IGNORECASE) for pattern in self.skip_titles)


def load_talkshows(path: Path = SHOWS_FILE) -> list[Talkshow]:
    """Every programme in the file (also the ones switched off)."""

    if not path.exists():
        return []
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    shows: list[Talkshow] = []
    names: set[str] = set()
    for show_id, entry in (raw.get("shows") or {}).items():
        config = TalkshowConfig.model_validate(entry or {})
        if config.name in names:
            raise ValueError(f"Two talk shows are called {config.name!r}")
        names.add(config.name)
        shows.append(
            Talkshow(
                id=str(show_id),
                name=config.name,
                channel_id=config.channel_id,
                broadcaster=config.broadcaster,
                skip_titles=tuple(config.skip_titles),
                programmes=tuple((p.name, p.match) for p in config.programmes),
                enabled=config.enabled,
                max_minutes=config.max_minutes,
                long_match=config.long_match,
                news_days=config.news_days,
            )
        )
    return shows


def video_url(video_id: str, start: int = 0) -> str:
    """The video's page, at ``start`` seconds when that is not the beginning."""

    base = f"https://www.youtube.com/watch?v={video_id}"
    return f"{base}&t={int(start)}s" if start > 0 else base


class TalkshowFeedReader(FeedReader):
    """Reads the channel feed of one programme."""

    def __init__(self, show: Talkshow):
        self.show = show
        super().__init__(show.feed_url)

    @property
    def id(self) -> str:
        return f"talkshow:{self.show.id}"

    @property
    def source_metadata(self) -> dict[str, Any]:
        return {"name": self.show.name, "media_type": "talkshow", "language": "nl"}

    async def fetch(self) -> list[FeedItem]:
        try:
            async with http_client() as client:
                response = await client.get(self.feed_url)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise FeedReaderError(f"{self.show.name}: {exc}") from exc
        return self.parse(response.content)

    def parse(self, content: bytes | str) -> list[FeedItem]:
        parsed = feedparser.parse(content)
        items: list[FeedItem] = []
        for entry in parsed.entries:
            video_id = entry.get("yt_videoid")
            title = (entry.get("title") or "").strip()
            published = entry.get("published_parsed")
            if not video_id or not title or not published:
                continue
            if self.show.skips(title):
                continue
            thumbnails = entry.get("media_thumbnail") or []
            items.append(
                FeedItem(
                    guid=f"youtube-{video_id}",
                    url=video_url(video_id),
                    title=title,
                    summary=(entry.get("summary") or "").strip() or None,
                    published_at=datetime(*published[:6], tzinfo=timezone.utc),
                    source_metadata={**self.source_metadata, "video_id": video_id},
                    image_url=thumbnails[0].get("url") if thumbnails else None,
                )
            )
        return self._filter_duplicates(items)


# --- Captions -------------------------------------------------------------------------------


class TranscriptBlockedError(RuntimeError):
    """YouTube refuses this address (too many requests): stop the round, try again later."""


class TranscriptUnavailableError(RuntimeError):
    """This video has no Dutch captions (switched off, not made yet, removed)."""


@dataclass(frozen=True)
class CaptionLine:
    start: float
    duration: float
    text: str


# Hand-made captions may carry a region: Lubach's are "nl-NL" (2026-12-08; with "nl" alone the
# episode had "no captions"). The library prefers hand-made over automatic within a code
DUTCH_CODES = ["nl", "nl-NL", "nl-BE"]


def fetch_transcript(video_id: str) -> list[CaptionLine]:
    """The Dutch captions of a video as lines with their time. Blocking (run in a thread).

    Raises ``TranscriptBlockedError`` when YouTube refuses the address and
    ``TranscriptUnavailableError`` when the video has no Dutch captions.
    """

    from youtube_transcript_api import (
        CouldNotRetrieveTranscript,
        RequestBlocked,
        YouTubeRequestFailed,
        YouTubeTranscriptApi,
    )

    try:
        fetched = YouTubeTranscriptApi().list(video_id).find_transcript(DUTCH_CODES).fetch()
    except RequestBlocked as exc:  # also IpBlocked
        raise TranscriptBlockedError(str(exc).splitlines()[0] if str(exc) else "blocked") from exc
    except YouTubeRequestFailed as exc:
        if "429" in str(exc):
            raise TranscriptBlockedError("HTTP 429") from exc
        raise TranscriptUnavailableError(type(exc).__name__) from exc
    except CouldNotRetrieveTranscript as exc:
        raise TranscriptUnavailableError(type(exc).__name__) from exc
    lines = [
        CaptionLine(start=float(s.start), duration=float(s.duration), text=caption_text(s.text))
        for s in fetched
        if s.text and s.text.strip()
    ]
    if not lines:
        raise TranscriptUnavailableError("empty")
    return lines


def caption_text(text: str) -> str:
    """One caption as plain text. Hand-made captions break lines inside a caption and glue two
    speakers' sentences together ("Goedenavond.Welkom bij 'Lubach'.")."""

    flat = " ".join((text or "").split())
    return re.sub(r"(?<=[a-z][.!?])(?=[A-Z'‘\"])", " ", flat)


# --- Captions from Gemini (when YouTube refuses or the captions are off) --------------------
#
# Owner 2026-12-07: "we moeten wel de transcripts hebben", "het moet wel gratis zijn". YouTube
# refused this address after 12 videos on 2026-12-06 and after 21 on 2026-12-07, for hours, also in
# a real browser ("Sorry..." on the timedtext request). Gemini reads a YouTube link itself (the
# official API, free tier): a 12-minute fragment took 40 s, a 25-minute episode 91 s (138,000 video
# tokens at low resolution). The answer is the spoken text with times, without speakers: who speaks
# comes, as with YouTube's captions, only from the title, the description or being addressed
# (allowed_speaker), never from a model's guess.

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GEMINI_TIMEOUT_SECONDS = 300.0
GEMINI_TRANSCRIPT_PROMPT = (
    "Schrijf woord voor woord uit wat er in deze video gezegd wordt, in de taal waarin het "
    "gezegd wordt. Eén regel per zin of korte passage. Elke regel begint met de tijd waarop die "
    "begint, als [mm:ss] (na een uur [u:mm:ss]), en daarna alleen de gesproken tekst: geen naam "
    "of rol van de spreker, geen beschrijving van beeld of geluid. Niets samenvatten, niets "
    "weglaten, niets toevoegen."
)
_TIMED_LINE = re.compile(r"^\s*\[?((?:\d{1,2}:)?\d{1,2}:\d{2})\]?\s*[-–:]?\s*(.*)$")
# A speaker in front of the text despite the prompt ("Presentator:", "Ruud Koopmans:"): left out,
# so a name the model guessed never reaches the split (allowed_speaker reads the captions)
_SPEAKER_LABEL = re.compile(
    r"^(?:Spreker \d+|Presentator|Presentatrice|Voice-over|Stem"
    r"|[A-ZÀ-Þ][\w.'’-]*(?: (?:van|de|der|den|het|ten|ter|el|[A-ZÀ-Þ][\w.'’-]*)){0,4}):\s+"
)
_SOUND = re.compile(r"[\[(][^\])]{0,40}[\])]")


class GeminiLimitError(RuntimeError):
    """Gemini cannot now (free tier used up, overloaded, no answer): no fallback this round."""


def parse_timed_text(text: str) -> list[CaptionLine]:
    """Lines "[mm:ss] text" (or "mm:ss text") as caption lines; a line lasts until the next."""

    rows: list[tuple[int, str]] = []
    for raw in (text or "").splitlines():
        match = _TIMED_LINE.match(raw)
        if not match:
            continue
        start = parse_clock(match.group(1))
        body = _SOUND.sub("", _SPEAKER_LABEL.sub("", match.group(2).strip(), count=1)).strip()
        if start is None or not re.search(r"\w", body):
            continue
        if rows and start < rows[-1][0]:
            start = rows[-1][0]
        rows.append((start, body))
    lines: list[CaptionLine] = []
    for index, (start, body) in enumerate(rows):
        end = rows[index + 1][0] if index + 1 < len(rows) else start + 5
        duration = float(max(end - start, 1))
        lines.append(CaptionLine(start=float(start), duration=duration, text=body))
    return lines


def gemini_transcript(
    video_id: str,
    *,
    api_key: str,
    model: str,
    max_seconds: int,
    timeout: float = GEMINI_TIMEOUT_SECONDS,
) -> list[CaptionLine]:
    """The spoken text of a video from Gemini, read up to a minute past ``max_seconds`` (a longer
    video then shows as too long without paying for all of it). Blocking (run in a thread).

    Raises ``GeminiLimitError`` when Gemini cannot now (429, 5xx, timeout) and
    ``TranscriptUnavailableError`` when it cannot read this video.
    """

    from backend.app.llm.usage import note_llm_call

    body = {
        "contents": [
            {
                "parts": [
                    {
                        "file_data": {"file_uri": f"https://www.youtube.com/watch?v={video_id}"},
                        "video_metadata": {"end_offset": f"{max_seconds + 60}s"},
                    },
                    {"text": GEMINI_TRANSCRIPT_PROMPT},
                ]
            }
        ],
        "generationConfig": {
            "mediaResolution": "MEDIA_RESOLUTION_LOW",
            "temperature": 0,
            "thinkingConfig": {"thinkingLevel": "minimal"},
        },
    }
    started = datetime.now(timezone.utc)
    try:
        # The key goes in a header, so it never shows in a logged URL
        response = httpx.post(
            GEMINI_URL.format(model=model),
            headers={"x-goog-api-key": api_key},
            json=body,
            timeout=timeout,
        )
    except httpx.HTTPError as exc:
        raise GeminiLimitError(type(exc).__name__) from exc
    try:
        data = response.json()
    except ValueError:
        data = {}
    if response.status_code in (200, 429):
        note_llm_call(
            provider="gemini",
            model=model,
            usage=data.get("usageMetadata"),
            step="talkshow_transcript",
            ok=response.status_code == 200,
            duration_ms=int((datetime.now(timezone.utc) - started).total_seconds() * 1000),
        )
    if response.status_code == 429 or response.status_code >= 500:
        raise GeminiLimitError(f"HTTP {response.status_code}")
    if response.status_code != 200:
        raise TranscriptUnavailableError(f"gemini HTTP {response.status_code}")
    parts = ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
    lines = parse_timed_text("".join(part.get("text", "") for part in parts))
    if not lines:
        raise TranscriptUnavailableError("gemini empty")
    return lines


def duration_of(lines: list[CaptionLine]) -> int:
    """The length of the video as far as the captions go, in seconds."""

    if not lines:
        return 0
    last = lines[-1]
    return int(last.start + last.duration)


def clock(seconds: float) -> str:
    """12:30, or 1:02:05 past an hour."""

    total = max(int(seconds), 0)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def parse_clock(value: Any) -> int | None:
    """Seconds from "12:30", "1:02:05", "750" or 750; None when it is no time."""

    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return max(int(value), 0)
    text = str(value or "").strip().strip("[]")
    if re.fullmatch(r"\d+", text):
        return int(text)
    match = re.fullmatch(r"(?:(\d+):)?(\d{1,2}):(\d{2})", text)
    if not match:
        return None
    hours, minutes, seconds = match.groups()
    return int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds)


def marked_text(lines: list[CaptionLine], every: int = MARK_EVERY_SECONDS) -> str:
    """The captions as running text with a time mark about every ``every`` seconds, so the LLM
    can say when something is said ("[0:00] Goedenavond ... [0:31] ...")."""

    parts: list[str] = []
    next_mark = 0.0
    for line in lines:
        if line.start >= next_mark:
            parts.append(f"[{clock(line.start)}]")
            next_mark = line.start + every
        parts.append(line.text.replace("\n", " "))
    return " ".join(parts)


def sections(
    lines: list[CaptionLine],
    *,
    length: int = SECTION_SECONDS,
    look: int = SECTION_LOOK_SECONDS,
) -> list[list[CaptionLine]]:
    """The captions of a whole episode in sections of about ``length`` seconds (equal parts),
    each cut before the line with the longest silence before it within ``look`` seconds of the
    cut, so a cut falls between two sentences rather than inside one. One section when the
    video is not longer than ``length``."""

    duration = duration_of(lines)
    count = math.ceil(duration / length) if duration > length else 1
    if count <= 1:
        return [list(lines)]
    cuts: list[int] = []
    for number in range(1, count):
        target = duration * number / count
        floor = cuts[-1] + 1 if cuts else 1
        window = range(floor, len(lines))
        if not window:
            break
        near = [i for i in window if abs(lines[i].start - target) <= look] or [
            min(window, key=lambda i: abs(lines[i].start - target))
        ]

        def silence(i: int) -> float:
            before = lines[i - 1]
            return lines[i].start - (before.start + before.duration)

        cuts.append(max(near, key=lambda i: (silence(i), -abs(lines[i].start - target))))
    bounds = [0, *cuts, len(lines)]
    return [list(lines[a:b]) for a, b in zip(bounds, bounds[1:], strict=False) if b > a]


def text_between(lines: list[CaptionLine], start: int, end: int) -> str:
    """The captions from ``start`` to ``end`` seconds (to check a statement against them)."""

    return " ".join(line.text for line in lines if start <= line.start <= end)


# --- A video that repeats one read before (2026-12-09) --------------------------------------
#
# Lighthouse TV puts the whole episode online (18 November 18:00, 5096 s, read in sections) and the
# next day clips of it (922, 1103, 1127 and 1019 s); each was read as a new video, so the same
# conversation stood twice in item 12088. Captions are compared word for word, no AI. Measured on
# the 64 stored videos (285 pairs of one programme within 7 days, runs of 5 words): the four clips
# share 71-81 % of their 5-word runs with the episode, a 139 s promo 37-61 % with several videos
# (the same promo inside episodes), all 277 other pairs at most 4.1 % (median 0).

REPEAT_WORDS = 5  # so many words in a row, the same in both videos
REPEAT_LINE_SHARE = 0.6  # of a caption line's words inside such a run: the line was said before
# Lines in between that differ (recognition errors: "4 jaar" / "vier jaar") stay in the span
REPEAT_GAP_SECONDS = 30
REPEAT_MIN_SECONDS = 60  # a shorter span stays in (a jingle, a sponsor line, a greeting)
REPEAT_DAYS = 7

# Letters and digits; punctuation and hyphens split words ("VVD-leider" = "VVD leider"), as the
# two videos' captions may punctuate one sentence differently
_RUN_WORD = re.compile(r"[^\W_]+", re.UNICODE)


def _line_words(line: CaptionLine) -> list[str]:
    return _RUN_WORD.findall(line.text.casefold())


def _word_runs(lines: Sequence[CaptionLine]) -> set[tuple[str, ...]]:
    """Every REPEAT_WORDS words in a row of the captions (runs go over line ends)."""

    words = [word for line in lines for word in _line_words(line)]
    return {tuple(words[i : i + REPEAT_WORDS]) for i in range(len(words) - REPEAT_WORDS + 1)}


def repeated_spans(
    lines: Sequence[CaptionLine], earlier: Iterable[Sequence[CaptionLine]]
) -> list[tuple[float, float]]:
    """The stretches of ``lines`` (start, end in seconds) that were said in one of the videos of
    ``earlier`` too: sorted, not overlapping, each at least REPEAT_MIN_SECONDS long.

    A word is covered when it lies in a run of REPEAT_WORDS words that stands in an earlier
    video; a line when REPEAT_LINE_SHARE of its words are (a line without words neither starts
    nor breaks a stretch); covered stretches less than REPEAT_GAP_SECONDS apart are one span.
    A span runs from its first line's start to its last line's end, but not past the start of
    the next line: automatic captions overlap (a line lasts until the one after the next), and
    the new line right after a span is not said before. A span holds the moments from its start
    up to, not including, its end."""

    seen: set[tuple[str, ...]] = set()
    for other in earlier:
        seen |= _word_runs(other)
    if not seen:
        return []
    words: list[str] = []
    owner: list[int] = []
    for index, line in enumerate(lines):
        for word in _line_words(line):
            words.append(word)
            owner.append(index)
    # One pass: a run that matches covers its words up to ``until``
    total = [0] * len(lines)
    covered = [0] * len(lines)
    until = 0
    for i, line_index in enumerate(owner):
        if i + REPEAT_WORDS <= len(words) and tuple(words[i : i + REPEAT_WORDS]) in seen:
            until = i + REPEAT_WORDS
        total[line_index] += 1
        covered[line_index] += i < until
    stretches: list[list[float]] = []
    open_stretch = False
    for index, line in enumerate(lines):
        if not total[index]:
            continue
        if covered[index] / total[index] < REPEAT_LINE_SHARE:
            open_stretch = False
            continue
        end = line.start + line.duration
        if index + 1 < len(lines) and lines[index + 1].start > line.start:
            end = min(end, lines[index + 1].start)
        if open_stretch:
            stretches[-1][1] = max(stretches[-1][1], end)
        else:
            stretches.append([line.start, end])
            open_stretch = True
    spans: list[list[float]] = []
    for start, end in stretches:
        if spans and start - spans[-1][1] < REPEAT_GAP_SECONDS:
            spans[-1][1] = max(spans[-1][1], end)
        else:
            spans.append([start, end])
    return [(start, end) for start, end in spans if end - start >= REPEAT_MIN_SECONDS]


def _in_spans(moment: float, spans: Sequence[tuple[float, float]]) -> bool:
    return any(start <= moment < end for start, end in spans)


def repeated_share(lines: Sequence[CaptionLine], spans: Sequence[tuple[float, float]]) -> float:
    """The share of the words of ``lines`` that stand in lines inside ``spans``."""

    total = inside = 0
    for line in lines:
        count = len(_line_words(line))
        total += count
        if _in_spans(line.start, spans):
            inside += count
    return inside / total if total else 0.0


def without_spans(
    lines: Sequence[CaptionLine], spans: Sequence[tuple[float, float]]
) -> list[CaptionLine]:
    """The lines whose start is in none of ``spans``: what was not said before."""

    return [line for line in lines if not _in_spans(line.start, spans)]


__all__ = [
    "CaptionLine",
    "DUTCH_WINDOW",
    "GeminiLimitError",
    "REPEAT_DAYS",
    "SHOWS_FILE",
    "Talkshow",
    "TalkshowFeedReader",
    "TranscriptBlockedError",
    "TranscriptUnavailableError",
    "clock",
    "duration_of",
    "fetch_transcript",
    "gemini_transcript",
    "load_talkshows",
    "marked_text",
    "parse_clock",
    "parse_timed_text",
    "repeated_share",
    "repeated_spans",
    "sections",
    "text_between",
    "video_url",
    "without_spans",
]
