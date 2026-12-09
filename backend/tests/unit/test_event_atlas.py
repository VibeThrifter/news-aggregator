"""Atlas van het nieuws (Story 14.55): the pure topic functions."""

import numpy as np

from backend.app.services.event_atlas import (
    AtlasItem,
    NameIndex,
    attach,
    build_areas,
    build_graph,
    build_topics,
    clean_names,
    consensus_groups,
    fold,
    is_news,
    keep_ids,
    matched_share,
    name_coverage,
    name_topic,
    new_topics,
)


def _clique(start: int, n: int, weight: float = 0.6) -> list[tuple[int, int, float]]:
    return [(a, b, weight) for a in range(start, start + n) for b in range(a + 1, start + n)]


def _items() -> dict[int, AtlasItem]:
    items = {}
    for i in range(10):
        items[i] = AtlasItem(
            i,
            f"Oekraïne meldt aanval op Kyiv nummer {i}",
            names=["Oekraïne", "Zelensky"],
            event_type="international",
        )
    for i in range(10, 20):
        items[i] = AtlasItem(
            i, f"Ajax wint van PSV in de Eredivisie ronde {i}", names=["Ajax"], event_type="sports"
        )
    return items


def _graph():
    edges = _clique(0, 10) + _clique(10, 10) + [(0, 10, 0.31)]
    return build_graph(range(20), edges)


def test_fold_and_is_news():
    assert fold("Oekraïne") == "oekraine"
    assert not is_news("Daghoroscoop: wat brengt jouw sterrenbeeld")
    assert not is_news("Wekdienst 17/10: Zelensky weer naar Witte Huis")
    assert is_news("Kabinet valt over asielwet")


def test_clean_names_drops_debris():
    names = clean_names(
        [
            "Nederland",
            "onCarrie ten Napel",
            "verification This",
            "NOS Nieuws•",
            "Direct",
            "Zelensky",
            "Zelensky",
            "VVD",
        ]
    )
    assert names == ["Zelensky", "VVD"]


def test_build_graph_keeps_strongest_weight_and_ignores_unknown():
    graph = build_graph([1, 2], [(1, 2, 0.3), (2, 1, 0.5), (1, 3, 0.9), (1, 1, 0.9)])
    assert graph[1][2]["weight"] == 0.5
    assert graph.number_of_edges() == 1


def test_consensus_finds_the_two_cliques():
    groups = consensus_groups(_graph(), seeds=range(6))
    assert sorted(sorted(g) for g in groups) == [list(range(10)), list(range(10, 20))]


def test_build_topics_names_cover_their_items():
    items = _items()
    topics = build_topics(_graph(), items, NameIndex.of(items), seeds=tuple(range(4)))
    assert len(topics) == 2
    for topic in topics:
        assert topic.coverage >= 0.5
        assert topic.label
    labels = {fold(" ".join(t.label)) for t in topics}
    assert any("oekraine" in label or "zelensky" in label for label in labels)
    assert any("ajax" in label for label in labels)


def test_name_coverage():
    items = _items()
    assert name_coverage(["Ajax"], list(range(10, 20)), items) == 1.0
    assert name_coverage(["Ajax"], list(range(10)), items) == 0.0
    assert name_coverage([], [1], items) == 0.0


def test_name_topic_prefers_distinctive_tokens():
    items = _items()
    label = name_topic(list(range(10, 20)), items, NameIndex.of(items))
    assert "Ajax" in label


def test_attach_joins_by_majority_and_support_and_never_moves_existing():
    graph = _graph()
    graph.add_edge(20, 1, weight=0.5)
    graph.add_edge(20, 2, weight=0.5)
    graph.add_edge(20, 11, weight=0.3)
    graph.add_edge(21, 3, weight=0.5)  # one link: too little support
    graph.add_edge(22, 20, weight=0.5)  # joins in the second round, through 20
    graph.add_edge(22, 4, weight=0.5)
    topic_of = {i: 0 for i in range(10)} | {i: 1 for i in range(10, 20)}
    added = attach(graph, topic_of, [20, 21, 22, 5])
    assert added == {20: 0, 22: 0}


def test_attach_needs_a_clear_majority():
    graph = _graph()
    for j in (1, 2, 11, 12):
        graph.add_edge(30, j, weight=0.5)
    topic_of = {i: 0 for i in range(10)} | {i: 1 for i in range(10, 20)}
    assert attach(graph, topic_of, [30]) == {30: 0} or attach(graph, topic_of, [30]) == {30: 1}
    assert attach(graph, topic_of, [30], share=0.6) == {}


def test_new_topics_from_loose_items():
    items = _items()
    for i in range(40, 48):
        items[i] = AtlasItem(
            i, f"Vogelgriep op pluimveebedrijf in Barneveld {i}", names=["Barneveld"]
        )
    graph = build_graph(items.keys(), _clique(0, 10) + _clique(10, 10) + _clique(40, 8))
    fresh = new_topics(graph, range(40, 48), items, NameIndex.of(items))
    assert len(fresh) == 1 and fresh[0].members == set(range(40, 48))


