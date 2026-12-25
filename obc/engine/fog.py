"""What one country can see of the game."""

from obc.engine.content import load_rules
from obc.engine.hexgrid import Hex, distance
from obc.engine.state import GameState

# Anything not listed is that country's (or that city's owner's) private affair.
_PUBLIC_COUNTRY = ("id", "name", "playable", "belligerent", "at_war_with", "allies",
                   "government")
_PUBLIC_CITY = ("id", "name", "hex", "owner", "controller", "port", "capital")


def visible_hexes(state: GameState, country: str) -> set[Hex]:
    """The country's own land, and all that is near its own or allied units."""
    sight = load_rules()["movement"]["sight"]
    seen = {place for place, tile in state.tiles.items() if tile.owner == country}
    side = {country, *state.countries[country].allies}
    for unit in state.units.values():
        if unit.owner in side:
            q, r = unit.hex
            seen.update(
                (q + dq, r + dr)
                for dq in range(-sight, sight + 1)
                for dr in range(-sight, sight + 1)
                if distance((0, 0), (dq, dr)) <= sight and (q + dq, r + dr) in state.tiles
            )
    return seen


def view_for(state: GameState, country: str) -> dict:
    """The map and the powers as this country knows them, ready for JSON.

    The map and who holds it are public; armies show only where they can be seen.
    """
    seen = visible_hexes(state, country)
    full = state.to_dict()
    return {
        "country": country,
        "you": full["countries"][country],
        "countries": {
            cid: {key: entry[key] for key in _PUBLIC_COUNTRY}
            for cid, entry in full["countries"].items()
        },
        "tiles": full["tiles"],
        "cities": {
            cid: city if city["controller"] == country
            else {key: city[key] for key in _PUBLIC_CITY}
            for cid, city in full["cities"].items()
        },
        "units": {
            uid: unit for uid, unit in full["units"].items() if tuple(unit["hex"]) in seen
        },
        "visible": sorted(list(place) for place in seen),
    }
