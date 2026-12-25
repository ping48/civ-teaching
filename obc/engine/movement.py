"""Where units may go, what moving takes over, and who is in supply.

The functions that change the state assume the change has been checked; the
checks that answer a player are in actions.py.
"""

from heapq import heappop, heappush

from obc.engine.content import NEUTRAL, SEA, load_json, load_rules
from obc.engine.hexgrid import Hex, distance, neighbors
from obc.engine.state import City, Event, GameState, Tile, Unit


def full_moves(unit: Unit) -> int:
    return load_json("units.json")["kinds"][unit.kind]["moves"]


def is_fresh(unit: Unit) -> bool:
    """Whether the unit has done nothing yet this month."""
    return not unit.has_moved and unit.moves_left >= full_moves(unit)


def is_open(state: GameState, country: str, tile: Tile) -> bool:
    """Whether the country's units may enter this land: it must be held by a
    friend or an enemy, and never belong to a neutral."""
    if tile.owner == NEUTRAL:
        return False
    return (tile.controller in state.side(country)
            or tile.controller in state.countries[country].at_war_with)


def unit_at(state: GameState, place: Hex) -> Unit | None:
    return next((u for u in state.units.values() if u.hex == place), None)


def _army_in_the_way(state: GameState, place: Hex, seen: set[Hex] | None) -> bool:
    return (seen is None or place in seen) and unit_at(state, place) is not None


def move_cost(state: GameState, unit: Unit, frm: Hex, to: Hex,
              seen: set[Hex] | None = None) -> int | None:
    """The price of the overland step from frm to its neighbour to, or None if
    the unit may never take it (off the map, sea, closed land, occupied).

    seen, here and below, is what the mover can see: armies outside it are taken
    not to be there. None means that all armies are known."""
    tile = state.tiles.get(to)
    if tile is None or tile.terrain == SEA:
        return None
    if not is_open(state, unit.owner, tile) or _army_in_the_way(state, to, seen):
        return None
    return load_rules()["movement"]["terrain_cost"][tile.terrain]


def reachable(state: GameState, unit_id: str, seen: set[Hex] | None = None) -> dict[Hex, int]:
    """Every hex the unit can move to now, with the moves it would have left."""
    found = routes(state, state.units[unit_id], seen)
    return {place: left for place, (left, _) in found.items()}


def routes(state: GameState, unit: Unit,
           seen: set[Hex] | None = None) -> dict[Hex, tuple[int, list[Hex]]]:
    """For each reachable hex: moves left on arrival, and the hexes entered on
    the way (the destination last), keeping as many moves as possible."""
    if unit.moves_left <= 0:
        return {}
    fresh = is_fresh(unit)
    enemy_zone = _enemy_zone(state, unit.owner, seen)
    best = {unit.hex: (unit.moves_left, [])}
    frontier = [(-unit.moves_left, unit.hex)]
    while frontier:
        negated, here = heappop(frontier)
        moves, path = best[here]
        if moves != -negated or moves == 0:
            continue  # stale entry, or nothing left to go on with
        for step in neighbors(here):
            price = move_cost(state, unit, here, step, seen)
            if price is None:
                continue
            if price > moves and not (fresh and here == unit.hex):
                continue  # only an unmoved unit may overspend, on its first step
            left = 0 if step in enemy_zone else max(moves - price, 0)
            if step not in best or left > best[step][0]:
                best[step] = (left, [*path, step])
                heappush(frontier, (-left, step))
    del best[unit.hex]
    if fresh:
        for port in _sea_destinations(state, unit, seen):
            best.setdefault(port, (0, [port]))
    return best


def rail_destinations(state: GameState, unit: Unit, seen: set[Hex] | None = None) -> list[Hex]:
    """The cities the unit can go to by rail: from one city of its country to another, over
    no more than rail_range hexes of land held by friends, with no enemy army next to
    either. seen as in move_cost."""
    enemy_zone = _enemy_zone(state, unit.owner, seen)
    own = {c.hex for c in state.cities.values() if c.controller == unit.owner}
    if not is_fresh(unit) or unit.hex not in own or unit.hex in enemy_zone:
        return []
    line = friendly_land_around(state, unit, load_rules()["movement"]["rail_range"])
    return sorted(place for place in own & line - enemy_zone - {unit.hex}
                  if not _army_in_the_way(state, place, seen))


def friendly_land_around(state: GameState, unit: Unit, steps: int | None = None) -> set[Hex]:
    """The land held by the unit's friends that a line over such land reaches from where the
    unit is: all of it, or as much as lies within this many hexes along the line."""
    return _connected_land(state, state.side(unit.owner), {unit.hex}, steps)


def walk(state: GameState, unit: Unit, path: list[Hex]) -> tuple[list[Hex], int]:
    """How far the unit really gets along a path planned without knowing of every
    army: the hexes it enters, and the moves it then has left."""
    enemy_zone = _enemy_zone(state, unit.owner)
    moves, here, walked = unit.moves_left, unit.hex, []
    for step in path:
        if unit_at(state, step):
            break
        # A step that is not next to the last is a voyage, which takes all moves.
        price = move_cost(state, unit, here, step) if step in neighbors(here) else moves
        moves = 0 if step in enemy_zone else max(moves - price, 0)
        here = step
        walked.append(step)
        if not moves:
            break
    return walked, moves


def move_unit(state: GameState, unit: Unit, path: list[Hex], moves_left: int) -> None:
    """Move along a path from routes(), taking over what it passes through."""
    for place in path:
        _take_control(state, unit.owner, place)
    unit.hex = path[-1]
    unit.moves_left = moves_left
    unit.entrench = 0
    unit.has_moved = True


