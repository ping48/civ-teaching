"""One army attacking another.

resolve_attack changes the state and assumes the attack has been checked; the
checks that answer a player are in actions.py. Every number is in
rules.json -> combat, except those of fortresses and the researched unit kinds,
which are in rules.json -> economy.
"""

from dataclasses import dataclass

from obc.engine import movement
from obc.engine.content import SEA, load_rules
from obc.engine.economy import lose_strength
from obc.engine.hexgrid import Hex, distance, neighbors
from obc.engine.homefront import is_in_mutiny
from obc.engine.research import effect_total, offensive_modifier
from obc.engine.state import City, Country, Event, GameState, Unit


@dataclass
class CombatResult:
    attacker_loss: int
    defender_loss: int
    took_hex: bool
    defender_destroyed: bool


def resolve_attack(state: GameState, attacker: Unit, defender: Unit,
                   commitment: str) -> CombatResult:
    """Fight it out: losses, shells, the dead, and any retreat and advance.

    An army left with no strength is removed from the game.
    """
    rules = load_rules()["combat"]
    committed = rules["commitment"][commitment]
    country = state.countries[attacker.owner]
    has_shells = country.munitions >= committed["munitions"]  # otherwise it fires what is left
    overcomes = offensive_modifier(country)  # how much of the defender's digging in
    if attacker.kind == "tank_corps":
        overcomes += (1 - overcomes) * load_rules()["economy"]["tank_entrenchment_ignored"]
    strength = attacker.strength + _artillery_support(state, attacker, defender)
    ratio = (_attack_power(country, attacker, strength, committed["attack"], has_shells)
             / _defence_power(state, defender, overcomes))
    country.munitions = max(country.munitions - committed["munitions"], 0)

    # Both losses grow with the size of the armies and the weight of the attack;
    # the odds then shift them from one side to the other.
    size = (attacker.strength + defender.strength) / 2 / load_rules()["start"]["unit_strength"]
    scale = rules["base_loss"] * committed["losses"] * size
    swing = ratio ** rules["loss_exponent"]
    rng, spread = state.rng(), rules["random_spread"]
    attacker_loss = scale / swing * rng.uniform(1 - spread, 1 + spread)
    if not has_shells:
        attacker_loss *= rules["no_munitions_losses"]
    attacker_loss = _whole_loss(attacker_loss, attacker)
    defender_loss = _whole_loss(scale * swing * rng.uniform(1 - spread, 1 + spread), defender)

    lose_strength(state, attacker, attacker_loss)
    lose_strength(state, defender, defender_loss)
    attacker_alive = attacker.strength > 0
    target = defender.hex
    destroyed = defender.strength == 0
    if not destroyed and attacker_alive and ratio > rules["breakthrough_ratio"]:
        refuge = _refuge(state, defender, attacker.hex)
        if refuge is None:
            destroyed = True
            defender_loss += defender.strength
            lose_strength(state, defender, defender.strength)
        else:
            defender.hex = refuge
            defender.entrench = 0

    for unit in (attacker, defender):
        if unit.strength == 0:
            del state.units[unit.id]
        else:
            unit.experience = min(unit.experience + 1, rules["max_experience"])

    attacker.has_attacked = True
    attacker.moves_left = 0
    took_hex = (attacker_alive and (destroyed or defender.hex != target)
                and movement.is_open(state, attacker.owner, state.tiles[target]))
    if took_hex:
        movement.move_unit(state, attacker, [target], moves_left=0)
    return CombatResult(attacker_loss, defender_loss, took_hex, destroyed)


def nearest_city(state: GameState, place: Hex) -> City:
    return min(state.cities.values(), key=lambda city: (distance(city.hex, place), city.id))


