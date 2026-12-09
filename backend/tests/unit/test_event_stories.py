"""The story above the news items (Story 14.54): who follows whom, and what a merge carries over."""

from __future__ import annotations

from backend.app.services.event_stories import (
    MAX_MERGE_HOPS,
    StoryItem,
    live_item,
    plan_follow,
    plan_merge,
)


def test_a_new_item_follows_an_item_without_a_story_and_that_item_starts_it() -> None:
    attack = StoryItem(id=10)
    second_attack = StoryItem(id=20)

    updates = plan_follow(second_attack, [attack])

    assert updates == {
        20: {"follows_event_id": 10, "story_id": 10},
        10: {"story_id": 10},
    }


def test_a_new_item_joins_the_story_of_the_item_it_follows() -> None:
    second_attack = StoryItem(id=20, story_id=10, follows_event_id=10)
    threat = StoryItem(id=30)

    assert plan_follow(threat, [second_attack]) == {30: {"follows_event_id": 20, "story_id": 10}}


def test_the_link_goes_through_a_merged_item_to_where_its_articles_went() -> None:
    merged = StoryItem(id=20, merged_into_event_id=21, archived=True)
    merged_again = StoryItem(id=21, merged_into_event_id=22, archived=True)
    live = StoryItem(id=22, story_id=10, follows_event_id=10)
    new = StoryItem(id=30)

    updates = plan_follow(new, [merged, merged_again, live], active_only=True)

    assert updates == {30: {"follows_event_id": 22, "story_id": 10}}


def test_a_chain_of_merges_ends_after_three_steps() -> None:
    chain = [StoryItem(id=n, merged_into_event_id=n + 1) for n in range(1, MAX_MERGE_HOPS + 1)]
    chain.append(StoryItem(id=MAX_MERGE_HOPS + 1))
    assert live_item(chain) == chain[-1]

    too_long = [StoryItem(id=n, merged_into_event_id=n + 1) for n in range(1, MAX_MERGE_HOPS + 2)]
    too_long.append(StoryItem(id=MAX_MERGE_HOPS + 2))
    assert live_item(too_long) is None
    assert plan_follow(StoryItem(id=99), too_long) == {}

    # A chain that does not hang together (a missing item) leads nowhere
    assert live_item([StoryItem(id=1, merged_into_event_id=2), StoryItem(id=3)]) is None


def test_an_item_that_has_a_story_keeps_it() -> None:
    other_story = StoryItem(id=40, story_id=40)
    item = StoryItem(id=50, story_id=7, follows_event_id=7)

    assert plan_follow(item, [other_story]) == {}


def test_an_item_never_follows_itself() -> None:
    item = StoryItem(id=60)

    assert plan_follow(item, [item]) == {}
    # Also not through a merge that ends in it
    assert plan_follow(item, [StoryItem(id=61, merged_into_event_id=60), item]) == {}


def test_only_an_active_item_is_followed_when_asked() -> None:
    archived = StoryItem(id=70, archived=True)

    assert plan_follow(StoryItem(id=71), [archived], active_only=True) == {}
    assert plan_follow(StoryItem(id=71), [archived]) == {
        71: {"follows_event_id": 70, "story_id": 70},
        70: {"story_id": 70},
    }


def test_a_merged_item_points_to_its_target_and_its_followers_follow_the_target() -> None:
    source = StoryItem(id=20, story_id=10, follows_event_id=10)
    target = StoryItem(id=25, story_id=10, follows_event_id=10)
    follower = StoryItem(id=30, story_id=10, follows_event_id=20)

    updates = plan_merge(source, target, [follower])

    assert updates == {20: {"merged_into_event_id": 25}, 30: {"follows_event_id": 25}}


def test_a_target_that_followed_the_merged_item_takes_over_what_it_followed() -> None:
    source = StoryItem(id=20, story_id=10, follows_event_id=10)
    target = StoryItem(id=30, story_id=10, follows_event_id=20)

    updates = plan_merge(source, target, [target])

    assert updates == {20: {"merged_into_event_id": 30}, 30: {"follows_event_id": 10}}


def test_a_target_without_a_story_gets_the_story_of_the_merged_item() -> None:
    source = StoryItem(id=20, story_id=10, follows_event_id=10)
    target = StoryItem(id=25)

    updates = plan_merge(source, target, [])

    assert updates == {
        20: {"merged_into_event_id": 25},
        25: {"story_id": 10, "follows_event_id": 10},
    }


def test_a_target_with_another_story_takes_the_whole_story_of_the_merged_item() -> None:
    root = StoryItem(id=10, story_id=10)
    source = StoryItem(id=20, story_id=10, follows_event_id=10)
    later = StoryItem(id=30, story_id=10, follows_event_id=20)
    target = StoryItem(id=40, story_id=35, follows_event_id=35)

    updates = plan_merge(source, target, [root, later])

    assert updates == {
        20: {"merged_into_event_id": 40, "story_id": 35},
        30: {"follows_event_id": 40, "story_id": 35},
        10: {"story_id": 35},
    }


def test_a_merge_without_stories_only_points_the_item_to_its_target() -> None:
    assert plan_merge(StoryItem(id=1), StoryItem(id=2), []) == {1: {"merged_into_event_id": 2}}
    assert plan_merge(StoryItem(id=1), StoryItem(id=1), []) == {}
