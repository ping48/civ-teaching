import pytest

from obc.engine import crisis
from obc.engine.actions import (Attack, CrisisChoice, DeclareWar, IllegalAction, Propose, SetPolicy,
                                Stop, apply_action, parse_action)
from obc.engine.content import load_rules
from obc.engine.diplomacy import make_peace, start_war
from obc.engine.hexgrid import neighbors
from obc.engine.judgement import judge
from obc.engine.state import GameState, Unit
from obc.engine.turn import TURN_ORDER, continue_crisis, end_turn, new_game
from tests.helpers import POWERS, refused, war_start



def idle(state, country):
    """A bot that does nothing."""


def historical_war(player):
    state = new_game(player, 1)
    while state.phase == "crisis":
        apply_action(state, player, CrisisChoice(crisis.historical_choice(state, player)))
        continue_crisis(state, crisis.historical_choice)
    return state


def small_war(player="germany"):
    """Only Germany and Russia are fighting."""
    state = war_start(player, 1)
    state.date, state.turn = "1914-08", 1
    start_war(state, "germany", "russia")
    return state


def kinds(events):
    return [event.kind for event in events]


# The start of the war


def test_new_game_starts_in_the_crisis_and_cannot_end_a_turn():
    state = new_game("france", 7)
    assert (state.phase, state.player, state.seed) == ("crisis", "france", 7)
    assert set(TURN_ORDER) == set(state.countries)
    before = state.to_dict()
    with pytest.raises(IllegalAction, match="July Crisis"):
        end_turn(state, idle)
    assert state.to_dict() == before


def test_the_first_month_is_set_up_when_the_crisis_becomes_a_war():
    state = new_game("russia", 1)
    unit = next(u for u in state.units.values() if u.owner == "russia")
    while state.phase == "crisis":
        assert not state.pending_decisions
        unit.moves_left, unit.supplied = 0, False
        apply_action(state, "russia", CrisisChoice(crisis.historical_choice(state, "russia")))
        continue_crisis(state, crisis.historical_choice)
    assert (state.phase, state.date, state.turn) == ("war", "1914-08", 1)
    assert unit.moves_left > 0 and unit.supplied
    assert {"id": "russia_vodka", "country": "russia"} in state.pending_decisions


# One month


def test_end_turn_advances_month_and_resets_moves():
    state = small_war()
    unit = next(u for u in state.units.values() if u.owner == "germany")
    unit.moves_left, unit.has_moved, unit.has_attacked = 0, True, True
    end_turn(state, idle)
    assert (state.date, state.turn, state.phase) == ("1914-09", 2, "war")
    assert unit.moves_left > 0 and not unit.has_moved and not unit.has_attacked


def test_the_year_turns():
    state = small_war()
    state.date = "1914-12"
    end_turn(state, idle)
    assert state.date == "1915-01"


def test_only_bots_are_asked_and_in_the_fixed_order():
    asked = []
    end_turn(small_war("france"), lambda state, country: asked.append(country))
    assert asked == ["germany", "austria", "ottoman", "britain", "russia", "italy"]


def test_rules_run_countries_only_dig_in():
    state = small_war()
    places = {u.id: u.hex for u in state.units.values() if u.owner == "serbia"}
    end_turn(state, idle)
    assert places and all(state.units[i].entrench == 1 and state.units[i].hex == place
                          for i, place in places.items())
    for _ in range(4):
        end_turn(state, idle)
    assert all(state.units[i].entrench == load_rules()["movement"]["max_entrench"] for i in places)


def test_every_event_of_the_month_is_logged_once_and_returned():
    state = small_war()
    apply_action(state, "germany", DeclareWar("france"))
    before = list(state.events)
    events = end_turn(state, lambda s, c: c == "italy" and apply_action(s, c, DeclareWar("greece")))
    assert state.events == before + events
    assert "war_declared" in kinds(events)
    # What there is to decide belongs to the month that begins.
    assert all(event.turn == (2 if event.kind == "decision_due" else 1) for event in events)


def test_the_first_news_of_the_war_begins_with_the_last_step_of_the_crisis():
    state = new_game("ottoman", 1)
    while state.phase == "crisis":
        last = state.crisis["step"]
        apply_action(state, "ottoman", CrisisChoice(crisis.historical_choice(state, "ottoman")))
        events = continue_crisis(state, crisis.historical_choice)
    unread = state.events[state.events_at_end_turn:]
    assert unread == events
    assert len({e.data["step"] for e in unread if e.kind == "crisis_move"}) == 1 and last == 3
    assert "war_declared" in kinds(unread)
    [due] = [e for e in unread if e.kind == "decision_due" and e.visible_to == ["ottoman"]]
    assert due.text == "Your government has to decide: Two German warships"


