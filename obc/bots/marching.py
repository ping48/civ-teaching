"""Finding the way over the map, and marching along it."""

from collections.abc import Collection, Iterable
from heapq import heappop, heappush

from obc.engine.actions import Action, Move
from obc.engine.content import NEUTRAL, SEA, load_rules
from obc.engine.hexgrid import Hex, distance, neighbors
from obc.engine.movement import reachable, sea_around
from obc.engine.state import GameState, Unit

# Every hex from which the goal can be reached -> (the price of the way, the goal it leads to)
Field = dict[Hex, tuple[int, Hex]]


def ways_to(state: GameState, country: str, goals: Iterable[Hex]) -> Field:
    """The way to the nearest of the goals from everywhere, over land the country
    may enter and between friendly ports. Its own armies do not count as in the
    way, for they may move on; an enemy army makes the way dearer."""
    rules = load_rules()
    prices = rules["movement"]["terrain_cost"]
    side, enemies = state.side(country), state.countries[country].at_war_with
    open_to = side | enemies
    guarded = {u.hex for u in state.units.values() if u.owner in enemies}
    ports = [c.hex for c in state.cities.values() if c.port and c.controller in side]
    crossed: set[Hex] = set()  # seas already used
    field: Field = {}
    frontier = [(0, goal, goal) for goal in sorted(goals)]
    while frontier:
        spent, here, goal = heappop(frontier)
        tile = state.tiles.get(here)
        if (here in field or tile is None or tile.terrain == SEA or tile.owner == NEUTRAL
                or tile.controller not in open_to):
            continue
        field[here] = (spent, goal)
        onward = spent + prices[tile.terrain]
        if here in guarded:
            onward += rules["bots"]["enemy_in_the_way"]
        for step in neighbors(here):
            if step not in field:
                heappush(frontier, (onward, step, goal))
        for water in neighbors(here) if here in ports else []:
            if water in crossed or water not in state.tiles or state.tiles[water].terrain != SEA:
                continue
            sea = sea_around(state, water) | {water}  # a port may lie on two seas
            crossed |= sea
            for port in ports:
                if port not in field and not sea.isdisjoint(neighbors(port)):
                    heappush(frontier, (spent + rules["bots"]["sea_crossing"], port, goal))
    return field


def march(state: GameState, unit: Unit, field: Field, taken: Collection[Hex] = ()) -> Hex | None:
    """The hex to go to now to get as near the goal as possible; None if the unit
    cannot get nearer. taken: hexes promised to others."""
    if unit.moves_left < 1 or unit.hex not in field:
        return None
    nearer = [(field[place], place) for place in reachable(state, unit.id)
              if place in field and place not in taken and field[place][0] < field[unit.hex][0]]
    return min(nearer)[1] if nearer else None


def armies_of(state: GameState, country: str) -> list[Unit]:
    return sorted((u for u in state.units.values() if u.owner == country), key=lambda u: u.id)


def transfer(state: GameState, country: str, intent: dict,
             busy: Collection[str]) -> list[Action]:
    start, goal = state.cities[intent["from_city"]], state.cities[intent["to_city"]]
    if goal.controller not in state.side(country):
        return []
    field = ways_to(state, country, [goal.hex])
    radius = load_rules()["bots"]["transfer_radius"]
    near = sorted((distance(u.hex, start.hex), u.id) for u in armies_of(state, country)
                  if u.id not in busy and distance(u.hex, start.hex) <= radius)
    actions: list[Action] = []
    taken: set[Hex] = set()
    for _, unit_id in near[:intent["units"]]:
        step = march(state, state.units[unit_id], field, taken)
        if step:
            actions.append(Move(unit_id, step))
            taken.add(step)
    return actions
