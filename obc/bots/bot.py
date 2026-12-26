"""The turn of a computer-run great power, its answers to offers, and its choices in
the July Crisis.

It does what its nation really did (script.py), as far as that fits, and departs from
it by the simple rules below. It acts only through apply_action. An action that is
not allowed is left out; any other error is a fault in the program and is not hidden.
Every number is in rules.json -> bots.
"""

from collections.abc import Collection

from obc.bots.line import facing_enemy, fill_gaps, gaps, garrisons
from obc.bots.marching import armies_of, march, ways_to
from obc.bots.offensive import can_attack, commitment_for
from obc.bots.peace import can_bear_peace, ready_to_stop
from obc.bots.script import (intent_to_actions, intents_for, peace_is_scripted, planned_research,
                             seeks_armistice, standing_intent)
from obc.engine import crisis, diplomacy, homefront, research
from obc.engine.actions import (Action, AnswerDecision, Attack, DeclareWar, Entrench,
                                IllegalAction, Move, Propose, SetResearch, apply_action)
from obc.engine.content import load_json, load_rules
from obc.engine.hexgrid import distance, neighbors
from obc.engine.state import GameState
from obc.engine.turn import TURN_ORDER


def take_bot_turn(state: GameState, country: str) -> None:
    """Everything a government does in one month of the war."""
    _answer_decisions(state, country)
    _seek_peace(state, country)
    _follow_up_human_ceasefires(state, country)
    _stand_by_belgium(state, country)
    # First of all, or the script would march the guards away.
    intents = intents_for(country, state.date)
    holding = garrisons(state, country, intents)
    guards = _guard_capital(state, country, holding) | holding
    fit_to_attack = (state.countries[country].army_morale
                     >= load_rules()["bots"]["attack_morale"])
    for intent in intents:
        if fit_to_attack or intent["kind"] != "offensive":
            _follow(state, country, intent, guards)
    _run_the_economy(state, country)
    if fit_to_attack:
        _storm_cities(state, country, guards)
    _help_friends(state, country, guards)
    _apply_all(state, country, fill_gaps(state, country, gaps(state, country), guards))
    _dig_in(state, country)


def _apply(state: GameState, country: str, action: Action) -> bool:
    if not _try(state, country, action):
        return False
    if (isinstance(action, Propose) and action.kind == "ceasefire"
            and action.to in state.countries[country].ceasefires):
        _spread_ceasefire(state, country, action.to)
    return True


def _try(state: GameState, country: str, action: Action) -> bool:
    try:
        apply_action(state, country, action)
    except IllegalAction:
        return False
    return True


def _apply_all(state: GameState, country: str, actions: list[Action]) -> bool:
    """Whether any of them could be carried out."""
    return any([_apply(state, country, action) for action in actions])


def _follow(state: GameState, country: str, intent: dict, guards: Collection[str] = ()) -> None:
    """Carry out one intent, without the guards. Armies that were in each other's way
    try again."""
    passes = load_rules()["bots"]["passes"] if intent["kind"] in ("offensive", "transfer") else 1
    for _ in range(passes):
        if not _apply_all(state, country, intent_to_actions(state, country, intent, guards)):
            return


def _answer_decisions(state: GameState, country: str) -> None:
    for pending in list(state.pending_decisions):
        if pending["country"] == country:
            options = homefront.decisions()[pending["id"]]["options"]
            choice = next(option["id"] for option in options if option.get("historical"))
            _apply(state, country, AnswerDecision(pending["id"], choice))


def _run_the_economy(state: GameState, country: str) -> None:
    """Keep to the standing orders for the cities, and never leave the researchers idle."""
    orders = standing_intent(country, state.date, "queue")
    if orders:
        _follow(state, country, orders)
    if state.countries[country].research_current is None:
        available = [tech for tech in research.available_techs(state, country)
                     if research.technologies()[tech]["earliest"] <= state.date]
        planned = [t for t in planned_research(country, state.date) if t in available]
        for tech in (planned or available)[:1]:
            _apply(state, country, SetResearch(tech))


