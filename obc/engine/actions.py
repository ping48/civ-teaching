"""What a country can do during its turn. apply_action is the only way in."""

from dataclasses import dataclass

from obc.engine import combat, crisis, diplomacy, economy, homefront, judgement, movement, research
from obc.engine.content import NEUTRAL, SEA, load_rules
from obc.engine.fog import visible_hexes
from obc.engine.hexgrid import Hex, distance
from obc.engine.state import Event, GameState, Unit


class IllegalAction(Exception):
    """The action is not allowed. The message is shown to the player."""


@dataclass
class Move:
    unit_id: str
    to: Hex


@dataclass
class Rail:
    unit_id: str
    to: Hex  # a city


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
class SetIdleCities:
    """The same order for every city that has none."""
    item: str  # "munitions" or "food"


@dataclass
class SetResearch:
    tech_id: str


@dataclass
class SetPolicy:
    name: str
    value: str


@dataclass
class AnswerDecision:
    decision_id: str
    option_id: str


@dataclass
class DeclareWar:
    target: str


@dataclass
class BreakAlliance:
    ally: str


@dataclass
class Propose:
    to: str
    kind: str  # "alliance" | "ceasefire" | "peace" | "territory_promise" | "help_request"
    terms: dict  # "cede" and "gain": city ids, as the proposer sees them; "front_city": a city id


@dataclass
class Respond:
    proposal_id: str
    accept: bool


@dataclass
class EndCeasefire:
    target: str


@dataclass
class CrisisChoice:
    option_id: str


@dataclass
class Stop:
    """The player ends the game, once out of the war."""


Action = (Move | Rail | Entrench | Attack | SetQueue | SetIdleCities | SetResearch | SetPolicy
          | AnswerDecision | DeclareWar | BreakAlliance | Propose | Respond | EndCeasefire
          | CrisisChoice | Stop)


def parse_action(d: dict) -> Action:
    """An action from its JSON form,
    {"type": "move" | "rail" | "entrench" | "attack" | "set_queue" | "set_idle_cities"
     | "set_research" | "set_policy" | "answer_decision" | "declare_war" | "break_alliance"
     | "propose" | "respond" | "end_ceasefire" | "crisis_choice" | "stop", ...}."""
    match d:
        case {"type": "move", "unit_id": str(unit_id), "to": [int(q), int(r)]}:
            return Move(unit_id, (q, r))
        case {"type": "rail", "unit_id": str(unit_id), "to": [int(q), int(r)]}:
            return Rail(unit_id, (q, r))
        case {"type": "entrench", "unit_id": str(unit_id)}:
            return Entrench(unit_id)
        case {"type": "attack", "unit_id": str(unit_id), "target": [int(q), int(r)],
              "commitment": str(commitment)}:
            return Attack(unit_id, (q, r), commitment)
        case {"type": "set_queue", "city_id": str(city_id), "items": list(items)} if all(
                isinstance(item, str) for item in items):
            return SetQueue(city_id, items)
        case {"type": "set_idle_cities", "item": str(item)}:
            return SetIdleCities(item)
        case {"type": "set_research", "tech_id": str(tech_id)}:
            return SetResearch(tech_id)
        case {"type": "set_policy", "name": str(name), "value": str(value)}:
            return SetPolicy(name, value)
        case {"type": "answer_decision", "decision_id": str(decision_id),
              "option_id": str(option_id)}:
            return AnswerDecision(decision_id, option_id)
        case {"type": "declare_war", "target": str(target)}:
            return DeclareWar(target)
        case {"type": "break_alliance", "ally": str(ally)}:
            return BreakAlliance(ally)
        case {"type": "propose", "to": str(to), "kind": str(kind), "terms": dict(terms)}:
            return Propose(to, kind, terms)
        case {"type": "respond", "proposal_id": str(proposal_id), "accept": bool(accept)}:
            return Respond(proposal_id, accept)
        case {"type": "end_ceasefire", "target": str(target)}:
            return EndCeasefire(target)
        case {"type": "crisis_choice", "option_id": str(option_id)}:
            return CrisisChoice(option_id)
        case {"type": "stop"}:
            return Stop()
    raise IllegalAction("That order was not understood.")


