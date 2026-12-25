"""What everyone reads of the war at the end of a month."""

import re

from obc.engine.actions import Attack, Move, apply_action
from obc.engine.content import load_rules
from obc.engine.hexgrid import offset_to_axial as at
from obc.engine.news import month_end_news
from obc.engine.state import Event, in_text
from tests.helpers import tiny_state, war_start

HEAVY = load_rules()["news"]["heavy_fighting"]
VERY_HEAVY = load_rules()["news"]["very_heavy_fighting"]


def west(**kwargs):
    """Metz (German) and Reims (French) on a strip of plain, at war."""
    return tiny_state(["pppppppp"], ["GGGGFFFF"], [("g", "germany", 3, 0), ("f", "france", 4, 0)],
                      cities=[("metz", 2, 0), ("reims", 5, 0)], war=[("germany", "france")], **kwargs)


def battle(state, attacker, defender, col, *, lost=10, took=False, turn=None):
    state.events.append(Event("battle", turn or state.turn, [attacker, defender], "Private.", {
        "attacker": attacker, "defender": defender, "target": list(at(col, 0)),
        "attacker_loss": lost, "defender_loss": lost, "took_hex": took}))


def lines(state):
    return [e.text for e in month_end_news(state) if e.kind == "war_news"]


def test_a_country_is_named_with_its_article_in_a_sentence():
    assert in_text("Germany") == "Germany"
    assert in_text("Ottoman Empire") == "the Ottoman Empire"
    assert in_text("United States", True) == "The United States"
    s = war_start("ottoman", 1)
    assert s.countries["ottoman"].in_text(True) == "The Ottoman Empire"


def test_one_public_line_for_each_pair_that_fought():
    s = west()
    battle(s, "germany", "france", 4)
    battle(s, "germany", "france", 5)
    battle(s, "russia", "austria", 2)
    events = [e for e in month_end_news(s) if e.kind == "war_news"]
    assert [e.visible_to for e in events] == [["*"], ["*"]]
    assert [e.data for e in events] == [{"countries": ["germany", "france"]},
                                        {"countries": ["russia", "austria"]}]
    assert events[0].text.startswith("Germany attacked France near Reims")


def test_battles_of_other_months_are_old_news():
    s = west()
    battle(s, "germany", "france", 4, turn=s.turn + 1)
    assert lines(s) == []


def test_the_line_weighs_the_fighting_in_words_and_gives_no_number():
    texts = []
    for lost in (HEAVY // 2 - 1, HEAVY // 2 + 1, VERY_HEAVY // 2 + 1):
        s = west()
        battle(s, "germany", "france", 4, lost=lost)
        texts += lines(s)
    assert texts == [
        "Germany attacked France near Reims; limited fighting, little ground changed hands.",
        "Germany attacked France near Reims; heavy fighting, little ground changed hands.",
        "Germany attacked France near Reims; very heavy fighting, little ground changed hands."]
    assert not any(re.search(r"\d", text) for text in texts)


def test_a_city_that_was_taken_is_named():
    s = west()
    s.units["f"].strength = 1
    s.units["g2"] = s.units["g"].__class__(**{**vars(s.units["g"]), "id": "g2", "hex": at(2, 0)})
    apply_action(s, "germany", Attack("g", at(4, 0), "all_out"))
    s.units["g"].moves_left = 1
    s.units["g"].has_moved = False
    apply_action(s, "germany", Move("g", at(5, 0)))
    assert lines(s) == ["Germany attacked France near Reims and took Reims."]


def test_ground_won_is_told_without_saying_where_the_armies_are():
    s = west()
    battle(s, "germany", "france", 4, took=True)
    assert lines(s) == ["Germany attacked France near Reims and gained some ground in "
                        "limited fighting."]


def test_two_that_attacked_each_other_share_a_line():
    s = west()
    battle(s, "germany", "france", 4)
    battle(s, "france", "germany", 2)
    battle(s, "france", "germany", 2)
    assert lines(s) == ["France and Germany attacked each other near Metz and Reims; "
                        "heavy fighting, little ground changed hands."]


def test_a_country_that_has_stopped_fighting_everyone_is_news_once():
    s = west()
    for country in s.countries.values():
        country.fighting_at_month_start = bool(country.at_war_with)
    s.stop_fighting("germany", "france")
    left = [e for e in month_end_news(s) if e.kind == "left_war"]
    assert [e.text for e in left] == ["Germany is no longer fighting anyone.",
                                      "France is no longer fighting anyone."]
    assert all(e.visible_to == ["*"] and e.data.keys() == {"country"} for e in left)
    for country in s.countries.values():
        country.fighting_at_month_start = bool(country.at_war_with)
    assert month_end_news(s) == []


def test_a_revolution_has_said_already_that_the_fighting_stopped():
    s = west()
    s.countries["france"].fighting_at_month_start = True
    s.stop_fighting("germany", "france", revolution_in="france")
    s.events.append(Event("revolution", s.turn, ["*"], "Revolution.", {"country": "france"}))
    assert month_end_news(s) == []