# Departures from the script


def _guard_capital(state: GameState, country: str, holding: Collection[str]) -> set[str]:
    """With an enemy army near the capital, the nearest armies turn back to it, and
    have no other task this month: the garrisons of other cities only if there are too
    few others. Returns their ids."""
    rules = load_rules()["bots"]
    enemies = state.countries[country].at_war_with
    capital = next((c for c in state.cities.values() if c.owner == country and c.capital), None)
    if capital is None or not any(
            u.owner in enemies and distance(u.hex, capital.hex) <= rules["capital_radius"]
            for u in state.units.values()):
        return set()
    field = ways_to(state, country, [capital.hex])
    near = sorted((u for u in armies_of(state, country) if u.hex in field),
                  key=lambda u: (u.id in holding and u.hex != capital.hex, field[u.hex], u.id))
    guards = near[:rules["capital_guards"]]
    for unit in guards:
        step = march(state, unit, field)
        # One that cannot get nearer stays where it is.
        _apply(state, country, Move(unit.id, step) if step else Entrench(unit.id))
    return {unit.id for unit in guards}


def _storm_cities(state: GameState, country: str, guards: Collection[str]) -> None:
    """Take a neighbouring enemy city that is empty or clearly outnumbered."""
    rules = load_rules()["bots"]
    for unit in armies_of(state, country):
        if unit.id in guards or unit.id not in state.units or unit.moves_left < 1:
            continue
        enemies = state.countries[country].at_war_with
        armies = {u.hex: u for u in state.units.values()}
        for place in neighbors(unit.hex):
            tile = state.tiles.get(place)
            if tile is None or tile.city is None:
                continue
            defender = armies.get(place)
            if defender is None and tile.controller in enemies:
                if _apply(state, country, Move(unit.id, place)):
                    break
            if defender is None or defender.owner not in enemies or not can_attack(unit):
                continue
            strength = sum(armies[n].strength for n in neighbors(place) if n in armies
                           and defender.owner in state.countries[armies[n].owner].at_war_with)
            commitment = commitment_for(state, country, rules["storm_commitment"])
            worth = defender.strength * (1 + defender.entrench * rules["storm_entrench"])
            if commitment and strength >= rules["storm_ratio"] * worth:
                if _apply(state, country, Attack(unit.id, place, commitment)):
                    break


def _help_friends(state: GameState, country: str, guards: Collection[str]) -> None:
    """Send free armies where help has been promised, this month or the last."""
    for event in state.events:
        if (event.kind == "proposal_accepted" and event.data["offer"] == "help_request"
                and event.turn >= state.turn - 1 and event.data["accepted_by"] == country):
            _follow(state, country, {"kind": "defend", **event.data["terms"]}, guards)


def _dig_in(state: GameState, country: str) -> None:
    for unit in armies_of(state, country):
        if facing_enemy(state, unit):
            _apply(state, country, Entrench(unit.id))


def _stand_by_belgium(state: GameState, country: str) -> None:
    """Britain, if it is still neutral, joins once Belgium has been invaded."""
    outrage = state.crisis.get("british_pressure", 0)
    if (country == "britain" and not state.countries[country].has_fought
            and outrage >= load_rules()["bots"]["british_pressure"]):
        for invader in sorted(state.countries["belgium"].at_war_with):
            _apply(state, country, DeclareWar(invader))


# War and peace


