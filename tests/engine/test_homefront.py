import pytest

from obc.engine import economy, homefront
from obc.engine.actions import (AnswerDecision, Attack, IllegalAction, SetPolicy, apply_action,
                                parse_action)
from obc.engine.content import load_json, load_rules, policies_of
from obc.engine.diplomacy import start_war
from obc.engine.hexgrid import offset_to_axial as at
from obc.engine.homefront import cost_of_peace, month_end_homefront, offer_decisions
from obc.engine.state import GameState
from tests.helpers import refused, tiny_state, war_start

RULES = load_rules()["homefront"]
COUNTRIES = load_json("countries.json")["countries"]
DECISIONS = load_json("decisions.json")["decisions"]
PLAYABLE = [cid for cid, entry in COUNTRIES.items() if entry["playable"]]
FRAGILE = ["russia", "austria", "ottoman"]


def at_war(state, *pairs):
    for a, b in pairs:
        start_war(state, a, b)
    return state


def lose_men(state, country, per_thousand):
    """Dead for one month, as a share of the country's people."""
    state.countries[country].dead_military += round(
        per_thousand * COUNTRIES[country]["population_thousands"])


def pressed(country, *, per_thousand=0.8, food=30, months=80):
    """Run a country at war through equal months of losses and hunger, up to its
    revolution. Returns the state and, by kind of event, the month it first came."""
    state = at_war(war_start("germany", 1),
                   (country, "france" if country != "france" else "germany"))
    first = {}
    for month in range(1, months + 1):
        state.turn = month
        lose_men(state, country, per_thousand)
        economy.month_end_economy(state, country)
        state.countries[country].food = food
        for event in month_end_homefront(state, country):
            first.setdefault(event.kind, month)
        if "revolution" in first:
            break
    return state, first


def quiet_state():
    return tiny_state(["pppp"], ["GGFF"], [("g1", "germany", 1, 0), ("f1", "france", 2, 0)],
                      cities=[("essen", 0, 0), ("lille", 3, 0)], war=[("germany", "france")])


def month_end(state, country="germany"):
    return month_end_homefront(state, country)


# --- will, hunger, morale, stability

def test_heavy_losses_and_hunger_erode_will():
    calm, losses, hungry, starving = (quiet_state() for _ in range(4))
    lose_men(losses, "germany", 2)
    hungry.countries["germany"].food = RULES["hunger"][0]["food_below"] - 1
    starving.countries["germany"].food = 0

    for state in (calm, losses, hungry, starving):
        month_end(state)

    will = [s.countries["germany"].will for s in (calm, losses, hungry, starving)]
    assert will[1] < will[0] and will[3] < will[2] < will[0]
    dead = [s.countries["germany"].dead_civilian for s in (calm, hungry, starving)]
    assert 0 == dead[0] < dead[1] < dead[2]
    assert [s.countries["germany"].hunger_months for s in (calm, hungry, starving)] == [0, 1, 1]


def test_only_the_new_dead_of_each_month_count():
    state = quiet_state()
    lose_men(state, "germany", 2)
    month_end(state)
    after = state.countries["germany"].will

    month_end(state)

    assert state.countries["germany"].will == after


def test_small_losses_add_up_over_the_months():
    state = quiet_state()
    state.countries["germany"].aggressor = 100  # no lift for a defender
    before = state.countries["germany"].will
    for _ in range(20):
        lose_men(state, "germany", 0.3)
        month_end(state)
    assert before - state.countries["germany"].will == pytest.approx(
        20 * 0.3 * RULES["will_per_dead_per_thousand"], abs=1)


def test_cities_lost_and_taken_move_will_once():
    state = quiet_state()
    nation = state.countries["germany"]
    state.cities["essen"].controller = "france"
    month_end(state)
    assert nation.will == 80 - RULES["will_per_city_lost"]
    month_end(state)
    assert nation.will == 80 - RULES["will_per_city_lost"]

    state.cities["essen"].controller = "germany"
    state.cities["lille"].controller = "germany"
    month_end(state)
    assert nation.will == 80 + RULES["will_per_city_taken"]


