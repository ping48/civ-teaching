import os
import subprocess
import sys

import pytest

from obc.bots.bot import crisis_choice, respond_to_proposal, take_bot_turn, why_not_accept
from obc.engine import crisis, diplomacy
from obc.engine.actions import BreakAlliance, CrisisChoice, Propose, apply_action, parse_action
from obc.engine.content import load_json, load_rules
from obc.engine.diplomacy import start_war
from obc.engine.hexgrid import distance, neighbors
from obc.engine.hexgrid import offset_to_axial as at
from obc.engine.homefront import decisions
from obc.engine.state import City, GameState
from obc.engine.turn import continue_crisis, end_turn, new_game
from tests.helpers import POWERS, assert_valid, refused, tiny_state, war_start
from tools.replay_report import august_1914

RULES = load_rules()["bots"]


@pytest.fixture(autouse=True)
def bots_answer():
    before = diplomacy.set_responder(respond_to_proposal)
    yield
    diplomacy.set_responder(before)


def armies(state, country):
    return [u for u in state.units.values() if u.owner == country]


def battles(state, country):
    return [e for e in state.events if e.kind == "battle" and e.data["attacker"] == country]


# The turn


def test_bot_follows_script_when_it_applies():
    s = august_1914(seed=1)
    paris = s.cities["paris"].hex
    before = {u.id: distance(u.hex, paris) for u in armies(s, "germany")}
    take_bot_turn(s, "germany")
    assert any(distance(s.units[uid].hex, paris) < far for uid, far in before.items()
               if uid in s.units)


def test_bot_answers_decisions_as_history_did():
    s = august_1914(seed=1)
    s.date = "1915-01"
    s.pending_decisions = [{"id": "germany_bread_cards", "country": "germany"}]
    take_bot_turn(s, "germany")
    options = decisions()["germany_bread_cards"]["options"]
    assert s.countries["germany"].decisions["germany_bread_cards"] == next(
        o["id"] for o in options if o.get("historical"))


def test_bot_stops_attacking_when_morale_collapses():
    s = august_1914(seed=1)
    twin = GameState.from_dict(s.to_dict())
    s.countries["germany"].army_morale = RULES["attack_morale"] - 1
    for state in (s, twin):
        for _ in range(3):
            take_bot_turn(state, "germany")
            for unit in state.units.values():
                unit.moves_left, unit.has_moved, unit.has_attacked = 2, False, False
    assert battles(twin, "germany") and not battles(s, "germany")


def test_bot_defends_threatened_capital():
    s = august_1914(seed=1)
    paris = s.cities["paris"].hex
    invader = s.units["germany_1"]
    invader.hex = next(h for h, t in s.tiles.items()
                       if distance(h, paris) == RULES["capital_radius"] and t.owner == "france"
                       and all(u.hex != h for u in s.units.values()))
    before = {u.id: distance(u.hex, paris) for u in armies(s, "france")}
    take_bot_turn(s, "france")
    closer = [uid for uid, far in before.items()
              if uid in s.units and distance(s.units[uid].hex, paris) < far]
    assert len(closer) >= RULES["capital_guards"]


def test_a_garrison_that_can_dig_no_deeper_stays_in_the_capital():
    s = august_1914(seed=1)
    paris = s.cities["paris"].hex
    for unit in armies(s, "france")[1:]:
        del s.units[unit.id]
    [garrison] = armies(s, "france")
    garrison.hex, garrison.entrench = paris, load_rules()["movement"]["max_entrench"]
    s.units["germany_1"].hex = next(h for h, t in s.tiles.items() if t.owner == "france"
                                    and distance(h, paris) == RULES["capital_radius"])
    take_bot_turn(s, "france")
    assert s.units[garrison.id].hex == paris