def test_build_areas_groups_close_topics():
    items = _items()
    topics = build_topics(_graph(), items, NameIndex.of(items), seeds=tuple(range(4)))
    rng = np.random.default_rng(1)
    base_a, base_b = rng.normal(size=8), rng.normal(size=8)
    vectors = {i: base_a + rng.normal(scale=0.01, size=8) for i in range(10)}
    vectors |= {i: base_b + rng.normal(scale=0.01, size=8) for i in range(10, 20)}
    areas = build_areas(topics, items, vectors, distance=0.35)
    assert len(areas) == 2
    kinds = {a["kind"] for a in areas}
    assert kinds == {"Buitenland", "Sport"}
    assert all(t.area is not None for t in topics)


def test_keep_ids_follows_the_majority_and_gives_new_numbers():
    old = {i: 7 for i in range(10)} | {i: 9 for i in range(10, 14)}
    ids, nxt = keep_ids(old, [set(range(8)), set(range(8, 14)), {50, 51}], next_id=20)
    assert ids[0] == 7
    assert ids[1] == 9  # 4 of 6 came from 9
    assert ids[2] == 20 and nxt == 21


def test_keep_ids_never_gives_one_number_twice():
    old = {i: 3 for i in range(10)}
    ids, _ = keep_ids(old, [set(range(6)), set(range(6, 10))], next_id=4)
    assert ids == [3, 4]


def test_matched_share():
    a = {1: 0, 2: 0, 3: 1, 4: 1}
    assert matched_share(a, {1: 5, 2: 5, 3: 6, 4: 6}) == 1.0
    assert matched_share(a, {1: 5, 2: 6, 3: 6, 4: 6}) == 0.75
    assert matched_share(a, {}) == 0.0


def test_strict_edges_need_text_and_a_rare_shared_name():
    from backend.app.services.event_atlas import strict_edges

    rng = np.random.default_rng(3)
    base = rng.normal(size=16)
    vectors = {i: base + rng.normal(scale=0.05, size=16) for i in range(4)}
    vectors |= {i: rng.normal(size=16) for i in range(4, 200)}
    items = {i: AtlasItem(i, f"titel {i}", specific=[f"Naam{i}"]) for i in range(200)}
    for i in (0, 1):
        items[i].specific = ["Floradorp"]
    items[2].specific = ["Trump"]
    items[3].specific = ["Trump"]
    for i in range(4, 200, 20):  # Trump in many items: too common to tie two items
        items[i].specific = ["Trump"]
    edges = strict_edges(vectors, items, k=5, min_cos=0.6, min_idf=2.0, max_name_share=0.04)
    pairs = {(a, b) for a, b, _ in edges}
    assert (0, 1) in pairs
    assert (2, 3) not in pairs
    assert all(a < 4 and b < 4 for a, b in pairs)


def test_is_shown_only_big_hard_news():
    from backend.app.services.event_atlas import Topic, is_shown

    items = {i: AtlasItem(i, "x", event_type="politics" if i < 20 else "sports") for i in range(40)}
    assert is_shown(Topic(set(range(12)), ["a"], 1.0), items)
    assert not is_shown(Topic(set(range(5)), ["a"], 1.0), items)
    assert not is_shown(Topic(set(range(20, 35)), ["a"], 1.0), items)


def test_pull_to_topics_keeps_a_topic_together_and_leaves_loose_items():
    from backend.app.services.event_atlas import pull_to_topics

    positions = {i: (0.5 + 0.001 * i, 0.5) for i in range(9)} | {9: (0.95, 0.95), 10: (0.1, 0.1)}
    topic_of = {i: 1 for i in range(10)}
    pulled = pull_to_topics(positions, topic_of)
    assert pulled[9][0] < 0.6 and pulled[9][1] < 0.6
    assert pulled[10] == (0.1, 0.1)
    assert pulled[3] == positions[3]


def test_place_new_lies_among_its_nearest_and_never_moves_others():
    from backend.app.services.event_atlas import place_new

    vectors = {1: np.array([1.0, 0.0]), 2: np.array([0.99, 0.14]), 3: np.array([0.0, 1.0]), 9: np.array([1.0, 0.05])}
    placed = {1: (0.2, 0.2), 2: (0.22, 0.2), 3: (0.8, 0.8)}
    x, y = place_new(9, vectors, placed, k=2)
    assert abs(x - 0.21) < 0.01 and abs(y - 0.2) < 0.01
    assert placed == {1: (0.2, 0.2), 2: (0.22, 0.2), 3: (0.8, 0.8)}
    # with a topic: only its own items count
    x, y = place_new(9, vectors, placed, topic_of={3: 5}, topic=5, k=2)
    assert abs(x - 0.8) < 0.01
    assert place_new(42, vectors, placed) == (0.5, 0.5)


def test_scaled_fits_in_the_unit_square():
    from backend.app.services.event_atlas import _scaled

    out = _scaled({1: (-10.0, 0.0), 2: (10.0, 5.0), 3: (0.0, -5.0)})
    xs = [p[0] for p in out.values()]
    ys = [p[1] for p in out.values()]
    assert min(xs) >= 0 and max(xs) <= 1 and min(ys) >= 0 and max(ys) <= 1
    assert _scaled({}) == {}
