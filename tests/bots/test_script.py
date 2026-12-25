import pytest

from obc.bots import script
from obc.bots.line import fill_gaps, gaps
from obc.bots.marching import ways_to
from obc.bots.peace import ready_to_stop
from obc.bots.script import intent_to_actions, intents_for, planned_research, standing_intent
from obc.engine.actions import (Attack, BreakAlliance, DeclareWar, Move, Propose, SetPolicy,
                                SetQueue, SetResearch)
from obc.engine.content import load_json, load_rules, policies_of
from obc.engine.diplomacy import PROPOSAL_TERMS, start_war
from obc.engine.economy import city_efforts, nearest_free_hex, raise_unit
from obc.engine.hexgrid import distance
from obc.engine.hexgrid import offset_to_axial as at
from tests.helpers import POWERS, tiny_state, war_start

RULES = load_rules()["bots"]
MONTHS = [f"{year}-{month:02}" for year in range(1914, 1919) for month in range(1, 13)
          if "1914-08" <= f"{year}-{month:02}" <= "1918-11"]
FIELDS = {  # kind -> the fields it must have; "otherwise" and "against" may be left out
    "offensive": {"toward", "commitment", "share"}, "defend": {"front_city"},
    "transfer": {"from_city", "to_city", "units"}, "policy": {"name", "value"},
    "research": {"tech"}, "queue": {"emphasis"}, "declare_war": {"target"},
    "join_war": {"side"}, "propose": {"to", "offer", "terms"}}


def every_intent():
    return [(country, month, intent) for country in POWERS for month in MONTHS
            for intent in intents_for(country, month)]


def front(**kwargs):
    """Germany (west) and France (east) at war on a strip of plain."""
    return tiny_state(["pppppppp"], ["GGGGFFFF"], [("g", "germany", 1, 0), ("f", "france", 6, 0)],
                      cities=[("metz", 0, 0), ("paris", 7, 0)], war=[("germany", "france")],
                      **kwargs)


def go_for(city, share=1.0, **more):
    return {"kind": "offensive", "toward": city, "commitment": "assault", "share": share, **more}


# The files


def test_scripts_cover_every_month_for_all_seven():
    for country in POWERS:
        data = load_json(f"scripts/{country}.json")
        assert list(data["months"]) == MONTHS, country
        assert data["review"] in ("unreviewed", "checked")
        assert len(data["sources"]) > 3


def test_script_intents_reference_real_ids():
    cities = {c["id"] for c in load_json("cities.json")["cities"]}
    techs = {t["id"] for t in load_json("research.json")["technologies"]}
    countries = set(load_json("countries.json")["countries"])
    for country, month, intent in every_intent():
        where = f"{country} {month} {intent}"
        kind = intent["kind"]
        assert FIELDS[kind] <= set(intent), where
        assert set(intent) <= FIELDS[kind] | {"kind", "otherwise", "against", "armistice"}, where
        named = [intent[key] for key in ("toward", "front_city", "from_city", "to_city")
                 if key in intent] + intent.get("otherwise", [])
        named += [city for listed in intent.get("terms", {}).values() for city in listed]
        assert set(named) <= cities, where
        assert set(intent.get("against", [])) <= countries, where
        assert intent.get("target", intent.get("to", "usa")) in countries, where
        match kind:
            case "offensive":
                assert intent["commitment"] in load_rules()["combat"]["commitment"], where
                assert 0 < intent["share"] <= 1, where
            case "policy":
                assert intent["value"] in policies_of(country)[intent["name"]], where
            case "research":
                assert intent["tech"] in techs, where
            case "queue":
                assert intent["emphasis"] in RULES["army_share"], where
            case "join_war":
                assert intent["side"] in script.SIDES, where
            case "propose":
                assert set(intent["terms"]) <= PROPOSAL_TERMS[intent["offer"]], where


def test_the_turning_points_are_in_the_scripts():
    def has(country, month, **wanted):
        return any(wanted.items() <= intent.items() for intent in intents_for(country, month))
    assert has("britain", "1914-08", kind="policy", name="blockade", value="on")
    assert has("ottoman", "1914-10", kind="join_war", side="central")
    assert has("italy", "1915-05", kind="join_war", side="entente", against=["austria"])
    assert has("germany", "1914-08", kind="offensive", toward="paris")
    assert has("germany", "1915-02", kind="policy", value="restricted")
    assert has("germany", "1916-02", kind="offensive", toward="verdun")
    assert has("germany", "1917-02", kind="policy", value="unrestricted")
    assert has("germany", "1918-03", kind="offensive", toward="paris")
    assert has("russia", "1916-06", kind="offensive", toward="lemberg")
    assert has("britain", "1916-07", kind="offensive", toward="lille")