def test_a_guard_that_arrives_with_a_move_left_goes_no_farther():
    s = august_1914(seed=1)
    paris = s.cities["paris"].hex
    for unit in armies(s, "france")[1:]:
        del s.units[unit.id]
    [guard] = armies(s, "france")
    guard.hex = next(h for h in neighbors(paris) if s.tiles[h].terrain == "p")
    s.units["germany_1"].hex = next(h for h, t in s.tiles.items() if t.owner == "france"
                                    and distance(h, paris) == RULES["capital_radius"]
                                    and distance(h, guard.hex) == RULES["capital_radius"])
    take_bot_turn(s, "france")
    assert s.units[guard.id].hex == paris


def test_a_city_the_script_defends_keeps_its_garrison(monkeypatch):
    """Or the garrison of Warsaw goes to fill a gap beside it and leaves it open."""
    s = tiny_state(["pppppppp"] * 3, ["GGGFFFFF"] * 3,
                   [("f", "france", 4, 1), ("far", "france", 7, 1)],
                   cities=[("reims", 4, 1), ("paris", 6, 1)], war=[("germany", "france")])
    orders = [{"kind": "offensive", "toward": "paris", "commitment": "assault", "share": 1},
              {"kind": "defend", "front_city": "reims"}]
    monkeypatch.setattr("obc.bots.bot.intents_for", lambda country, date: orders)
    s.date = "1914-01"
    take_bot_turn(s, "france")
    assert s.units["f"].hex == at(4, 1)
    assert s.units["far"].hex != at(7, 1)  # only the garrison is tied down


def test_a_border_city_the_script_defends_is_held_before_its_war_begins():
    """The army at Kars waits for the Ottoman Empire, and does not sail to Poland."""
    s = august_1914(seed=1)
    [garrison] = [u for u in armies(s, "russia") if u.hex == s.cities["kars"].hex]
    assert "ottoman" not in s.countries["russia"].at_war_with
    take_bot_turn(s, "russia")
    assert garrison.hex == s.cities["kars"].hex


def test_the_capital_calls_on_a_fortress_garrison_last():
    """Paris was saved by armies from elsewhere, and Verdun was held."""
    s = august_1914(seed=1)
    paris, verdun = s.cities["paris"].hex, s.cities["verdun"].hex
    [garrison] = [u for u in armies(s, "france") if u.hex == verdun]
    for unit, place in zip([u for u in armies(s, "france") if u is not garrison],
                           [h for h in s.tiles if s.tiles[h].owner == "france"
                            and distance(h, paris) > distance(verdun, paris)]):
        unit.hex = place  # farther off than Verdun is
    s.units["germany_1"].hex = next(h for h, t in s.tiles.items() if t.owner == "france"
                                    and distance(h, paris) == RULES["capital_radius"])
    take_bot_turn(s, "france")
    assert garrison.hex == verdun


def test_an_army_that_cannot_enter_one_empty_city_takes_the_next():
    s = tiny_state(["ppp"] * 3, ["GFF"] * 3, [("g", "germany", 1, 1)],
                   war=[("germany", "france")])
    first, second = [h for h in neighbors(at(1, 1)) if s.tiles[h].controller == "france"][:2]
    for city, place in (("metz", first), ("nancy", second)):
        s.tiles[place].city = city
        s.cities[city] = City(city, city.title(), place, "france", "france", 1, False, False,
                              [], [], 0)
    s.tiles[at(1, 1)].owner = s.tiles[at(1, 1)].controller = "germany"
    s.tiles[first].terrain = "h"  # dearer than the one move that is left
    s.units["g"].moves_left, s.units["g"].has_moved = 1, True
    s.date = "1914-01"
    take_bot_turn(s, "germany")
    assert s.units["g"].hex == second


def test_a_worn_out_army_can_still_walk_into_an_empty_city():
    s = tiny_state(["ppp"], ["GGF"], [("g", "germany", 1, 0)], cities=[("warsaw", 2, 0)],
                   war=[("germany", "france")])
    s.units["g"].strength = RULES["attack_strength"] - 1
    s.date = "1914-01"
    take_bot_turn(s, "germany")
    assert s.units["g"].hex == at(2, 0)


