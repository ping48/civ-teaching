import json

from obc.engine import crisis, turn
from obc.engine.actions import CrisisChoice, apply_action
from obc.engine.content import build_start_state
from obc.engine.diplomacy import start_war
from obc.engine.fog import view_for, visible_hexes
from obc.engine.hexgrid import offset_to_axial as at
from obc.engine.state import GameState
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


def after_ottoman_choice(option: str):
    """August 1914, every government having done what it really did, but for the
    Ottoman choice of the last step."""
    state = turn.new_game("france", 1)

    def choose(s, country):
        if country == "ottoman" and s.crisis["step"] == 3:
            return option
        return crisis.historical_choice(s, country)

    while state.phase == "crisis":
        apply_action(state, "france", CrisisChoice(crisis.historical_choice(state, "france")))
        turn.continue_crisis(state, choose)
    return state


def allies_seen(state, viewer: str, of: str) -> list[str]:
    return view_for(state, viewer)["countries"][of]["allies"]


def test_secret_alliance_is_hidden_from_those_not_party_to_it():
    s = after_ottoman_choice("secret_alliance")
    assert "germany" in s.countries["ottoman"].allies
    assert allies_seen(s, "france", "ottoman") == []
    assert "ottoman" not in allies_seen(s, "france", "germany")
    assert "austria" in allies_seen(s, "france", "germany")  # a public alliance
    assert "germany" in allies_seen(s, "ottoman", "ottoman")
    assert "ottoman" in allies_seen(s, "germany", "germany")
    assert GameState.from_dict(json.loads(json.dumps(s.to_dict()))) == s


def test_secret_alliance_is_out_once_the_two_fight_the_same_enemy():
    s = after_ottoman_choice("secret_alliance")
    start_war(s, "ottoman", "russia")
    assert allies_seen(s, "france", "ottoman") == ["germany"]


def test_an_alliance_declared_openly_is_public():
    s = after_ottoman_choice("join_war")
    assert allies_seen(s, "france", "ottoman") == ["germany"]


def test_wars_and_ceasefires_between_others_are_public():
    s = front(war=[("austria", "russia"), ("britain", "russia")])
    s.stop_fighting("austria", "russia")
    countries = view_for(s, "germany")["countries"]
    assert countries["russia"]["at_war_with"] == ["britain"]
    assert countries["russia"]["ceasefires"] == ["austria"]


def test_own_view_holds_what_the_screens_need_and_no_bookkeeping():
    s = front(cities=[("berlin", 0, 0)])
    you = view_for(s, "germany")["you"]
    assert set(you) == {
        "id", "name", "playable", "government", "belligerent", "at_war_with", "allies",
        "ceasefires", "manpower", "industry", "munitions", "food", "army_morale", "will",
        "stability", "policies", "research_current", "research_progress", "research_done"}
    assert you["industry"] == 1


def test_of_a_foreign_army_only_what_can_be_seen_from_outside():
    units = view_for(front(), "germany")["units"]
    assert units["near"].keys() == {"id", "owner", "kind", "hex", "strength", "entrench"}
    assert {"experience", "supplied", "moves_left", "has_moved", "has_attacked"} <= set(units["g1"])