def entrench_unit(unit: Unit) -> None:
    unit.entrench += 1
    unit.moves_left = 0


def reset_moves(state: GameState, country: str) -> None:
    """Give the country's units a new turn: full moves and an attack, and more
    moves to those starting at a rail depot."""
    depots = {c.hex for c in state.cities.values() if "rail_depot" in c.buildings}
    bonus = load_rules()["economy"]["rail_depot_moves"]
    for unit in state.units.values():
        if unit.owner == country:
            unit.moves_left = full_moves(unit) + (bonus if unit.hex in depots else 0)
            unit.has_attacked = False
            unit.has_moved = False


def refresh_supply(state: GameState) -> None:
    """A unit is supplied if land held by its side connects it to a city its
    owner controls, or to a port of its side that the owner can ship to."""
    supplied = {owner: _supplied_hexes(state, owner)
                for owner in {u.owner for u in state.units.values()}}
    for unit in state.units.values():
        unit.supplied = unit.hex in supplied[unit.owner]


def _supplied_hexes(state: GameState, country: str) -> set[Hex]:
    return _connected_land(state, state.side(country), _supply_sources(state, country))


def _connected_land(state: GameState, side: set[str], start: set[Hex],
                    steps: int | None = None) -> set[Hex]:
    """The land the side holds that can be reached over its land from the starting hexes,
    in any number of steps or in no more than these."""
    found = {place for place in start if state.tiles[place].controller in side}
    ring = list(found)
    while ring and steps != 0:
        next_ring = []
        for place in (n for here in ring for n in neighbors(here)):
            tile = state.tiles.get(place)
            if place not in found and tile is not None and tile.controller in side:
                found.add(place)
                next_ring.append(place)
        ring = next_ring
        steps = None if steps is None else steps - 1
    return found


def _supply_sources(state: GameState, country: str) -> set[Hex]:
    """The country's cities, and friendly ports on a sea where it holds a port.
    A country whose home is off the map (the United States) can ship to them all."""
    friends = state.side(country) - {country}
    if not any(c.owner == country for c in state.cities.values()):
        return {c.hex for c in state.cities.values() if c.port and c.controller in friends}
    own = [c for c in state.cities.values() if c.controller == country]
    home_seas = set().union(*(sea_around(state, c.hex) for c in own if c.port))
    overseas = {c.hex for c in state.cities.values()
                if c.port and c.controller in friends
                and not home_seas.isdisjoint(neighbors(c.hex))}
    return overseas | {c.hex for c in own}


def send_stranded_home(state: GameState) -> list[Event]:
    """Armies on land that is closed to them go to the nearest free hex their
    country holds, or are disbanded if it has none. To be called whenever two
    countries stop being friends or enemies, or land changes hands by treaty."""
    events = []
    for unit in sorted(state.units.values(), key=lambda u: u.id):
        if is_open(state, unit.owner, state.tiles[unit.hex]):
            continue
        occupied = {u.hex for u in state.units.values()}
        free = [place for place, tile in state.tiles.items()
                if tile.terrain != SEA and tile.controller == unit.owner and place not in occupied]
        left = unit.hex
        if free:
            unit.hex = min(free, key=lambda place: (distance(left, place), place))
            unit.entrench = 0
            kind, text = "unit_withdrawn", ("One of your armies had to leave land that is now "
                                            "closed to it, and has gone home.")
        else:
            del state.units[unit.id]
            kind, text = "unit_disbanded", ("An army with nowhere to withdraw to has been "
                                            "disbanded.")
        events.append(Event(kind, state.turn, [unit.owner], text,
                            {"unit": unit.id, "from": list(left), "hex": list(unit.hex)}))
    return events


def _enemy_zone(state: GameState, owner: str, seen: set[Hex] | None = None) -> set[Hex]:
    enemies = state.countries[owner].at_war_with
    return {n for u in state.units.values()
            if u.owner in enemies and (seen is None or u.hex in seen) for n in neighbors(u.hex)}


def _sea_destinations(state: GameState, unit: Unit, seen: set[Hex] | None) -> list[Hex]:
    """Free friendly ports on a sea that also touches the port the unit is in."""
    side = state.side(unit.owner)
    ports = {c.hex for c in state.cities.values()
             if c.port and c.controller in side
             and is_open(state, unit.owner, state.tiles[c.hex])}
    if unit.hex not in ports:
        return []
    sea = sea_around(state, unit.hex)
    return sorted(p for p in ports
                  if not _army_in_the_way(state, p, seen) and not sea.isdisjoint(neighbors(p)))


def sea_around(state: GameState, place: Hex) -> set[Hex]:
    """All sea hexes connected to the sea that touches this hex."""
    found: set[Hex] = set()
    frontier = [place]
    while frontier:
        for step in neighbors(frontier.pop()):
            if step not in found and step in state.tiles and state.tiles[step].terrain == SEA:
                found.add(step)
                frontier.append(step)
    return found


def _take_control(state: GameState, country: str, place: Hex) -> None:
    tile = state.tiles[place]
    tile.controller = _controller_after_entry(state, country, tile.owner, tile.controller)
    if tile.city is not None:
        city = state.cities[tile.city]
        hand_over(city, _controller_after_entry(state, country, city.owner, city.controller))


def hand_over(city: City, controller: str) -> None:
    """A city that changes hands loses its orders and its work in progress."""
    if controller != city.controller:
        city.controller = controller
        city.queue = []
        city.progress = 0


def _controller_after_entry(state: GameState, country: str, owner: str, controller: str) -> str:
    """A friend's hold is left alone. What is taken from an enemy goes back to
    its owner if the owner is a friend, and otherwise to the country entering."""
    if controller not in state.countries[country].at_war_with:
        return controller
    return owner if owner in state.side(country) else country