def test_bot_storms_a_city_only_when_it_is_clearly_stronger():
    def beside_the_city(attackers, entrench=0):
        s = tiny_state(["ppppp"] * 3, ["GGFFF"] * 3,
                       [("f", "france", 2, 1), *attackers], cities=[("reims", 2, 1)],
                       war=[("germany", "france")])
        s.date = "1914-01"  # nothing scripted
        s.units["f"].entrench = entrench
        take_bot_turn(s, "germany")
        return battles(s, "germany")
    assert not beside_the_city([("a", "germany", 1, 1)])
    two = [("a", "germany", 1, 1), ("b", "germany", 2, 0)]
    assert beside_the_city(two)
    assert not beside_the_city(two, entrench=3)  # a trench is worth more armies


def test_a_bot_never_attacks_with_its_last_shells():
    reserve = RULES["munitions_reserve"]
    assert reserve >= 1  # with none at all its armies defend much worse
    s = tiny_state(["ppp", "ppp"], ["GGF", "GGF"],
                   [("a", "germany", 1, 1), ("b", "germany", 1, 0), ("f", "france", 2, 0)],
                   cities=[("paris", 2, 0)], war=[("germany", "france")])
    s.date = "1914-01"  # nothing scripted
    s.countries["germany"].munitions = reserve
    twin = GameState.from_dict(s.to_dict())
    twin.countries["germany"].munitions += 1
    for state in (s, twin):
        take_bot_turn(state, "germany")
        assert state.countries["germany"].munitions == reserve
    assert battles(twin, "germany") and not battles(s, "germany")


def test_idle_armies_in_the_line_dig_in():
    s = tiny_state(["pppp"], ["GGFF"], [("g", "germany", 1, 0), ("f", "france", 2, 0)],
                   war=[("germany", "france")])
    s.date = "1914-01"
    take_bot_turn(s, "germany")
    assert s.units["g"].entrench == 1


def test_neutral_britain_joins_when_belgium_is_invaded_later():
    s = war_start("france", 1)
    s.date = "1915-06"
    s.countries["britain"].controller = "bot"
    take_bot_turn(s, "britain")
    assert not s.countries["britain"].at_war_with
    start_war(s, "germany", "belgium")
    s.crisis["british_pressure"] = RULES["british_pressure"]
    take_bot_turn(s, "britain")
    assert "germany" in s.countries["britain"].at_war_with


def test_bot_turn_never_raises_on_wrecked_state():
    start = august_1914(seed=1).to_dict()
    for country in POWERS:
        for date in ("1914-08", "1915-05", "1916-06", "1917-12", "1918-03", "1918-10"):
            for wreck in WRECKS:
                s = GameState.from_dict(start)
                s.date = date
                wreck(s, country)
                take_bot_turn(s, country)
                assert_valid(s)


def half_the_army(s, country):
    for unit in armies(s, country)[::2]:
        del s.units[unit.id]


def nothing_left(s, country):
    for unit in armies(s, country):
        del s.units[unit.id]
    nation = s.countries[country]
    nation.manpower = nation.munitions = nation.food = nation.will = nation.army_morale = 0


def targets_taken(s, country):
    for city in s.cities.values():
        if city.owner != country:
            city.controller = s.tiles[city.hex].controller = country


def country_taken(s, country):
    enemy = "russia" if country in ("germany", "austria", "ottoman") else "germany"
    if enemy not in s.countries[country].at_war_with:
        start_war(s, country, enemy)
    for tile in s.tiles.values():
        if tile.owner == country:
            tile.controller = enemy
    for city in s.cities.values():
        if city.owner == country:
            city.controller = enemy


def wars_over(s, country):
    for enemy in list(s.countries[country].at_war_with):
        s.stop_fighting(country, enemy)


def revolution(s, country):
    wars_over(s, country)
    s.countries[country].government = "successor"
    s.countries[country].allies.clear()


WRECKS = [half_the_army, nothing_left, targets_taken, country_taken, wars_over, revolution]