def apply_action(state: GameState, country: str, action: Action) -> list[Event]:
    """Carry out one action for a country, or raise IllegalAction and change nothing.

    What happened is returned and also added to the game's event log.
    """
    _check(_why_not_now(state, action))
    events: list[Event] = []
    held = {city.id: city.controller for city in state.cities.values()}
    match action:
        case Move():
            events = _move(state, country, action) + _cities_taken(state, country, held)
        case Rail():
            events = _go_by_rail(state, country, action)
        case Entrench():
            _entrench(state, country, action)
        case Attack():
            events.append(_attack(state, country, action))
            events += _cities_taken(state, country, held)
        case SetQueue():
            _set_queue(state, country, action)
        case SetIdleCities():
            _set_idle_cities(state, country, action)
        case SetResearch():
            _check(research.why_not_research(state, country, action.tech_id))
            research.set_research(state, country, action.tech_id)
        case SetPolicy():
            _check(homefront.why_not_set_policy(state, country, action.name, action.value))
            homefront.set_policy(state, country, action.name, action.value)
        case AnswerDecision():
            events.append(_answer_decision(state, country, action))
        case DeclareWar():
            _check(diplomacy.why_not_declare(state, country, action.target))
            events = diplomacy.declare_war(state, country, action.target)
        case BreakAlliance():
            _check(diplomacy.why_not_break_alliance(state, country, action.ally))
            events = diplomacy.break_alliance(state, country, action.ally)
        case Propose():
            _check(diplomacy.why_not_propose(state, country, action.to, action.kind, action.terms))
            events = diplomacy.propose(state, country, action.to, action.kind, action.terms)
        case Respond():
            _check(diplomacy.why_not_respond(state, country, action.proposal_id, action.accept))
            events = diplomacy.respond(state, action.proposal_id, action.accept)
        case EndCeasefire():
            _check(diplomacy.why_not_end_ceasefire(state, country, action.target))
            events = diplomacy.end_ceasefire(state, country, action.target)
        case CrisisChoice():
            _check(crisis.why_not_choose(state, country, action.option_id))
            events = crisis.apply_crisis_choice(state, country, action.option_id)
        case Stop():
            events.append(_stop(state, country))
        case _:
            raise IllegalAction("That order was not understood.")
    state.events.extend(events)
    return events


def _why_not_now(state: GameState, action: Action) -> str | None:
    """Whether this is the part of the game the action belongs to."""
    if state.phase == "ended":
        return "The game is over."
    if state.phase == "crisis" and not isinstance(action, CrisisChoice):
        return "The July Crisis comes first. Decide what your government will do."
    if state.phase == "war" and isinstance(action, CrisisChoice):
        return "The July Crisis is over."
    return None


def _check(reason: str | None) -> None:
    if reason:
        raise IllegalAction(reason)


def _own_unit(state: GameState, country: str, unit_id: str) -> Unit:
    unit = state.units.get(unit_id)
    if unit is None or unit.owner != country:
        raise IllegalAction("You have no such army.")
    return unit


def _move(state: GameState, country: str, action: Move) -> list[Event]:
    """Move the army. A human player does not know where the unseen armies are:
    an order that only they make impossible is carried out as far as it can be,
    and no refusal depends on them."""
    unit = _own_unit(state, country, action.unit_id)
    if unit.moves_left <= 0:
        raise IllegalAction("That army has no moves left this turn.")
    route = movement.routes(state, unit).get(action.to)
    if route is not None:
        moves_left, path = route
        movement.move_unit(state, unit, path, moves_left)
        return []
    seen = None
    if state.countries[country].controller == "human":
        seen = visible_hexes(state, country)
    planned = None if seen is None else movement.routes(state, unit, seen).get(action.to)
    if planned is None:
        raise IllegalAction(_why_not(state, unit, action.to, seen))
    walked, moves_left = movement.walk(state, unit, planned[1])
    if walked:
        movement.move_unit(state, unit, walked, moves_left)
    else:
        unit.moves_left = 0  # trying costs something, or it would tell for nothing
    return [_stopped_short(state, unit)]


def _go_by_rail(state: GameState, country: str, action: Rail) -> list[Event]:
    """Send the army by train. As in _move, a human is not told of unseen armies by a
    refusal: the train is held up on the way instead."""
    unit = _own_unit(state, country, action.unit_id)
    seen = visible_hexes(state, country) if state.countries[country].controller == "human" else None
    if action.to not in movement.rail_destinations(state, unit, seen):
        raise IllegalAction(_why_not_rail(state, unit, action.to, seen))
    if action.to not in movement.rail_destinations(state, unit):
        unit.moves_left = 0
        return [_stopped_short(state, unit)]
    movement.move_unit(state, unit, [action.to], moves_left=0)
    return []


def _why_not_rail(state: GameState, unit: Unit, to: Hex, seen: set[Hex] | None) -> str:
    if not movement.is_fresh(unit):
        return "Only an army that has not already moved this month can go by rail."
    own = {city.hex for city in state.cities.values() if city.controller == unit.owner}
    if unit.hex not in own or to not in own or to == unit.hex:
        return "Trains run only from one city your country holds to another."
    if (seen is None or to in seen) and movement.unit_at(state, to):
        return "There is already an army there."
    enemies = state.countries[unit.owner].at_war_with
    if any(other.owner in enemies and (seen is None or other.hex in seen)
           and 1 in (distance(other.hex, unit.hex), distance(other.hex, to))
           for other in state.units.values()):
        return "No train can leave or reach a city with an enemy army next to it."
    if to not in movement.friendly_land_around(state, unit):
        return "The railway line there does not run over friendly land all the way."
    return "That is too far to go by rail in one month."


