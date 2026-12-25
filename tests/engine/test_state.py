import json

from obc.engine.content import build_start_state
from obc.engine.state import Event, GameState


def test_round_trip_is_exact():
    s = build_start_state("germany", seed=7)
    assert GameState.from_dict(json.loads(json.dumps(s.to_dict()))).to_dict() == s.to_dict()


def test_round_trip_restores_types():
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


def test_rng_is_reproducible_across_reload():
    a = build_start_state("france", 3)
    b = GameState.from_dict(a.to_dict())
    assert [a.rng().random() for _ in range(3)] == [b.rng().random() for _ in range(3)]


def test_rng_continues_after_reload():
    a = build_start_state("france", 3)
    first = a.rng().random()
    b = GameState.from_dict(a.to_dict())
    second = b.rng().random()
    assert second != first
    assert second == a.rng().random()