HASH_SEED_CHECK = """
import hashlib, json
from obc.bots.bot import crisis_choice, take_bot_turn
from obc.engine.turn import continue_crisis, end_turn, new_game
state = new_game("france", 1)
state.countries["france"].controller = "bot"
while state.phase == "crisis":
    continue_crisis(state, crisis_choice)
while state.date < "1914-11":
    end_turn(state, take_bot_turn)
for nation in state.countries.values():
    nation.will = 10  # tired of it all: ceasefires and treaties follow
while state.phase == "war" and state.date < "1915-04":
    end_turn(state, take_bot_turn)
assert any(event.kind == "ceasefire" for event in state.events)
assert any(event.kind == "peace" for event in state.events)
print(hashlib.sha256(json.dumps(state.to_dict(), sort_keys=True).encode()).hexdigest())
"""


def test_the_order_of_sets_does_not_change_a_game():
    """Python orders sets of strings differently from one run to the next."""
    results = [subprocess.run([sys.executable, "-c", HASH_SEED_CHECK], capture_output=True,
                              text=True, check=True, env=os.environ | {"PYTHONHASHSEED": seed}
                              ).stdout for seed in ("1", "2")]
    assert results[0] == results[1] != ""


def test_the_war_widens_on_the_real_dates():
    s = august_1914(seed=1)
    while s.date < "1915-06":
        end_turn(s, take_bot_turn)
    declared = {(e.data["country"], e.data["target"]): e.turn for e in s.events
                if e.kind == "war_declared"}
    assert declared["ottoman", "russia"] == 3  # October 1914
    assert "ottoman" in s.countries["britain"].at_war_with
    assert declared["italy", "austria"] == 10  # May 1915
    assert s.countries["italy"].allies == {"france", "britain", "russia"}
    # The treaty of April 1915. The rules want the old alliances ended first.
    signed = [e.turn for e in s.events if e.kind == "alliance" and "italy" in e.data["countries"]]
    assert signed == [10, 10, 10]
    assert "germany" not in s.countries["italy"].at_war_with
    assert s.countries["britain"].policies["blockade"] == "on"
    assert s.countries["germany"].policies["submarines"] == "restricted"


# Offers


def two_sides(will):
    s = tiny_state(["pp"], ["GF"], [], cities=[("berlin", 0, 0), ("paris", 1, 0)],
                   war=[("germany", "france")])
    s.cities["paris"].capital = True
    s.countries["france"].will = will
    return s


def offer(kind, sender="germany", **terms):
    return {"id": "p1", "kind": kind, "from": sender, "to": "france", "terms": terms, "turn": 1}


def test_bot_refuses_peace_when_strong_accepts_when_exhausted():
    for kind in ("ceasefire", "peace"):
        assert not respond_to_proposal(two_sides(80), "france", offer(kind))
        assert respond_to_proposal(two_sides(RULES["peace_will"] - 1), "france", offer(kind))


def test_a_weary_bot_accepts_only_if_its_government_can_bear_it():
    s = two_sides(RULES["weary_will"] - 1)
    assert respond_to_proposal(s, "france", offer("ceasefire"))
    s.countries["france"].dead_military = 5_000_000
    assert not respond_to_proposal(s, "france", offer("ceasefire"))


def test_an_exhausted_bot_stops_whatever_peace_will_cost_it():
    s = two_sides(RULES["peace_will"] - 1)
    s.countries["france"].dead_military = 5_000_000
    assert respond_to_proposal(s, "france", offer("ceasefire"))


def test_bot_never_gives_up_its_capital():
    s = two_sides(0)
    assert not respond_to_proposal(s, "france", offer("peace", gain=["paris"]))


def test_bot_turns_a_ceasefire_into_peace_if_it_can_afford_to():
    s = two_sides(80)
    s.stop_fighting("germany", "france")
    assert respond_to_proposal(s, "france", offer("peace"))
    s.countries["france"].dead_military = 5_000_000
    assert not respond_to_proposal(s, "france", offer("peace"))


