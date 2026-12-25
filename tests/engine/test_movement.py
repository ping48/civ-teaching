import copy
import dataclasses

import pytest

from obc.engine import crisis, turn
from obc.engine.actions import (CrisisChoice, Entrench, IllegalAction, Move, apply_action,
                                parse_action)
from obc.engine.fog import visible_hexes
from obc.engine.diplomacy import start_war
from obc.engine.hexgrid import distance, find_path, neighbors, offset_to_axial as at
from obc.engine.movement import full_moves, move_cost, reachable, refresh_supply, reset_moves
from tests.helpers import refused, tiny_state, war_start

WAR = [("germany", "france")]


def line(owners, units=(("g1", "germany", 0, 0),), terrain=None, **kwargs):
    return tiny_state([terrain or "p" * len(owners)], [owners], list(units), **kwargs)


def test_move_spends_terrain_cost_and_takes_control():
    s = line("GFFF", war=WAR)
    apply_action(s, "germany", Move("g1", at(1, 0)))
    assert s.units["g1"].hex == at(1, 0)
    assert s.units["g1"].moves_left == 1
    assert s.tiles[at(1, 0)].controller == "germany"
    assert s.tiles[at(1, 0)].owner == "france"


def test_a_two_hex_move_takes_every_hex_passed():
    s = line("GFFF", war=WAR)
    apply_action(s, "germany", Move("g1", at(2, 0)))
    assert [s.tiles[at(c, 0)].controller for c in (1, 2, 3)] == ["germany", "germany", "france"]


@pytest.mark.parametrize("terrain, cost", [("p", 1), ("f", 2), ("h", 2), ("m", 3), ("s", 2),
                                           ("d", 2)])
def test_terrain_costs(terrain, cost):
    s = line("GG", terrain="p" + terrain)
    assert move_cost(s, s.units["g1"], at(0, 0), at(1, 0)) == cost


def test_mountain_takes_all_moves_of_a_fresh_unit_only():
    s = line("GGGG", terrain="ppmp")
    assert at(2, 0) not in reachable(s, "g1")  # one move left when it gets to the foot
    apply_action(s, "germany", Move("g1", at(1, 0)))
    refused(s, "germany", Move("g1", at(2, 0)))
    reset_moves(s, "germany")
    apply_action(s, "germany", Move("g1", at(2, 0)))
    assert s.units["g1"].moves_left == 0


def test_cannot_move_twice_beyond_allowance_and_state_unchanged_on_error():
    s = line("GGGG")
    apply_action(s, "germany", Move("g1", at(1, 0)))
    apply_action(s, "germany", Move("g1", at(2, 0)))
    assert "moves" in refused(s, "germany", Move("g1", at(3, 0)))


def test_cannot_move_another_countrys_unit():
    s = line("GFF", units=[("f1", "france", 2, 0)], war=WAR)
    refused(s, "germany", Move("f1", at(1, 0)))
    refused(s, "germany", Entrench("f1"))
    refused(s, "germany", Move("nobody", at(1, 0)))


def test_cannot_enter_neutral_land():
    s = line("GNG")
    refused(s, "germany", Move("g1", at(1, 0)))


def test_cannot_enter_land_of_a_country_at_peace_but_allies_land_is_open():
    s = line("GE")
    refused(s, "germany", Move("g1", at(1, 0)))
    s = line("GA", allies=[("germany", "austria")])
    apply_action(s, "germany", Move("g1", at(1, 0)))
    assert s.tiles[at(1, 0)].controller == "austria"


def test_cannot_enter_sea_or_leave_the_map():
    s = line("G ", terrain="p.")
    refused(s, "germany", Move("g1", at(1, 0)))
    refused(s, "germany", Move("g1", at(-1, 0)))


def test_move_cost_keeps_path_search_finite_when_the_goal_is_unreachable():
    s = line("GNG")
    cost = lambda a, b: move_cost(s, s.units["g1"], a, b)
    assert find_path(at(0, 0), at(2, 0), cost) is None