def test_a_country_seen_as_the_defender_holds_its_will_better():
    defender, aggressor = quiet_state(), quiet_state()
    aggressor.countries["germany"].aggressor = RULES["defender_aggressor_below"]
    for state in (defender, aggressor):
        for state.turn in range(1, 13):
            month_end(state)
    assert defender.countries["germany"].will > aggressor.countries["germany"].will == 80


def test_failed_attacks_wear_down_the_army_and_rest_restores_it():
    state = quiet_state()
    germany = state.countries["germany"]
    germany.army_morale = 60
    state.units["f1"].entrench = 3
    [battle] = apply_action(state, "germany", Attack("g1", at(2, 0), "assault"))
    assert battle.data["outcome"] == "held"
    month_end(state)
    worn = germany.army_morale
    assert worn < 60

    state.turn += 1
    state.units["g1"].has_attacked = False
    month_end(state)
    assert germany.army_morale > worn

    germany.army_morale = RULES["morale_rest_cap"]
    month_end(state)
    assert germany.army_morale == RULES["morale_rest_cap"]


def test_low_will_wears_down_army_and_government():
    low, steady = quiet_state(), quiet_state()
    low.countries["germany"].will = RULES["low_will"] - 15
    steady.countries["germany"].will = RULES["low_will"] + 5
    for state in (low, steady):
        month_end(state)
    assert low.countries["germany"].army_morale < steady.countries["germany"].army_morale == 80
    assert low.countries["germany"].stability < steady.countries["germany"].stability == 80


def test_a_country_at_peace_slowly_recovers():
    state = quiet_state()
    italy_like = state.countries["austria"]
    italy_like.will = italy_like.stability = 20
    for state.turn in range(1, 61):
        month_end(state, "austria")
    assert italy_like.will == italy_like.stability == RULES["peace_recovery_cap"]


# --- breaking points

@pytest.mark.parametrize("country", PLAYABLE)
def test_strikes_then_mutiny_then_revolution_in_that_order_under_sustained_pressure(country):
    _, first = pressed(country)
    assert first["strike"] < first["mutiny"] < first["revolution"]


def test_fragile_empires_break_sooner_than_britain_under_identical_pressure():
    broke = {c: pressed(c)[1]["revolution"] for c in [*FRAGILE, "britain"]}
    assert all(broke[c] <= broke["britain"] - 6 for c in FRAGILE), broke


def test_a_government_at_peace_can_fall():
    state = quiet_state()
    austria = state.countries["austria"]
    austria.stability = 0
    [event] = [e for e in month_end(state, "austria") if e.kind == "revolution"]
    assert event.data["ceasefires"] == []
    assert (austria.government, austria.stability) == ("successor", RULES["revolution_stability"])


def test_a_country_that_is_fed_and_loses_few_men_does_not_break():
    for country in PLAYABLE:
        _, first = pressed(country, per_thousand=0.1, food=80, months=52)
        assert first == {}, country


def test_strikes_cut_industry():
    state = quiet_state()
    state.cities["essen"].industry = 20
    state.countries["germany"].will = RULES["strike_will"]
    assert economy.industry_of(state, "germany") == 20
    state.countries["germany"].will -= 1
    assert economy.industry_of(state, "germany") == 16


def test_a_mutinous_army_will_not_attack():
    state = quiet_state()
    state.countries["germany"].army_morale = RULES["mutiny_morale"] - 5
    [mutiny] = [e for e in month_end(state) if e.kind == "mutiny"]
    assert mutiny.text.endswith(".")
    order = Attack("g1", at(2, 0), "probe")
    assert "refus" in refused(state, "germany", order)

    state.countries["germany"].army_morale = RULES["mutiny_morale"]
    apply_action(state, "germany", order)


def test_revolution_ends_wars_as_ceasefires_and_installs_successor():
    state = at_war(war_start("germany", 1),
                   ("russia", "germany"), ("russia", "austria"), ("france", "germany"))
    russia, germany = state.countries["russia"], state.countries["germany"]
    russia.stability, russia.will = 1, 0

    [event] = [e for e in month_end(state, "russia") if e.kind == "revolution"]

    assert event.visible_to == ["*"]
    assert (russia.government, russia.stability, russia.belligerent) == (
        "successor", RULES["revolution_stability"], False)
    assert (russia.at_war_with, russia.ceasefires) == (set(), {"germany", "austria"})
    assert (germany.at_war_with, germany.ceasefires) == ({"france"}, {"russia"})
    austria = state.countries["austria"]
    assert (austria.at_war_with, austria.ceasefires, austria.belligerent) == (
        set(), {"russia"}, False)
    assert germany.belligerent
    assert GameState.from_dict(state.to_dict()) == state


