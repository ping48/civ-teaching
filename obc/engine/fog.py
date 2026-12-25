"""What one country can see of the game."""

from obc.engine.content import load_rules
from obc.engine.economy import industry_of
from obc.engine.hexgrid import Hex, distance
from obc.engine.state import GameState, pair_key

# Anything not listed is that country's (or that city's owner's) private affair.
# Allies are public too, except where the alliance is secret.
_PUBLIC_COUNTRY = ("id", "name", "playable", "belligerent", "at_war_with", "ceasefires",
                   "government")
# What a country's own screens show of it, with its industry. The rest of Country is
# bookkeeping, some of which would give away the judgement at the end.
_OWN_COUNTRY = (*_PUBLIC_COUNTRY, "allies", "manpower", "munitions", "food", "army_morale",
                "will", "stability", "policies", "research_current", "research_progress",
                "research_done")
# Of an army that is not its own, a country sees only this.
_FOREIGN_UNIT = ("id", "owner", "kind", "hex", "strength", "entrench")
# The industry is that of 1914. What has been built since is the holder's affair.
_PUBLIC_CITY = ("id", "name", "hex", "owner", "controller", "port", "capital", "industry")


def visible_hexes(state: GameState, country: str) -> set[Hex]:
    """The country's own land, and all that is near its own or friendly units."""
    sight = load_rules()["movement"]["sight"]
    seen = {place for place, tile in state.tiles.items() if tile.owner == country}
    side = state.side(country)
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
        "you": {key: full["countries"][country][key] for key in _OWN_COUNTRY}
        | {"industry": industry_of(state, country)},
        "countries": {
            cid: {key: entry[key] for key in _PUBLIC_COUNTRY}
            | {"allies": _known_allies(state, country, cid)}
            for cid, entry in full["countries"].items()
        },
        "tiles": full["tiles"],
        "cities": {
            cid: city if city["controller"] == country
            else {key: city[key] for key in _PUBLIC_CITY}
            for cid, city in full["cities"].items()
        },
        "units": {
            uid: unit if unit["owner"] == country else {key: unit[key] for key in _FOREIGN_UNIT}
            for uid, unit in full["units"].items() if tuple(unit["hex"]) in seen
        },
        "visible": sorted(list(place) for place in seen),
    }


def _known_allies(state: GameState, viewer: str, country: str) -> list[str]:
    return sorted(ally for ally in state.countries[country].allies
                  if viewer in (country, ally) or not is_secret_alliance(state, country, ally))


def is_secret_alliance(state: GameState, a: str, b: str) -> bool:
    """A secret alliance is out once the two are fighting a common enemy."""
    return (pair_key(a, b) in state.secret_alliances
            and not state.countries[a].at_war_with & state.countries[b].at_war_with)