def test_enemy_adjacent_hex_ends_movement():
    s = line("GGFF", units=[("g1", "germany", 0, 0), ("f1", "france", 2, 0)], war=WAR)
    apply_action(s, "germany", Move("g1", at(1, 0)))
    assert s.units["g1"].moves_left == 0


def test_cannot_pass_through_an_enemy_zone():
    s = tiny_state(["ppppp", "ppppp"], ["GGGGG", "GGGGG"],
                   [("g1", "germany", 0, 0), ("f1", "france", 1, 1)], war=WAR)
    assert reachable(s, "g1")[at(1, 0)] == 0
    assert at(2, 0) not in reachable(s, "g1")


def test_one_unit_per_hex():
    s = line("GGG", units=[("g1", "germany", 0, 0), ("g2", "germany", 1, 0)])
    refused(s, "germany", Move("g1", at(1, 0)))
    refused(s, "germany", Move("g1", at(2, 0)))  # nor through it
    refused(s, "germany", Move("g1", at(0, 0)))  # nor to where it already is


def test_entering_an_enemy_city_takes_it_and_retaking_restores_the_owner():
    s = line("GFFF", cities=[("lille", 1, 0)], war=WAR,
             units=[("g1", "germany", 0, 0), ("f1", "france", 3, 0)])
    apply_action(s, "germany", Move("g1", at(1, 0)))
    assert s.cities["lille"].controller == "germany"
    assert s.cities["lille"].owner == "france"
    s.units["g1"].hex = at(0, 0)
    apply_action(s, "france", Move("f1", at(1, 0)))
    assert s.cities["lille"].controller == "france"
    assert s.tiles[at(1, 0)].controller == "france"


def test_everyone_hears_of_a_city_that_is_taken_or_won_back():
    s = line("GFFA", cities=[("lille", 1, 0), ("wien", 3, 0)],
             war=[("germany", "france"), ("austria", "france")], allies=[("germany", "austria")],
             units=[("g1", "germany", 0, 0), ("f1", "france", 2, 0)])
    def news(country, unit, column):
        s.units[unit].moves_left = 2
        events = apply_action(s, country, Move(unit, at(column, 0)))
        assert all(e.kind == "city_taken" and e in s.events for e in events)
        heard = [e.visible_to for e in events]
        if len(events) == 1:
            assert heard == [["*"]]
        else:  # everyone hears it once, and only the two whose army it was
            assert heard[0] == ["germany", "austria"]
            assert sorted(heard[0] + heard[1]) == sorted(s.countries)
            assert "Germany" not in events[1].text and "germany" not in events[1].data.values()
            assert events[1].text.endswith(" is back in the hands of Austria.")
        return events[0].text.replace(s.cities["lille"].name, "Lille").replace(
            s.cities["wien"].name, "Vienna")
    assert news("germany", "g1", 1) == "Germany has taken Lille."
    assert news("france", "f1", 3) == "France has taken Vienna."
    s.units["g1"].hex, s.units["f1"].hex = at(2, 0), at(0, 0)
    assert news("france", "f1", 1) == "France has won back Lille."
    assert news("germany", "g1", 3) == "Germany has won back Vienna for Austria."
    # Land without a city is no news, and nor is a city that was held already.
    s.units["f1"].moves_left = 2
    assert apply_action(s, "france", Move("f1", at(2, 0))) == []


def test_retaking_an_allys_land_gives_it_back_to_the_ally():
    s = line("GA", war=[("germany", "russia")], allies=[("germany", "austria")])
    s.tiles[at(1, 0)].controller = "russia"
    apply_action(s, "germany", Move("g1", at(1, 0)))
    assert s.tiles[at(1, 0)].controller == "austria"


