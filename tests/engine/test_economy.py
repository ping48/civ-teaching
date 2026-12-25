import pytest

from obc.engine import combat, economy, movement
from obc.engine import research as research_module
from obc.engine.actions import (Attack, Entrench, IllegalAction, Move, SetQueue, apply_action,
                                parse_action)
from obc.engine.content import build_start_state, load_json, load_rules
from obc.engine.hexgrid import offset_to_axial
from tests.helpers import tiny_state

ECONOMY = load_rules()["economy"]
RESEARCH = {
    "siege_guns": {"id": "siege_guns", "effects": {"unlock_unit": "heavy_artillery"}},
    "tanks": {"id": "tanks", "effects": {"unlock_unit": "tank_corps"}},
}


@pytest.fixture
def research(monkeypatch):
    monkeypatch.setattr(research_module, "technologies", lambda: RESEARCH)


def home(units=(), *, industry=5, war=()):
    """Four plains in a row: germany's, with a city on the first."""
    state = tiny_state(["pppp"], ["GGGG"], list(units), cities=[("town", 0, 0)], war=war)
    state.cities["town"].industry = industry
    return state


def months(state, country="germany", count=1):
    return [e for _ in range(count) for e in economy.month_end_economy(state, country)]


def built(state):
    return [u for u in state.units.values() if u.id != "g1"]