def test_a_month_ends_with_news_of_the_wars_of_others():
    state = historical_war("italy")

    def attack(s, country):
        for unit in [u for u in s.units.values() if u.owner == country]:
            for enemy in [u for u in s.units.values() if u.hex in neighbors(unit.hex)]:
                try:
                    apply_action(s, country, Attack(unit.id, enemy.hex, "probe"))
                except IllegalAction:
                    pass

    news = [e for _ in range(3) for e in end_turn(state, attack) if e.kind == "war_news"]
    assert news and all(e.visible_to == ["*"] for e in news)


def test_supply_is_judged_after_everyone_has_moved_and_again_for_the_new_month():
    state = small_war()
    unit = next(u for u in state.units.values() if u.owner == "germany")
    unit.supplied = False  # stale
    end_turn(state, idle)
    assert unit.supplied and unit.strength == 100

    def cut_off(state, country):
        for tile in state.tiles.values():
            if tile.controller == "germany":
                tile.controller = "russia"
        for city in state.cities.values():
            if city.controller == "germany":
                city.controller = "russia"

    end_turn(state, cut_off)
    assert not unit.supplied
    assert unit.strength == 100 - load_rules()["economy"]["attrition"]


def test_belligerents_grow_readier_and_neutrals_do_not():
    state = small_war()
    state.countries["germany"].readiness = 10
    state.countries["russia"].readiness = 99
    state.countries["italy"].readiness = 10
    end_turn(state, idle)
    assert state.countries["germany"].readiness == 10 + load_rules()["turn"]["readiness_recovery"]
    assert state.countries["russia"].readiness == 100
    assert state.countries["italy"].readiness == 10


def test_unanswered_decisions_get_their_default_and_new_ones_are_offered():
    state = small_war("russia")
    state.pending_decisions = [{"id": "russia_vodka", "country": "russia"}]
    end_turn(state, idle)
    assert "russia_vodka" in state.countries["russia"].decisions
    assert {"id": "russia_vodka", "country": "russia"} not in state.pending_decisions
    state = small_war("germany")
    state.date = "1914-12"
    end_turn(state, idle)
    assert {"id": "germany_bread_cards", "country": "germany"} in state.pending_decisions


@pytest.mark.parametrize("gun_attacks_itself", [False, True])
def test_allied_guns_serve_once_a_month(gun_attacks_itself):
    """They may support the player's attack or make their own, but not both."""
    state = small_war()
    start_war(state, "austria", "russia")
    army = next(u for u in state.units.values() if u.owner == "germany" and u.kind == "army")
    # A lone meeting place: the player's army, a Russian one and Austrian guns next to both.
    place, target, gun_hex = next(
        (a, b, c) for a in state.tiles for b in neighbors(a) for c in neighbors(a)
        if c in neighbors(b)
        and all(h in state.tiles and state.tiles[h].terrain == "p"
                and state.tiles[h].owner == "russia" for h in (a, b, c)))
    foe = next(u for u in state.units.values() if u.owner == "russia")
    army.hex, foe.hex = place, target
    guns = Unit("guns", "austria", "heavy_artillery", gun_hex, strength=100, entrench=0,
                experience=0, moves_left=1, supplied=True, has_attacked=False)
    state.units = {u.id: u for u in (army, foe, guns)}
    if not gun_attacks_itself:
        apply_action(state, "germany", Attack(army.id, target, "probe"))
        assert guns.has_attacked
    tried = []

    def austria_attacks(state, country):
        if country == "austria":
            try:
                apply_action(state, country, Attack("guns", foe.hex, "probe"))
                tried.append("attacked")
            except IllegalAction as refusal:
                tried.append(str(refusal))

    end_turn(state, austria_attacks)
    assert len(tried) == 1
    assert ("attacked" == tried[0]) if gun_attacks_itself else ("already attacked" in tried[0])
    assert not guns.has_attacked  # ready for the new month


def test_a_war_resumed_this_month_is_seen_by_the_small_countries():
    """Diplomacy comes before the minors: Greece joins France, which has only now
    gone back to war."""
    state = war_start("italy", 1)
    state.date, state.turn = "1917-06", 35
    state.countries["france"].ceasefires.add("germany")
    state.countries["germany"].ceasefires.add("france")
    state.ceasefire_notices["france|germany"] = 34
    events = end_turn(state, idle)
    assert kinds(events).index("war_resumed") < kinds(events).index("minor_joins")
    assert "germany" in state.countries["greece"].at_war_with