def test_entrench_caps_at_three_and_moving_resets_it():
    s = line("GG")
    for level in (1, 2, 3):
        apply_action(s, "germany", Entrench("g1"))
        assert (s.units["g1"].entrench, s.units["g1"].moves_left) == (level, 0)
        refused(s, "germany", Entrench("g1"))  # no moves left
        reset_moves(s, "germany")
    refused(s, "germany", Entrench("g1"))  # fully dug in
    apply_action(s, "germany", Move("g1", at(1, 0)))
    assert s.units["g1"].entrench == 0


def test_entrench_needs_full_moves():
    s = line("GG")
    apply_action(s, "germany", Move("g1", at(1, 0)))
    refused(s, "germany", Entrench("g1"))


def test_reset_moves_restores_only_that_countrys_units():
    s = line("GFF", units=[("g1", "germany", 0, 0), ("f1", "france", 2, 0)])
    for unit in s.units.values():
        unit.moves_left, unit.has_attacked = 0, True
    reset_moves(s, "germany")
    assert (s.units["g1"].moves_left, s.units["g1"].has_attacked) == (2, False)
    assert (s.units["f1"].moves_left, s.units["f1"].has_attacked) == (0, True)


def coast(*cities, units=(("g1", "germany", 0, 0),), **kwargs):
    """Ports on two seas: cols 1-2 are one body of water, col 6 another."""
    return tiny_state(["p..ppp."], ["G  GFG "], list(units), cities=list(cities), **kwargs)


def test_sea_move_only_between_friendly_ports():
    home, far = ("kiel", 0, 0, "port"), ("danzig", 3, 0, "port")
    s = coast(home, far)
    assert reachable(s, "g1")[at(3, 0)] == 0
    apply_action(s, "germany", Move("g1", at(3, 0)))
    assert (s.units["g1"].hex, s.units["g1"].moves_left) == (at(3, 0), 0)


def test_sea_move_refusals():
    home = ("kiel", 0, 0, "port")
    # not a port, a port on another sea, an enemy port
    refused(coast(home, ("town", 3, 0)), "germany", Move("g1", at(3, 0)))
    refused(coast(home, ("baku", 5, 0, "port")), "germany", Move("g1", at(5, 0)))
    s = coast(home, ("brest", 3, 0, "port"), war=WAR)
    s.cities["brest"].controller = "france"
    refused(s, "germany", Move("g1", at(3, 0)))
    # from a place that is no port
    refused(coast(("town", 0, 0), ("danzig", 3, 0, "port")), "germany", Move("g1", at(3, 0)))
    # without full moves
    s = coast(home, ("danzig", 3, 0, "port"))
    s.units["g1"].moves_left = 1
    refused(s, "germany", Move("g1", at(3, 0)))


def test_sea_move_to_an_allied_port_leaves_it_with_the_ally():
    s = tiny_state(["p..p"], ["G  A"], [("g1", "germany", 0, 0)], allies=[("germany", "austria")],
                   cities=[("kiel", 0, 0, "port"), ("pola", 3, 0, "port")])
    apply_action(s, "germany", Move("g1", at(3, 0)))
    assert (s.units["g1"].hex, s.units["g1"].moves_left) == (at(3, 0), 0)
    assert s.cities["pola"].controller == s.tiles[at(3, 0)].controller == "austria"


def test_sea_move_to_a_co_belligerents_port():
    s = tiny_state(["p..p"], ["B  E"], [("b1", "britain", 0, 0)],
                   war=[("britain", "germany"), ("belgium", "germany")],
                   cities=[("dover", 0, 0, "port"), ("ostend", 3, 0, "port")])
    apply_action(s, "britain", Move("b1", at(3, 0)))
    assert s.units["b1"].hex == at(3, 0)
    assert s.cities["ostend"].controller == "belgium"


