"""Small hand-drawn game states for tests."""

import pytest
from fastapi.testclient import TestClient

from obc.engine.actions import Action, IllegalAction, apply_action
from obc.engine.content import build_start_state, policies_of
from obc.engine.hexgrid import offset_to_axial
from obc.engine.state import City, Country, GameState, Tile, Unit

COUNTRY_LETTERS = {"G": "germany", "F": "france", "R": "russia", "A": "austria",
                   "B": "britain", "E": "belgium"}
POWERS = ["germany", "austria", "ottoman", "france", "britain", "russia", "italy"]
OWNER_LETTERS = COUNTRY_LETTERS | {"N": "neutral", " ": None}


def tiny_state(
    rows: list[str],
    owners: list[str],
    units: list[tuple],
    *,
    cities: list[tuple] = (),
    war: list[tuple[str, str]] = (),
    allies: list[tuple[str, str]] = (),
) -> GameState:
    """A war-phase game on a little map, seen by germany as the player.

    rows: terrain letters as in map.txt (. p f h m s d), in odd-r offset rows.
    owners: same shape; a key of OWNER_LETTERS per hex, space for sea.
    units: (id, owner, col, row) tuples; full moves, not entrenched.
    cities: (id, col, row) or (id, col, row, "port"); owned and controlled by
        whoever owns the land under it.
    war, allies: pairs of country ids, applied both ways.

    Every country in COUNTRY_LETTERS exists, whether or not it is on the map.
    """
    tiles = {}
    for row, (terrain_row, owner_row) in enumerate(zip(rows, owners, strict=True)):
        for col, (terrain, letter) in enumerate(zip(terrain_row, owner_row, strict=True)):
            owner = OWNER_LETTERS[letter]
            tiles[offset_to_axial(col, row)] = Tile(terrain, owner, owner, None)

    built = {}
    for cid, col, row, *flags in cities:
        place = offset_to_axial(col, row)
        tiles[place].city = cid
        owner = tiles[place].owner
        built[cid] = City(cid, cid.title(), place, owner, owner, industry=1,
                          port="port" in flags, capital=False, buildings=[], queue=[],
                          progress=0)

    countries = {cid: _country(cid) for cid in COUNTRY_LETTERS.values()}
    for a, b in war:
        countries[a].at_war_with.add(b)
        countries[b].at_war_with.add(a)
    for a, b in allies:
        countries[a].allies.add(b)
        countries[b].allies.add(a)

    return GameState(
        seed=1, rng_calls=0, turn=1, date="1914-08", phase="war", ending=None,
        player="germany", tiles=tiles, cities=built,
        units={
            uid: Unit(uid, owner, "army", offset_to_axial(col, row), strength=100,
                      entrench=0, experience=0, moves_left=2, supplied=True,
                      has_attacked=False)
            for uid, owner, col, row in units
        },
        countries=countries, us_entry=0, crisis={}, proposals=[], pending_decisions=[],
        people={}, events=[],
    )


def browser_at(app) -> TestClient:
    """A client that asks for the address a player's browser asks for."""
    return TestClient(app, base_url="http://127.0.0.1:8000")


def war_start(player: str, seed: int) -> GameState:
    """The opening state with the July Crisis skipped and no one at war."""
    state = build_start_state(player, seed)
    state.phase = "war"
    return state


def assert_valid(state: GameState) -> None:
    assert GameState.from_dict(state.to_dict()) == state
    places = [u.hex for u in state.units.values()]
    assert len(set(places)) == len(places)
    for nation in state.countries.values():
        assert nation.manpower >= 0 and nation.munitions >= 0
        assert not nation.at_war_with & nation.allies


def refused(state: GameState, country: str, action: Action) -> str:
    """Check that the action is rejected and leaves no trace; returns the message."""
    before = state.to_dict()
    with pytest.raises(IllegalAction) as error:
        apply_action(state, country, action)
    assert state.to_dict() == before
    return str(error.value)


def _country(cid: str) -> Country:
    return Country(
        id=cid, name=cid.title(), playable=True,
        controller="human" if cid == "germany" else "bot",
        at_war_with=set(), allies=set(), belligerent=False, manpower=100, munitions=100,
        food=80, army_morale=80, will=80, stability=80,
        policies={name: values[0] for name, values in policies_of(cid).items()}
        | {"conscription": "general"},
        research_current=None, research_progress=0, research_done=set(),
        trust={other: 50 for other in COUNTRY_LETTERS.values() if other != cid},
        dead_military=0, dead_civilian=0, hunger_months=0, government="original", readiness=0, aggressor=0,
    )
