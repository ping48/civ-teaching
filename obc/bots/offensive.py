"""Attacks on the way to a city."""

from collections.abc import Collection

from obc.bots.line import facing_enemy, on_the_line
from obc.bots.marching import Field, armies_of, march, ways_to
from obc.engine.actions import Action, Attack, Move
from obc.engine.content import load_rules
from obc.engine.hexgrid import Hex, distance
from obc.engine.movement import reachable
from obc.engine.state import GameState, Unit


def can_attack(unit: Unit) -> bool:
    """Guns support the attacks of others and make none themselves."""
    return (unit.kind != "heavy_artillery" and not unit.has_attacked and unit.moves_left >= 1
            and unit.strength >= load_rules()["bots"]["attack_strength"])


def commitment_for(state: GameState, country: str, wanted: str) -> str | None:
    """The heaviest attack up to the one wanted for which there are shells, besides
    those kept back: armies without any defend themselves much worse."""
    kinds = load_rules()["combat"]["commitment"]
    stock = state.countries[country].munitions - load_rules()["bots"]["munitions_reserve"]
    affordable = [name for name, kind in kinds.items()
                  if kind["munitions"] <= min(stock, kinds[wanted]["munitions"])]
    return max(affordable, key=lambda name: kinds[name]["munitions"], default=None)


def offensive(state: GameState, country: str, intent: dict,
              busy: Collection[str]) -> list[Action]:
    enemies = state.countries[country].at_war_with
    target = next((state.cities[c] for c in (intent["toward"], *intent.get("otherwise", []))
                   if state.cities[c].controller in enemies), None)
    if target is None:
        return []  # taken already, or its holder is not an enemy
    field = ways_to(state, country, [target.hex])
    armies = armies_of(state, country)
    size = max(round(len(armies) * intent["share"]), 1)
    reach = load_rules()["bots"]["offensive_reach"]
    near = sorted((u for u in armies if u.id not in busy and u.hex in field
                   and field[u.hex][0] <= reach),
                  key=lambda u: (field[u.hex], u.id))
    actions: list[Action] = []
    taken: set[Hex] = set()
    for unit in near[:size]:
        if unit.has_attacked or unit.moves_left < 1:
            continue
        if unit.strength < load_rules()["bots"]["attack_strength"]:
            step = _make_room(state, unit, near, taken)  # and rest
            blocked = None
        else:
            at_the_gates = _besiegers(state, unit)
            step = None if at_the_gates else march(state, unit, field, taken)
            blocked = _in_the_way(state, unit, field, step) or at_the_gates
        commitment = commitment_for(state, country, intent["commitment"])
        if blocked and commitment and can_attack(unit):
            actions.append(Attack(unit.id, blocked, commitment))
        elif step:
            actions.append(Move(unit.id, step))
            taken.add(step)
    return actions


def _besiegers(state: GameState, unit: Unit) -> Hex | None:
    """Where the weakest enemy army beside the unit stands, if the unit is all that
    keeps it out of a city."""
    if state.tiles[unit.hex].city is None:
        return None
    enemies = state.countries[unit.owner].at_war_with
    near = [(u.strength, u.hex) for u in state.units.values()
            if u.owner in enemies and distance(u.hex, unit.hex) == 1]
    return min(near)[1] if near else None


def _make_room(state: GameState, unit: Unit, others: list[Unit],
               taken: Collection[Hex]) -> Hex | None:
    """Where a worn-out unit in the line goes when a fresh one stands right behind it
    to take its place."""
    if not facing_enemy(state, unit) or not any(
            can_attack(other) and distance(other.hex, unit.hex) == 1
            and not facing_enemy(state, other) for other in others):
        return None
    enemies = state.countries[unit.owner].at_war_with
    behind = [place for place in reachable(state, unit.id) if place not in taken
              and state.tiles[place].controller not in enemies
              and not on_the_line(state, place, enemies)]
    return min(behind, key=lambda place: (distance(place, unit.hex), place), default=None)


def _in_the_way(state: GameState, unit: Unit, field: Field, step: Hex | None) -> Hex | None:
    """The hex of a neighbouring enemy on the way to the goal, unless the unit can
    go round it and get as near or nearer."""
    enemies = state.countries[unit.owner].at_war_with
    here = field[step or unit.hex][0]
    near = [(field[u.hex][0], u.strength, u.hex) for u in state.units.values()
            if u.owner in enemies and distance(u.hex, unit.hex) == 1
            and u.hex in field and field[u.hex][0] < here]
    return min(near)[2] if near else None
