import json

import pytest

from obc.engine import diplomacy
from obc.engine.actions import (CrisisChoice, DeclareWar, Entrench, SetPolicy, apply_action,
                                parse_action)
from obc.engine.content import build_start_state, load_json, load_rules
from obc.engine.crisis import advance_crisis, crisis_view, historical_choice
from obc.engine.state import GameState
from tests.helpers import refused, war_start

RULES = load_rules()["crisis"]
POWERS = ["germany", "austria", "russia", "france", "britain", "italy", "ottoman"]
STEPS = ["blank_cheque", "ultimatum", "mobilization", "declarations"]


def step_of(state):
    return STEPS[state.crisis["step"]]


def options_of(step, country):
    return load_json("crisis.json")["steps"][STEPS.index(step)]["options"][country]


def restraint(state, country):
    """The choice of a power that backs down at every step."""
    return next(o["id"] for o in options_of(step_of(state), country) if o.get("restraint"))


def choosing(changes, otherwise=historical_choice):
    """A chooser: changes maps (step, country) to an option id, or a country to a chooser."""
    def choose(state, country):
        if country in changes:
            return changes[country](state, country)
        return changes.get((step_of(state), country)) or otherwise(state, country)
    return choose


def play_step(state, choose=historical_choice):
    if state.countries[state.player].controller == "human":
        apply_action(state, state.player, CrisisChoice(choose(state, state.player)))
    return advance_crisis(state, choose)


def play(choose=historical_choice, player="italy"):
    state = build_start_state(player, 1)
    while state.phase == "crisis":
        play_step(state, choose)
    return state


def at_war(state, a, b):
    assert (b in state.countries[a].at_war_with) == (a in state.countries[b].at_war_with)
    return b in state.countries[a].at_war_with


def standing(state, country):
    return {c.id: c.trust[country] for c in state.countries.values() if c.id != country}


# How the crisis ends


@pytest.mark.parametrize("player", POWERS)
def test_all_historical_choices_produce_the_historical_war(player):
    s = play(player=player)
    for central in ("germany", "austria"):
        assert s.countries[central].at_war_with == {"russia", "france", "britain", "serbia",
                                                    "belgium"}
    for neutral in ("italy", "ottoman"):
        assert not s.countries[neutral].at_war_with and not s.countries[neutral].belligerent
    assert s.countries["germany"].aggressor > s.countries["france"].aggressor
    assert (s.phase, s.ending, s.date, s.turn) == ("war", None, "1914-08", 1)
    assert s.proposals == []
    # Italy was not called, so its alliance stands and it has broken no word.
    assert s.countries["italy"].allies == {"germany", "austria"}
    assert s.countries["ottoman"].allies == {"germany"}
    assert s.crisis["declared"] == [
        ["austria", "serbia"], ["germany", "russia"], ["germany", "france"],
        ["germany", "belgium"], ["austria", "russia"], ["britain", "germany"]]


def test_the_defenders_are_seen_as_defenders():
    s = play()
    threshold = load_rules()["homefront"]["defender_aggressor_below"]
    for country in ("france", "britain", "russia", "serbia", "belgium"):
        assert s.countries[country].aggressor < threshold
    for country in ("germany", "austria"):
        assert s.countries[country].aggressor >= threshold


def test_peace_if_every_power_stands_down():
    s = play(restraint)
    assert (s.phase, s.ending) == ("ended", "peace_1914")
    assert diplomacy.all_at_peace(s)
    assert s.events[-1].kind == "peace_1914"


@pytest.mark.parametrize("country", POWERS)
def test_no_single_power_can_keep_the_peace(country):
    s = play(choosing({country: restraint}), player=country)
    assert s.phase == "war"
    assert any(at_war(s, a, b) for a in POWERS for b in POWERS)
    assert s.proposals == []


def test_germany_and_russia_together_can_still_keep_the_peace_at_the_last_step():
    s = play(choosing({("declarations", "germany"): "hold_back",
                       ("declarations", "russia"): "stand_down"}))
    assert (s.phase, s.ending) == ("ended", "peace_1914")
    assert at_war(s, "austria", "serbia")