def test_no_attack_across_a_ceasefire():
    state = quiet_state()
    state.countries["france"].stability = state.countries["france"].will = 0
    month_end(state, "france")
    assert "ceasefire" in refused(state, "germany", Attack("g1", at(2, 0), "assault"))


def test_a_common_enemy_does_not_make_friends_of_countries_in_a_ceasefire():
    state = quiet_state()
    at_war(state, ("germany", "russia"), ("france", "russia"))
    state.stop_fighting("germany", "france")
    assert state.side("germany") == {"germany"}


def test_events_are_plain_sentences_and_not_logged_here():
    state, _ = pressed("russia")
    assert state.events == []
    broken = quiet_state()
    nation = broken.countries["germany"]
    nation.will = nation.army_morale = nation.food = 0
    nation.stability = 1
    events = month_end(broken)
    assert {e.kind for e in events} == {"hunger", "strike", "mutiny", "revolution"}
    assert all(e.text.endswith(".") and "Germany" in e.text for e in events)


# --- policies

def test_policy_restricted_to_its_country():
    state = quiet_state()
    refused(state, "france", SetPolicy("submarines", "restricted"))
    refused(state, "germany", SetPolicy("blockade", "on"))
    refused(state, "germany", SetPolicy("rationing", "severe"))
    refused(state, "germany", SetPolicy("prayer", "on"))
    apply_action(state, "germany",
                 parse_action({"type": "set_policy", "name": "submarines", "value": "restricted"}))
    assert state.countries["germany"].policies["submarines"] == "restricted"


def test_every_country_starts_with_a_valid_value_for_each_of_its_policies():
    state = war_start("germany", 1)
    for cid, nation in state.countries.items():
        allowed = policies_of(cid)
        assert set(nation.policies) == set(allowed)
        assert all(nation.policies[name] in allowed[name] for name in allowed)
    assert state.countries["britain"].policies["conscription"] == "regulars"


def test_a_policy_cannot_be_changed_again_at_once():
    state = quiet_state()
    apply_action(state, "germany", SetPolicy("rationing", "moderate"))
    for state.turn in range(1, 1 + RULES["policy_change_cooldown"]):
        assert "rationing" in refused(state, "germany", SetPolicy("rationing", "none"))
    apply_action(state, "germany", SetPolicy("censorship", "heavy"))  # each has its own wait
    state.turn += 1
    apply_action(state, "germany", SetPolicy("rationing", "none"))
    assert GameState.from_dict(state.to_dict()) == state


def test_choosing_the_policy_already_in_force_changes_nothing():
    state = quiet_state()
    before = state.to_dict()
    apply_action(state, "germany", SetPolicy("rationing", "none"))
    assert state.to_dict() == before


@pytest.mark.parametrize("name, value, steps", [
    ("rationing", "moderate", 1), ("rationing", "strict", 2), ("conscription", "total", 1),
    ("censorship", "heavy", 1), ("submarines", "unrestricted", 0), ("conscription", "regulars", 0)])
def test_tightening_a_policy_costs_something_once(name, value, steps):
    state = quiet_state()
    apply_action(state, "germany", SetPolicy(name, value))
    price = RULES["policy_tightening"].get(name, {})
    germany = state.countries["germany"]
    assert germany.will == 80 - steps * price.get("will", 0)
    assert germany.stability == 80 - steps * price.get("stability", 0)
    assert (germany.will + germany.stability < 160) == (steps > 0)


@pytest.mark.parametrize("name, tight, rating", [
    ("rationing", "strict", "will"), ("censorship", "heavy", "stability")])