def asked_in(date, sender, country, sender_will, will):
    """Whether the country takes a ceasefire the sender asks for that month."""
    s = august_1914(seed=1)
    s.date = date
    s.countries[sender].controller = "human"
    s.countries[sender].will, s.countries[country].will = sender_will, will
    return respond_to_proposal(s, country, offer("ceasefire", sender) | {"to": country})


TIRED, STRONG = RULES["peace_will"] - 1, 80


@pytest.mark.parametrize("date, country", [("1916-12", "germany"), ("1916-12", "austria"),
                                           ("1918-09", "austria"), ("1918-10", "germany")])
def test_a_peace_note_does_not_make_a_strong_government_take_any_offer(date, country):
    assert not asked_in(date, "france", country, sender_will=TIRED, will=STRONG)
    assert asked_in(date, "france", country, sender_will=STRONG, will=TIRED)


def test_the_armistice_in_the_east_is_for_an_enemy_that_can_fight_no_longer():
    """In December 1917 even a strong Germany wants an end to it, but only of a
    Russia that is beaten."""
    assert asked_in("1917-12", "russia", "germany", sender_will=TIRED, will=STRONG)
    assert not asked_in("1917-12", "russia", "germany", sender_will=STRONG, will=STRONG)
    assert not asked_in("1917-11", "russia", "germany", sender_will=TIRED, will=STRONG)
    assert not asked_in("1917-12", "france", "germany", sender_will=TIRED, will=STRONG)


def test_an_exhausted_bot_does_not_sign_a_treaty_that_would_topple_it():
    """The guns are silent already: there is nothing to gain by paying the price now."""
    s = two_sides(RULES["peace_will"] - 1)
    s.countries["france"].dead_military = 5_000_000
    s.stop_fighting("germany", "france")
    assert not respond_to_proposal(s, "france", offer("peace"))


def test_alliances_and_promises_depend_on_trust():
    s = tiny_state(["pp"], ["GF"], [])
    trust = s.countries["france"].trust
    trust["germany"] = RULES["alliance_trust"]
    assert respond_to_proposal(s, "france", offer("alliance"))
    trust["germany"] -= 1
    assert not respond_to_proposal(s, "france", offer("alliance"))
    start_war(s, "germany", "russia")
    start_war(s, "france", "russia")
    assert respond_to_proposal(s, "france", offer("alliance"))  # they share an enemy
    promise = offer("territory_promise", cede=["berlin"])
    trust["germany"] = 100
    assert not respond_to_proposal(s, "france", promise)  # it is at war already
    s.countries["france"].at_war_with.clear()
    assert respond_to_proposal(s, "france", promise)
    trust["germany"] = RULES["promise_trust"] - 1
    assert not respond_to_proposal(s, "france", promise)


def test_a_bot_with_one_ceasefire_offers_it_to_the_whole_coalition():
    s = august_1914(seed=1)
    germany = s.countries["germany"]
    for country in ("germany", "france", "britain", "russia", "austria"):
        s.countries[country].will = RULES["peace_will"] - 1
    apply_action(s, "france", Propose("germany", "ceasefire", {}))
    assert "france" in germany.ceasefires
    take_bot_turn(s, "germany")
    assert {"france", "britain", "russia"} <= germany.ceasefires
    take_bot_turn(s, "austria")  # its ally has stopped
    assert not s.countries["austria"].at_war_with & {"france", "britain", "russia"}


def weary_coalitions(initiator):
    """All seven at war or tired enough to stop; only the initiator asks unprompted."""
    s = august_1914(seed=1)
    s.turn = RULES["peace_feeler_every"]
    s.date = "1914-10"
    for country in POWERS:
        s.countries[country].will = RULES["peace_will"] - 1
    s.countries[initiator].will = RULES["peace_feeler_will"] - 1
    s.countries["britain"].allies |= {"france", "russia"}
    s.countries["france"].allies.add("britain")
    s.countries["russia"].allies.add("britain")
    return s


