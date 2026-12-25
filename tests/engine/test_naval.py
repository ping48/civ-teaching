import subprocess
import sys

import pytest

from obc.engine import economy, movement, naval
from obc.engine.actions import AnswerDecision, SetPolicy, apply_action
from obc.engine.content import build_start_state, load_json, load_rules
from obc.engine.diplomacy import start_war
from obc.engine.hexgrid import distance
from obc.engine.homefront import offer_decisions
from obc.engine.naval import food_modifier, month_end_naval
from obc.engine.state import GameState

RULES = load_rules()["naval"]
CENTRAL = ["germany", "austria", "ottoman"]


def war_state(*, blockade="off", submarines="none"):
    """The start map with the war of the real 1914-16 alliances."""
    state = build_start_state("germany", 1)
    for a in CENTRAL:
        for b in ("britain", "france", "russia"):
            start_war(state, a, b)
    state.countries["britain"].policies["blockade"] = blockade
    state.countries["germany"].policies["submarines"] = submarines
    state.turn = 1
    return state


def run(state, months, countries=()):
    """Month ends of the economy (for these countries) and of the war at sea."""
    events = []
    for _ in range(months):
        for cid in countries:
            economy.month_end_economy(state, cid)
        events += month_end_naval(state)
        state.turn += 1
    return events


def test_importing_any_engine_module_wires_the_war_at_sea_into_the_economy():
    for module in ("economy", "actions", "state", "naval"):
        code = (f"import obc.engine.{module}; from obc.engine import economy, naval; "
                "assert economy.food_modifier_hook is naval.food_modifier; "
                "assert economy.industry_modifier_hook is naval.industry_modifier")
        subprocess.run([sys.executable, "-c", code], check=True)


def test_blockade_starves_central_powers_over_time_not_britain():
    blockaded, open_seas = war_state(blockade="on"), war_state()
    first = food_modifier(blockaded, "germany")
    assert first < 0
    countries = [*CENTRAL, "britain", "france"]
    run(blockaded, 30, countries)
    run(open_seas, 30, countries)
    assert food_modifier(blockaded, "germany") < first  # it deepens
    for cid in CENTRAL:
        assert blockaded.countries[cid].food < 40 < open_seas.countries[cid].food, cid
    for cid in ("britain", "france", "italy"):
        assert food_modifier(blockaded, cid) == 0
        assert blockaded.countries[cid].food == open_seas.countries[cid].food


def farms(country):
    return load_json("countries.json")["countries"][country]["farm_base"]


@pytest.mark.parametrize("country", [*CENTRAL, "bulgaria"])
def test_blockade_takes_a_share_of_the_harvest_and_never_all_of_it(country):
    state = war_state(blockade="on")
    if country == "bulgaria":
        start_war(state, "bulgaria", "britain")
    run(state, 100)
    assert RULES["blockade_share_max"] < 1
    assert food_modifier(state, country) == -round(farms(country) * RULES["blockade_share_max"])
    assert -food_modifier(state, country) < farms(country)


def test_blockade_ends_with_the_policy():
    state = war_state(blockade="on")
    run(state, 100)
    state.countries["britain"].policies["blockade"] = "off"
    run(state, 1)
    assert food_modifier(state, "germany") == 0
    assert state.countries["germany"].blockaded_months == 0


@pytest.mark.parametrize("cares", [True, False])
def test_a_germany_that_puts_food_first_does_not_starve_in_1917(cares):
    """With the real numbers, a full army in the field and no luck: the blockade is hard,
    but not a sentence. Without that care the food runs out."""
    state = war_state(blockade="on")
    run(state, 17)  # to the end of 1915
    germany = state.countries["germany"]
    berlin = state.cities["berlin"].hex
    while sum(u.owner == "germany" for u in state.units.values()) < 17:
        economy.raise_unit(state, "germany", "army",
                           economy.nearest_free_hex(state, "germany", berlin))
    germany.food, lowest = 50, 50
    if cares:
        germany.policies["rationing"] = "strict"
        germany.research_done = {"railway_logistics", "rationing_administration"}
    for city in state.cities.values():
        if city.controller == "germany":
            city.queue = ["food" if cares else "munitions"]
    for _ in range(24):
        run(state, 1, ["germany"])
        lowest = min(lowest, germany.food)
    assert lowest > 0 if cares else lowest == 0