def test_switching_a_policy_on_and_off_does_not_dodge_its_cost(name, tight, rating):
    def lost_per_month_in_force(toggling):
        state = quiet_state()
        nation = state.countries["germany"]
        nation.aggressor = 100
        loose = nation.policies[name]
        apply_action(state, "germany", SetPolicy(name, tight))
        in_force = 0
        for state.turn in range(1, 49):
            if toggling:  # off on every even month, as far as the rules allow
                try:
                    apply_action(state, "germany",
                                 SetPolicy(name, tight if state.turn % 2 else loose))
                except IllegalAction:
                    pass
            in_force += nation.policies[name] == tight
            month_end(state)
        return (80 - getattr(nation, rating)) / in_force

    assert lost_per_month_in_force(toggling=True) >= lost_per_month_in_force(toggling=False) > 0


def test_policy_costs_build_up_whatever_month_it_is():
    state = quiet_state()
    germany = state.countries["germany"]
    germany.aggressor = 100
    germany.policies["rationing"] = "strict"
    for _ in range(10):  # the turn stands still
        month_end(state)
    assert germany.will == 80 - 10 * RULES["policy_costs"]["rationing"]["strict"]["will"]


def test_strict_rationing_stretches_food_and_costs_will(monkeypatch):
    monkeypatch.setattr(economy, "food_modifier_hook", lambda state, country: -20)
    food, will = [], []
    for value in homefront.POLICIES["rationing"]:
        state = quiet_state()
        state.countries["germany"].policies["rationing"] = value
        for state.turn in range(1, 5):
            economy.month_end_economy(state, "germany")
            month_end(state)
        food.append(state.countries["germany"].food)
        state = quiet_state()
        state.countries["germany"].policies["rationing"] = value
        for state.turn in range(1, 13):
            month_end(state)
        will.append(state.countries["germany"].will)
    assert food[0] < food[1] < food[2]
    assert will[0] > will[1] > will[2]


def test_rationing_does_not_make_food_out_of_nothing(monkeypatch):
    monkeypatch.setattr(economy, "food_modifier_hook",
                        lambda state, country: 1 - COUNTRIES["germany"]["farm_base"])
    state = quiet_state()  # one army eats what is left of the harvest
    state.countries["germany"].policies["rationing"] = "strict"
    economy.month_end_economy(state, "germany")
    assert state.countries["germany"].food == 80


def test_heavy_censorship_slows_the_loss_of_will_and_costs_stability():
    light, heavy = quiet_state(), quiet_state()
    heavy.countries["germany"].policies["censorship"] = "heavy"
    for state in (light, heavy):
        for state.turn in range(1, 13):
            lose_men(state, "germany", 1)
            month_end(state)
    assert heavy.countries["germany"].will > light.countries["germany"].will
    assert 80 - 12 < heavy.countries["germany"].stability < light.countries["germany"].stability


def test_total_conscription_raises_manpower_and_cuts_industry():
    general, total = quiet_state(), quiet_state()
    total.countries["germany"].policies["conscription"] = "total"
    for state in (general, total):
        state.cities["essen"].industry = 20
    assert economy.industry_of(total, "germany") < economy.industry_of(general, "germany")
    for state in (general, total):
        economy.month_end_economy(state, "germany")
    assert total.countries["germany"].manpower > general.countries["germany"].manpower


# --- the price of peace

def test_cost_of_peace_grows_with_the_dead():
    s_1914, s_1916 = war_start("france", 1), war_start("france", 1)
    s_1916.countries["france"].dead_military = 900_000
    assert cost_of_peace(s_1916, "france", {}) > cost_of_peace(s_1914, "france", {}) > 0
    giving = cost_of_peace(s_1916, "france", {"cede": ["lille"]})
    gaining = cost_of_peace(s_1916, "france", {"gain": ["strasbourg"]})
    assert gaining < cost_of_peace(s_1916, "france", {}) < giving
    assert cost_of_peace(s_1914, "france", {"gain": ["strasbourg"] * 50}) == 0


# --- decisions

def decision_state(did):
    """The month the decision comes up, with everything its condition asks for."""
    entry = next(d for d in DECISIONS if d["id"] == did)
    state = war_start("germany", 1)
    nation = state.countries[entry["country"]]
    state.date = entry["from"]
    condition = entry.get("condition", {})
    if condition.get("at_war"):
        at_war(state, (nation.id, "serbia"))
    if enemy := condition.get("at_war_with"):
        at_war(state, (nation.id, enemy))
    if ally := condition.get("allied_with"):
        nation.allies.add(ally)
    for name, values in condition.get("policies", {}).items():
        nation.policies[name] = values[0]
    nation.government = condition.get("government", nation.government)
    if below := condition.get("army_morale_below"):
        nation.army_morale = below - 1
    if below := condition.get("food_below"):
        nation.food = below - 1
    if city := condition.get("city_lost"):
        state.cities[city].controller = condition["at_war_with"]
    return state, entry