def test_coalitions_stop_together_in_the_month_of_the_first_ceasefire():
    s = weary_coalitions("russia")  # its turn comes after those of all the others
    end_turn(s, take_bot_turn)
    for ally in ("france", "britain", "russia"):
        assert {"germany", "austria"} <= s.countries[ally].ceasefires


def test_a_human_ally_is_asked_when_the_others_stop():
    s = weary_coalitions("russia")
    s.countries["france"].controller = "human"
    end_turn(s, take_bot_turn)
    assert {"germany", "austria"} <= s.countries["britain"].ceasefires
    asked = {p["from"] for p in s.proposals if p["to"] == "france" and p["kind"] == "ceasefire"}
    assert {"germany", "austria"} <= asked


def test_the_ceasefire_of_a_human_is_followed_up_the_same_month():
    s = weary_coalitions("france")
    s.countries["france"].controller = "human"
    apply_action(s, "france", Propose("germany", "ceasefire", {}))
    end_turn(s, take_bot_turn)
    assert not s.countries["germany"].at_war_with & {"france", "britain", "russia"}
    assert not s.countries["austria"].at_war_with & {"britain", "russia"}
    assert any(p["from"] == "austria" and p["to"] == "france" for p in s.proposals)


def ceasefire_in_the_east(date):
    """Only Germany and Russia were at war, and Germany holds Warsaw and Petrograd."""
    s = war_start("france", 1)
    s.date = date
    start_war(s, "germany", "russia")
    s.stop_fighting("germany", "russia")
    for city in ("warsaw", "petrograd"):
        s.cities[city].controller = s.tiles[s.cities[city].hex].controller = "germany"
    return s


def test_a_bot_does_not_get_ahead_of_a_peace_that_is_in_the_scripts():
    s = ceasefire_in_the_east("1918-01")
    take_bot_turn(s, "germany")
    assert "russia" in s.countries["germany"].ceasefires
    s.countries["russia"].controller = "human"  # who follows no script
    take_bot_turn(s, "germany")
    assert [p["to"] for p in s.proposals if p["kind"] == "peace"] == ["russia"]


def test_a_bot_asks_for_the_cities_it_holds_but_never_for_a_capital():
    s = ceasefire_in_the_east("1918-04")
    s.countries["russia"].stability = 100
    take_bot_turn(s, "germany")
    assert "russia" not in s.countries["germany"].ceasefires
    assert s.cities["warsaw"].owner == "germany"
    assert s.cities["petrograd"].controller == "russia"


def test_a_bot_that_has_lost_cities_waits_to_hear_the_price():
    s = ceasefire_in_the_east("1918-04")
    s.countries["russia"].stability = 100
    take_bot_turn(s, "russia")
    assert "russia" in s.countries["germany"].ceasefires
    assert s.cities["warsaw"].controller == "germany"


def test_two_bots_that_hold_cities_of_each_other_give_them_back():
    """Neither waits for the other to name a price: the first in the order of turns asks."""
    s = ceasefire_in_the_east("1918-04")
    s.cities["konigsberg"].controller = "russia"
    s.tiles[s.cities["konigsberg"].hex].controller = "russia"
    s.countries["russia"].stability = s.countries["germany"].stability = 100
    take_bot_turn(s, "russia")
    assert "russia" in s.countries["germany"].ceasefires  # it is not its turn to ask
    take_bot_turn(s, "germany")
    assert "russia" not in s.countries["germany"].ceasefires
    for city in ("warsaw", "konigsberg"):
        assert s.cities[city].controller == s.cities[city].owner
    assert s.cities["warsaw"].owner == "russia"


def test_help_that_was_promised_comes():
    s = tiny_state(["pppppppp"] * 2, ["FFFFFBGG"] * 2, [("f", "france", 1, 0)],
                   cities=[("lille", 5, 0)],
                   war=[("germany", "france"), ("germany", "britain")],
                   allies=[("france", "britain")])
    s.date = "1914-01"
    s.countries["france"].trust["britain"] = RULES["help_trust"]
    apply_action(s, "britain", Propose("france", "help_request", {"front_city": "lille"}))
    take_bot_turn(s, "france")
    assert distance(s.units["f"].hex, at(5, 0)) < distance(at(1, 0), at(5, 0))


