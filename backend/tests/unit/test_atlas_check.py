"""Atlas (Story 14.55): the check of the LLM's verdict on a topic."""

from backend.app.llm.atlas_check import (
    JoinCheck,
    TopicCheck,
    checked_join,
    checked_topic,
    join_prompt,
    topic_prompt,
)


def test_prompts_number_the_titles():
    prompt = topic_prompt(["Brand in skibar", "Slachtoffers geïdentificeerd"])
    assert "1. Brand in skibar" in prompt and "2. Slachtoffers" in prompt
    assert "hoort_niet" in prompt
    join = join_prompt("Brand in Crans-Montana", ["Brand in skibar"], ["Eigenaar opgepakt"])
    assert "1. Eigenaar opgepakt" in join and "Brand in Crans-Montana" in join


def test_checked_topic_accepts_a_good_answer():
    good = checked_topic(TopicCheck(onderwerp="Brand  in Crans-Montana", hoort_niet=[3, 3, 1]), 10)
    assert good.onderwerp == "Brand in Crans-Montana" and good.hoort_niet == [1, 3]
    assert not good.geen_onderwerp


def test_checked_topic_rejects_bad_numbers_and_names():
    assert checked_topic(TopicCheck(onderwerp="Iets", hoort_niet=[11]), 10) is None
    assert checked_topic(TopicCheck(onderwerp="", hoort_niet=[]), 10) is None
    assert (
        checked_topic(
            TopicCheck(onderwerp="een veel te lange naam voor een onderwerp hier", hoort_niet=[]),
            10,
        )
        is None
    )


def test_checked_topic_fewer_than_five_left_is_no_topic():
    answer = checked_topic(TopicCheck(onderwerp="Mengsel", hoort_niet=[1, 2, 3, 4, 5, 6]), 10)
    assert answer.geen_onderwerp
    core = checked_topic(TopicCheck(onderwerp="Kern", hoort_niet=list(range(1, 11))), 15)
    assert not core.geen_onderwerp and len(core.hoort_niet) == 10
    assert checked_topic(TopicCheck(geen_onderwerp=True), 10).geen_onderwerp


def test_checked_join():
    assert checked_join(JoinCheck(hoort_erbij=[2, 1, 2]), 3) == [1, 2]
    assert checked_join(JoinCheck(hoort_erbij=[4]), 3) is None
    assert checked_join(JoinCheck(), 3) == []