def test_city_finishes_army_after_enough_months_and_spends_manpower():
    state = home()
    state.countries["germany"].manpower = 500
    apply_action(state, "germany", SetQueue("town", ["army"]))
    needed = -(-ECONOMY["costs"]["army"] // 5)
    growth = load_json("countries.json")["countries"]["germany"]["manpower_growth"]

    assert months(state, count=needed - 1) == []
    assert not state.units
    events = months(state)

    [army] = state.units.values()
    assert (army.owner, army.kind, army.strength) == ("germany", "army", 100)
    assert army.hex == state.cities["town"].hex
    assert state.cities["town"].queue == []
    assert state.countries["germany"].manpower == (
        500 - ECONOMY["manpower_cost"]["army"] + needed * growth)
    assert [(e.kind, e.visible_to) for e in events] == [("unit_built", ["germany"])]
    assert state.events == []  # the month loop records them


def test_army_not_built_without_manpower_and_stays_queued():
    state = home(industry=50)
    state.countries["germany"].manpower = 0
    state.cities["town"].queue = ["army"]

    months(state)

    assert not state.units
    assert state.cities["town"].queue == ["army"]
    assert state.cities["town"].progress == ECONOMY["costs"]["army"]


def test_army_takes_the_nearest_free_hex_or_waits():
    state = home([("g1", "germany", 0, 0)], industry=50)
    state.countries["germany"].manpower = 500
    state.cities["town"].queue = ["army"]
    months(state)
    assert built(state)[0].hex == offset_to_axial(1, 0)

    full = tiny_state(["p.p"], ["G G"], [("g1", "germany", 0, 0)], cities=[("town", 0, 0)])
    full.cities["town"].industry = 50
    full.cities["town"].queue = ["army"]
    months(full)
    assert len(full.units) == 1
    assert full.cities["town"].queue == ["army"]


def test_empty_queue_makes_munitions():
    state = home()

    months(state)

    assert state.countries["germany"].munitions == 100 + 5 // ECONOMY["costs"]["munitions"]


def test_food_item_stays_in_the_queue_and_keeps_its_remainder():
    state = home(industry=ECONOMY["costs"]["food"] + 1)
    state.countries["germany"].food = 50
    state.cities["town"].queue = ["food"]
    farm = load_json("countries.json")["countries"]["germany"]["farm_base"]

    months(state)

    assert state.countries["germany"].food == 50 + farm + 1
    assert state.cities["town"].queue == ["food"]
    assert state.cities["town"].progress == 1


def test_captured_city_produces_for_its_controller():
    state = home()
    state.cities["town"].controller = "france"

    months(state, "germany")
    months(state, "france")

    assert state.countries["germany"].munitions == 100
    assert state.countries["france"].munitions > 100
    assert economy.industry_of(state, "germany") == 0
    assert economy.industry_of(state, "france") == 5


def test_captured_city_drops_an_item_its_new_holder_cannot_build(research):
    state = home()
    state.countries["germany"].research_done = {"tanks"}
    state.cities["town"].queue = ["tank_corps", "rail_depot"]
    state.cities["town"].controller = "france"

    months(state, "france")

    assert state.cities["town"].queue == ["rail_depot"]


def test_factory_adds_industry_and_cannot_be_built_twice():
    state = home(industry=ECONOMY["costs"]["factory"])
    apply_action(state, "germany", SetQueue("town", ["factory"]))

    months(state)

    assert state.cities["town"].buildings == ["factory"]
    assert economy.industry_of(state, "germany") == (
        ECONOMY["costs"]["factory"] + ECONOMY["factory_industry"])
    with pytest.raises(IllegalAction):
        apply_action(state, "germany", SetQueue("town", ["factory"]))
    state.cities["town"].buildings = []
    with pytest.raises(IllegalAction):
        apply_action(state, "germany", SetQueue("town", ["factory", "factory"]))


def test_reinforcement_spends_manpower_and_stops_at_zero():
    state = home([("g1", "germany", 0, 0), ("g2", "germany", 1, 0)])
    for unit in state.units.values():
        unit.strength = 50
    rate = ECONOMY["reinforce_rate"]
    state.countries["germany"].manpower = rate + 3

    months(state)

    assert [u.strength for u in state.units.values()] == [50 + rate, 53]
    assert state.countries["germany"].manpower == load_json(
        "countries.json")["countries"]["germany"]["manpower_growth"]


def test_reinforcement_stops_at_full_strength():
    state = home([("g1", "germany", 0, 0)])
    state.units["g1"].strength = 98

    months(state)

    assert state.units["g1"].strength == 100


def test_unsupplied_unit_wastes_away():
    state = home([("g1", "germany", 3, 0)])
    unit = state.units["g1"]
    unit.supplied, unit.strength = False, ECONOMY["attrition"] + 1
    manpower = state.countries["germany"].manpower

    assert months(state) == []
    assert unit.strength == 1
    assert state.countries["germany"].manpower >= manpower
    [event] = months(state)

    assert event.kind == "unit_lost"
    assert not state.units
    assert state.countries["germany"].dead_military == (
        (ECONOMY["attrition"] + 1) * load_rules()["combat"]["men_per_strength"])


def test_food_falls_when_armies_outgrow_farms():
    farm = load_json("countries.json")["countries"]["germany"]["farm_base"]
    count = farm + 3
    state = tiny_state(["p" * count], ["G" * count],
                       [(f"g{i}", "germany", i, 0) for i in range(count)])
    state.countries["germany"].food = ECONOMY["food_shortage"] + 1

    [event] = months(state)

    assert state.countries["germany"].food == ECONOMY["food_shortage"] + 1 - 3
    assert event.kind == "food_shortage"
    assert months(state) == []  # only said once


def test_blockade_hook_changes_food_and_food_stays_in_range(monkeypatch):
    monkeypatch.setattr(economy, "food_modifier_hook", lambda state, country: -500)
    state = home()

    months(state)

    assert state.countries["germany"].food == 0


@pytest.mark.parametrize("policy, scale", ECONOMY["conscription_growth"].items())
def test_conscription_scales_manpower_growth(policy, scale):
    state = home()
    state.countries["germany"].policies["conscription"] = policy
    growth = load_json("countries.json")["countries"]["germany"]["manpower_growth"]

    months(state)

    assert state.countries["germany"].manpower == 100 + round(growth * scale)


def test_every_country_can_run_a_month_from_the_start_map():
    state = build_start_state("germany", 1)
    for country in state.countries:
        economy.month_end_economy(state, country)


def test_set_queue_parses_from_json():
    action = parse_action({"type": "set_queue", "city_id": "town", "items": ["army", "food"]})

    assert action == SetQueue("town", ["army", "food"])
    for items in ("army", [1], None):
        with pytest.raises(IllegalAction):
            parse_action({"type": "set_queue", "city_id": "town", "items": items})


def test_unknown_queue_item_rejected():
    state = home()
    state.cities["town"].queue = ["army"]
    before = state.to_dict()

    with pytest.raises(IllegalAction):
        apply_action(state, "germany", SetQueue("town", ["army", "zeppelin"]))
    with pytest.raises(IllegalAction):
        apply_action(state, "germany", SetQueue("nowhere", ["army"]))
    with pytest.raises(IllegalAction):
        apply_action(state, "france", SetQueue("town", ["army"]))

    assert state.to_dict() == before


@pytest.mark.parametrize("kind, technology", [("heavy_artillery", "siege_guns"),
                                              ("tank_corps", "tanks")])
def test_unresearched_unit_kind_rejected(research, kind, technology):
    state = home()
    with pytest.raises(IllegalAction):
        apply_action(state, "germany", SetQueue("town", [kind]))

    state.countries["germany"].research_done = {technology}
    apply_action(state, "germany", SetQueue("town", [kind]))

    assert state.cities["town"].queue == [kind]


def test_rail_depot_gives_one_more_move_that_cannot_be_used_twice():
    state = home([("g1", "germany", 0, 0)])
    state.cities["town"].buildings = ["rail_depot"]
    unit = state.units["g1"]

    movement.reset_moves(state, "germany")
    assert unit.moves_left == movement.full_moves(unit) + ECONOMY["rail_depot_moves"]
    assert offset_to_axial(3, 0) in movement.reachable(state, "g1")

    apply_action(state, "germany", Move("g1", offset_to_axial(1, 0)))
    assert unit.moves_left == movement.full_moves(unit)
    with pytest.raises(IllegalAction):
        apply_action(state, "germany", Entrench("g1"))

    movement.reset_moves(state, "germany")
    assert unit.moves_left == movement.full_moves(unit)
    apply_action(state, "germany", Entrench("g1"))


def battlefield(*, kind="army", entrench=0, buildings=(), guns=()):
    """A german army facing a french one in a city, german guns where given."""
    state = tiny_state(["pppp"], ["GGFF"],
                       [("g1", "germany", 1, 0), ("f1", "france", 2, 0),
                        *(("guns", "germany", col, 0) for col in guns)],
                       cities=[("fort", 2, 0)], war=[("germany", "france")])
    state.units["g1"].kind = kind
    state.units["f1"].entrench = entrench
    state.cities["fort"].buildings = list(buildings)
    if guns:
        state.units["guns"].kind = "heavy_artillery"
    return state


def duel(**setup):
    state = battlefield(**setup)
    [event] = apply_action(state, "germany", Attack("g1", offset_to_axial(2, 0), "assault"))
    return event.data["attacker_loss"], event.data["defender_loss"]


def fight(**setup):
    """The same battle without the checks of an order."""
    state = battlefield(**setup)
    result = combat.resolve_attack(state, state.units["g1"], state.units["f1"], "assault")
    return result.attacker_loss, result.defender_loss


@pytest.mark.parametrize("battle", [duel, fight])
def test_fortress_defends_as_fully_dug_in(battle):
    assert battle(buildings=["fortress"]) == battle(entrench=ECONOMY["fortress_entrench"])
    assert battle(buildings=["fortress"]) != battle()


@pytest.mark.parametrize("entrench", [0, 1])
def test_fortress_leaves_the_defenders_own_entrenchment_alone(entrench):
    state = battlefield(entrench=entrench, buildings=["fortress"])

    apply_action(state, "germany", Attack("g1", offset_to_axial(2, 0), "assault"))

    assert state.units["f1"].hex == offset_to_axial(2, 0)
    assert state.units["f1"].entrench == entrench


def test_heavy_artillery_adds_to_an_adjacent_friendly_attack():
    alone, supported = duel(), duel(guns=[0])

    assert supported[0] < alone[0] and supported[1] > alone[1]


def test_heavy_artillery_further_off_adds_nothing():
    assert duel(guns=[3]) == duel()


def test_tank_corps_ignores_half_of_entrenchment():
    assert ECONOMY["tank_entrenchment_ignored"] == 0.5
    assert duel(kind="tank_corps", entrench=2) == duel(entrench=1)
