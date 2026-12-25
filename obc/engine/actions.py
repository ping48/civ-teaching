"""What a country can do during its turn. apply_action is the only way in."""

from dataclasses import dataclass

from obc.engine import combat, economy, movement, research
from obc.engine.content import NEUTRAL, SEA, load_rules
from obc.engine.hexgrid import Hex, distance
from obc.engine.state import Event, GameState, Unit


class IllegalAction(Exception):
    """The action is not allowed. The message is shown to the player."""


@dataclass
class Move:
    unit_id: str
    to: Hex


@dataclass
class Entrench:
    unit_id: str


@dataclass
class Attack:
    unit_id: str
    target: Hex
    commitment: str  # "probe" | "assault" | "all_out"


@dataclass
class SetQueue:
    city_id: str
    items: list[str]  # unit kinds, buildings, "munitions" or "food"


@dataclass
class SetResearch:
    tech_id: str


Action = Move | Entrench | Attack | SetQueue | SetResearch


def parse_action(d: dict) -> Action:
    """An action from its JSON form,
    {"type": "move" | "entrench" | "attack" | "set_queue" | "set_research", ...}."""
    match d:
        case {"type": "move", "unit_id": str(unit_id), "to": [int(q), int(r)]}:
            return Move(unit_id, (q, r))
        case {"type": "entrench", "unit_id": str(unit_id)}:
            return Entrench(unit_id)
        case {"type": "attack", "unit_id": str(unit_id), "target": [int(q), int(r)],
              "commitment": str(commitment)}:
            return Attack(unit_id, (q, r), commitment)
        case {"type": "set_queue", "city_id": str(city_id), "items": list(items)} if all(
                isinstance(item, str) for item in items):
            return SetQueue(city_id, items)
        case {"type": "set_research", "tech_id": str(tech_id)}:
            return SetResearch(tech_id)
    raise IllegalAction("That order was not understood.")


def apply_action(state: GameState, country: str, action: Action) -> list[Event]:
    """Carry out one action for a country, or raise IllegalAction and change nothing.

    What happened is returned and also added to the game's event log.
    """
    events: list[Event] = []
    match action:
        case Move():
            _move(state, country, action)
        case Entrench():
            _entrench(state, country, action)
        case Attack():
            events.append(_attack(state, country, action))
        case SetQueue():
            _set_queue(state, country, action)
        case SetResearch():
            _set_research(state, country, action)
        case _:
            raise IllegalAction("That order was not understood.")
    state.events.extend(events)
    return events


def _own_unit(state: GameState, country: str, unit_id: str) -> Unit:
    unit = state.units.get(unit_id)
    if unit is None or unit.owner != country:
        raise IllegalAction("You have no such army.")
    return unit


def _move(state: GameState, country: str, action: Move) -> None:
    unit = _own_unit(state, country, action.unit_id)
    if unit.moves_left <= 0:
        raise IllegalAction("That army has no moves left this turn.")
    route = movement.routes(state, unit).get(action.to)
    if route is None:
        raise IllegalAction(_why_not(state, unit, action.to))
    moves_left, path = route
    movement.move_unit(state, unit, path, moves_left)


def _why_not(state: GameState, unit: Unit, to: Hex) -> str:
    tile = state.tiles.get(to)
    if tile is None:
        return "That is off the map."
    if tile.terrain == SEA:
        return "Armies cannot stop at sea. They sail only from one friendly port to another."
    if tile.owner == NEUTRAL:
        return "That country is neutral and closed to all armies."
    if not movement.is_open(state, unit.owner, tile):
        return "That land is held by a country you are neither at war with nor fighting beside."
    if movement.unit_at(state, to):
        return "There is already an army there."
    return "That army cannot get there with the moves it has left."


def _entrench(state: GameState, country: str, action: Entrench) -> None:
    unit = _own_unit(state, country, action.unit_id)
    if unit.entrench >= load_rules()["movement"]["max_entrench"]:
        raise IllegalAction("That army is already fully dug in.")
    if unit.has_moved or unit.moves_left < movement.full_moves(unit):
        raise IllegalAction("An army needs all its moves to dig in.")
    movement.entrench_unit(unit)


def _attack(state: GameState, country: str, action: Attack) -> Event:
    unit = _own_unit(state, country, action.unit_id)
    if action.commitment not in load_rules()["combat"]["commitment"]:
        raise IllegalAction("An attack is a probe, an assault or all out.")
    if unit.has_attacked:
        raise IllegalAction("That army has already attacked or supported an attack this turn.")
    if unit.moves_left < 1:
        raise IllegalAction("That army has no moves left this turn.")
    if distance(unit.hex, action.target) != 1:
        raise IllegalAction("An army can only attack the hex next to it.")
    defender = movement.unit_at(state, action.target)
    if defender is None or defender.owner not in state.countries[country].at_war_with:
        raise IllegalAction("There is no enemy army there to attack.")
    result = combat.resolve_attack(state, unit, defender, action.commitment)
    return combat.battle_event(state, unit, defender, action.target, action.commitment, result)


def _set_queue(state: GameState, country: str, action: SetQueue) -> None:
    city = state.cities.get(action.city_id)
    if city is None or city.controller != country:
        raise IllegalAction("You have no such city.")
    reason = economy.why_not_queue(state, city, action.items)
    if reason:
        raise IllegalAction(reason)
    economy.set_queue(city, action.items)


def _set_research(state: GameState, country: str, action: SetResearch) -> None:
    reason = research.why_not_research(state, country, action.tech_id)
    if reason:
        raise IllegalAction(reason)
    research.set_research(state, country, action.tech_id)