def _cities_taken(state: GameState, country: str, held: dict[str, str]) -> list[Event]:
    """News of each city an army has just marched into, for everyone: who holds the map
    is no secret. If the city went back to an ally, only the ally hears whose army it was.
    held: who controlled each city before."""
    events = []
    taker = state.countries[country].in_text(True)
    for city in state.cities.values():
        if city.controller == held[city.id]:
            continue
        holder = state.countries[city.controller]
        data = {"city": city.id, "from": held[city.id], "holder": holder.id}
        if holder.id == country:
            text = f"{taker} has {'won back' if city.owner == country else 'taken'} {city.name}."
            events.append(Event("city_taken", state.turn, ["*"], text, data))
            continue
        in_the_know = [country, holder.id]
        events += [
            Event("city_taken", state.turn, in_the_know,
                  f"{taker} has won back {city.name} for {holder.in_text()}.", data),
            Event("city_taken", state.turn,
                  [other for other in state.countries if other not in in_the_know],
                  f"{city.name} is back in the hands of {holder.in_text()}.", data)]
    return events


def _stopped_short(state: GameState, unit: Unit) -> Event:
    """Why the army is not where it was sent, in terms of what can be seen now."""
    seen = visible_hexes(state, unit.owner)
    enemies = state.countries[unit.owner].at_war_with
    close = any(other.owner in enemies and other.hex in seen
                and distance(other.hex, unit.hex) == 1 for other in state.units.values())
    reason = "an enemy army is next to it" if close else "the way was not open"
    return Event("move_stopped", state.turn, [unit.owner],
                 f"Your army could not go as far as ordered: {reason}.",
                 {"unit": unit.id, "hex": list(unit.hex)})


def _why_not(state: GameState, unit: Unit, to: Hex, seen: set[Hex] | None) -> str:
    tile = state.tiles.get(to)
    if tile is None:
        return "That is off the map."
    if tile.terrain == SEA:
        return "Armies cannot stop at sea. They sail only from one friendly port to another."
    if tile.owner == NEUTRAL:
        return "That country is neutral and closed to all armies."
    if not movement.is_open(state, unit.owner, tile):
        return "That land is held by a country you are neither at war with nor fighting beside."
    if (seen is None or to in seen) and movement.unit_at(state, to):
        return "There is already an army there."
    return "That army cannot get there with the moves it has left."


def why_not_entrench(unit: Unit) -> str | None:
    if unit.entrench >= load_rules()["movement"]["max_entrench"]:
        return "That army is already fully dug in."
    if not movement.is_fresh(unit):
        return "An army needs all its moves to dig in."
    return None


def _entrench(state: GameState, country: str, action: Entrench) -> None:
    unit = _own_unit(state, country, action.unit_id)
    _check(why_not_entrench(unit))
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
    if homefront.is_in_mutiny(state.countries[country]):
        raise IllegalAction("Your soldiers are refusing to attack. They will hold their lines, "
                            "but their morale must recover first.")
    defender = movement.unit_at(state, action.target)
    if defender is not None and defender.owner in state.countries[country].ceasefires:
        raise IllegalAction("You have a ceasefire with "
                            f"{state.countries[defender.owner].in_text()}.")
    if defender is None or defender.owner not in state.countries[country].at_war_with:
        raise IllegalAction("There is no enemy army there to attack.")
    result = combat.resolve_attack(state, unit, defender, action.commitment)
    return combat.battle_event(state, unit, defender, action.target, action.commitment, result)


def _set_queue(state: GameState, country: str, action: SetQueue) -> None:
    city = state.cities.get(action.city_id)
    if city is None or city.controller != country:
        raise IllegalAction("You have no such city.")
    _check(economy.why_not_queue(state, city, action.items))
    economy.set_queue(city, action.items)


def _set_idle_cities(state: GameState, country: str, action: SetIdleCities) -> None:
    if action.item not in economy.STOCKS:
        raise IllegalAction("Only munitions or food can be made month after month.")
    idle = [c for c in state.cities.values() if c.controller == country and not c.queue]
    if not idle:
        raise IllegalAction("All your cities have orders already.")
    for city in idle:
        economy.set_queue(city, [action.item])


def _answer_decision(state: GameState, country: str, action: AnswerDecision) -> Event:
    if {"id": action.decision_id, "country": country} not in state.pending_decisions:
        raise IllegalAction("There is no such decision waiting for you.")
    options = homefront.decisions()[action.decision_id]["options"]
    if all(option["id"] != action.option_id for option in options):
        raise IllegalAction("That is not one of the choices.")
    return homefront.take_decision(state, country, action.decision_id, action.option_id)


def why_not_stop(state: GameState, country: str) -> str | None:
    if country != state.player:
        return "Only the player can stop the game."
    nation = state.countries[country]
    if not nation.has_fought:
        return ("Your country has not been in the war. You can stop only after it has "
                "fought and come out of it.")
    if nation.belligerent:
        return "Your country is still at war. You can stop only once it is out of it."
    return None


def _stop(state: GameState, country: str) -> Event:
    _check(why_not_stop(state, country))
    judgement.record_month(state)
    state.phase, state.ending = "ended", "player_stopped"
    return Event("player_stopped", state.turn, ["*"],
                 f"The story of {state.countries[country].in_text()} ends here, with the country "
                 "out of the war.", {})