def test_an_army_from_a_rail_depot_cannot_move_and_then_sail():
    s = tiny_state(["pp..p"], ["GG  G"], [("g1", "germany", 0, 0)],
                   cities=[("berlin", 0, 0), ("kiel", 1, 0, "port"), ("danzig", 4, 0, "port")])
    s.cities["berlin"].buildings = ["rail_depot"]
    reset_moves(s, "germany")
    apply_action(s, "germany", Move("g1", at(1, 0)))
    assert s.units["g1"].moves_left == full_moves(s.units["g1"])
    refused(s, "germany", Move("g1", at(4, 0)))


def test_a_port_on_two_seas_sails_to_both_but_does_not_join_them():
    cities = [("bremen", 0, 0, "port"), ("kiel", 2, 0, "port"), ("danzig", 4, 0, "port")]
    s = tiny_state(["p.p.p"], ["G G G"], [("g1", "germany", 2, 0)], cities=cities)
    assert set(reachable(s, "g1")) == {at(0, 0), at(4, 0)}
    s = tiny_state(["p.p.p"], ["G G G"], [("g1", "germany", 0, 0)], cities=cities)
    assert set(reachable(s, "g1")) == {at(2, 0)}


def test_cannot_sail_into_an_occupied_port():
    s = coast(("kiel", 0, 0, "port"), ("danzig", 3, 0, "port"),
              units=[("g1", "germany", 0, 0), ("g2", "germany", 3, 0)])
    assert "already an army" in refused(s, "germany", Move("g1", at(3, 0)))


def test_cut_off_unit_is_unsupplied():
    s = line("GGGG", units=[("g1", "germany", 3, 0)], cities=[("berlin", 0, 0)], war=WAR)
    refresh_supply(s)
    assert s.units["g1"].supplied
    s.tiles[at(1, 0)].controller = "france"
    refresh_supply(s)
    assert not s.units["g1"].supplied


def test_supply_runs_over_allied_land_but_only_from_the_owners_cities():
    s = line("GAA", units=[("g1", "germany", 2, 0)], cities=[("berlin", 0, 0), ("wien", 1, 0)],
             allies=[("germany", "austria")])
    refresh_supply(s)
    assert s.units["g1"].supplied
    s.cities["berlin"].controller = "france"
    refresh_supply(s)
    assert not s.units["g1"].supplied


def test_parse_action_reads_move_and_entrench():
    assert parse_action({"type": "move", "unit_id": "g1", "to": [1, -2]}) == Move("g1", (1, -2))
    assert parse_action({"type": "entrench", "unit_id": "g1"}) == Entrench("g1")


@pytest.mark.parametrize("data", [
    {"type": "teleport"}, {}, {"type": ["move"]}, None, "move",
    {"type": "move", "unit_id": "g1"},
    {"type": "move", "unit_id": "g1", "to": [1]},
    {"type": "move", "unit_id": "g1", "to": [1, "2"]},
    {"type": "move", "unit_id": "g1", "to": "12"},
    {"type": "move", "unit_id": 7, "to": [1, 2]},
    {"type": "entrench"},
])
def test_parse_action_rejects_unknown_type(data):
    with pytest.raises(IllegalAction):
        parse_action(data)


def expedition(army_col, *cities):
    """A British army in France. London (col 0) shares a sea with cols 1-2."""
    return tiny_state(["p..ppp.p"], ["B  FFF F"], [("b1", "britain", army_col, 0)],
                      cities=[("london", 0, 0, "port"), *cities],
                      allies=[("britain", "france")], war=[("britain", "germany")])


def test_army_overseas_is_supplied_through_an_allied_port_on_its_home_sea():
    s = expedition(5, ("calais", 3, 0, "port"))
    refresh_supply(s)
    assert s.units["b1"].supplied


def test_army_overseas_cut_off_from_the_port_is_unsupplied():
    s = expedition(5, ("calais", 3, 0, "port"))
    s.tiles[at(4, 0)].controller = "germany"
    refresh_supply(s)
    assert not s.units["b1"].supplied