def test_standing_orders_hold_until_the_next():
    assert standing_intent("germany", "1914-12", "queue")["emphasis"] == "armies"
    assert standing_intent("germany", "1915-01", "queue")["emphasis"] == "munitions"
    assert standing_intent("germany", "1914-07", "queue") is None
    assert planned_research("germany", "1914-10") == ["heavy_artillery", "war_industry_boards"]


# Offensives


def test_an_offensive_marches_on_the_city():
    s = front()
    [action] = intent_to_actions(s, "germany", go_for("paris"))
    assert action == Move("g", at(3, 0))


def test_an_empty_city_that_is_to_be_defended_is_manned():
    s = tiny_state(["pppppppp"], ["GGFFFFFF"], [("f", "france", 7, 0), ("g", "germany", 0, 0),
                                                 ("line", "france", 2, 0)],
                   cities=[("reims", 4, 0)], war=[("germany", "france")])
    [action] = intent_to_actions(s, "france", {"kind": "defend", "front_city": "reims"})
    assert action == Move("f", at(5, 0))
    s.units["f"].hex = at(5, 0)
    [action] = intent_to_actions(s, "france", {"kind": "defend", "front_city": "reims"})
    assert action == Move("f", at(4, 0))


def test_an_army_does_not_march_out_of_a_city_with_an_enemy_at_the_gates():
    """Or the enemy walks into Königsberg while its garrison is off to Warsaw."""
    s = tiny_state(["pppppp"] * 2, ["GGGGFF"] * 2,
                   [("g", "germany", 1, 0), ("f", "france", 0, 0)],
                   cities=[("metz", 1, 0), ("paris", 5, 0)], war=[("germany", "france")])
    [action] = intent_to_actions(s, "germany", go_for("paris"))
    assert action == Attack("g", at(0, 0), "assault")  # what it can do from the city
    s.units["f"].hex = at(5, 0)
    assert intent_to_actions(s, "germany", go_for("paris"))


def test_an_offensive_does_not_set_out_for_a_place_out_of_reach():
    """Or a British army would leave France to walk to Baghdad through Germany."""
    long = "p" * (RULES["offensive_reach"] + 2)
    s = tiny_state([long], ["G" + "F" * (len(long) - 1)], [("g", "germany", 0, 0)],
                   cities=[("near", len(long) - 2, 0), ("far", len(long) - 1, 0)],
                   war=[("germany", "france")])
    assert intent_to_actions(s, "germany", go_for("near"))
    assert not intent_to_actions(s, "germany", go_for("far"))


def test_an_offensive_attacks_what_is_in_the_way():
    s = front()
    s.units["g"].hex = at(5, 0)
    assert intent_to_actions(s, "germany", go_for("paris")) == [Attack("g", at(6, 0), "assault")]
    s.units["g"].strength = RULES["attack_strength"] - 1
    assert intent_to_actions(s, "germany", go_for("paris")) == []


def test_an_offensive_makes_do_with_the_shells_there_are():
    s = front()
    s.units["g"].hex = at(5, 0)
    s.countries["germany"].munitions = RULES["munitions_reserve"] + 1
    assert intent_to_actions(s, "germany", go_for("paris")) == [Attack("g", at(6, 0), "probe")]
    s.countries["germany"].munitions = RULES["munitions_reserve"]
    assert not any(isinstance(a, Attack) for a in intent_to_actions(s, "germany", go_for("paris")))


def test_a_port_on_two_seas_leads_on_to_both():
    """Like Kiel, between the North Sea and the Baltic."""
    s = tiny_state(["p.p.p"], ["G G G"], [("g", "germany", 4, 0)],
                   cities=[("hamburg", 0, 0, "port"), ("kiel", 2, 0, "port"),
                           ("danzig", 4, 0, "port")])
    assert set(ways_to(s, "germany", [at(0, 0)])) == {at(0, 0), at(2, 0), at(4, 0)}