def _seek_peace(state: GameState, country: str) -> None:
    """Coalitions stop together: a government that has a ceasefire with one enemy
    offers it to that enemy's friends too, one whose ally has stopped asks for the
    same if it is weary, and an exhausted one asks every enemy from time to time.
    Once no ally fights on, a ceasefire is turned into peace."""
    nation = state.countries[country]
    allies = [state.countries[a] for a in sorted(nation.allies)]
    stopped = {e for e in nation.ceasefires if diplomacy.is_agreed_ceasefire(state, country, e)}
    exhausted = (nation.will < load_rules()["bots"]["peace_feeler_will"]
                 and state.turn % load_rules()["bots"]["peace_feeler_every"] == 0)
    for enemy in sorted(stopped):
        terms = _peace_terms(state, country, enemy)
        if (terms is not None
                and not any(enemy in ally.at_war_with for ally in allies)
                and can_bear_peace(state, country, terms)):
            _apply(state, country, Propose(enemy, "peace", terms))
    for enemy in sorted(nation.at_war_with):
        friends_of_enemy = state.side(enemy)
        ally_stopped = any(enemy in ally.ceasefires for ally in allies)
        if (exhausted or stopped & friends_of_enemy
                or ally_stopped and ready_to_stop(state, country, enemy, {})):
            _apply(state, country, Propose(enemy, "ceasefire", {}))


def _peace_terms(state: GameState, country: str, enemy: str) -> dict | None:
    """What to ask for in a peace the script does not have: the enemy's cities the
    country holds, but not its capital. If both hold some, each gives them back. None to
    wait: the peace the two really made is still to come, or the other bot is the one to
    name terms, because it alone holds cities, or both do and its turn comes first."""
    if peace_is_scripted(state, country, enemy) or peace_is_scripted(state, enemy, country):
        return None
    gain, lost = _held(state, country, enemy), _held(state, enemy, country)
    if lost and state.countries[enemy].controller == "bot" and (
            not gain or TURN_ORDER.index(enemy) < TURN_ORDER.index(country)):
        return None
    return {"gain": gain} if gain and not lost else {}


def _held(state: GameState, holder: str, owner: str) -> list[str]:
    """The cities of the owner, except its capital, that the holder has taken."""
    return sorted(c.id for c in state.cities.values()
                  if c.owner == owner and c.controller == holder and not c.capital)


def _spread_ceasefire(state: GameState, country: str, enemy: str) -> None:
    """The two have just stopped fighting: the same is offered at once to the friends
    of each who are still at war with the other, and between those friends. A
    government has to be ready for it; a human one is always asked, never spoken for."""
    ours = [country, *sorted(state.side(country) - {country})]
    theirs = [enemy, *sorted(state.side(enemy) - {enemy})]
    for one in ours:
        for other in theirs:
            if other not in state.countries[one].at_war_with:
                continue
            for sender, receiver in ((one, other), (other, one)):
                if (state.countries[sender].controller == "human"
                        or sender not in (country, enemy)
                        and not ready_to_stop(state, sender, receiver, {})):
                    continue
                _try(state, sender, Propose(receiver, "ceasefire", {}))
                break


def _follow_up_human_ceasefires(state: GameState, country: str) -> None:
    """A human government has no turn of a bot's in which to follow up a ceasefire of
    its own: the bot it was agreed with does so."""
    for event in list(state.events):
        if event.kind == "ceasefire" and event.turn == state.turn:
            others = [c for c in event.data["countries"] if c != country]
            if len(others) == 1 and state.countries[others[0]].controller == "human":
                _spread_ceasefire(state, country, others[0])


def respond_to_proposal(state: GameState, country: str, proposal: dict) -> bool:
    """Whether the government accepts an offer or a call to arms."""
    return why_not_accept(state, country, proposal) is None


