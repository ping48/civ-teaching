import json

from obc.engine.content import build_start_state
from obc.engine.fog import view_for, visible_hexes
from obc.engine.hexgrid import offset_to_axial as at
from tests.helpers import tiny_state

WAR = [("germany", "france")]


def front(**kwargs):
    units = [("g1", "germany", 0, 0), ("near", "france", 2, 0), ("far", "france", 6, 0)]
    return tiny_state(["p" * 8], ["GFFFFFFF"], units, **{"war": WAR} | kwargs)


def test_view_hides_enemy_units_out_of_sight_and_shows_adjacent_ones():
    assert set(view_for(front(), "germany")["units"]) == {"g1", "near"}


def test_sight_is_own_land_plus_two_hexes_around_own_and_allied_units():
    s = front()
    assert visible_hexes(s, "germany") == {at(c, 0) for c in range(3)}
    s = tiny_state(["p" * 8], ["GFFFFFFR"], [("a1", "austria", 4, 0)],
                   allies=[("germany", "austria")])
    assert visible_hexes(s, "germany") == {at(c, 0) for c in (0, 2, 3, 4, 5, 6)}


def test_co_belligerents_armies_lend_their_sight():
    units = [("e1", "belgium", 4, 0)]
    s = tiny_state(["p" * 8], ["BFFFFFFF"], units,
                   war=[("britain", "germany"), ("belgium", "germany")])
    assert visible_hexes(s, "britain") == {at(c, 0) for c in (0, 2, 3, 4, 5, 6)}


def test_view_is_json_and_keeps_other_countries_affairs_private():
    s = front(cities=[("berlin", 0, 0), ("paris", 7, 0)])
    s.cities["paris"].queue.append("army")
    view = json.loads(json.dumps(view_for(s, "germany")))
    assert view["you"]["manpower"] == 100
    assert "manpower" not in view["countries"]["france"]
    assert view["countries"]["france"]["at_war_with"] == ["germany"]
    assert "queue" in view["cities"]["berlin"]
    assert "queue" not in view["cities"]["paris"]
    assert len(view["tiles"]) == 8
    assert list(at(1, 0)) in view["visible"]
    assert not {"seed", "rng_calls", "events"} & set(view)


def test_view_of_the_real_map_holds_border_armies_but_no_distant_ones():
    s = build_start_state("germany", 1)
    seen = view_for(s, "germany")["units"]
    assert {u for u in s.units if u.startswith("germany")} <= set(seen)
    assert "france_3" in seen  # Verdun, two hexes from Metz
    assert not {"britain", "ottoman", "greece"} & {u["owner"] for u in seen.values()}
