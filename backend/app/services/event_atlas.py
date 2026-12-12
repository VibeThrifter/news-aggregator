"""Atlas van het nieuws (Story 14.55): topics above item and story, without AI.

A topic is a group of news items about the same matter over weeks or months. Topics are made once
(consensus over several Louvain runs on the related-events graph, split until their name covers
them) and then kept: new items attach to the topic most of their links go to, what stays loose
of recent news may form a new topic. Areas are groups of topics. Recomputing every day would move
a quarter of the items (measured 2026-12-09), so nothing that stands is ever moved by a refresh.

The pure functions (graph in, assignment out) come first; ``EventAtlasService`` at the end reads
and writes the database and asks the LLM (``backend/app/llm/atlas_check.py``).
"""

from __future__ import annotations

import asyncio
import json
import math
import random
import re
import time
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import networkx as nx
import numpy as np
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.logging import get_logger

MIN_TOPIC = 6
CONSENSUS_KEEP = 0.6
NAME_COVERAGE_MIN = 0.5
ATTACH_SHARE = 0.5
ATTACH_SUPPORT = 2
SPLIT_RESOLUTIONS = (2.0, 4.0, 8.0)
AREA_KIND_SHARE = 0.45
TEMPLATE_COHESION = 0.95
AREA_DISTANCE = 0.35
STRICT_K = 30
STRICT_MIN_COS = 0.6
STRICT_MIN_IDF = 3.0
STRICT_MAX_NAME_SHARE = 0.02
HARD_NEWS_EXCLUDE = frozenset({"entertainment", "sports", "weather", "royal"})
BIG_TOPIC = 10

TYPE_NL = {
    "politics": "Politiek",
    "international": "Buitenland",
    "crime": "Misdaad",
    "legal": "Recht",
    "business": "Economie",
    "sports": "Sport",
    "entertainment": "Entertainment",
    "weather": "Weer",
}

STOP = frozenset(
    """
de het een en van in op te dat die voor met is zijn er aan als bij om ook niet door naar uit
over dan of maar nog wel al dit deze wordt worden werd was waren heeft hebben had kan kunnen
moet moeten zal zullen wil willen na tot onder tegen sinds tussen zo meer veel geen hun haar
hij zij ze we wij je jij u ik mijn ons onze wat wie waar hoe waarom welke wanneer toch nu
weer heel erg gaat gaan komt komen krijgt krijgen zegt zeggen eerste twee drie vier vijf
nieuwe nieuw jaar jaren dag dagen week weken uur man vrouw mensen mens procent euro miljoen
miljard alle iets niets steeds even later laatste grote groot kleine paar tijdens volgens
rond af toe zich elkaar the of and for with to vs live update video foto fotos kijk lees
bekijk liveblog podcast interview column opinie analyse doet doen gaan zien ziet vind vindt
wordt blijkt blijft lijkt staat staan
""".split()
)

NON_NEWS = re.compile(
    r"horoscoop|sterrenbeeld|wekdienst|puzzel|kruiswoord|weerbericht vandaag|\bverification\b", re.I
)
_WORD = re.compile(r"[a-zà-ÿ][a-zà-ÿ\-]+", re.I)
_GLUED = re.compile(r"[a-zà-ÿ][A-Z]")
_BAD_NAME = re.compile(
    r"^(?:Direct|Privacy|Krant|Video|Foto|This|The|Live|Lees|Bekijk|Nieuws|Update)\b|[0-9@#/•|]|\bThis\b"
)
GENERIC_NAMES = frozenset({"Nederland", "Nederlanders", "Nederlander", "Nederlandse", "Amsterdam"})


# ---------------------------------------------------------------------- items


@dataclass(slots=True)
class AtlasItem:
    """What the atlas needs of one news item."""

    id: int
    title: str
    headlines: list[str] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    event_type: str | None = None
    # people, organisations, places and groups (no countries): what ties two items to one matter
    specific: list[str] = field(default_factory=list)


def fold(text: str) -> str:
    """Lower case without accents (Oekraïne -> oekraine), for search and matching."""

    decomposed = unicodedata.normalize("NFD", text or "")
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()


def is_news(title: str) -> bool:
    return not NON_NEWS.search(title or "")


def clean_names(names: Iterable[str]) -> list[str]:
    """Entity names that can name a topic: no NER debris, no glued text, nothing generic."""

    out: list[str] = []
    for raw in names:
        name = (raw or "").strip()
        if len(name) < 3 or len(name) > 40 or not name[0].isupper():
            continue
        if _BAD_NAME.search(name) or _GLUED.search(name):
            continue
        if name in GENERIC_NAMES or name in out:
            continue
        out.append(name)
    return out


def words(text: str) -> list[str]:
    return [w.lower() for w in _WORD.findall(text or "") if len(w) > 2 and w.lower() not in STOP]


def item_text(item: AtlasItem) -> str:
    return " ".join([item.title, *item.headlines[:3]])


# ---------------------------------------------------------------------- graph


def build_graph(nodes: Iterable[int], edges: Iterable[tuple[int, int, float]]) -> nx.Graph:
    """Undirected graph of the related events; the strongest weight of a pair counts."""

    graph = nx.Graph()
    graph.add_nodes_from(nodes)
    for a, b, weight in edges:
        if a == b or a not in graph or b not in graph:
            continue
        if not graph.has_edge(a, b) or graph[a][b]["weight"] < weight:
            graph.add_edge(a, b, weight=float(weight))
    return graph


def _louvain(graph: nx.Graph, resolution: float, seed: int) -> list[set[int]]:
    if graph.number_of_edges() == 0:
        return [{n} for n in graph.nodes]
    return nx.community.louvain_communities(
        graph, weight="weight", resolution=resolution, seed=seed
    )


def _two_level(graph: nx.Graph, seed: int) -> dict[int, int]:
    """One run: areas (resolution 1) and topics inside each area (resolution 1)."""

    topic_of: dict[int, int] = {}
    tid = 0
    for area in _louvain(graph, 1.0, seed):
        if len(area) < MIN_TOPIC:
            continue
        for part in _louvain(graph.subgraph(area), 1.0, seed):
            if len(part) >= MIN_TOPIC:
                for node in part:
                    topic_of[node] = tid
                tid += 1
    return topic_of