@pytest.mark.parametrize("country", CENTRAL)
def test_rationing_administration_eases_the_blockade_a_little_and_convoys_do_not(country):
    state = war_state(blockade="on")
    run(state, 100)
    full = food_modifier(state, country)
    state.countries[country].research_done = {"convoy_system"}
    assert food_modifier(state, country) == full
    state.countries[country].research_done = {"rationing_administration"}
    assert full < food_modifier(state, country) <= 0.7 * full


def test_blockade_news_comes_when_it_begins_and_deepens():
    state = war_state(blockade="on")
    events = run(state, RULES["blockade_deepens_every"] + 1)
    assert len([e for e in events if e.visible_to == ["germany", "britain"]]) == 2
    assert all(e.kind == "blockade" and e.text.endswith(".") for e in events)


def test_submarines_cut_british_food_and_industry_more_when_unrestricted():
    states = [war_state(submarines=p) for p in ("none", "restricted", "unrestricted")]
    food = [food_modifier(s, "britain") for s in states]
    industry = [economy.industry_of(s, "britain") for s in states]
    assert 0 == food[0] > food[1] > food[2]
    assert industry[0] > industry[1] > industry[2]
    assert economy.industry_of(states[2], "france") == economy.industry_of(states[0], "france")
    states[2].countries["germany"].at_war_with.remove("britain")
    assert food_modifier(states[2], "britain") == 0


def test_submarine_doctrine_makes_submarines_more_dangerous():
    state = war_state(submarines="unrestricted")
    before = food_modifier(state, "britain")
    state.countries["germany"].research_done = {"unrestricted_submarine_doctrine"}
    assert food_modifier(state, "britain") < before


def test_convoys_blunt_submarines():
    state = war_state(submarines="unrestricted")
    food, industry = food_modifier(state, "britain"), naval.industry_modifier(state, "britain")
    state.countries["britain"].research_done = {"convoy_system"}
    assert food_modifier(state, "britain") == round(food * 0.4)
    assert naval.industry_modifier(state, "britain") == pytest.approx(industry * 0.4)


def test_submarine_research_helps_only_the_side_it_is_for():
    state = war_state(submarines="unrestricted")
    food = food_modifier(state, "britain")
    state.countries["germany"].research_done = {"convoy_system"}
    assert food_modifier(state, "britain") == food  # German convoys do not hold back U-boats
    state.countries["britain"].research_done = {"unrestricted_submarine_doctrine",
                                                "rationing_administration"}
    assert food_modifier(state, "britain") == food


def test_us_entry_rises_with_submarine_warfare():
    calm, restricted, unrestricted = (
        war_state(submarines=p) for p in ("none", "restricted", "unrestricted"))
    for state in (calm, restricted, unrestricted):
        run(state, 1)
    some, more = (RULES["submarines"][p]["us_entry"] for p in ("restricted", "unrestricted"))
    shock = RULES["us_entry_first_unrestricted"]
    assert 0 < some < more < shock
    assert [s.us_entry for s in (calm, restricted, unrestricted)] == [0, some, more + shock]
    unrestricted.countries["germany"].policies["submarines"] = "restricted"
    run(unrestricted, 1)
    unrestricted.countries["germany"].policies["submarines"] = "unrestricted"
    run(unrestricted, 1)
    assert unrestricted.us_entry == shock + some + 2 * more  # the first shock comes only once


def test_unrestricted_submarines_cost_the_same_by_policy_and_by_decision():
    by_policy, by_decision = war_state(submarines="restricted"), war_state(submarines="restricted")
    by_policy.phase = by_decision.phase = "war"
    apply_action(by_policy, "germany", SetPolicy("submarines", "unrestricted"))
    by_decision.date = "1917-01"
    offer_decisions(by_decision, "germany")
    apply_action(by_decision, "germany",
                 AnswerDecision("germany_unrestricted_submarines", "unrestricted"))
    for state in (by_policy, by_decision):
        assert state.countries["germany"].policies["submarines"] == "unrestricted"
        run(state, 1)
    assert by_policy.us_entry == by_decision.us_entry > 0


