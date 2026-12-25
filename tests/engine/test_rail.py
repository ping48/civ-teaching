"""Moving an army by train between two cities of its country."""

import pytest

from obc.engine.actions import Entrench, Move, Rail, apply_action, parse_action
from obc.engine.content import load_rules
from obc.engine.hexgrid import distance
from obc.engine.hexgrid import offset_to_axial as at
from obc.engine.movement import rail_destinations
from tests.helpers import refused, tiny_state, war_start

RANGE = load_rules()["movement"]["rail_range"]


def track(owners, units=(("g", "germany", 0, 0),), cities=(("a", 0, 0), ("b", 4, 0)), **kwargs):
    return tiny_state(["p" * len(owners)], [owners], list(units), cities=list(cities), **kwargs)


def test_an_army_goes_by_rail_and_uses_all_its_moves():
    s = track("GGGGG")
    s.units["g"].entrench = 2
    assert apply_action(s, "germany", Rail("g", at(4, 0))) == []
    unit = s.units["g"]
    assert (unit.hex, unit.moves_left, unit.entrench, unit.has_moved) == (at(4, 0), 0, 0, True)
    refused(s, "germany", Rail("g", at(0, 0)))


def test_only_an_army_that_has_not_moved_can_board():
    s = track("GGGGG", cities=[("a", 0, 0), ("b", 4, 0), ("c", 1, 0)])
    apply_action(s, "germany", Move("g", at(1, 0)))
    assert s.units["g"].moves_left
    assert "already moved" in refused(s, "germany", Rail("g", at(4, 0)))
    s = track("GGGGG")
    apply_action(s, "germany", Entrench("g"))
    refused(s, "germany", Rail("g", at(4, 0)))


def test_rail_runs_only_between_cities_the_country_controls():
    s = track("GGGGG")
    assert "city" in refused(s, "germany", Rail("g", at(3, 0)))
    s.units["g"].hex = at(1, 0)
    assert "city" in refused(s, "germany", Rail("g", at(4, 0)))
    # An ally's city is no destination, and nor is an occupied one of one's own.
    s = track("GGGGF", allies=[("germany", "france")])
    refused(s, "germany", Rail("g", at(4, 0)))
    s = track("GGGGG", war=[("germany", "france")])
    s.cities["b"].controller = s.tiles[at(4, 0)].controller = "france"
    refused(s, "germany", Rail("g", at(4, 0)))


def test_the_line_must_run_over_friendly_land():
    friends = track("GGFGG", allies=[("germany", "france")])
    apply_action(friends, "germany", Rail("g", at(4, 0)))
    for owners, kwargs in (("GGFGG", {}), ("GGFGG", {"war": [("germany", "france")]}),
                           ("GGNGG", {})):
        s = track(owners, **kwargs)
        assert "line" in refused(s, "germany", Rail("g", at(4, 0)))


def test_rail_reaches_only_so_far():
    owners = "G" * (RANGE + 2)
    s = track(owners, cities=[("a", 0, 0), ("b", RANGE, 0), ("c", RANGE + 1, 0)])
    assert rail_destinations(s, s.units["g"]) == [at(RANGE, 0)]
    assert "far" in refused(s, "germany", Rail("g", at(RANGE + 1, 0)))


@pytest.mark.parametrize("enemy_at", [1, 5])
def test_no_trains_next_to_an_enemy_army(enemy_at):
    s = track("GGGGGG", units=[("g", "germany", 0, 0), ("f", "france", enemy_at, 0)],
              war=[("germany", "france")])
    assert rail_destinations(s, s.units["g"]) == []
    assert "enemy" in refused(s, "germany", Rail("g", at(4, 0)))


def test_an_occupied_city_takes_no_second_army():
    s = track("GGGGG", units=[("g", "germany", 0, 0), ("g2", "germany", 4, 0)])
    assert "already an army" in refused(s, "germany", Rail("g", at(4, 0)))


def test_an_unseen_enemy_stops_the_train_and_no_refusal_gives_it_away():
    # Far-off land Germany has taken, with an enemy army its government cannot see.
    s = track("GGGGFF", units=[("g", "germany", 0, 0), ("f", "france", 5, 0)],
              war=[("germany", "france")])
    s.tiles[at(4, 0)].controller = s.cities["b"].controller = "germany"
    [event] = apply_action(s, "germany", Rail("g", at(4, 0)))
    assert (event.kind, event.visible_to) == ("move_stopped", ["germany"])
    assert (s.units["g"].hex, s.units["g"].moves_left) == (at(0, 0), 0)


def test_petrograd_is_two_or_three_months_from_warsaw():
    s = war_start("russia", 1)
    armies = [u for u in s.units.values() if u.owner == "russia"]
    unit = armies[0]
    for other in armies[1:]:
        del s.units[other.id]
    unit.hex, warsaw = s.cities["petrograd"].hex, s.cities["warsaw"].hex
    months = 0
    while unit.hex != warsaw:
        unit.moves_left, unit.has_moved = 2, False
        to = min(rail_destinations(s, unit), key=lambda place: distance(place, warsaw))
        apply_action(s, "russia", Rail(unit.id, to))
        months += 1
    assert months in (2, 3)


def test_the_order_is_read_from_json():
    assert parse_action({"type": "rail", "unit_id": "g", "to": [4, 0]}) == Rail("g", (4, 0))


def test_the_range_is_measured_along_the_line_and_not_as_the_crow_flies():
    # Two cities 4 hexes apart with foreign land between them, and friendly land round it.
    s = tiny_state(["ppppp", "ppppp", "ppppp"], ["GFFFG", "GFFFG", "GGGGG"],
                   [("g", "germany", 0, 0)], cities=[("a", 0, 0), ("b", 4, 0)])
    assert distance(at(0, 0), at(4, 0)) <= RANGE < 8
    assert rail_destinations(s, s.units["g"]) == []
    assert "far" in refused(s, "germany", Rail("g", at(4, 0)))