def consensus_groups(
    graph: nx.Graph,
    seeds: Sequence[int],
    keep: float = CONSENSUS_KEEP,
    min_size: int = MIN_TOPIC,
) -> list[set[int]]:
    """Groups that several Louvain runs agree on.

    A link counts when at least ``keep`` of the runs put both ends in the same topic; the groups
    are the connected parts of what counts (a big loose part is split once more by Louvain).
    """

    together: Counter[tuple[int, int]] = Counter()
    for seed in seeds:
        topic_of = _two_level(graph, seed)
        for a, b in graph.edges():
            ta = topic_of.get(a)
            if ta is not None and ta == topic_of.get(b):
                together[(a, b) if a < b else (b, a)] += 1
    agreed = nx.Graph()
    agreed.add_nodes_from(graph.nodes)
    runs = len(seeds)
    for (a, b), count in together.items():
        if count / runs >= keep:
            agreed.add_edge(a, b, weight=(count / runs) * graph[a][b]["weight"])
    groups: list[set[int]] = []
    for part in nx.connected_components(agreed):
        if len(part) < min_size:
            continue
        if len(part) > 400:
            pieces = _louvain(agreed.subgraph(part), 1.0, seeds[0] if seeds else 0)
        else:
            pieces = [part]
        groups.extend(set(p) for p in pieces if len(p) >= min_size)
    groups.sort(key=lambda g: (-len(g), min(g)))
    return groups


def strict_edges(
    vectors: Mapping[int, np.ndarray],
    items: Mapping[int, AtlasItem],
    k: int = STRICT_K,
    min_cos: float = STRICT_MIN_COS,
    min_idf: float = STRICT_MIN_IDF,
    max_name_share: float = STRICT_MAX_NAME_SHARE,
) -> list[tuple[int, int, float]]:
    """Links between items about the same matter (Stap 0 failed on the related-events graph,
    2026-12-09: "same theme" tied news that only shared a country or a kind).

    Two items are linked when each is among the other's ``k`` nearest by text (cosine of the
    centroids, at least ``min_cos``) and they share a person, organisation, place or group that
    is rare enough: the shared names together weigh at least ``min_idf`` (log of the number of
    items over the items with the name), and a name in more than ``max_name_share`` of all items
    (Trump, Israël) does not count. Weight = cosine."""

    ids = [i for i in items if i in vectors]
    if len(ids) < 2:
        return []
    matrix = np.vstack([vectors[i] for i in ids]).astype(np.float32)
    matrix /= np.linalg.norm(matrix, axis=1, keepdims=True) + 1e-9
    total = len(ids)
    df: Counter = Counter()
    for i in ids:
        df.update(set(items[i].specific))
    idf = {n: math.log(total / c) for n, c in df.items() if c >= 2 and c / total <= max_name_share}
    names = [set(n for n in items[i].specific if n in idf) for i in ids]
    near: list[dict[int, float]] = []
    for start in range(0, total, 2048):
        sims = matrix[start : start + 2048] @ matrix.T
        for row, sim in enumerate(sims):
            sim[start + row] = -1.0
            top = np.argpartition(-sim, k)[:k]
            near.append({int(j): float(sim[j]) for j in top if sim[j] >= min_cos})
    edges: list[tuple[int, int, float]] = []
    for a in range(total):
        for b, cos in near[a].items():
            if b <= a or a not in near[b]:
                continue
            shared = names[a] & names[b]
            if shared and sum(idf[n] for n in shared) >= min_idf:
                edges.append((ids[a], ids[b], cos))
    return edges


# ---------------------------------------------------------------------- names


@dataclass(slots=True)
class NameIndex:
    """Document frequencies of words and names over all items (for distinctive names)."""

    total: int
    word_df: Counter
    name_df: Counter
    surface: dict[str, Counter]

    @classmethod
    def of(cls, items: Mapping[int, AtlasItem]) -> NameIndex:
        word_df: Counter = Counter()
        name_df: Counter = Counter()
        surface: dict[str, Counter] = defaultdict(Counter)
        for item in items.values():
            word_df.update(set(words(item_text(item))))
            name_df.update(set(item.names))
            for w in re.findall(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ\-]+", item.title):
                surface[w.lower()][w] += 1
        return cls(len(items), word_df, name_df, surface)

    def nice(self, token: str) -> str:
        """A word as it is written in titles (Oekraïne, not oekraïne)."""

        if token != token.lower():
            return token
        forms = self.surface.get(token)
        if not forms:
            return token
        best, count = forms.most_common(1)[0]
        if best[:1].isupper() and count >= 0.6 * sum(forms.values()):
            return best
        return token


def name_topic(
    members: Sequence[int],
    items: Mapping[int, AtlasItem],
    index: NameIndex,
    context: Sequence[int] | None = None,
    size: int = 3,
) -> list[str]:
    """The names and words that are frequent in the topic and rare elsewhere.

    ``context`` (the items of the area) makes the name tell the topic apart from its neighbours;
    every token is also weighed against all items, so a word everyone uses never names one.
    """

    n = len(members)
    if not n:
        return []
    ctx = list(context) if context else []
    ctx_words: Counter = Counter()
    ctx_names: Counter = Counter()
    for i in ctx:
        ctx_words.update(set(words(item_text(items[i]))))
        ctx_names.update(set(items[i].names))
    nctx = max(1, len(ctx))
    wc: Counter = Counter()
    nc: Counter = Counter()
    for i in members:
        wc.update(set(words(item_text(items[i]))))
        nc.update(set(items[i].names))
    floor = max(2, 0.05 * n) if n > 3 else 1

    def score(freq: int, df_ctx: int, df_all: int) -> float:
        local = math.log(1 + nctx / max(1, df_ctx)) if ctx else 1.0
        return (freq / n) * local * math.log(1 + index.total / max(1, df_all))

    scored: list[tuple[float, str]] = []
    for name, freq in nc.items():
        if freq >= floor:
            scored.append((score(freq, ctx_names[name], index.name_df[name]), name))
    for word, freq in wc.items():
        if freq >= floor:
            scored.append((0.8 * score(freq, ctx_words[word], index.word_df[word]), word))
    scored.sort(key=lambda s: (-s[0], s[1]))
    out: list[str] = []
    seen: list[str] = []
    for _, token in scored:
        low = fold(token)
        if any(low in s or s in low for s in seen):
            continue
        out.append(index.nice(token))
        seen.append(low)
        if len(out) == size:
            break
    return out


