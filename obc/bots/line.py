"""Holding the line: garrisons, gaps and reserves."""

from collections.abc import Collection

from obc.bots.marching import armies_of, march, ways_to
from obc.engine.actions import Action, Move
from obc.engine.content import NEUTRAL, SEA, load_rules
from obc.engine.hexgrid import Hex, distance, neighbors
from obc.engine.movement import full_moves, reachable
from obc.engine.state import GameState, Unit


def facing_enemy(state: GameState, unit: Unit) -> bool:
    """Whether the unit stands next to an enemy army or to land an enemy holds."""
    return on_the_line(state, unit.hex, state.countries[unit.owner].at_war_with)


def on_the_line(state: GameState, place: Hex, enemies: set[str]) -> bool:
    return any(step in state.tiles and state.tiles[step].controller in enemies
               for step in neighbors(place))


def has_front(state: GameState, country: str, city_id: str) -> bool:
    """Whether an enemy holds land near the city."""
    enemies, radius = state.countries[country].at_war_with, load_rules()["bots"]["front_radius"]
    return any(tile.controller in enemies and distance(place, state.cities[city_id].hex) <= radius
               for place, tile in state.tiles.items())


def garrisons(state: GameState, country: str, intents: list[dict]) -> set[str]:
    """The country's armies in the cities it is to defend, where there is a front or the
    city stands on a border: the army at Kars waits there for its war."""
    foreign = set(state.countries) - state.side(country)
    named = {state.cities[i["front_city"]].hex: i["front_city"] for i in intents
             if i["kind"] == "defend"}
    return {u.id for u in armies_of(state, country)
            if u.hex in named and (has_front(state, country, named[u.hex])
                                   or on_the_line(state, u.hex, foreign))}


def gaps(state: GameState, country: str, near: Hex | None = None) -> list[Hex]:
    """Hexes of the line that no army holds, and land of the country's side that the
    enemy has taken but does not guard: on the country's own land, or near a place."""
    enemies = state.countries[country].at_war_with
    if not enemies:
        return []
    side = state.side(country)
    held = {u.hex for u in state.units.values()}
    radius = load_rules()["bots"]["front_radius"]
    found = []
    for place, tile in state.tiles.items():
        if tile.terrain == SEA or tile.owner == NEUTRAL or place in held:
            continue
        if near is None:
            if country not in (tile.owner, tile.controller):
                continue
        elif distance(place, near) > radius:
            continue
        lost = tile.controller in enemies and tile.owner in side
        if lost or tile.controller in side and on_the_line(state, place, enemies):
            found.append(place)
    return found


def fill_gaps(state: GameState, country: str, places: list[Hex],
              busy: Collection[str] = ()) -> list[Action]:
    """Send the armies that are free towards the places, one to each. An empty city
    is worth more than the line beside it, and is manned from there."""
    ready = [u for u in armies_of(state, country)
             if u.id not in busy and not u.has_moved and not u.has_attacked
             and u.moves_left >= full_moves(u)]
    actions: list[Action] = []
    taken: set[Hex] = set()
    open_places = set(places)
    for place in places:
        if state.tiles[place].city is None:
            continue
        guard = next((u for u in ready if distance(u.hex, place) == 1
                      and state.tiles[u.hex].city is None
                      and place in reachable(state, u.id)), None)
        if guard:
            ready.remove(guard)
            open_places.discard(place)
            actions.append(Move(guard.id, place))
            taken.add(place)

    free = [u for u in ready if not facing_enemy(state, u)]
    for _ in range(load_rules()["bots"]["passes"]):
        if not free or not open_places:
            break
        field = ways_to(state, country, open_places)
        waiting = []
        for unit in sorted((u for u in free if u.hex in field),
                           key=lambda u: (field[u.hex], u.id)):
            goal = field[unit.hex][1]
            if goal not in open_places:
                waiting.append(unit)  # another is on its way there: look again
                continue
            open_places.discard(goal)
            step = march(state, unit, field, taken)
            if step:
                actions.append(Move(unit.id, step))
                taken.add(step)
        free = waiting
    return actions


def defend(state: GameState, country: str, city_id: str,
           busy: Collection[str]) -> list[Action]:
    """Man the city, fill the gaps near it, and keep a few armies in reserve behind the
    line."""
    if not has_front(state, country, city_id):
        return []
    rules, city = load_rules()["bots"], state.cities[city_id].hex
    places = gaps(state, country, city)
    if (state.cities[city_id].controller in state.side(country) and city not in places
            and all(u.hex != city for u in state.units.values())):
        places.insert(0, city)
    actions = fill_gaps(state, country, places, busy)
    busy = {action.unit_id for action in actions} | set(busy)
    free = [u for u in armies_of(state, country) if u.id not in busy and not u.has_moved
            and u.moves_left >= full_moves(u) and not facing_enemy(state, u)]
    field = ways_to(state, country, [city])
    free = sorted((u for u in free if u.hex in field), key=lambda u: (field[u.hex], u.id))
    near = sum(field[u.hex][0] <= rules["front_radius"] for u in free)  # across a sea is not near
    taken = {action.to for action in actions}
    for unit in free[near:rules["front_reserve"]]:
        step = march(state, unit, field, taken)
        if step:
            actions.append(Move(unit.id, step))
            taken.add(step)
    return actions
