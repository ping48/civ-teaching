"""What a country can do during its turn. apply_action is the only way in."""

from dataclasses import dataclass

from obc.engine import movement
from obc.engine.content import NEUTRAL, SEA, load_rules
from obc.engine.hexgrid import Hex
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


Action = Move | Entrench


def parse_action(d: dict) -> Action:
    """An action from its JSON form, {"type": "move" | "entrench", ...}."""
    match d:
        case {"type": "move", "unit_id": str(unit_id), "to": [int(q), int(r)]}:
            return Move(unit_id, (q, r))
        case {"type": "entrench", "unit_id": str(unit_id)}:
            return Entrench(unit_id)
    raise IllegalAction("That order was not understood.")


def apply_action(state: GameState, country: str, action: Action) -> list[Event]:
    """Carry out one action for a country, or raise IllegalAction and change nothing."""
    match action:
        case Move():
            _move(state, country, action)
        case Entrench():
            _entrench(state, country, action)
        case _:
            raise IllegalAction("That order was not understood.")
    return []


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
    if unit.moves_left < movement.full_moves(unit):
        raise IllegalAction("An army needs all its moves to dig in.")
    movement.entrench_unit(unit)