def test_allied_port_on_another_sea_gives_no_supply():
    # col 7 touches only the water at col 6, which London does not
    s = expedition(7, ("baku", 7, 0, "port"))
    refresh_supply(s)
    assert not s.units["b1"].supplied


def test_sea_supply_needs_a_home_port_and_an_allied_one():
    s = expedition(5, ("calais", 3, 0, "port"))
    s.cities["london"].controller = "germany"
    refresh_supply(s)
    assert not s.units["b1"].supplied
    s = expedition(5, ("calais", 3, 0, "port"))
    s.cities["calais"].controller = "germany"
    refresh_supply(s)
    assert not s.units["b1"].supplied


BELGIAN_FRONT = [("germany", "france"), ("germany", "belgium")]


def test_french_army_enters_german_held_belgium_and_gives_it_back():
    s = line("FE", units=[("f1", "france", 0, 0)], war=BELGIAN_FRONT)
    s.tiles[at(1, 0)].controller = "germany"
    apply_action(s, "france", Move("f1", at(1, 0)))
    assert s.tiles[at(1, 0)].controller == "belgium"


def test_co_belligerents_held_land_is_open_and_stays_theirs():
    s = line("FE", units=[("f1", "france", 0, 0)], war=BELGIAN_FRONT)
    apply_action(s, "france", Move("f1", at(1, 0)))
    assert s.tiles[at(1, 0)].controller == "belgium"


def test_enemy_land_taken_from_a_stranger_goes_to_the_taker():
    # Germany holds Belgian land; France fights Germany, but Belgium is not in the war.
    s = line("FE", units=[("f1", "france", 0, 0)], war=[("germany", "france")])
    s.tiles[at(1, 0)].controller = "germany"
    apply_action(s, "france", Move("f1", at(1, 0)))
    assert s.tiles[at(1, 0)].controller == "france"


def test_an_army_entering_its_allys_city_leaves_it_with_the_ally():
    s = line("GA", cities=[("wien", 1, 0)], allies=[("germany", "austria")])
    apply_action(s, "germany", Move("g1", at(1, 0)))
    assert s.cities["wien"].controller == s.tiles[at(1, 0)].controller == "austria"


def test_neutral_owned_land_is_closed_whoever_controls_it():
    s = line("GN", war=[("germany", "france")])
    s.tiles[at(1, 0)].controller = "france"
    refused(s, "germany", Move("g1", at(1, 0)))


def test_side_is_allies_and_co_belligerents_but_never_an_enemy():
    s = line("G", war=BELGIAN_FRONT, allies=[("germany", "austria")])
    assert s.side("france") == {"france", "belgium"}
    assert s.side("belgium") == {"belgium", "france"}
    assert s.side("germany") == {"germany", "austria"}
    assert s.side("russia") == {"russia"}
    # a three-way fight: sharing an enemy does not make an enemy a friend
    s = line("G", war=[*BELGIAN_FRONT, ("france", "belgium")])
    assert s.side("france") == {"france"}


def test_co_belligerents_port_and_land_count_for_supply():
    s = tiny_state(["p..ppp.p"], ["B  EEE F"], [("b1", "britain", 5, 0)],
                   cities=[("london", 0, 0, "port"), ("ostend", 3, 0, "port")],
                   war=[("britain", "germany"), ("belgium", "germany")])
    refresh_supply(s)
    assert s.units["b1"].supplied


def france_in_august_1914():
    state = turn.new_game("france", 1)
    while state.phase == "crisis":
        apply_action(state, "france", CrisisChoice(crisis.historical_choice(state, "france")))
        turn.continue_crisis(state, crisis.historical_choice)
    return state


def answer(state, order: Move) -> str:
    """What the player is told of a move order: the refusal, or that the army set out."""
    if order.to in reachable(state, order.unit_id, visible_hexes(state, "france")):
        state = copy.deepcopy(state)
    try:
        apply_action(state, "france", order)
    except IllegalAction as refusal:
        return str(refusal)
    return "accepted"