def battle_event(state: GameState, attacker: Unit, defender: Unit, target: Hex,
                 commitment: str, result: CombatResult) -> Event:
    """The report of a battle that has been resolved, for the two countries in it."""
    men = load_rules()["combat"]["men_per_strength"]
    ours, theirs = state.countries[attacker.owner], state.countries[defender.owner]
    if result.defender_destroyed:
        outcome, ending = "destroyed", f"destroyed an army of {theirs.in_text()}"
    elif defender.hex != target:
        outcome, ending = "retreated", f"drove an army of {theirs.in_text()} back"
    else:
        outcome, ending = "held", f"failed to break an army of {theirs.in_text()}"
    attacker_destroyed = attacker.id not in state.units
    losses = (f"About {result.attacker_loss * men:,} of the attackers and "
              f"{result.defender_loss * men:,} of the defenders were lost.")
    if attacker_destroyed:
        losses += " The attacking army no longer exists."
    return Event(
        kind="battle",
        turn=state.turn,
        visible_to=[ours.id, theirs.id],
        text=(f"{ours.in_text(True)} attacked near {nearest_city(state, target).name} and "
              f"{ending}. {losses}"),
        data={
            "attacker": ours.id, "defender": theirs.id,
            "attacker_unit": attacker.id, "defender_unit": defender.id,
            "target": list(target), "commitment": commitment, "outcome": outcome,
            "attacker_loss": result.attacker_loss, "defender_loss": result.defender_loss,
            "took_hex": result.took_hex, "attacker_destroyed": attacker_destroyed,
            "defender_destroyed": result.defender_destroyed,
        },
    )


def _artillery_support(state: GameState, attacker: Unit, defender: Unit) -> float:
    """Strength lent to an attack by heavy artillery next to the attacker, of
    its friends that are themselves at war with the defender.

    Guns can do this once a turn, and not after an attack of their own.
    """
    friends = {friend for friend in state.side(attacker.owner)
               if defender.owner in state.countries[friend].at_war_with
               and not is_in_mutiny(state.countries[friend])}
    guns = [u for u in state.units.values()
            if u.kind == "heavy_artillery" and u.owner in friends and not u.has_attacked
            and distance(u.hex, attacker.hex) == 1]
    for unit in guns:
        unit.has_attacked = True
    return sum(u.strength for u in guns) * load_rules()["economy"]["artillery_support"]


def _attack_power(country: Country, unit: Unit, strength: float, commitment: float,
                  has_shells: bool) -> float:
    rules = load_rules()["combat"]
    return (strength * commitment
            * _spirit(country.army_morale, rules["morale_floor"])
            * _spirit(country.readiness, rules["readiness_floor"])
            * _experience(unit)
            * (1 if unit.supplied else rules["unsupplied"])
            * (1 if has_shells else rules["no_munitions_attack"]))


def _defence_power(state: GameState, unit: Unit, attackers_modifier: float) -> float:
    rules = load_rules()["combat"]
    dug_in = 1 + _entrenchment(state, unit) * rules["entrench_bonus"] * (1 - attackers_modifier)
    country = state.countries[unit.owner]
    prepared = 1 + effect_total(country, "defensive_modifier")
    return (unit.strength * rules["terrain_defence"][state.tiles[unit.hex].terrain] * dug_in
            * _experience(unit) * prepared * _steadiness(country)
            * (1 if country.munitions else rules["no_munitions_defence"])
            * (1 if unit.supplied else rules["unsupplied"]))


def _entrenchment(state: GameState, unit: Unit) -> int:
    """How well the unit is dug in for a defence: its own digging, or a fortress
    city's walls if those are better."""
    city = state.tiles[unit.hex].city
    if city is None or "fortress" not in state.cities[city].buildings:
        return unit.entrench
    return max(unit.entrench, load_rules()["economy"]["fortress_entrench"])


def _steadiness(country: Country) -> float:
    """How well the country's soldiers hold a trench: 1.0 as long as their morale is
    steady, and from there falling to a floor at 0, as whole units give themselves up."""
    rules = load_rules()["combat"]
    held = min(country.army_morale / rules["steady_morale"], 1)
    return rules["broken_defence"] + (1 - rules["broken_defence"]) * held


def _spirit(value: int, floor: float) -> float:
    """A factor for a 0..100 rating: 1.0 at 100, falling to the floor at 0."""
    return floor + (1 - floor) * value / 100


def _experience(unit: Unit) -> float:
    return 1 + unit.experience * load_rules()["combat"]["experience_bonus"]


def _whole_loss(loss: float, unit: Unit) -> int:
    """A battle always costs something, and never more than the army has."""
    return min(max(round(loss), load_rules()["combat"]["min_loss"]), unit.strength)


def _refuge(state: GameState, unit: Unit, threat: Hex) -> Hex | None:
    """A free neighbouring hex held by a friend of the unit's country: its own if
    there is one, and then as far from the attacker as there is."""
    friends = state.side(unit.owner)
    places = [
        place for place in neighbors(unit.hex)
        if (tile := state.tiles.get(place)) is not None and tile.terrain != SEA
        and tile.controller in friends and not movement.unit_at(state, place)
    ]
    return max(places, default=None, key=lambda place: (
        state.tiles[place].controller == unit.owner, distance(place, threat), place))