@pytest.mark.parametrize("did", [d["id"] for d in DECISIONS])
def test_every_decision_can_come_up_and_every_option_can_be_chosen(did):
    for number in range(len(decision_state(did)[1]["options"])):
        state, entry = decision_state(did)
        country = entry["country"]
        offer_decisions(state, country)
        assert {"id": did, "country": country} in state.pending_decisions
        option = entry["options"][number]
        before = state.to_dict()
        [event] = apply_action(state, country, AnswerDecision(did, option["id"]))
        assert option["label"] in event.text and event.visible_to == [country]
        assert state.countries[country].decisions == {did: option["id"]}
        assert {"id": did, "country": country} not in state.pending_decisions
        assert state.to_dict()["countries"][country] != before["countries"][country]
        assert GameState.from_dict(state.to_dict()) == state
        offer_decisions(state, country)
        assert did not in {d["id"] for d in state.pending_decisions}  # only once


def test_decisions_wait_for_their_dates_and_conditions():
    state, entry = decision_state("france_mutinies")
    state.date = "1917-04"
    state.countries["france"].decisions = {"france_spring_offensive": "cancel"}
    offer_decisions(state, "france")
    assert state.pending_decisions == []
    state.date = "1917-05"
    state.countries["france"].army_morale = 90
    offer_decisions(state, "france")
    assert state.pending_decisions == []
    state.date = "1917-06"
    state.countries["france"].army_morale = 40
    offer_decisions(state, "germany")
    assert not [d for d in state.pending_decisions if d["country"] == "france"]
    offer_decisions(state, "france")
    offer_decisions(state, "france")
    assert [d["id"] for d in state.pending_decisions if d["country"] == "france"].count(
        "france_mutinies") == 1


def test_answers_are_checked():
    state, entry = decision_state("france_mutinies")
    refused(state, "france", AnswerDecision("france_mutinies", "rest_only"))  # not offered yet
    offer_decisions(state, "france")
    refused(state, "france", AnswerDecision("france_mutinies", "surrender"))
    refused(state, "germany", AnswerDecision("france_mutinies", "rest_only"))
    order = {"type": "answer_decision", "decision_id": "france_mutinies", "option_id": "rest_only"}
    assert parse_action(order) == AnswerDecision("france_mutinies", "rest_only")


def test_unanswered_decision_takes_default_at_month_end():
    left, chosen = decision_state("austria_trentino")[0], decision_state("austria_trentino")[0]
    other = {"id": "germany_liner", "country": "germany"}
    for state in (left, chosen):
        offer_decisions(state, "austria")
        state.pending_decisions.append(other)
    apply_action(chosen, "austria", AnswerDecision("austria_trentino", "after_the_war"))

    events = month_end(left, "austria")
    month_end(chosen, "austria")

    assert left.pending_decisions == [other]  # another country's decision is left alone
    assert left.countries["austria"].decisions == {"austria_trentino": "after_the_war"}
    assert left.countries == chosen.countries
    assert [e.kind for e in events] == ["decision"]


@pytest.mark.parametrize("changed_by_hand", [True, False])
def test_a_default_does_not_undo_a_policy_set_since_the_decision_came_up(changed_by_hand):
    state, entry = decision_state("germany_bread_cards")
    germany = state.countries["germany"]
    state.turn = 6
    germany.policies_changed["rationing"] = 6 if changed_by_hand else 5
    germany.policies["rationing"] = "moderate"
    state.pending_decisions = [{"id": entry["id"], "country": "germany"}]
    stability = germany.stability
    month_end(state)
    assert germany.policies["rationing"] == ("moderate" if changed_by_hand else "none")
    assert germany.decisions == {entry["id"]: entry["default"]}
    default = next(o for o in entry["options"] if o["id"] == entry["default"])
    assert germany.stability == stability + default["effects"]["stability"]  # this still counts


