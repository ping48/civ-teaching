"""The acceptance test of the design's promise that history pushes back: with every
great power following its historical script, the war must come out much as it did.

tools/replay_report.py shows why a game went as it did.
"""

import pytest

from obc.engine.content import load_json
from obc.engine.hexgrid import distance
from tests.helpers import assert_valid
from tools.replay_report import great_powers, run_all_bots

PLAYABLE = great_powers()


@pytest.mark.slow
@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5])
def test_all_bots_reproduce_the_shape_of_the_real_war(seed):
    s, snap = run_all_bots(seed)
    assert controller(snap["1914-12"], "paris") == "france"  # the Marne holds
    assert controller(snap["1914-12"], "brussels") == "germany"
    for d in ["1915-12", "1916-12", "1917-12"]:
        assert west_front_moved(snap["1914-12"], snap[d]) <= 3  # hexes: stalemate
    assert controller(snap["1915-12"], "warsaw") == "germany"
    assert out_of_war_by(s, "russia") in months("1917-03", "1918-06")
    assert joined(s, "italy") in months("1915-03", "1915-09")
    assert joined(s, "usa") in months("1917-01", "1917-09")
    assert (out_of_war_by(s, "germany") in months("1918-07", "1918-11")
            or s.ending == "armistice_1918")
    assert snap["1917-06"]["food"]["germany"] < 40
    for c in ("britain", "france"):  # the blockade does this, not the war in general
        assert snap["1917-06"]["food"][c] > snap["1917-06"]["food"]["germany"]
    for d in ("1914-12", "1916-12"):
        assert controller(snap[d], "verdun") == "france"
    end = snap["1918-11"]
    germany_is_out = not end["belligerent"]["germany"]
    assert germany_is_out or ground_won_in_the_west(snap["1918-06"], end) >= 1  # hexes
    assert germany_is_out or end["will"]["germany"] < 30
    for c in PLAYABLE:
        assert 0.5 <= s.countries[c].dead_military / real_dead(c) <= 2.0, c


@pytest.mark.slow
def test_replay_is_deterministic():
    s, _ = run_all_bots(1)
    assert s.phase == "ended"
    assert_valid(s)
    assert run_all_bots(1)[0].to_dict() == s.to_dict()


def controller(summary, city):
    return summary["cities"][city]


def west_front_moved(before, after):
    """How deep, in hexes, either side has got into land in the west that the other
    held before: 0 if the front is where it was."""
    return max(_depth(before, after, central) for central in (True, False))


def ground_won_in_the_west(before, after):
    """How deep, in hexes, the Entente has got into land the Central Powers held."""
    return _depth(before, after, False)


def _depth(before, after, central):
    """The farthest from its old line that the side has taken land in the west."""
    was, now = before["west"], after["west"]
    return max((min(distance(place, old) for old in was if was[old] == central)
                for place in was if now[place] == central != was[place]), default=0)


def months(first, last):
    """Every month from the first to the last, as dates like 1917-03."""
    year, month = map(int, first.split("-"))
    found = [first]
    while found[-1] < last:
        year, month = year + month // 12, month % 12 + 1
        found.append(f"{year}-{month:02}")
    return found


def date_of(turn):
    return months("1914-07", "1918-12")[turn]


def joined(state, country):
    """The month in which the country first went to war, or None."""
    for event in state.events:
        entered = {
            "war_declared": lambda data: [data["country"], data["target"]],
            "war_spreads": lambda data: data["countries"],
            "minor_joins": lambda data: [data["country"]],
            "us_joined": lambda data: [data["country"], data["target"]],
        }.get(event.kind)
        if entered and country in entered(event.data):
            return date_of(event.turn)
    return None


def out_of_war_by(state, country):
    """The month in which the last fighting of the country stopped for good, or None
    if it was still fighting at the end, or never fought."""
    if state.countries[country].at_war_with:
        return None
    stopped = {}  # enemy -> the turn in which the two last stopped
    for event in state.events:
        data = event.data
        if event.kind in ("ceasefire", "peace") and country in data["countries"]:
            enemy = next(c for c in data["countries"] if c != country)
            stopped.setdefault(enemy, event.turn)  # peace may follow a ceasefire
        elif event.kind == "war_resumed" and country in data["countries"]:
            stopped.pop(next(c for c in data["countries"] if c != country), None)
        elif event.kind == "revolution" and data["country"] == country:
            stopped |= {enemy: event.turn for enemy in data["ceasefires"]}
        elif event.kind == "revolution" and country in data["ceasefires"]:
            stopped[data["country"]] = event.turn
    return date_of(max(stopped.values())) if stopped else None


def real_dead(country):
    return load_json("outcomes.json")["countries"][country]["military_dead"]