def test_an_alliance_can_be_left_without_a_war():
    s = war_start("italy", 1)
    refused(s, "italy", BreakAlliance("france"))
    apply_action(s, "italy", parse_action({"type": "break_alliance", "ally": "germany"}))
    assert s.countries["italy"].allies == {"austria"}
    assert not s.countries["italy"].at_war_with


# The July Crisis


def play_crisis(player, choices):
    """The player takes these options, by step, and the historical one elsewhere."""
    state = new_game(player, 1)
    steps = load_json("crisis.json")["steps"]
    while state.phase == "crisis":
        step = steps[state.crisis["step"]]["id"]
        option = choices.get(step) or crisis.historical_choice(state, player)
        apply_action(state, player, CrisisChoice(option))
        continue_crisis(state, crisis_choice)
    return state


def chosen(state, country):
    return [e.data["option"] for e in state.events
            if e.kind == "crisis_move" and e.data["country"] == country]


def test_without_restraint_the_crisis_goes_as_it_did():
    assert play_crisis("france", {}).to_dict() == _historical_crisis("france").to_dict()


def _historical_crisis(player):
    state = new_game(player, 1)
    while state.phase == "crisis":
        apply_action(state, player, CrisisChoice(crisis.historical_choice(state, player)))
        continue_crisis(state, crisis.historical_choice)
    return state


def test_bot_stands_down_in_crisis_only_if_others_did():
    s = play_crisis("russia", {"mobilization": "stay_at_peace_strength"})
    assert chosen(s, "germany")[-1] == "hold_back"
    s = play_crisis("russia", {"mobilization": "partial_mobilization"})
    assert chosen(s, "germany")[-1] == "through_belgium"
    s = play_crisis("germany", {"ultimatum": "ask_for_time"})
    assert chosen(s, "russia")[2:] == ["stay_at_peace_strength", "fight"]


def test_a_promise_made_in_secret_reassures_no_one():
    s = play_crisis("germany", {"blank_cheque": "advise_patience"})
    assert chosen(s, "russia")[1] == "prepare"


@pytest.mark.parametrize("player, one_step", [
    ("germany", {"blank_cheque": "advise_patience"}), ("germany", {"ultimatum": "ask_for_time"}),
    ("germany", {"mobilization": "halt_in_belgrade"}), ("germany", {"declarations": "hold_back"}),
    ("russia", {"blank_cheque": "keep_out"}), ("russia", {"ultimatum": "advise_serbia_yield"}),
    ("russia", {"mobilization": "stay_at_peace_strength"}),
    ("russia", {"declarations": "stand_down"}),
    ("austria", {"blank_cheque": "await_inquiry"}), ("austria", {"ultimatum": "firm_demands"}),
    ("austria", {"mobilization": "mobilize_and_talk"}),
    ("austria", {"declarations": "avoid_russia"}),
    ("france", {"mobilization": "restrain_russia", "declarations": "stay_neutral"}),
    ("britain", {"declarations": "stay_neutral"})])
def test_a_single_act_of_restraint_does_not_prevent_the_war(player, one_step):
    assert play_crisis(player, one_step).phase == "war"


@pytest.mark.parametrize("player, restraint, also_stands_down", [
    ("germany", {"mobilization": "halt_in_belgrade", "declarations": "hold_back"}, "russia"),
    ("russia", {"mobilization": "stay_at_peace_strength", "declarations": "defend_only"},
     "germany"),
    ("austria", {"mobilization": "settle"}, "germany")])
def test_general_peace_is_within_reach_and_takes_two_powers(player, restraint, also_stands_down):
    s = play_crisis(player, restraint)
    assert s.ending == "peace_1914"
    last = load_json("crisis.json")["steps"][-1]["options"][also_stands_down]
    assert next(o for o in last if o["id"] == chosen(s, also_stands_down)[-1])["restraint"]