def test_a_player_out_of_the_war_still_governs():
    state = small_war("france")
    france = state.countries["france"]
    assert not france.belligerent
    munitions = france.munitions
    apply_action(state, "france", SetPolicy("rationing", "moderate"))
    end_turn(state, idle)
    assert france.munitions > munitions and france.policies["rationing"] == "moderate"


def test_same_seed_and_actions_give_the_same_game_also_after_saving():
    one, two = historical_war("britain"), historical_war("britain")
    for _ in range(3):
        end_turn(one, idle)
        two = GameState.from_dict(two.to_dict())
        end_turn(two, idle)
    assert one.to_dict() == two.to_dict()


# The end


def test_turn_52_is_november_1918_and_then_the_game_ends():
    state = small_war()
    state.turn, state.date = 51, "1918-10"
    end_turn(state, idle)
    assert (state.turn, state.date, state.phase) == (52, "1918-11", "war")
    events = end_turn(state, idle)
    assert (state.turn, state.date) == (52, "1918-11")
    assert (state.phase, state.ending) == ("ended", "armistice_1918")
    assert events[-1].kind == "armistice_1918" and events[-1].visible_to == ["*"]


def test_general_peace_ends_the_game_early():
    state = small_war()
    end_turn(state, idle)
    assert state.phase == "war"
    state.stop_fighting("germany", "russia")
    events = end_turn(state, idle)
    assert (state.phase, state.ending, state.date) == ("ended", "general_peace", "1914-09")
    assert events[-1].kind == "general_peace"


def test_gutted_player_nation_runs_to_the_end_without_error():
    state = historical_war("germany")
    germany = state.countries["germany"]
    for enemy in sorted(germany.at_war_with):  # as a revolution leaves it
        state.stop_fighting("germany", enemy)
    germany.government = "successor"
    germany.manpower = 0
    berlin = state.cities["berlin"]
    berlin.controller = state.tiles[berlin.hex].controller = "russia"
    state.units = {}
    months = 0
    while state.phase != "ended":
        end_turn(state, idle)
        months += 1
        assert months <= 52
    assert state.ending == "armistice_1918"
    assert len(judge(state, "germany").measures) == 4


def test_a_nation_that_falls_apart_while_at_war_also_reaches_the_end():
    state = historical_war("austria")
    austria = state.countries["austria"]
    state.units = {}
    austria.manpower = austria.stability = austria.will = austria.food = 0
    for city in state.cities.values():
        if city.owner == "austria":
            city.controller = state.tiles[city.hex].controller = "russia"
    events = end_turn(state, idle)
    assert "revolution" in kinds(events) and state.phase == "war"
    while state.phase != "ended":
        end_turn(state, idle)
    assert len(judge(state, "austria").measures) == 4


def test_stop_only_when_out_of_the_war():
    state = small_war()
    assert "war" in refused(state, "germany", Stop())
    end_turn(state, idle)
    state.countries["germany"].at_war_with.clear()
    state.countries["germany"].belligerent = False
    assert "player" in refused(state, "austria", Stop())
    events = apply_action(state, "germany", parse_action({"type": "stop"}))
    assert (state.phase, state.ending) == ("ended", "player_stopped")
    assert kinds(events) == ["player_stopped"]


def test_a_country_that_never_fought_cannot_stop():
    state = small_war("italy")
    assert "has not been in the war" in refused(state, "italy", Stop())
    apply_action(state, "italy", DeclareWar("austria"))
    assert "still at war" in refused(state, "italy", Stop())
    apply_action(state, "italy", Propose("austria", "ceasefire", {}))  # turned down
    make_peace(state, "italy", "austria", {})
    state = GameState.from_dict(state.to_dict())
    apply_action(state, "italy", Stop())
    assert state.ending == "player_stopped"


def test_double_end_after_game_over_rejected():
    state = small_war()
    state.date = "1918-11"
    end_turn(state, idle)
    before = state.to_dict()
    with pytest.raises(IllegalAction, match="over"):
        end_turn(state, idle)
    assert state.to_dict() == before
    refused(state, "germany", Stop())


def test_a_whole_game_from_the_crisis_to_the_armistice():
    state = historical_war("italy")
    for month in range(52):
        assert state.phase == "war", month
        end_turn(state, idle)
    assert (state.phase, state.ending, state.date) == ("ended", "armistice_1918", "1918-11")
    for country in POWERS:
        assert len(judge(state, country).measures) == 4