def test_a_worn_out_army_makes_room_for_a_fresh_one():
    s = tiny_state(["pppppppp"] * 2, ["GGGGGFFF"] * 2,
                   [("worn", "germany", 4, 0), ("fresh", "germany", 3, 0), ("f", "france", 5, 0)],
                   cities=[("paris", 7, 0)], war=[("germany", "france")])
    s.units["worn"].strength = 10
    moves = [a for a in intent_to_actions(s, "germany", go_for("paris")) if a.unit_id == "worn"]
    assert len(moves) == 1 and isinstance(moves[0], Move)
    assert distance(moves[0].to, at(5, 0)) > 1


def test_intent_for_missing_target_yields_no_actions():
    s = front()
    assert intent_to_actions(s, "germany", go_for("metz")) == []  # its own
    s.cities["paris"].controller = "germany"
    assert intent_to_actions(s, "germany", go_for("paris")) == []
    s.cities["paris"].controller = "france"
    del s.units["g"]
    for intent in (go_for("paris"), {"kind": "defend", "front_city": "metz"},
                   {"kind": "transfer", "from_city": "metz", "to_city": "metz", "units": 2}):
        assert intent_to_actions(s, "germany", intent) == []


def test_an_offensive_goes_on_to_the_next_city_named():
    s = front()
    assert intent_to_actions(s, "germany", go_for("metz", otherwise=["paris"])) == [
        Move("g", at(3, 0))]


def test_the_way_leads_across_the_sea_between_friendly_ports():
    s = tiny_state(["ppp..ppp"], ["BBB  FFF"], [("b", "britain", 0, 0)],
                   cities=[("dover", 2, 0, "port"), ("calais", 5, 0, "port")],
                   allies=[("britain", "france")])
    field = ways_to(s, "britain", [at(7, 0)])
    assert at(0, 0) in field and at(3, 0) not in field
    s.countries["france"].allies.clear()
    s.countries["britain"].allies.clear()
    assert ways_to(s, "britain", [at(7, 0)]) == {}


# The line


def test_a_free_army_fills_a_gap_and_an_army_in_the_line_stays():
    s = tiny_state(["pppp"] * 3, ["GGFF"] * 3,
                   [("line", "germany", 1, 0), ("free", "germany", 0, 1)],
                   war=[("germany", "france")])
    places = gaps(s, "germany")
    assert at(1, 0) not in places and at(1, 1) in places
    [action] = fill_gaps(s, "germany", places)
    assert action.unit_id == "free" and action.to in places


def test_an_empty_city_is_manned_from_the_line():
    s = tiny_state(["pppp"] * 2, ["GGFF"] * 2, [("g", "germany", 1, 0)],
                   cities=[("metz", 1, 1)], war=[("germany", "france")])
    assert fill_gaps(s, "germany", gaps(s, "germany")) == [Move("g", at(1, 1))]


def test_a_transfer_moves_the_nearest_armies():
    s = tiny_state(["pppppppp"], ["GGGGGGGG"], [("a", "germany", 0, 0), ("b", "germany", 7, 0)],
                   cities=[("metz", 1, 0), ("posen", 6, 0)])
    order = {"kind": "transfer", "from_city": "metz", "to_city": "posen", "units": 1}
    assert intent_to_actions(s, "germany", order) == [Move("a", at(2, 0))]


# Everything else


def test_simple_intents_become_their_actions_and_stop_when_done():
    s = war_start("france", 1)
    policy = {"kind": "policy", "name": "submarines", "value": "restricted"}
    assert intent_to_actions(s, "germany", policy) == [SetPolicy("submarines", "restricted")]
    s.countries["germany"].policies["submarines"] = "restricted"
    assert intent_to_actions(s, "germany", policy) == []
    study = {"kind": "research", "tech": "heavy_artillery"}
    assert intent_to_actions(s, "germany", study) == [SetResearch("heavy_artillery")]
    s.countries["germany"].research_current = "poison_gas"
    assert intent_to_actions(s, "germany", study) == []


def test_production_feeds_the_country_first():
    s = war_start("france", 1)
    make = {"kind": "queue", "emphasis": "armies"}
    nation = s.countries["germany"]

    def ordered():
        return [a.items[0] for a in intent_to_actions(s, "germany", make)
                if isinstance(a, SetQueue)]
    assert "army" in ordered() and "food" not in ordered()
    nation.food, nation.policies["rationing"] = 10, "none"
    assert "food" in ordered() and "army" not in ordered()
    nation.food, nation.manpower = 90, 0
    assert set(ordered()) == {"munitions"}