def test_refused_moves_do_not_give_away_unseen_armies():
    empty = france_in_august_1914()
    seen = visible_hexes(empty, "france")
    empty.units = {uid: u for uid, u in empty.units.items() if u.hex in seen}
    crowded = copy.deepcopy(empty)
    unseen = [place for place, tile in empty.tiles.items()
              if place not in seen and tile.terrain != "."]
    model = next(u for u in empty.units.values() if u.owner == "france")
    for number, place in enumerate(unseen):
        crowded.units[f"hidden{number}"] = dataclasses.replace(
            model, id=f"hidden{number}", owner="germany", hex=place)
    assert visible_hexes(crowded, "france") == seen

    told = set()
    for unit_id in sorted(u.id for u in empty.units.values() if u.owner == "france"):
        # Every hidden hex an army might get to, and a sample of those far beyond.
        near = [p for p in unseen if distance(p, empty.units[unit_id].hex) <= 6]
        for place in near + unseen[::40]:
            order = Move(unit_id, place)
            assert answer(crowded, order) == answer(empty, order), (unit_id, place)
            told.add(answer(crowded, order))
    assert "There is already an army there." not in told


def behind_the_lines():
    """An army with three moves; a French one waits out of sight, three hexes off."""
    s = line("GFFFFF", units=[("g1", "germany", 0, 0), ("f1", "france", 3, 0)], war=WAR)
    s.units["g1"].moves_left = 3
    assert at(3, 0) not in visible_hexes(s, "germany")
    return s


def test_reach_is_worked_out_from_what_the_mover_can_see():
    s = behind_the_lines()
    assert set(reachable(s, "g1")) == {at(1, 0), at(2, 0)}
    assert set(reachable(s, "g1", visible_hexes(s, "germany"))) == {at(1, 0), at(2, 0), at(3, 0)}


def test_a_move_into_an_unseen_army_stops_short_and_says_what_is_now_seen():
    s = behind_the_lines()
    [event] = apply_action(s, "germany", Move("g1", at(3, 0)))
    unit = s.units["g1"]
    assert (unit.hex, unit.moves_left, unit.has_moved) == (at(2, 0), 0, True)
    assert (event.kind, event.visible_to) == ("move_stopped", ["germany"])
    assert "enemy army" in event.text and event in s.events


def test_a_seen_army_is_still_a_reason_to_refuse():
    s = line("GFFF", units=[("g1", "germany", 0, 0), ("f1", "france", 2, 0)], war=WAR)
    assert refused(s, "germany", Move("g1", at(2, 0))) == "There is already an army there."


def test_a_computer_power_is_refused_as_before():
    s = behind_the_lines()
    s.countries["germany"].controller = "bot"
    refused(s, "germany", Move("g1", at(3, 0)))


def test_the_ottoman_empire_has_its_article_in_news_of_cities():
    s = war_start("ottoman", 1)
    start_war(s, "ottoman", "russia")
    start_war(s, "germany", "russia")
    army = next(u for u in s.units.values() if u.owner == "ottoman")
    for unit in [u for u in s.units.values() if u is not army]:
        del s.units[unit.id]

    def takes(owner, city):
        army.owner = owner
        place = s.cities[city].hex
        army.hex = next(h for h in neighbors(place) if s.tiles[h].terrain != ".")
        s.tiles[army.hex].controller = owner
        army.moves_left, army.has_moved = 2, False
        return [e.text for e in apply_action(s, owner, Move(army.id, place))]

    assert takes("ottoman", "kars") == ["The Ottoman Empire has taken Kars."]
    city = next(c for c in s.cities.values() if c.owner == "ottoman" and not c.capital)
    city.controller = s.tiles[city.hex].controller = "russia"
    assert takes("germany", city.id) == [
        f"Germany has won back {city.name} for the Ottoman Empire.",
        f"{city.name} is back in the hands of the Ottoman Empire."]
