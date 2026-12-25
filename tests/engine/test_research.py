import pytest

from obc.engine import economy, research
from obc.engine.actions import SetQueue, SetResearch, apply_action, parse_action
from obc.engine.combat import offensive_modifier, resolve_attack
from obc.engine.content import load_json, load_rules
from obc.engine.research import available_techs, effect_total, month_end_research
from tests.helpers import refused, tiny_state, war_start

TREE = {entry["id"]: entry for entry in load_json("research.json")["technologies"]}
REQUIRED = {"heavy_artillery", "creeping_barrage", "poison_gas", "gas_masks",
            "air_reconnaissance", "fighter_aircraft", "tanks", "infiltration_tactics",
            "combined_arms", "convoy_system", "unrestricted_submarine_doctrine",
            "rationing_administration", "war_industry_boards", "railway_logistics"}
EFFECT_KEYS = {"offensive_modifier", "defensive_modifier", "sub_effect", "blockade_resist",
               "food_efficiency", "industry_bonus", "unlock_unit"}


def home(*, industry=40):
    """A germany with one city."""
    state = tiny_state(["pppp"], ["GGGG"], [], cities=[("town", 0, 0)])
    state.cities["town"].industry = industry
    return state


def months(state, count, country="germany"):
    return [e for _ in range(count) for e in month_end_research(state, country)]


def next_month(date):
    year, month = map(int, date.split("-"))
    return f"{year + month // 12}-{month % 12 + 1:02d}"


def test_tree_is_valid():
    entries = load_json("research.json")["technologies"]
    assert len(TREE) == len(entries)
    assert 14 <= len(TREE) <= 18
    assert REQUIRED <= set(TREE)
    units = load_json("units.json")["kinds"]
    for tech in entries:
        assert tech["name"] and tech["blurb"] and tech["sources"]
        assert tech["review"] == "unreviewed"
        assert tech["cost"] > 0
        assert set(tech["requires"]) <= set(TREE)
        assert tech["effects"] and set(tech["effects"]) <= EFFECT_KEYS
        assert tech["effects"].get("unlock_unit", "army") in units
        assert "1914-08" <= tech["earliest"] <= "1918-11"
        # nothing can be finished before what it builds on has appeared
        assert all(TREE[r]["earliest"] <= tech["earliest"] for r in tech["requires"])
    finished = set()
    while ready := {t for t in TREE if t not in finished and set(TREE[t]["requires"]) <= finished}:
        finished |= ready
    assert finished == set(TREE)  # no cycles


def test_cannot_research_without_prerequisite():
    state = home()
    assert "heavy_artillery" in available_techs(state, "germany")
    assert "creeping_barrage" not in available_techs(state, "germany")
    for tech_id in ("creeping_barrage", "death_ray"):
        refused(state, "germany", SetResearch(tech_id))


def test_finished_research_cannot_be_chosen_again():
    state = home()
    state.countries["germany"].research_done = {"heavy_artillery"}
    assert "heavy_artillery" not in available_techs(state, "germany")
    assert "creeping_barrage" in available_techs(state, "germany")
    refused(state, "germany", SetResearch("heavy_artillery"))


def test_changing_research_loses_progress_but_choosing_it_again_does_not():
    state = home(industry=4)
    germany = state.countries["germany"]
    order = {"type": "set_research", "tech_id": "heavy_artillery"}
    apply_action(state, "germany", parse_action(order))
    months(state, 1)
    progress = germany.research_progress

    apply_action(state, "germany", SetResearch("heavy_artillery"))
    assert germany.research_progress == progress > 0

    apply_action(state, "germany", SetResearch("air_reconnaissance"))
    assert (germany.research_current, germany.research_progress) == ("air_reconnaissance", 0)