def test_germany_starts_no_war_once_the_balkan_quarrel_is_settled():
    s = play_crisis("austria", {"mobilization": "settle"})
    assert chosen(s, "germany")[-1] == "hold_back"
    assert chosen(s, "russia")[2] == "general_mobilization"


def test_a_feint_does_not_talk_france_and_britain_out_of_the_war():
    s = play_crisis("germany", {"mobilization": "halt_in_belgrade"})
    assert s.countries["germany"].at_war_with >= {"france", "britain", "russia"}


def test_a_refusal_has_a_reason_and_an_acceptance_none():
    def reason(state, kind, **terms):
        why = why_not_accept(state, "france", offer(kind, **terms))
        assert (why is None) == respond_to_proposal(state, "france", offer(kind, **terms))
        return why

    s = two_sides(80)
    assert reason(s, "ceasefire") == "is not ready to stop fighting"
    assert reason(s, "peace") == "is not ready to stop fighting"
    assert reason(s, "peace", gain=["paris"]) == "will not give up its capital"
    assert reason(two_sides(RULES["peace_will"] - 1), "ceasefire") is None

    calm = tiny_state(["pp"], ["GF"], [], allies=[("france", "austria")])
    trust = calm.countries["france"].trust
    trust["germany"] = 0
    for kind in ("alliance", "territory_promise", "help_request"):
        assert reason(calm, kind) == "does not trust you enough"
    trust["germany"] = 100
    assert reason(calm, "alliance") is None
    assert reason(calm, "help_request") == "is not fighting on your side"
    calm.countries["france"].at_war_with.add("russia")
    assert reason(calm, "territory_promise") == "makes no such bargains while it is at war"


def test_a_refusal_does_not_give_a_secret_ally_away():
    def refusal(trust, *, allied, secret):
        s = tiny_state(["pp"], ["GF"], [], war=[("germany", "austria")],
                       allies=[("france", "austria")] if allied else [])
        s.secret_alliances = ["austria|france"] if secret else []
        s.countries["france"].trust["germany"] = trust
        assert respond_to_proposal(s, "france", offer("alliance")) == (
            not allied and trust >= RULES["alliance_trust"])
        return why_not_accept(s, "france", offer("alliance"))

    low = RULES["alliance_trust"] - 1
    assert refusal(low, allied=True, secret=True) == refusal(low, allied=False, secret=False)
    # A neutral that trusts the sender this much would accept, so there is no wording of
    # its own to match: the one reason a neutral ever gives has to do.
    assert refusal(100, allied=True, secret=True) == refusal(low, allied=False, secret=False)


def test_a_government_does_not_mind_that_someone_has_left_its_enemies():
    s = tiny_state(["pp"], ["GF"], [], war=[("france", "austria")],
                   allies=[("germany", "austria"), ("germany", "russia")])
    s.countries["france"].trust["germany"] = RULES["alliance_trust"]
    apply_action(s, "germany", BreakAlliance("austria"))
    assert respond_to_proposal(s, "france", offer("alliance"))
    apply_action(s, "germany", BreakAlliance("russia"))  # no enemy of France: that counts
    assert not respond_to_proposal(s, "france", offer("alliance"))


@pytest.mark.parametrize("sender", ["france", "russia", "britain"])
def test_the_ottoman_empire_refuses_like_any_neutral_in_august_1914(sender):
    s = new_game(sender, 1)
    while s.phase == "crisis":
        apply_action(s, sender, CrisisChoice(crisis.historical_choice(s, sender)))
        continue_crisis(s, crisis.historical_choice)
    assert s.secret_alliances == ["germany|ottoman"]
    neutral = "bulgaria"
    s.countries["ottoman"].trust[sender] = s.countries[neutral].trust[sender] = 50
    texts = [apply_action(s, sender, Propose(to, "alliance", {}))[0].text.replace(
        s.countries[to].in_text(True), "X") for to in ("ottoman", neutral)]
    assert texts[0] == texts[1]