def why_not_accept(state: GameState, country: str, proposal: dict) -> str | None:
    """Why the government turns an offer or a call to arms down, as the end of a sentence
    about it, or None if it accepts. Terms are written as the other side sees them: what
    it gains, this country gives up. The reason is read by the government that made the
    offer, so it may not name what that government does not know, such as a secret ally."""
    rules, nation = load_rules()["bots"], state.countries[country]
    sender, terms = proposal["from"], proposal["terms"]
    trust = nation.trust[sender]
    distrust = "does not trust you enough"
    match proposal["kind"]:
        case "alliance_call":
            return None if trust >= rules["call_trust"] else distrust
        case "alliance":
            other = state.countries[sender]
            # The rules refuse an offer to a friend of the enemy. Only a secret one gets as
            # far as this: it must not show, so the answer is that of a neutral with none.
            if diplomacy.friends_at_war_with(state, country, sender):
                return distrust
            # It does not hold against anyone that they have left its enemies.
            left = {event.data["ally"] for event in state.events
                    if event.kind == "alliance_broken" and event.data["country"] == sender}
            trust += load_rules()["diplomacy"]["betrayal_trust"] * len(left & nation.at_war_with)
            if other.at_war_with & nation.at_war_with:
                trust += rules["common_enemy_trust"]
            return None if trust >= rules["alliance_trust"] else distrust
        case "ceasefire":
            # The small countries have no script.
            if (ready_to_stop(state, country, sender, {})
                    or nation.playable and seeks_armistice(country, state.date, sender)
                    and ready_to_stop(state, sender, country, {})):
                return None
            return "is not ready to stop fighting"
        case "peace":
            given_up = terms.get("gain", [])
            seen = {"cede": given_up, "gain": terms.get("cede", [])}
            if any(state.cities[c].capital for c in given_up):
                return "will not give up its capital"
            if sender in nation.at_war_with:
                if ready_to_stop(state, country, sender, seen):
                    return None
                return ("does not accept these terms" if ready_to_stop(state, country, sender, {})
                        else "is not ready to stop fighting")
            # The fighting has stopped already; what counts is what peace costs at home.
            return (None if can_bear_peace(state, country, seen)
                    else "fears what its own people would say to these terms")
        case "territory_promise":
            if trust < rules["promise_trust"]:
                return distrust
            return "makes no such bargains while it is at war" if nation.at_war_with else None
        case "help_request":
            if trust < rules["help_trust"]:
                return distrust
            return None if sender in state.side(country) else "is not fighting on your side"
    raise ValueError(f"unknown offer {proposal['kind']}")


# The July Crisis


def crisis_choice(state: GameState, country: str) -> str:
    """What the real government did, unless every power that threatens this one was
    seen to hold back in the step before.

    Only the powers that could begin the general war have anyone to stand down from.
    What the others really did was to answer an attack, so that a show of restraint
    cannot talk them out of defending themselves.
    """
    threats = load_rules()["bots"]["crisis_threats"].get(country, [])
    holds_back = bool(threats) and all(_held_back(state, country, other) for other in threats)
    if country == "germany" and _balkan_quarrel_settled(state):
        holds_back = True  # its war grew out of that quarrel
    if holds_back:
        step = load_json("crisis.json")["steps"][state.crisis["step"]]
        for option in step["options"][country]:
            if option.get("restraint"):
                return option["id"]
    return crisis.historical_choice(state, country)


def _held_back(state: GameState, viewer: str, other: str) -> bool:
    """Whether the viewer has heard that the other chose restraint in the last step."""
    number = state.crisis["step"] - 1
    if number < 0:
        return False
    step = load_json("crisis.json")["steps"][number]
    restraint = {o["id"] for o in step["options"][other] if o.get("restraint")}
    return any(event.kind == "crisis_move" and event.data["step"] == step["id"]
               and event.data["country"] == other and event.data["option"] in restraint
               and ("*" in event.visible_to or viewer in event.visible_to)
               for event in state.events)


def _balkan_quarrel_settled(state: GameState) -> bool:
    """In the last step: Austria-Hungary has made its peace with Serbia, and no one
    has declared war on Serbia."""
    last = state.crisis["step"] == len(load_json("crisis.json")["steps"]) - 1
    return (last and _held_back(state, "germany", "austria")
            and all(target != "serbia" for _, target in state.crisis["declared"]))