def name_coverage(
    label: Sequence[str], members: Sequence[int], items: Mapping[int, AtlasItem]
) -> float:
    """Share of the items whose title, headlines or names hold one of the label's tokens."""

    if not members or not label:
        return 0.0
    tokens = [fold(t) for t in label if t]
    hit = 0
    for i in members:
        item = items[i]
        text = fold(item_text(item) + " " + " ".join(item.names))
        if any(t in text for t in tokens):
            hit += 1
    return hit / len(members)


# ---------------------------------------------------------------------- topics


@dataclass(slots=True)
class Topic:
    members: set[int]
    label: list[str]
    coverage: float
    area: int | None = None


def _consensus_split(
    graph: nx.Graph, group: set[int], resolution: float, seeds: Sequence[int], keep: float
) -> list[set[int]]:
    """Split ``group`` into the parts several Louvain runs at ``resolution`` agree on."""

    sub = graph.subgraph(group)
    together: Counter[tuple[int, int]] = Counter()
    for seed in seeds:
        part_of: dict[int, int] = {}
        for p, part in enumerate(_louvain(sub, resolution, seed)):
            for node in part:
                part_of[node] = p
        for a, b in sub.edges():
            if part_of[a] == part_of[b]:
                together[(a, b) if a < b else (b, a)] += 1
    agreed = nx.Graph()
    agreed.add_nodes_from(group)
    for (a, b), count in together.items():
        if count / max(1, len(seeds)) >= keep:
            agreed.add_edge(a, b)
    return sorted(
        (set(p) for p in nx.connected_components(agreed)), key=lambda p: (-len(p), min(p))
    )


def refine(
    group: set[int],
    graph: nx.Graph,
    items: Mapping[int, AtlasItem],
    index: NameIndex,
    seeds: Sequence[int] = tuple(range(8)),
    keep: float = CONSENSUS_KEEP,
    resolutions: Sequence[float] = SPLIT_RESOLUTIONS,
) -> list[Topic]:
    """A group whose name covers it is a topic; otherwise split finer (by consensus) until the
    name covers or fewer than ``MIN_TOPIC`` are left (those are loose)."""

    label = name_topic(sorted(group), items, index, context=None)
    coverage = name_coverage(label, sorted(group), items)
    if coverage >= NAME_COVERAGE_MIN:
        return [Topic(set(group), label, coverage)]
    if not resolutions:
        return []
    parts = _consensus_split(graph, group, resolutions[0], seeds, keep)
    if len(parts) <= 1:
        return refine(group, graph, items, index, seeds, keep, resolutions[1:])
    out: list[Topic] = []
    for part in parts:
        if len(part) >= MIN_TOPIC:
            out.extend(refine(part, graph, items, index, seeds, keep, resolutions[1:]))
    return out


def is_shown(topic: Topic, items: Mapping[int, AtlasItem]) -> bool:
    """Only big topics of hard news go on the map (owner 2026-12-09: "2 goed idee"):
    at least ``BIG_TOPIC`` items, less than half of them entertainment, sport, weather or royals."""

    if len(topic.members) < BIG_TOPIC:
        return False
    soft = sum(1 for i in topic.members if items[i].event_type in HARD_NEWS_EXCLUDE)
    return soft / len(topic.members) < 0.5


def build_topics(
    graph: nx.Graph,
    items: Mapping[int, AtlasItem],
    index: NameIndex,
    seeds: Sequence[int] = tuple(range(8)),
    keep: float = CONSENSUS_KEEP,
) -> list[Topic]:
    """Consensus groups, each refined until its name covers it."""

    topics: list[Topic] = []
    for group in consensus_groups(graph, seeds, keep=keep):
        topics.extend(refine(group, graph, items, index, seeds=tuple(seeds)[:8], keep=keep))
    topics.sort(key=lambda t: (-len(t.members), min(t.members)))
    return topics


def attach(
    graph: nx.Graph,
    topic_of: Mapping[int, int],
    new_items: Iterable[int],
    share: float = ATTACH_SHARE,
    support: int = ATTACH_SUPPORT,
    max_rounds: int = 8,
) -> dict[int, int]:
    """New items join the topic at least ``share`` of their link weight (to items with a topic)
    goes to, with at least ``support`` such links; repeated until nothing joins. Existing
    assignments never change. Returns only the new assignments."""

    known = dict(topic_of)
    pending = [i for i in new_items if i not in known and i in graph]
    added: dict[int, int] = {}
    for _ in range(max_rounds):
        step: dict[int, int] = {}
        for i in pending:
            if i in known:
                continue
            votes: Counter = Counter()
            counts: Counter = Counter()
            for j in graph.neighbors(i):
                t = known.get(j)
                if t is not None:
                    votes[t] += graph[i][j]["weight"]
                    counts[t] += 1
            if not votes:
                continue
            best, weight = max(votes.items(), key=lambda kv: (kv[1], -kv[0]))
            if weight / sum(votes.values()) >= share and counts[best] >= support:
                step[i] = best
        if not step:
            break
        known.update(step)
        added.update(step)
    return added


def new_topics(
    graph: nx.Graph,
    loose: Iterable[int],
    items: Mapping[int, AtlasItem],
    index: NameIndex,
    seed: int = 0,
) -> list[Topic]:
    """Loose items that form a group of their own with a covering name."""

    loose = [i for i in loose if i in graph]
    sub = graph.subgraph(loose)
    out: list[Topic] = []
    for part in _louvain(sub, 1.0, seed):
        if len(part) >= MIN_TOPIC:
            out.extend(refine(set(part), graph, items, index, seeds=tuple(range(seed, seed + 8))))
    return out


def _topic_graph(graph: nx.Graph, topics: Sequence[Topic]) -> nx.Graph:
    topic_of = {i: k for k, t in enumerate(topics) for i in t.members}
    tg = nx.Graph()
    tg.add_nodes_from(range(len(topics)))
    for a, b, data in graph.edges(data=True):
        ta, tb = topic_of.get(a), topic_of.get(b)
        if ta is None or tb is None or ta == tb:
            continue
        w = data["weight"] / math.sqrt(len(topics[ta].members) * len(topics[tb].members))
        tg.add_edge(ta, tb, weight=tg[ta][tb]["weight"] + w if tg.has_edge(ta, tb) else w)
    return tg