def test_a_war_of_austria_and_serbia_alone_is_no_general_war():
    s = play(choosing({"austria": historical_choice}, otherwise=restraint))
    assert s.ending == "peace_1914"
    assert at_war(s, "austria", "serbia")


def test_east_first_germany_keeps_britain_out_but_pays_readiness():
    s = play(choosing({("declarations", "germany"): "east_first"}))
    real = play()
    assert not s.countries["britain"].at_war_with and not s.countries["belgium"].at_war_with
    assert at_war(s, "germany", "russia")
    assert at_war(s, "germany", "france")  # France stands by Russia
    assert s.countries["germany"].readiness == real.countries["germany"].readiness - 40


def test_attack_on_the_common_border_costs_readiness_and_does_not_bring_britain_in():
    s = play(choosing({("declarations", "germany"): "common_border"}))
    assert at_war(s, "germany", "france") and not s.countries["belgium"].at_war_with
    assert not s.countries["britain"].at_war_with
    assert s.countries["germany"].readiness == play().countries["germany"].readiness - 25


def test_a_promise_to_defend_belgium_does_not_cover_an_attack_on_france():
    def britain(option):
        return play(choosing({("declarations", "germany"): "common_border",
                              ("mobilization", "britain"): "promise_france",
                              ("declarations", "britain"): option}))
    assert not britain("defend_belgium").countries["britain"].at_war_with
    assert at_war(britain("beside_france"), "britain", "germany")


def test_the_outrage_over_belgium_comes_before_britain_enters():
    s = play()
    outrage = (load_rules()["diplomacy"]["belgium_outrage"]
               + RULES["attack_on_france_pressure"])
    assert s.crisis["british_pressure"] == outrage
    kinds = [e.kind for e in s.events]
    assert kinds.count("outrage") == 1
    britain = next(i for i, e in enumerate(s.events)
                   if e.kind == "war_declared" and e.data["country"] == "britain")
    assert kinds.index("outrage") < britain


def test_british_neutrality_costs_more_when_belgium_is_invaded():
    def loss(germany):
        s = play(choosing({("declarations", "germany"): germany,
                           ("declarations", "britain"): "stay_neutral"}))
        assert not s.countries["britain"].at_war_with
        return -s.countries["britain"].stability
    assert loss("through_belgium") > loss("common_border") > loss("east_first")


# The human's alliances are answered by the choices, not by a proposal


@pytest.mark.parametrize("option, fights", [("honour_alliance", True), ("stay_neutral", False)])
def test_the_choice_of_a_human_ally_answers_the_call(option, fights):
    s = play(choosing({("declarations", "germany"): "east_first",
                       ("declarations", "france"): option}), player="france")
    assert s.proposals == []
    assert at_war(s, "france", "germany") == fights
    assert ("russia" in s.countries["france"].allies) == fights
    assert ("alliance_broken" in [e.kind for e in s.events]) != fights


def test_a_pledge_to_austria_binds_germany_even_though_austria_attacked():
    held_back = choosing({("declarations", "germany"): "hold_back"})
    s = play(held_back)
    assert at_war(s, "russia", "austria") and not s.countries["germany"].at_war_with
    assert "austria" not in s.countries["germany"].allies
    # Without a pledge the treaty does not cover a war that Austria-Hungary began.
    s = play(choosing({"germany": restraint}))
    assert at_war(s, "russia", "austria") and not s.countries["germany"].at_war_with
    assert "austria" in s.countries["germany"].allies