def test_progress_accumulates_and_completes():
    state = home(industry=8)
    germany = state.countries["germany"]
    points = round(8 * load_rules()["research"]["share"])
    needed = -(-TREE["heavy_artillery"]["cost"] // points)
    apply_action(state, "germany", SetResearch("heavy_artillery"))

    assert months(state, 1) == []
    assert germany.research_progress == points
    assert months(state, needed - 2) == []
    [event] = months(state, 1)

    assert germany.research_done == {"heavy_artillery"}
    assert (germany.research_current, germany.research_progress) == (None, 0)
    assert (event.kind, event.visible_to) == ("research_done", ["germany"])
    assert "heavy artillery" in event.text
    assert state.events == []  # the month loop records them
    assert months(state, 1) == []  # nothing chosen


def test_not_completed_before_earliest_month():
    state = home(industry=1000)
    germany = state.countries["germany"]
    germany.research_done = {"heavy_artillery", "creeping_barrage"}
    apply_action(state, "germany", SetResearch("tanks"))

    state.date = "1916-08"
    assert months(state, 3) == []
    assert germany.research_progress == TREE["tanks"]["cost"]  # no more than it needs

    state.date = "1916-09"
    assert len(months(state, 1)) == 1
    assert "tanks" in germany.research_done


def test_offensive_modifier_sums_completed_effects_and_caps_at_rule_max(monkeypatch):
    germany = home().countries["germany"]
    assert offensive_modifier(germany) == 0.0
    germany.research_done = {"creeping_barrage", "tanks", "gas_masks"}
    assert offensive_modifier(germany) == pytest.approx(
        TREE["creeping_barrage"]["effects"]["offensive_modifier"]
        + TREE["tanks"]["effects"]["offensive_modifier"])

    monkeypatch.setattr(research, "technologies",
                        lambda: {"wonder": {"effects": {"offensive_modifier": 5}}})
    germany.research_done = {"wonder"}
    assert offensive_modifier(germany) == load_rules()["combat"]["max_offensive_modifier"]


@pytest.mark.parametrize("country", ["germany", "britain", "france", "russia"])
def test_offensive_research_reaches_the_breakthrough_level_in_early_1918(country):
    """Choosing only what leads to attack, from the opening industry."""
    state = war_start(country, seed=1)
    nation = state.countries[country]
    order = ["heavy_artillery", "air_reconnaissance", "poison_gas", "creeping_barrage",
             "tanks", "infiltration_tactics", "combined_arms"]
    state.date = "1914-08"
    while offensive_modifier(nation) < 0.6 - 1e-9:
        assert state.date < "1919-01"
        if nation.research_current is None:
            chosen = next(t for t in order if t not in nation.research_done)
            apply_action(state, country, SetResearch(chosen))
        month_end_research(state, country)
        state.date = next_month(state.date)
    reached = state.date  # the first month the country fights with it

    assert "1917-12" <= reached <= "1918-04"


@pytest.mark.parametrize("technology, unit", [
    ("tanks", "tank_corps"), ("heavy_artillery", "heavy_artillery")])
def test_tanks_unlock_tank_corps_in_queues(technology, unit):
    state = home()
    refused(state, "germany", SetQueue("town", [unit]))
    state.countries["germany"].research_done = {technology}
    apply_action(state, "germany", SetQueue("town", [unit]))
    assert state.cities["town"].queue == [unit]


def test_effect_total_adds_up_one_key():
    britain = home().countries["britain"]
    assert effect_total(britain, "food_efficiency") == 0.0
    britain.research_done = {"railway_logistics", "rationing_administration", "convoy_system"}
    assert effect_total(britain, "food_efficiency") == pytest.approx(
        TREE["railway_logistics"]["effects"]["food_efficiency"]
        + TREE["rationing_administration"]["effects"]["food_efficiency"])
    assert effect_total(britain, "blockade_resist") == (
        TREE["rationing_administration"]["effects"]["blockade_resist"])


def test_defensive_research_strengthens_the_defender():
    def battle(done):
        state = tiny_state(["pp"], ["FG"], [("g1", "germany", 1, 0), ("f1", "france", 0, 0)],
                           war=[("germany", "france")])
        state.countries["france"].research_done = done
        return resolve_attack(state, state.units["g1"], state.units["f1"], "all_out")

    plain, prepared = battle(set()), battle({"defence_in_depth", "gas_masks"})

    assert prepared.defender_loss < plain.defender_loss
    assert prepared.attacker_loss > plain.attacker_loss


def test_industry_bonus_raises_industry_and_the_work_done_in_cities():
    state = home(industry=20)
    germany = state.countries["germany"]
    germany.research_done = {"war_industry_boards"}
    bonus = TREE["war_industry_boards"]["effects"]["industry_bonus"]
    expected = round(20 * (1 + bonus))
    assert expected > 20
    assert economy.industry_of(state, "germany") == expected

    before = germany.munitions
    economy.month_end_economy(state, "germany")
    made = germany.munitions - before
    assert made == expected // load_rules()["economy"]["costs"]["munitions"]


def test_industry_bonus_goes_to_each_city_by_its_own_industry():
    state = tiny_state(["ppp"], ["GGG"], [],
                       cities=[("large", 0, 0), ("middle", 1, 0), ("small", 2, 0)])
    for name, industry in (("large", 20), ("middle", 10), ("small", 4)):
        state.cities[name].industry = industry
        state.cities[name].queue = ["factory"]
    state.countries["germany"].research_done = {"war_industry_boards"}
    assert economy.industry_of(state, "germany") == 34 + 5

    economy.month_end_economy(state, "germany")

    # 15% more is 23, 11.5 and 4.6: the odd point goes where most of one was earned
    assert [city.progress for city in state.cities.values()] == [23, 11, 5]


def test_food_efficiency_stretches_the_harvest():
    def food_after(done):
        state = home()
        state.cities["town"].controller = "france"  # leave only the farms
        state.countries["germany"].food = 50
        state.countries["germany"].research_done = done
        economy.month_end_economy(state, "germany")
        return state.countries["germany"].food

    farm = load_json("countries.json")["countries"]["germany"]["farm_base"]
    efficiency = TREE["rationing_administration"]["effects"]["food_efficiency"]
    extra = round(farm * (1 + efficiency)) - farm
    assert extra > 0
    assert food_after({"rationing_administration"}) == food_after(set()) + extra


def test_effect_total_does_not_depend_on_the_order_of_addition(monkeypatch):
    # 0.1 + 0.2 is a hair over 0.3, which would round 5 x 1.3 up instead of down.
    monkeypatch.setattr(research, "technologies", lambda: {
        "a": {"effects": {"food_efficiency": 0.1}},
        "b": {"effects": {"food_efficiency": 0.2}},
    })
    germany = home().countries["germany"]
    germany.research_done = {"a", "b"}
    total = effect_total(germany, "food_efficiency")
    assert total == 0.3
    assert round(5 * (1 + total)) == round(5 * 1.3)


def test_months_to_finish_agrees_with_what_happens():
    for tech_id, date in (("heavy_artillery", "1914-08"), ("poison_gas", "1914-12")):
        s = home()
        s.date = date
        research.set_research(s, "germany", tech_id)
        s.countries["germany"].research_progress = 1
        expected = research.months_to_finish(s, "germany", tech_id)
        months_taken = 0
        while tech_id not in s.countries["germany"].research_done:
            month_end_research(s, "germany")
            s.date = next_month(s.date)
            months_taken += 1
        assert months_taken == expected > 1


def test_months_to_finish_counts_only_work_that_would_be_kept():
    s = home(industry=10)
    s.countries["germany"].research_current = "heavy_artillery"
    s.countries["germany"].research_progress = 11
    assert (research.months_to_finish(s, "germany", "heavy_artillery")
            < research.months_to_finish(s, "germany", "war_industry_boards"))
    s.cities["town"].industry = 0
    assert research.months_to_finish(s, "germany", "heavy_artillery") is None


def test_a_technology_is_far_off_if_more_than_a_year_away():
    s = home()
    year, month = map(int, TREE["tanks"]["earliest"].split("-"))
    s.date = f"{year - 1}-{month:02d}"
    assert not research.is_far_off(s, "tanks")
    s.date = f"{year - 2}-{month:02d}"
    assert research.is_far_off(s, "tanks")