def topic_vector(members: Iterable[int], vectors: Mapping[int, np.ndarray]) -> np.ndarray | None:
    rows = [vectors[i] for i in members if i in vectors]
    if not rows:
        return None
    mean = np.mean(rows, axis=0)
    norm = float(np.linalg.norm(mean))
    return mean / norm if norm else None


def build_areas(
    topics: Sequence[Topic],
    items: Mapping[int, AtlasItem],
    vectors: Mapping[int, np.ndarray],
    distance: float = AREA_DISTANCE,
) -> list[dict]:
    """Group topics into areas and name every area.

    Deterministic (no seeds, measured 2026-12-09: Louvain areas kept only 70-85 % of the items
    from one build to the next): average-linkage clustering of the topics' mean embeddings, cut at
    ``distance`` (cosine). An area is named after the kind of news that is at least
    ``AREA_KIND_SHARE`` of it (the existing classification) and the first names of its biggest
    topics."""

    from sklearn.cluster import AgglomerativeClustering

    keys = [k for k, t in enumerate(topics) if topic_vector(t.members, vectors) is not None]
    labels: dict[int, int] = {}
    if len(keys) >= 2:
        matrix = np.vstack([topic_vector(topics[k].members, vectors) for k in keys])
        model = AgglomerativeClustering(
            n_clusters=None, metric="cosine", linkage="average", distance_threshold=distance
        )
        for k, lab in zip(keys, model.fit_predict(matrix), strict=True):
            labels[k] = int(lab)
    elif keys:
        labels[keys[0]] = 0
    nxt = max(labels.values(), default=-1) + 1
    for k in range(len(topics)):
        if k not in labels:
            labels[k] = nxt
            nxt += 1
    groups: dict[int, list[int]] = defaultdict(list)
    for k, lab in labels.items():
        groups[lab].append(k)
    parts = sorted(groups.values(), key=lambda p: (-sum(len(topics[k].members) for k in p), min(p)))
    areas: list[dict] = []
    for part in parts:
        members = [i for k in part for i in topics[k].members]
        types = Counter(items[i].event_type for i in members if items[i].event_type in TYPE_NL)
        kind = None
        if types:
            top, count = types.most_common(1)[0]
            if count / sum(types.values()) >= AREA_KIND_SHARE:
                kind = TYPE_NL[top]
        biggest = sorted(part, key=lambda k: -len(topics[k].members))
        lead: list[str] = []
        for k in biggest[:3]:
            if topics[k].label and fold(topics[k].label[0]) not in {fold(x) for x in lead}:
                lead.append(topics[k].label[0])
        area_id = len(areas)
        for k in part:
            topics[k].area = area_id
        areas.append({"topics": sorted(part), "kind": kind, "lead": lead, "n": len(members)})
    return areas


def keep_ids(
    old: Mapping[int, int], new_groups: Sequence[set[int]], next_id: int
) -> tuple[list[int], int]:
    """Numbers for rebuilt groups: the old number most of a group's items had, when that is at
    least half of the group and no bigger group claimed it first; otherwise a new number."""

    ids: list[int] = []
    taken: set[int] = set()
    order = sorted(range(len(new_groups)), key=lambda k: -len(new_groups[k]))
    chosen: dict[int, int] = {}
    for k in order:
        votes = Counter(old[i] for i in new_groups[k] if i in old)
        pick = None
        if votes:
            best, count = votes.most_common(1)[0]
            if count >= 0.5 * len(new_groups[k]) and best not in taken:
                pick = best
        if pick is None:
            pick = next_id
            next_id += 1
        taken.add(pick)
        chosen[k] = pick
    ids = [chosen[k] for k in range(len(new_groups))]
    return ids, next_id


def matched_share(a: Mapping[int, int], b: Mapping[int, int]) -> float:
    """Share of the items in both that stay with the group their group of ``a`` mostly went to."""

    by: dict[int, Counter] = defaultdict(Counter)
    common = 0
    for i, ga in a.items():
        gb = b.get(i)
        if gb is None:
            continue
        by[ga][gb] += 1
        common += 1
    if not common:
        return 0.0
    return sum(c.most_common(1)[0][1] for c in by.values()) / common


# ====================================================================== the service
#
# Everything above is pure. The service reads the local database, asks the LLM (step
# ``atlas_check``) and writes ``atlas_topics`` and ``event_atlas`` (migration 038), which the
# publisher sends to Supabase. Nothing here runs while the switch ``atlas`` is off.

logger = get_logger(__name__).bind(component="EventAtlas")

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
CHECK_PARALLEL = 2
PULL_RADIUS = 1.5  # a topic's item lies at most this many median distances from its centre
SEEDS = tuple(range(16))
NEW_TOPIC_DAYS = 30
ATLAS_STATE = "data/atlas_state.json"

_ITEMS_SQL = """
with dutch as (
  select ea.event_id,
         array_agg(distinct a.source_name)
           filter (where not coalesce(a.is_international, false)) as outlets,
         (array_agg(a.title order by a.published_at nulls last)
            filter (where not coalesce(a.is_international, false)))[1:4] as headlines,
         (array_agg(a.image_url order by a.published_at nulls last)
            filter (where not coalesce(a.is_international, false) and a.image_url like 'http%'))[1]
           as image_url
  from event_articles ea join articles a on a.id = ea.article_id
  group by ea.event_id
),
ents as (
  select event_id, array_agg(name order by salience desc) filter (where rn <= 6) as names,
         array_agg(distinct name) filter (where kind <> 'country') as specific
  from (select event_id, name, kind, salience,
               row_number() over (partition by event_id order by salience desc) rn
        from event_entities where kind in ('person','org','place','country','group')) e
  group by event_id
)
select e.id, e.title, e.slug, e.first_seen_at, e.event_type, e.follows_event_id,
       e.centroid_embedding::text as centroid, d.outlets, d.headlines, d.image_url,
       ents.names, ents.specific
from events e
join dutch d on d.event_id = e.id
left join ents on ents.event_id = e.id
where e.merged_into_event_id is null and e.centroid_embedding is not null
  and exists (select 1 from llm_insights li where li.event_id = e.id)
"""