def test_leaving_serbia_after_promising_support_costs_stability_and_trust():
    def russia_stays_out(changes):
        s = play(choosing({"germany": restraint,
                           ("mobilization", "russia"): "stay_at_peace_strength",
                           ("declarations", "russia"): "stand_down"} | changes))
        assert at_war(s, "austria", "serbia") and not s.countries["russia"].at_war_with
        return s.countries["russia"].stability, s.countries["greece"].trust["russia"]

    prepare = next(o for o in options_of("ultimatum", "russia") if o["id"] == "prepare")
    ask = next(o for o in options_of("ultimatum", "russia") if o["id"] == "ask_for_time")
    promised = russia_stays_out({})
    free = russia_stays_out({("ultimatum", "russia"): "ask_for_time"})
    own_cost = prepare["effects"]["stability"] - ask["effects"]["stability"]
    assert promised[0] <= free[0] + own_cost - RULES["broken_backing"]["stability"]
    assert promised[1] == free[1] - RULES["broken_backing"]["trust"]


def test_an_attacked_power_still_fights_beside_its_ally():
    """Germany did not want a war, but France attacked it: it does not desert Austria."""
    s = play(choosing({("declarations", "germany"): "hold_back",
                       ("declarations", "france"): "strike_first"}))
    assert at_war(s, "germany", "france") and at_war(s, "germany", "russia")
    assert "austria" in s.countries["germany"].allies


# Pressure within a step


def test_restraint_costs_stability_and_allied_trust():
    s = build_start_state("germany", 1)
    before = s.countries["germany"].stability
    trust = s.countries["austria"].trust["germany"]
    play_step(s, choosing({"germany": restraint}))
    assert s.countries["germany"].stability < before
    assert s.countries["austria"].trust["germany"] < trust


def test_backing_down_costs_more_when_the_tension_is_higher():
    def cost(tension):
        s = build_start_state("germany", 1)
        s.crisis["tension"] = tension
        option = next(o for o in crisis_view(s, "germany")["options"]
                      if o["id"] == "advise_patience")
        before = s.countries["germany"].stability
        play_step(s, choosing({("blank_cheque", "germany"): "advise_patience"}))
        assert s.countries["germany"].stability - before == option["stability"]  # as announced
        return -option["stability"]
    assert cost(80) - cost(0) == 80 // RULES["tension_per_stability"]


def stability_after_mobilization(country, option, neighbour, neighbours_option):
    s = build_start_state(country, 1)
    for _ in range(2):
        play_step(s)
    shown = next(o for o in crisis_view(s, country)["options"] if o["id"] == option)
    play_step(s, choosing({("mobilization", country): option,
                           ("mobilization", neighbour): neighbours_option}))
    return s.countries[country].stability, shown["unmobilized_cost"]


def test_a_neighbours_mobilization_makes_waiting_dearer_in_the_same_step():
    calm, shown = stability_after_mobilization("russia", "stay_at_peace_strength",
                                               "austria", "settle")
    alarmed, _ = stability_after_mobilization("russia", "stay_at_peace_strength",
                                              "austria", "war_on_serbia")
    assert calm - alarmed == shown == RULES["unmobilized_stability"]


@pytest.mark.parametrize("country, option", [
    ("russia", "general_mobilization"),  # it mobilizes
    ("germany", "prepare_quietly"), ("germany", "ultimatums")])  # no option that mobilizes
def test_who_mobilizes_or_cannot_does_not_pay_for_a_neighbour(country, option):
    calm, shown = stability_after_mobilization(country, option, "austria", "settle")
    alarmed, _ = stability_after_mobilization(country, option, "austria", "war_on_serbia")
    assert calm == alarmed and shown == 0


def test_the_earlier_a_power_mobilizes_the_readier_it_is():
    s = play()
    assert s.crisis["mobilized"] == ["austria", "russia", "germany", "france", "ottoman", "britain"]
    ready = [s.countries[c].readiness for c in s.crisis["mobilized"]]
    assert ready == [100, 90, 80, 70, 60, 50]
    assert s.countries["italy"].readiness < min(ready)
    assert s.countries["serbia"].readiness == s.countries["belgium"].readiness == 100


def test_late_mobilizer_has_lower_readiness():
    early = play(choosing({("mobilization", "france"): "mobilize_first"}))
    late = play()  # France mobilizes too, but one step later and after Germany
    assert early.crisis["mobilized"].index("france") < late.crisis["mobilized"].index("france")
    assert late.countries["france"].readiness < early.countries["france"].readiness
    assert early.countries["germany"].readiness < late.countries["germany"].readiness