def test_an_answer_given_by_hand_always_sets_its_policy():
    state, entry = decision_state("germany_bread_cards")
    offer_decisions(state, "germany")
    apply_action(state, "germany", SetPolicy("rationing", "moderate"))
    apply_action(state, "germany", AnswerDecision(entry["id"], "price_limits"))
    assert state.countries["germany"].policies["rationing"] == "none"


def test_decision_effects_stay_in_range_and_reach_beyond_the_country():
    state, _ = decision_state("germany_voting_reform")
    state.countries["germany"].will = 99
    offer_decisions(state, "germany")
    apply_action(state, "germany", AnswerDecision("germany_voting_reform", "reform_now"))
    assert state.countries["germany"].will == 100

    state, _ = decision_state("germany_unrestricted_submarines")
    offer_decisions(state, "germany")
    apply_action(state, "germany",
                 AnswerDecision("germany_unrestricted_submarines", "unrestricted"))
    assert state.countries["germany"].policies["submarines"] == "unrestricted"

    state, _ = decision_state("germany_liner")
    offer_decisions(state, "germany")
    apply_action(state, "germany", AnswerDecision("germany_liner", "spare_liners"))
    assert state.us_entry == 0
    state, _ = decision_state("austria_sixtus")
    trust = state.countries["germany"].trust["austria"]
    offer_decisions(state, "austria")
    apply_action(state, "austria", AnswerDecision("austria_sixtus", "secret_letter"))
    assert state.countries["germany"].trust["austria"] < trust


def test_a_decision_sets_its_policy_at_its_own_price():
    state, _ = decision_state("germany_bread_cards")
    germany = state.countries["germany"]
    germany.policies_changed["rationing"] = state.turn  # no waiting for a decision
    will, stability = germany.will, germany.stability
    offer_decisions(state, "germany")
    apply_action(state, "germany", AnswerDecision("germany_bread_cards", "ration"))
    option = homefront.decisions()["germany_bread_cards"]["options"][0]["effects"]
    assert germany.policies["rationing"] == option["set_policy"]["rationing"] != "none"
    assert germany.will == will + option["will"] and germany.stability == stability
    refused(state, "germany", SetPolicy("rationing", "none"))  # the answer holds for a while


def test_decisions_about_a_policy_always_say_what_it_becomes():
    for did, policy in (("germany_bread_cards", "rationing"), ("britain_food_queues", "rationing"),
                        ("britain_conscription", "conscription"), ("germany_liner", "submarines"),
                        ("germany_unrestricted_submarines", "submarines")):
        entry = homefront.decisions()[did]
        assert all(policy in o["effects"]["set_policy"] for o in entry["options"]), did
        assert policy in entry["condition"]["policies"]


def test_unrestricted_submarine_warfare_is_never_rewarded_at_home():
    seen = 0
    for entry in DECISIONS:
        choices = {o["effects"].get("set_policy", {}).get("submarines"): o["effects"]
                   for o in entry["options"]}
        if "unrestricted" not in choices:
            continue
        seen += 1
        for rating in ("will", "stability", "army_morale", "food", "munitions", "manpower"):
            harsh = choices["unrestricted"].get(rating, 0)
            assert harsh <= 0 and harsh <= choices["restricted"].get(rating, 0)
    assert seen == 2


def test_the_land_question_waits_for_a_new_government():
    state, _ = decision_state("russia_land")
    state.countries["russia"].government = "original"
    offer_decisions(state, "russia")
    assert "russia_land" not in {d["id"] for d in state.pending_decisions}


def test_decisions_content_valid():
    war_start("germany", 1)  # the loader checks the form, conditions and effects
    for cid in PLAYABLE:
        assert 6 <= sum(d["country"] == cid for d in DECISIONS) <= 10
    for entry in DECISIONS:
        assert len(entry["options"]) >= 2
        assert "1914-08" <= entry["from"] <= entry["until"] <= "1918-11"
        assert 2 <= sum(entry["text"].count(mark) for mark in ".?!") <= 4
        assert all(any(year in s for year in ("1914", "1915", "1916", "1917", "1918"))
                   for s in entry["sources"])