def _group_key(members: Sequence[int]) -> str:
    return f"{min(members)}:{len(members)}:{max(members)}"


def _read_state() -> dict[str, Any]:
    try:
        with open(ATLAS_STATE, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def _write_state(state: Mapping[str, Any]) -> None:
    try:
        with open(ATLAS_STATE, "w", encoding="utf-8") as handle:
            json.dump(state, handle)
    except OSError as exc:
        logger.warning("atlas_state_not_saved", error=str(exc))


def _default_session_factory() -> AbstractAsyncContextManager[AsyncSession]:
    from backend.app.db.session import get_sessionmaker

    return get_sessionmaker()()


@dataclass(slots=True)
class AtlasRow:
    """What the atlas reads of one news item."""

    item: AtlasItem
    slug: str | None
    first_seen_at: datetime
    outlets: list[str]
    follows_event_id: int | None
    vector: np.ndarray
    image_url: str | None = None


def tsne_positions(
    ids: Sequence[int], vectors: Mapping[int, np.ndarray], seed: int = 7
) -> dict[int, tuple[float, float]]:
    """t-SNE of the centroids (cosine), scaled to 0..1. Once, at a build."""

    from sklearn.manifold import TSNE

    if len(ids) < 5:
        return {i: (0.5, 0.5) for i in ids}
    matrix = np.vstack([vectors[i] for i in ids])
    xy = TSNE(
        n_components=2,
        metric="cosine",
        init="pca",
        perplexity=min(40, len(ids) // 4),
        random_state=seed,
    ).fit_transform(matrix)
    return _scaled({i: (float(x), float(y)) for i, (x, y) in zip(ids, xy, strict=True)})


def _scaled(
    points: Mapping[int, tuple[float, float]], margin: float = 0.02
) -> dict[int, tuple[float, float]]:
    if not points:
        return {}
    xs = [p[0] for p in points.values()]
    ys = [p[1] for p in points.values()]
    span = max(max(xs) - min(xs), max(ys) - min(ys)) or 1.0
    ox = (1 - (max(xs) - min(xs)) / span * (1 - 2 * margin)) / 2
    oy = (1 - (max(ys) - min(ys)) / span * (1 - 2 * margin)) / 2
    return {
        i: (
            ox + (x - min(xs)) / span * (1 - 2 * margin),
            oy + (y - min(ys)) / span * (1 - 2 * margin),
        )
        for i, (x, y) in points.items()
    }


def pull_to_topics(
    positions: Mapping[int, tuple[float, float]], topic_of: Mapping[int, int]
) -> dict[int, tuple[float, float]]:
    """Every item of a topic goes at most ``PULL_RADIUS`` median distances from the topic's
    centre, so a topic is one cloud and its name stands on its items."""

    out = dict(positions)
    members: dict[int, list[int]] = defaultdict(list)
    for i, t in topic_of.items():
        if i in positions:
            members[t].append(i)
    for ms in members.values():
        cx = float(np.median([positions[i][0] for i in ms]))
        cy = float(np.median([positions[i][1] for i in ms]))
        dist = [math.hypot(positions[i][0] - cx, positions[i][1] - cy) for i in ms]
        limit = PULL_RADIUS * (float(np.median(dist)) or 0.005)
        for i, d in zip(ms, dist, strict=True):
            if d > limit:
                f = limit / d
                x, y = positions[i]
                out[i] = (cx + (x - cx) * f, cy + (y - cy) * f)
    return out


def place_new(
    new_id: int,
    vectors: Mapping[int, np.ndarray],
    placed: Mapping[int, tuple[float, float]],
    topic_of: Mapping[int, int] | None = None,
    topic: int | None = None,
    k: int = 5,
) -> tuple[float, float]:
    """A new item lies at the mean place of its ``k`` nearest placed items (by text; of its own
    topic when it has one), with a small fixed shift so it does not cover them."""

    pool = [
        i for i in placed if i in vectors and (topic is None or (topic_of or {}).get(i) == topic)
    ]
    if not pool:
        pool = [i for i in placed if i in vectors]
    if not pool or new_id not in vectors:
        return (0.5, 0.5)
    matrix = np.vstack([vectors[i] for i in pool])
    sims = matrix @ vectors[new_id]
    best = np.argsort(-sims)[:k]
    x = float(np.mean([placed[pool[b]][0] for b in best]))
    y = float(np.mean([placed[pool[b]][1] for b in best]))
    rng = random.Random(new_id)  # noqa: S311 - a fixed shift, not security
    return (
        min(1.0, max(0.0, x + rng.uniform(-0.004, 0.004))),
        min(1.0, max(0.0, y + rng.uniform(-0.004, 0.004))),
    )


class EventAtlasService:
    """Builds and keeps the atlas (Story 14.55)."""

    def __init__(
        self, session_factory: SessionFactory | None = None, llm: Any | None = None
    ) -> None:
        self._session = session_factory or _default_session_factory
        self._llm = llm

    # ---------------------------------------------------------------- inputs
    async def enabled(self) -> bool:
        from backend.app.core import settings_registry

        return bool(await settings_registry.read("atlas"))

    def llm(self):
        if self._llm is None:
            from backend.app.llm.providers import StepLLMClient

            self._llm = StepLLMClient(
                "provider_atlas_check",
                fallback_keys=(),
                default="claude-code:haiku",
                step="atlas_check",
            )
        return self._llm

    async def load(self) -> dict[int, AtlasRow]:
        from backend.app.db.models import NewsSource

        async with self._session() as session:
            main = set(
                (
                    await session.execute(
                        select(NewsSource.display_name).where(NewsSource.is_main_source)
                    )
                ).scalars()
            )
            main |= set(
                (
                    await session.execute(
                        select(NewsSource.source_id).where(NewsSource.is_main_source)
                    )
                ).scalars()
            )
            rows = (await session.execute(text(_ITEMS_SQL))).mappings().all()
        out: dict[int, AtlasRow] = {}
        for r in rows:
            outlets = sorted(set(r["outlets"] or []))
            title = (r["title"] or "").strip()
            if not (set(outlets) & main) or not title or not is_news(title) or not r["centroid"]:
                continue
            vector = np.asarray(json.loads(r["centroid"]), dtype=np.float32)
            norm = float(np.linalg.norm(vector))
            if not norm:
                continue
            out[r["id"]] = AtlasRow(
                item=AtlasItem(
                    id=r["id"],
                    title=title,
                    headlines=[h for h in (r["headlines"] or []) if h],
                    names=clean_names(r["names"] or []),
                    event_type=r["event_type"],
                    specific=clean_names(r["specific"] or []),
                ),
                slug=r["slug"],
                first_seen_at=r["first_seen_at"],
                outlets=outlets,
                follows_event_id=r["follows_event_id"],
                vector=vector / norm,
                image_url=r["image_url"],
            )
        return out

    # ---------------------------------------------------------------- the LLM
    async def _check_topics(
        self, groups: Sequence[list[int]], rows: Mapping[int, AtlasRow]
    ) -> list[tuple[str, list[int]] | None]:
        """Per group: the LLM's name and the members about its matter, or None (no topic, or an
        answer that failed the check)."""

        from backend.app.llm.atlas_check import TopicCheck, checked_topic, topic_prompt

        sem = asyncio.Semaphore(CHECK_PARALLEL)

        async def one(ms: list[int]):
            async with sem:
                try:
                    result = await self.llm().generate_json(
                        topic_prompt([rows[i].item.title for i in ms]), TopicCheck
                    )
                except (
                    Exception
                ) as exc:  # noqa: BLE001 - the group stays out, asked again at a rebuild
                    logger.warning("atlas_check_failed", size=len(ms), error=str(exc)[:200])
                    return None
            answer = (
                result.payload
                if isinstance(result.payload, TopicCheck)
                else TopicCheck(**dict(result.payload))
            )
            good = checked_topic(answer, len(ms))
            if good is None or good.geen_onderwerp:
                return None
            drop = {ms[n - 1] for n in good.hoort_niet}
            return good.onderwerp, [i for i in ms if i not in drop]

        return list(await asyncio.gather(*(one(ms) for ms in groups)))

    async def _check_join(
        self, name: str, members: list[int], candidates: list[int], rows: Mapping[int, AtlasRow]
    ) -> list[int]:
        from backend.app.llm.atlas_check import JoinCheck, checked_join, join_prompt

        try:
            result = await self.llm().generate_json(
                join_prompt(
                    name,
                    [rows[i].item.title for i in members[-12:] if i in rows],
                    [rows[i].item.title for i in candidates],
                ),
                JoinCheck,
            )
        except Exception as exc:  # noqa: BLE001 - the items stay loose and are asked again
            logger.warning("atlas_join_failed", topic=name, error=str(exc)[:200])
            return []
        answer = (
            result.payload
            if isinstance(result.payload, JoinCheck)
            else JoinCheck(**dict(result.payload))
        )
        numbers = checked_join(answer, len(candidates)) or []
        return [candidates[n - 1] for n in numbers]

    # ---------------------------------------------------------------- build
    async def build(self, *, dry_run: bool = False, relayout: bool = True) -> dict[str, Any]:
        """Make the topics (Stap 0 procedure + the LLM check) and place every item. By hand."""

        started = time.time()
        rows = await self.load()
        items = {i: r.item for i, r in rows.items()}
        vectors = {i: r.vector for i, r in rows.items()}
        graph = build_graph(items.keys(), strict_edges(vectors, items))
        topics = [
            t
            for t in build_topics(graph, items, NameIndex.of(items), seeds=SEEDS)
            if is_shown(t, items)
        ]
        order = {i: rows[i].first_seen_at for i in rows}
        groups = [sorted(t.members, key=order.__getitem__) for t in topics]
        checked = await self._check_topics(groups, rows)
        merged: dict[str, tuple[str, list[int]]] = {}
        for answer in checked:
            if answer:
                name, ms = merged.get(fold(answer[0]), (answer[0], []))
                merged[fold(answer[0])] = (name, ms + answer[1])
        kept = [Topic(set(ms), [name], 1.0) for name, ms in merged.values()]
        kept.sort(key=lambda t: (-len(t.members), min(t.members)))
        areas = build_areas(kept, items, vectors)
        stats = {
            "items": len(rows),
            "candidates": len(topics),
            "topics": len(kept),
            "areas": len(areas),
            "items_in_topic": sum(len(t.members) for t in kept),
        }
        if dry_run:
            stats["names"] = [(t.label[0], len(t.members)) for t in kept]
            stats["seconds"] = round(time.time() - started)
            return stats

        async with self._session() as session:
            old_rows = (
                await session.execute(text("select event_id, topic_id, x, y from event_atlas"))
            ).all()
            next_id = int(
                (
                    await session.execute(text("select coalesce(max(id), 0) + 1 from atlas_topics"))
                ).scalar()
            )
        old_topic = {r[0]: r[1] for r in old_rows if r[1] is not None}
        old_xy = {r[0]: (r[2], r[3]) for r in old_rows}
        topic_ids, next_id = keep_ids(old_topic, [t.members for t in kept], next_id)
        area_ids = list(range(next_id, next_id + len(areas)))
        topic_of = {i: topic_ids[k] for k, t in enumerate(kept) for i in t.members}
        if relayout or not old_xy:
            positions = await asyncio.to_thread(tsne_positions, sorted(rows), vectors)
        else:
            positions = {i: old_xy[i] for i in rows if i in old_xy}
            for i in sorted(rows):
                if i not in positions:
                    positions[i] = place_new(i, vectors, positions)
        positions = pull_to_topics(positions, topic_of)
        await self._write_all(rows, kept, topic_ids, areas, area_ids, topic_of, positions, vectors)
        stats["seconds"] = round(time.time() - started)
        logger.info("atlas_built", **stats)
        return stats

    async def _write_all(
        self, rows, kept, topic_ids, areas, area_ids, topic_of, positions, vectors
    ) -> None:
        from backend.app.db.models import AtlasTopic, EventAtlas

        now = datetime.now(timezone.utc)
        area_of_topic = {
            topic_ids[k]: area_ids[t.area] for k, t in enumerate(kept) if t.area is not None
        }
        topic_rows = self._topic_rows(kept, topic_ids, area_of_topic, positions, vectors, rows, now)
        for a, area in enumerate(areas):
            ms = [i for k in area["topics"] for i in kept[k].members]
            topic_rows.append(
                AtlasTopic(
                    id=area_ids[a],
                    level=1,
                    parent_id=None,
                    label=area["kind"] or " · ".join(area["lead"][:2]),
                    kind=area["kind"],
                    names=area["lead"],
                    item_count=len(ms),
                    first_seen_at=min(rows[i].first_seen_at for i in ms),
                    last_seen_at=max(rows[i].first_seen_at for i in ms),
                    x=float(np.mean([positions[i][0] for i in ms])),
                    y=float(np.mean([positions[i][1] for i in ms])),
                    near=[],
                    stats={},
                    computed_at=now,
                )
            )
        async with self._session() as session:
            await session.execute(delete(EventAtlas))
            await session.execute(delete(AtlasTopic))
            session.add_all(topic_rows)
            session.add_all(
                self._item_row(
                    rows[i], topic_of.get(i), area_of_topic.get(topic_of.get(i)), positions[i], now
                )
                for i in sorted(rows)
            )
            await session.commit()

    @staticmethod
    def _item_row(row: AtlasRow, topic_id, area_id, xy, now):
        from backend.app.db.models import EventAtlas

        return EventAtlas(
            event_id=row.item.id,
            topic_id=topic_id,
            area_id=area_id,
            x=round(float(xy[0]), 5),
            y=round(float(xy[1]), 5),
            title=row.item.title,
            title_fold=fold(row.item.title),
            slug=row.slug,
            first_seen_at=row.first_seen_at,
            outlets=row.outlets,
            outlet_count=len(row.outlets),
            event_type=row.item.event_type,
            follows_event_id=row.follows_event_id,
            image_url=row.image_url,
            computed_at=now,
        )

    @staticmethod
    def _topic_rows(kept, topic_ids, area_of_topic, positions, vectors, rows, now):
        from backend.app.db.models import AtlasTopic

        centres = {topic_ids[k]: topic_vector(t.members, vectors) for k, t in enumerate(kept)}
        out = []
        for k, t in enumerate(kept):
            tid = topic_ids[k]
            ms = sorted(t.members)
            near = []
            if centres[tid] is not None:
                sims = [
                    (float(centres[tid] @ c), other)
                    for other, c in centres.items()
                    if other != tid and c is not None
                ]
                near = [
                    {"id": other, "score": round(s, 3)}
                    for s, other in sorted(sims, reverse=True)[:5]
                ]
            out.append(
                AtlasTopic(
                    id=tid,
                    level=2,
                    parent_id=area_of_topic.get(tid),
                    label=t.label[0],
                    kind=None,
                    names=t.label,
                    item_count=len(ms),
                    first_seen_at=min(rows[i].first_seen_at for i in ms),
                    last_seen_at=max(rows[i].first_seen_at for i in ms),
                    x=float(np.median([positions[i][0] for i in ms])),
                    y=float(np.median([positions[i][1] for i in ms])),
                    near=near,
                    stats={},
                    computed_at=now,
                )
            )
        return out

    # ---------------------------------------------------------------- refresh
    async def refresh(
        self, event_ids: Iterable[int] | None = None, *, dry_run: bool = False
    ) -> dict[str, Any]:
        """New items get a place and, when the LLM agrees, the topic most of their links go to.

        Never moves an item that stands, never changes a topic's members other than adding. Items
        that left (merged) go; titles and outlets that changed are written again. The picture is
        set once, when the item comes: a dead link that was replaced by hand stays replaced."""

        from backend.app.db.models import AtlasTopic, EventAtlas

        if not dry_run and not await self.enabled():
            return {"skipped": "off"}
        rows = await self.load()
        async with self._session() as session:
            stored = {r.event_id: r for r in (await session.execute(select(EventAtlas))).scalars()}
            topics = {
                t.id: t
                for t in (
                    await session.execute(select(AtlasTopic).where(AtlasTopic.level == 2))
                ).scalars()
            }
        if not stored:
            return {"skipped": "not built"}
        wanted = set(event_ids) if event_ids is not None else None
        new = [i for i in rows if i not in stored and (wanted is None or i in wanted)]
        gone = [i for i in stored if i not in rows and (wanted is None or i in wanted)]
        items = {i: r.item for i, r in rows.items()}
        vectors = {i: r.vector for i, r in rows.items()}
        topic_of = {
            i: s.topic_id for i, s in stored.items() if s.topic_id is not None and i in rows
        }
        joined: dict[int, int] = {}
        graph: nx.Graph | None = None
        if new and topics:
            graph = build_graph(items.keys(), strict_edges(vectors, items))
            proposals = attach(graph, topic_of, new)
            by_topic: dict[int, list[int]] = defaultdict(list)
            for i, t in proposals.items():
                by_topic[t].append(i)
            for t, cand in by_topic.items():
                members = sorted(
                    (i for i, tt in topic_of.items() if tt == t),
                    key=lambda i: rows[i].first_seen_at,
                )
                for i in await self._check_join(
                    topics[t].label,
                    members,
                    sorted(cand, key=lambda i: rows[i].first_seen_at),
                    rows,
                ):
                    joined[i] = t
        fresh: list[tuple[str, list[int]]] = []
        if event_ids is None:
            # The daily refresh: loose news of the last weeks that forms a topic of its own
            if graph is None:
                graph = build_graph(items.keys(), strict_edges(vectors, items))
            fresh = await self._new_topics(graph, rows, {**topic_of, **joined}, ask=not dry_run)
        placed = {i: (s.x, s.y) for i, s in stored.items()}
        changed = 0
        stats = {
            "new": len(new),
            "joined": len(joined),
            "gone": len(gone),
            "new_topics": [name for name, _ in fresh],
        }
        if dry_run:
            return stats
        now = datetime.now(timezone.utc)
        async with self._session() as session:
            if gone:
                await session.execute(delete(EventAtlas).where(EventAtlas.event_id.in_(gone)))
            for i in new:
                t = joined.get(i)
                xy = place_new(i, vectors, placed, topic_of, t)
                placed[i] = xy
                area = topics[t].parent_id if t is not None else None
                session.add(self._item_row(rows[i], t, area, xy, now))
            for i, s in stored.items():
                r = rows.get(i)
                if r is None:
                    continue
                if (
                    s.title != r.item.title
                    or s.outlets != r.outlets
                    or s.slug != r.slug
                    or s.follows_event_id != r.follows_event_id
                ):
                    row = await session.get(EventAtlas, i)
                    row.title, row.title_fold, row.slug = r.item.title, fold(r.item.title), r.slug
                    row.outlets, row.outlet_count, row.follows_event_id = (
                        r.outlets,
                        len(r.outlets),
                        r.follows_event_id,
                    )
                    row.computed_at = now
                    changed += 1
            if fresh:
                await self._write_new_topics(session, fresh, rows, vectors, placed, topics, now)
            for t in set(joined.values()):
                topic = await session.get(AtlasTopic, t)
                ms = [i for i, tt in {**topic_of, **joined}.items() if tt == t]
                topic.item_count = len(ms)
                topic.last_seen_at = max(rows[i].first_seen_at for i in ms)
                topic.computed_at = now
            await session.commit()
        stats["changed"] = changed
        if new or gone or joined or fresh:
            logger.info("atlas_refreshed", **stats)
        return stats

    async def _new_topics(
        self,
        graph: nx.Graph,
        rows: Mapping[int, AtlasRow],
        topic_of: Mapping[int, int],
        *,
        ask: bool = True,
    ) -> list[tuple[str, list[int]]]:
        """Loose items of the last ``NEW_TOPIC_DAYS`` days that form a big group of hard news,
        checked and named by the LLM. A group asked once is not asked again (``ATLAS_STATE``)."""

        if not rows:
            return []
        last = max(r.first_seen_at for r in rows.values())
        loose = [
            i
            for i, r in rows.items()
            if i not in topic_of and (last - r.first_seen_at).days <= NEW_TOPIC_DAYS
        ]
        items = {i: r.item for i, r in rows.items()}
        groups = [
            sorted(t.members, key=lambda i: rows[i].first_seen_at)
            for t in new_topics(graph, loose, items, NameIndex.of(items))
            if is_shown(t, items)
        ]
        state = _read_state()
        asked = set(state.get("asked", []))
        todo = [g for g in groups if _group_key(g) not in asked]
        if not todo:
            return []
        if not ask:  # a dry run: the candidates, without the LLM and without noting them
            return [(f"kandidaat van {len(g)} items", g) for g in todo]
        checked = await self._check_topics(todo, rows)
        state["asked"] = sorted(asked | {_group_key(g) for g in todo})[-2000:]
        _write_state(state)
        return [answer for answer in checked if answer]

    async def _write_new_topics(self, session, fresh, rows, vectors, placed, topics, now) -> None:
        from backend.app.db.models import AtlasTopic, EventAtlas

        next_id = int(
            (
                await session.execute(text("select coalesce(max(id), 0) + 1 from atlas_topics"))
            ).scalar()
        )
        centres = {
            t.id: topic_vector(
                [
                    r.event_id
                    for r in (
                        await session.execute(
                            select(EventAtlas.event_id).where(EventAtlas.topic_id == t.id)
                        )
                    ).all()
                ],
                vectors,
            )
            for t in topics.values()
        }
        for name, members in fresh:
            same = next((t for t in topics.values() if fold(t.label) == fold(name)), None)
            centre = topic_vector(members, vectors)
            near = sorted(
                (
                    (float(centre @ c), tid)
                    for tid, c in centres.items()
                    if c is not None and centre is not None
                ),
                reverse=True,
            )[:5]
            if same is not None:
                tid, parent = same.id, same.parent_id
            else:
                tid, next_id = next_id, next_id + 1
                parent = topics[near[0][1]].parent_id if near else None
            xs = [placed[i][0] for i in members if i in placed]
            ys = [placed[i][1] for i in members if i in placed]
            if same is None:
                session.add(
                    AtlasTopic(
                        id=tid,
                        level=2,
                        parent_id=parent,
                        label=name,
                        kind=None,
                        names=[name],
                        item_count=len(members),
                        first_seen_at=min(rows[i].first_seen_at for i in members),
                        last_seen_at=max(rows[i].first_seen_at for i in members),
                        x=float(np.median(xs)) if xs else None,
                        y=float(np.median(ys)) if ys else None,
                        near=[{"id": t, "score": round(sc, 3)} for sc, t in near],
                        stats={},
                        computed_at=now,
                    )
                )
            await session.flush()
            for i in members:
                row = await session.get(EventAtlas, i)
                if row is not None:
                    row.topic_id, row.area_id, row.computed_at = tid, parent, now
            if same is not None:
                topic = await session.get(AtlasTopic, tid)
                count = (
                    await session.execute(
                        text("select count(*) from event_atlas where topic_id = :t"), {"t": tid}
                    )
                ).scalar()
                topic.item_count = int(count or 0)
                topic.last_seen_at = max(rows[i].first_seen_at for i in members)
                topic.computed_at = now

    async def clear(self) -> dict[str, int]:
        from backend.app.db.models import AtlasTopic, EventAtlas

        async with self._session() as session:
            items = (await session.execute(delete(EventAtlas))).rowcount
            topics = (await session.execute(delete(AtlasTopic))).rowcount
            await session.commit()
        return {"items": items or 0, "topics": topics or 0}

    async def status(self) -> dict[str, Any]:
        async with self._session() as session:
            row = (
                await session.execute(
                    text(
                        "select (select count(*) from event_atlas),"
                        " (select count(*) from event_atlas where topic_id is not null),"
                        " (select count(*) from atlas_topics where level = 2),"
                        " (select count(*) from atlas_topics where level = 1),"
                        " (select max(computed_at) from event_atlas)"
                    )
                )
            ).one()
        return {
            "enabled": await self.enabled(),
            "items": row[0],
            "items_in_topic": row[1],
            "topics": row[2],
            "areas": row[3],
            "last_change": row[4].isoformat() if row[4] else None,
        }


_service: EventAtlasService | None = None


def get_event_atlas_service() -> EventAtlasService:
    global _service
    if _service is None:
        _service = EventAtlasService()
    return _service
