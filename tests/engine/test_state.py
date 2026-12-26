import json
from dataclasses import MISSING, fields

from obc.engine.content import build_start_state
from obc.engine.state import Country, Event, GameState


def test_round_trip_is_exact():
    s = build_start_state("germany", seed=7)
    s.countries["germany"].at_war_with.add("france")
    s.events.append(Event("test", 1, ["*"], "text", {"dead": 5}))
    assert GameState.from_dict(json.loads(json.dumps(s.to_dict()))) == s


def test_dict_shares_nothing_with_the_state():
    a = build_start_state("germany", seed=7)
    d = a.to_dict()
    b = GameState.from_dict(d)
    b.crisis["tension"] = 1
    b.countries["germany"].trust["france"] = 0
    b.cities["berlin"].queue.append("army")
    assert a.to_dict() == d


def test_rng_continues_after_reload():
    a = build_start_state("france", 3)
    first = a.rng().random()
    b = GameState.from_dict(a.to_dict())
    second = b.rng().random()
    assert second != first
    assert second == a.rng().random()


def test_every_field_that_starts_empty_survives_saving():
    s = build_start_state("france", 1)
    s.unrestricted_since, s.us_war_since, s.proposals_made = 30, 32, 4
    s.ceasefire_notices = {"austria|italy": 3}
    s.months_of_war = [{"at_war": True, "attacked": False, "beside": {"britain": 3000}}]
    s.ceasefire_notices_by = {"austria|italy": "italy"}
    s.ceasefire_causes = {"austria|italy": "austria", "france|italy": None}
    s.deserted_months = {"italy|austria|germany": 1}
    s.minor_rules_fired = ["belgium_resists"]
    s.secret_alliances = ["germany|ottoman"]
    s.events_at_end_turn, s.events_at_opening, s.events_at_last_opening = 12, 9, 5
    s.divergences = ["In your game Italy is still neutral."]
    france = s.countries["france"]
    france.ceasefires, france.cities_lost, france.cities_taken = {"italy"}, {"lille"}, {"metz"}
    france.decisions, france.policies_changed = {"france_joffre": "petain"}, {"rationing": 5}
    france.will_fraction, france.stability_fraction = -0.35, 0.25
    france.dead_military_at_month_start, france.blockaded_months = 1000, 7
    france.enemies_this_month = {"germany"}
    france.has_fought = france.fighting_at_month_start = True
    for kind, filled in ((GameState, s), (Country, france)):
        for f in fields(kind):  # a field added later has to be filled above
            default = f.default if f.default_factory is MISSING else f.default_factory()
            assert getattr(filled, f.name) != default, f.name

    assert GameState.from_dict(json.loads(json.dumps(s.to_dict()))) == s