# Content, view, saving and the rules on actions


def test_crisis_content_valid():
    steps = load_json("crisis.json")["steps"]
    assert [step["id"] for step in steps] == STEPS
    for step in steps:
        assert 3 <= step["narrative"].count(". ") + 1 <= 6
        for options in step["options"].values():
            assert any(o.get("restraint") for o in options)


def test_view_shows_the_step_and_does_not_give_history_away():
    s = build_start_state("austria", 1)
    view = crisis_view(s, "austria")
    assert view["step"] == "blank_cheque" and view["chosen"] is None
    assert [o["id"] for o in view["options"]] == [
        o["id"] for o in options_of("blank_cheque", "austria")]
    assert "historical" not in json.dumps(view)
    apply_action(s, "austria", CrisisChoice("ask_berlin"))
    assert crisis_view(s, "austria")["chosen"] == "ask_berlin"


def test_view_shows_what_an_option_costs_in_readiness():
    s = build_start_state("germany", 1)
    s.crisis["step"] = STEPS.index("declarations")
    readiness = {o["id"]: o["readiness"] for o in crisis_view(s, "germany")["options"]}
    assert readiness == {"through_belgium": 0, "common_border": -25, "east_first": -40,
                         "hold_back": 0}


def test_secret_moves_are_seen_only_by_those_who_knew():
    s = play()
    secret = [e for e in s.events if e.kind == "alliance"]
    assert [e.visible_to for e in secret] == [["ottoman", "germany"]]
    cheque = next(e for e in s.events if e.data.get("option") == "full_support")
    assert cheque.visible_to == ["germany", "austria"]


def test_choice_outside_current_step_rejected():
    s = build_start_state("germany", 1)
    refused(s, "germany", CrisisChoice("through_belgium"))
    refused(s, "germany", CrisisChoice("ask_berlin"))  # another country's
    refused(s, "serbia", CrisisChoice("full_support"))
    apply_action(s, "germany", CrisisChoice("full_support"))
    refused(s, "germany", CrisisChoice("treaty_only"))


def test_the_crisis_waits_for_the_player():
    s = build_start_state("germany", 1)
    before = s.to_dict()
    with pytest.raises(ValueError):
        advance_crisis(s, historical_choice)
    assert s.to_dict() == before


def test_the_crisis_runs_with_no_human_at_all():
    s = build_start_state("germany", 1)
    s.countries["germany"].controller = "bot"
    while s.phase == "crisis":
        advance_crisis(s, historical_choice)
    assert at_war(s, "germany", "france")


def test_events_are_returned_and_recorded():
    s = build_start_state("germany", 1)
    assert play_step(s) == s.events != []


def test_saving_in_the_middle_changes_nothing():
    s = build_start_state("france", 1)
    play_step(s)
    play_step(s)
    apply_action(s, "france", CrisisChoice("ten_kilometres"))
    loaded = GameState.from_dict(json.loads(json.dumps(s.to_dict())))
    for state in (s, loaded):
        advance_crisis(state, historical_choice)
        play_step(state)
    assert loaded.to_dict() == s.to_dict()


@pytest.mark.parametrize("action", [DeclareWar("france"), SetPolicy("rationing", "strict"),
                                    Entrench("germany_1")])
def test_only_crisis_choices_during_the_crisis(action):
    assert "July Crisis" in refused(build_start_state("germany", 1), "germany", action)


def test_no_crisis_choices_during_the_war():
    assert "over" in refused(war_start("germany", 1), "germany", CrisisChoice("full_support"))


@pytest.mark.parametrize("action", [CrisisChoice("full_support"), DeclareWar("france"),
                                    SetPolicy("rationing", "strict")])
def test_nothing_after_the_end(action):
    s = build_start_state("germany", 1)
    s.phase = "ended"
    assert "over" in refused(s, "germany", action)


def test_crisis_choice_parses():
    assert parse_action({"type": "crisis_choice", "option_id": "x"}) == CrisisChoice("x")