def test_a_hungry_country_puts_only_part_of_its_work_into_food():
    """More of it when the script puts food first. It begins while there is still enough."""
    s = war_start("france", 1)
    berlin = s.cities["berlin"].hex
    for _ in range(20):
        raise_unit(s, "germany", "army", nearest_free_hex(s, "germany", berlin))
    s.countries["germany"].food = RULES["food_comfort"] - 1
    assert RULES["food_comfort"] >= 50

    def share_on_food(emphasis):
        for city in s.cities.values():
            city.queue = []
        orders = intent_to_actions(s, "germany", {"kind": "queue", "emphasis": emphasis})
        food = {a.city_id for a in orders if a.items == ["food"]}
        output = {c.id: effort for c, effort in city_efforts(s, "germany")}
        return sum(output[c] for c in food) / sum(output.values())
    assert 0 < share_on_food("munitions") < share_on_food("food") < 1


def test_production_counts_what_the_cities_really_make():
    """A factory in a captured city, a strike or research change it."""
    s = war_start("france", 1)
    make = {"kind": "queue", "emphasis": "food"}
    berlin = s.cities["berlin"].hex
    for _ in range(7):  # more armies than the farms can feed
        raise_unit(s, "germany", "army", nearest_free_hex(s, "germany", berlin))

    def cities_on_food():
        for city in s.cities.values():
            city.queue = []
        s.countries["germany"].food = 30
        return sum(a.items == ["food"] for a in intent_to_actions(s, "germany", make))
    before = cities_on_food()
    for city in s.cities.values():
        if city.controller == "germany":
            city.buildings.append("factory")
    assert 0 < cities_on_food() < before


def test_a_factory_is_built_where_there_is_none():
    s = war_start("france", 1)
    make = {"kind": "queue", "emphasis": "factory"}
    [first] = [a for a in intent_to_actions(s, "germany", make) if a.items == ["factory"]]
    s.cities[first.city_id].buildings.append("factory")
    [second] = [a for a in intent_to_actions(s, "germany", make) if a.items == ["factory"]]
    assert second.city_id != first.city_id


def test_italy_changes_sides_without_a_war_on_germany():
    s = war_start("germany", 1)
    order = {"kind": "join_war", "side": "entente", "against": ["austria"]}
    assert intent_to_actions(s, "italy", order) == []  # there is no war to join
    start_war(s, "austria", "russia")
    assert intent_to_actions(s, "italy", order) == [DeclareWar("austria"),
                                                    BreakAlliance("germany")]
    s.countries["italy"].government = "successor"
    assert intent_to_actions(s, "italy", order) == []


def test_a_script_declares_war_only_beside_a_friend():
    s = war_start("germany", 1)
    order = {"kind": "declare_war", "target": "ottoman"}
    assert intent_to_actions(s, "britain", order) == []
    start_war(s, "britain", "germany")
    start_war(s, "russia", "germany")
    start_war(s, "russia", "ottoman")
    assert intent_to_actions(s, "britain", order) == [DeclareWar("ottoman")]


def test_a_scripted_peace_gives_up_only_what_is_lost():
    s = war_start("germany", 1)
    start_war(s, "russia", "germany")
    order = {"kind": "propose", "to": "germany", "offer": "peace",
             "terms": {"cede": ["warsaw", "riga"]}}
    assert intent_to_actions(s, "russia", order) == []  # it can still fight
    s.countries["russia"].will = RULES["peace_will"] - 1
    s.cities["warsaw"].controller = "germany"
    assert intent_to_actions(s, "russia", order) == [
        Propose("germany", "peace", {"cede": ["warsaw"]})]


def test_a_weary_country_waits_for_an_ally_that_can_still_fight():
    s = tiny_state(["pp"], ["GF"], [], war=[("germany", "france"), ("germany", "russia")],
                   allies=[("france", "russia")])
    s.countries["france"].will = RULES["weary_will"] - 1
    assert not ready_to_stop(s, "france", "germany", {})
    s.countries["russia"].will = RULES["weary_will"] - 1
    assert ready_to_stop(s, "france", "germany", {})


@pytest.mark.parametrize("country", POWERS)
def test_every_intent_can_be_read_in_the_opening_state(country):
    s = war_start("germany", 1)
    for month in MONTHS:
        for intent in intents_for(country, month):
            intent_to_actions(s, country, intent)
