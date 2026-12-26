import copy

import pytest

from obc.engine import content, minors
from obc.engine.content import ContentError, build_start_state, load_json, load_rules
from obc.engine.diplomacy import declare_war, start_war
from obc.engine.minors import month_end_minors

CENTRAL = ["germany", "austria"]


def game(date):
    s = build_start_state("britain", 1)
    s.phase, s.date = "war", date
    return s


def occupy(state, owner, by, count=20):
    places = sorted(p for p, t in state.tiles.items() if t.owner == owner and t.controller == owner)
    for place in places[:count]:
        state.tiles[place].controller = by


def joined(state, country):
    return (state.countries[country].at_war_with, state.countries[country].allies)


def test_minor_rules_content_valid():
    build_start_state("germany", 1)  # the loader checks each rule
    rules = load_json("minors.json")["rules"]
    assert {r["country"] for r in rules} == {"belgium", "serbia", "bulgaria", "romania", "greece"}


@pytest.mark.parametrize("change", [
    {"country": "narnia"},
    {"country": "france"},
    {"when": {"phase_of_moon": {}}},
    {"when": {"date_at_least": {"date": "soon"}}},
    {"when": {"date_at_least": {}}},
    {"when": {"at_war_with": {"country": "narnia"}}},
    {"when": {"side_advancing_in": {"side": ["narnia"], "against": ["serbia"]}}},
    {"then": {"explode": {}}},
    {"then": {"join": {"allies": []}}},
    {"sources": []},
    {"review": "maybe"},
])
def test_bad_minor_rules_are_rejected(monkeypatch, change):
    data = copy.deepcopy(load_json("minors.json"))
    data["rules"][0].update(change)
    monkeypatch.setattr(content, "load_json",
                        lambda name: data if name == "minors.json" else load_json(name))
    with pytest.raises(ContentError, match="minors.json"):
        build_start_state("germany", 1)


def test_nothing_happens_at_the_start():
    s = game("1914-08")
    assert month_end_minors(s) == []


def test_serbia_fights_austria_if_attacked():
    s = game("1914-08")
    declare_war(s, "austria", "serbia")
    events = month_end_minors(s)
    assert s.countries["serbia"].at_war_with == {"austria"}
    assert [e.kind for e in events] == ["minor_news"]


def advance(state):
    declare_war(state, "germany", "russia")
    declare_war(state, "austria", "serbia")
    occupy(state, "serbia", "austria")


def test_bulgaria_joins_the_central_powers_when_they_advance_in_late_1915():
    early = game("1915-09")
    advance(early)
    month_end_minors(early)
    assert not early.countries["bulgaria"].at_war_with

    s = game("1915-10")
    advance(s)
    events = month_end_minors(s)
    enemies, allies = joined(s, "bulgaria")
    assert {"serbia", "russia", "france"} <= enemies
    assert allies == set(CENTRAL)
    assert "bulgaria" in s.countries["germany"].allies
    assert "minor_joins" in [e.kind for e in events]
    assert month_end_minors(s) == []


def test_bulgaria_waits_while_the_central_powers_are_not_advancing():
    s = game("1916-01")
    declare_war(s, "austria", "serbia")
    month_end_minors(s)
    assert not s.countries["bulgaria"].at_war_with


def test_romania_joins_the_entente_while_russia_advances_on_austria():
    s = game("1916-08")
    declare_war(s, "austria", "russia")
    month_end_minors(s)
    assert not s.countries["romania"].at_war_with
    occupy(s, "austria", "russia")
    month_end_minors(s)
    enemies, allies = joined(s, "romania")
    assert "austria" in enemies and {"russia", "france"} <= allies


def test_greece_joins_the_entente_in_mid_1917():
    s = game("1917-05")
    declare_war(s, "germany", "france")
    month_end_minors(s)
    assert not s.countries["greece"].at_war_with
    s.date = "1917-06"
    month_end_minors(s)
    enemies, allies = joined(s, "greece")
    assert "germany" in enemies and "france" in allies


def test_an_invaded_minor_does_not_change_sides():
    s = game("1917-06")
    declare_war(s, "france", "greece")
    declare_war(s, "germany", "france")
    month_end_minors(s)
    assert s.countries["greece"].at_war_with == {"france"}


def test_britain_invading_belgium_loses_american_trust_but_is_not_outraged():
    s = game("1914-08")
    standing = s.countries["usa"].trust["britain"]
    declare_war(s, "britain", "belgium")
    [event] = month_end_minors(s)
    assert s.countries["usa"].trust["britain"] == (
        standing - load_rules()["diplomacy"]["belgium_usa_standing"])
    assert s.crisis["british_pressure"] == 0
    assert event.data["invaders"] == ["britain"]
    assert "Britain" not in event.text and "United States" in event.text


def test_a_joining_minor_does_not_fight_its_own_partners():
    s = game("1917-06")
    declare_war(s, "france", "britain")
    declare_war(s, "germany", "france")
    month_end_minors(s)
    assert s.countries["greece"].at_war_with == {"germany"}


def test_a_joining_minor_does_not_ally_with_partners_who_fight_each_other():
    for former_ally, joined in ((None, "germany"), ("austria", "austria")):
        s = game("1915-10")
        for nation in s.countries.values():
            nation.allies.clear()
        if former_ally:
            s.countries["bulgaria"].allies.add(former_ally)
            s.countries[former_ally].allies.add("bulgaria")
        for enemy in ("france", "austria"):
            start_war(s, "germany", enemy)
        start_war(s, "austria", "russia")
        minors._join(s, "bulgaria", ["germany", "austria"])
        bulgaria = s.countries["bulgaria"]
        assert bulgaria.allies == {joined}
        assert not {"germany", "austria"} & bulgaria.at_war_with


def test_a_joining_minor_ends_an_alliance_with_an_enemy_of_its_partners():
    s = game("1917-06")
    for one, other in (("greece", "germany"), ("germany", "greece")):
        s.countries[one].allies.add(other)
    declare_war(s, "germany", "france")
    month_end_minors(s)
    assert "germany" in s.countries["greece"].at_war_with
    assert "germany" not in s.countries["greece"].allies
    assert "greece" not in s.countries["germany"].allies


def test_an_invaded_neutral_is_named_as_in_any_sentence():
    s = game("1914-08")
    start_war(s, "germany", "belgium")
    s.countries["belgium"].name = "Belgian Empire"
    [event] = [e for e in month_end_minors(s) if e.kind == "outrage"]
    assert event.text.startswith("The invasion of the Belgian Empire, a neutral country, has")