def test_unrestricted_submarines_bring_in_america_within_about_a_year():
    state = war_state(submarines="unrestricted")
    months = 0
    while "germany" not in state.countries["usa"].at_war_with:
        events = run(state, 1)
        months += 1
        assert months <= 14
    assert months >= 9
    [joined] = [e for e in events if e.kind == "us_joined"]
    assert joined.visible_to == ["*"]
    usa = state.countries["usa"]
    assert usa.at_war_with == {"germany"} and usa.belligerent
    assert "usa" in state.countries["germany"].at_war_with
    assert GameState.from_dict(state.to_dict()) == state


def joined_state():
    state = war_state()
    state.us_entry = 100
    run(state, 1)
    assert "germany" in state.countries["usa"].at_war_with
    return state


def americans(state):
    return [u for u in state.units.values() if u.owner == "usa"]


def test_american_armies_land_in_france_from_six_months_after_joining():
    state = joined_state()
    run(state, 5)
    assert americans(state) == []
    [event] = run(state, 1)
    [army] = americans(state)
    assert event.kind == "us_army_landed"
    port = state.cities[event.data["city"]]
    assert port.port and port.controller == "france"
    assert army.hex == port.hex  # Brest was free
    run(state, 2)
    assert len({u.hex for u in americans(state)}) == 3
    assert max(distance(u.hex, port.hex) for u in americans(state)) <= 2
    movement.refresh_supply(state)
    assert all(u.supplied for u in americans(state))  # their home is over the sea


def test_american_armies_need_a_friendly_port_on_the_continent():
    state = joined_state()
    for city in state.cities.values():
        if city.controller == "france":
            city.controller = state.tiles[city.hex].controller = "germany"
    run(state, 6)
    assert americans(state) == []  # British ports at home are not on the continent

    calais = state.cities["calais"]
    calais.controller = state.tiles[calais.hex].controller = "britain"
    run(state, 1)
    assert [u.hex for u in americans(state)] == [calais.hex]


def test_america_does_not_rejoin_after_a_ceasefire():
    state = joined_state()
    usa = state.countries["usa"]
    state.stop_fighting("usa", "germany")
    run(state, 10)
    assert usa.at_war_with == set() and americans(state) == []


def test_american_armies_come_too_when_germany_declares_the_war():
    state = war_state()
    start_war(state, "germany", "usa")
    events = run(state, 1 + RULES["us_army_delay"])
    assert [e.kind for e in events] == ["us_army_landed"]
    state.us_entry = 100
    assert "us_joined" not in [e.kind for e in run(state, 1)]  # it is in the war already


def test_america_joining_ends_its_alliance_and_ceasefire_with_germany():
    state = war_state()
    usa, germany = state.countries["usa"], state.countries["germany"]
    for one, other in ((usa, germany), (germany, usa)):
        one.allies.add(other.id)
        one.ceasefires.add(other.id)
    state.us_entry = 100
    run(state, 1)
    assert usa.at_war_with == {"germany"} and germany.belligerent and usa.has_fought
    assert not usa.allies | usa.ceasefires and "usa" not in germany.allies | germany.ceasefires


def test_no_american_army_lands_in_a_country_that_has_left_the_war():
    state = joined_state()
    for enemy in CENTRAL:
        state.stop_fighting("france", enemy)
    run(state, 8)
    assert americans(state) == []


def test_the_months_news_is_returned_and_not_logged():
    state = war_state(blockade="on", submarines="unrestricted")
    assert run(state, 1) and state.events == []


def test_submarine_news_is_a_plain_sentence():
    [event, *_] = run(war_state(submarines="unrestricted"), 1)
    assert event.visible_to == ["britain", "germany"] and event.kind == "submarines"
    assert event.text.endswith(".")
