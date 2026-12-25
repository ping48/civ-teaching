"""Alliances, war, offers between governments, ceasefire and peace.

The why_not_ functions say why an action is not allowed; the functions that
change the state assume that has been asked. They return their events and do not
add them to state.events: apply_action and the month loop do that.

Alliances are defensive: a country that is attacked calls its allies, a country
that attacks does not. Every number is in rules.json -> diplomacy.
"""

from collections.abc import Callable, Collection

from obc.engine.content import SEA, load_rules
from obc.engine.hexgrid import distance
from obc.engine.homefront import cost_of_peace
from obc.engine.movement import is_open, unit_at
from obc.engine.state import City, Event, GameState

# The offers a government may make, with what the terms of each may hold.
# "alliance_call" is not among them: it arises from a declaration of war.
PROPOSAL_TERMS = {
    "alliance": set(),
    "ceasefire": set(),
    "peace": {"cede", "gain"},
    "territory_promise": {"cede", "gain"},
    "help_request": {"front_city"},
}
_OFFERS = {
    "alliance": "an alliance",
    "ceasefire": "a ceasefire",
    "peace": "a peace treaty",
    "territory_promise": "a promise of territory",
    "help_request": "a request for help",
}

Responder = Callable[[GameState, str, dict], bool]


def _default_responder(state: GameState, country: str, proposal: dict) -> bool:
    """Honour alliances and turn everything else down."""
    return proposal["kind"] == "alliance_call"


_responder: Responder = _default_responder


def set_responder(fn: Responder | None) -> None:
    """Who answers for the countries no human plays: fn(state, country, proposal)
    is True to accept. None brings back the default."""
    global _responder
    _responder = fn or _default_responder


def all_at_peace(state: GameState) -> bool:
    """Whether no one is fighting. A ceasefire counts as not fighting."""
    return not any(nation.at_war_with for nation in state.countries.values())


# Declaring war


def why_not_declare(state: GameState, attacker: str, target: str) -> str | None:
    if target not in state.countries:
        return "There is no such country."
    if target == attacker:
        return "You cannot declare war on your own country."
    name = state.countries[target].name
    if target in state.countries[attacker].at_war_with:
        return f"You are already at war with {name}."
    if target in state.countries[attacker].ceasefires:
        return f"You have a ceasefire with {name}. Give a month's notice to end it."
    return None


def declare_war(state: GameState, attacker: str, target: str, *,
                not_called: Collection[str] = (),
                responder: Responder | None = None) -> list[Event]:
    """Open a war and call in the target's allies. Attacking an ally breaks the
    alliance first. A human ally is asked in state.proposals and stays at peace
    until answering.

    The July Crisis passes the allies whom the treaty does not bind, and a
    responder that answers at once for every ally, the human one too."""
    aggressor, victim = state.countries[attacker], state.countries[target]
    events = break_alliance(state, attacker, target) if target in aggressor.allies else []
    start_war(state, attacker, target)
    events.append(_public(state, "war_declared",
                          f"{aggressor.name} has declared war on {victim.name}.",
                          country=attacker, target=target))
    for ally in sorted(victim.allies):
        nation = state.countries[ally]
        # An ally of both sides stays out, and a ceasefire is not broken this way.
        if (ally in aggressor.allies | aggressor.at_war_with | aggressor.ceasefires
                or ally == attacker or ally in not_called):
            continue
        call = _new_proposal(state, "alliance_call", target, ally, {"against": attacker})
        if nation.controller == "human" and responder is None:
            state.proposals.append(call)
            events.append(_private(
                state, "proposal", [ally, target],
                f"{victim.name} has been attacked by {aggressor.name} and calls on "
                f"{nation.name} to honour their alliance.", proposal=call["id"]))
        elif (responder or _responder)(state, ally, call):
            events.append(_join(state, ally, attacker, target))
        else:
            events += break_alliance(state, ally, target)
    return events


def break_alliance(state: GameState, country: str, ally: str) -> list[Event]:
    """End an alliance in bad faith: the one who breaks it loses stability at
    home and the trust of every other government."""
    rules = load_rules()["diplomacy"]
    breaker, left = state.countries[country], state.countries[ally]
    breaker.allies.discard(ally)
    left.allies.discard(country)
    breaker.stability = max(breaker.stability - rules["betrayal_stability"], 0)
    for other in state.countries.values():
        if country in other.trust:
            other.trust[country] = max(other.trust[country] - rules["betrayal_trust"], 0)
    return [_public(state, "alliance_broken",
                    f"{breaker.name} has broken its alliance with {left.name}.",
                    country=country, ally=ally)]


def _join(state: GameState, ally: str, attacker: str, target: str) -> Event:
    start_war(state, ally, attacker)
    nation = state.countries[ally]
    return _public(state, "war_declared",
                   f"{nation.name} stands by {state.countries[target].name} and is now at war "
                   f"with {state.countries[attacker].name}.", country=ally, target=attacker)


def start_war(state: GameState, a: str, b: str) -> None:
    """Put the two at war, and nothing more: no calls to arms and no events."""
    for one, other in ((a, b), (b, a)):
        nation = state.countries[one]
        nation.at_war_with.add(other)
        nation.ceasefires.discard(other)
        nation.belligerent = nation.has_fought = True
    _forget_ceasefire(state, a, b)


def _stop_war(state: GameState, a: str, b: str) -> None:
    for one, other in ((a, b), (b, a)):
        nation = state.countries[one]
        nation.at_war_with.discard(other)
        nation.belligerent = bool(nation.at_war_with)


# Offers and answers


def why_not_propose(state: GameState, country: str, to: str, kind: str,
                    terms: dict) -> str | None:
    if to not in state.countries or to == country:
        return "There is no such government to make an offer to."
    if kind not in PROPOSAL_TERMS:
        return "There is no such kind of offer."
    if any(p["from"] == country and p["to"] == to and p["kind"] == kind for p in state.proposals):
        return "You have already made that offer and are waiting for an answer."
    return _why_not_offer(state, country, to, kind, terms)


def _why_not_offer(state: GameState, country: str, to: str, kind: str, terms: dict) -> str | None:
    """Whether the offer makes sense as things stand."""
    nation, name = state.countries[country], state.countries[to].name
    if not set(terms) <= PROPOSAL_TERMS[kind]:
        return "Those terms do not belong in such an offer."
    for key in ("cede", "gain"):
        cities = terms.get(key, [])
        if not (isinstance(cities, list)
                and all(isinstance(c, str) and c in state.cities for c in cities)
                and len(set(cities)) == len(cities)):
            return "The terms must name cities, each of them once."
    match kind:
        case "alliance":
            if to in nation.allies:
                return f"You are already allied with {name}."
            if to in nation.at_war_with | nation.ceasefires:
                return f"You cannot ally with {name} before making peace."
        case "ceasefire":
            if to not in nation.at_war_with:
                return f"You are not at war with {name}."
        case "peace":
            if to not in nation.at_war_with | nation.ceasefires:
                return f"You are not at war with {name}."
            if any(state.cities[c].owner != country for c in terms.get("cede", [])):
                return "You can only give up cities that are yours."
            if any(state.cities[c].owner != to for c in terms.get("gain", [])):
                return f"You can only ask {name} for cities that are theirs."
        case "territory_promise":
            if not terms.get("cede") and not terms.get("gain"):
                return "A promise of territory must name a city."
        case "help_request":
            front = terms.get("front_city")
            if not isinstance(front, str) or front not in state.cities:
                return "Say which city's front needs help."
    return None


def propose(state: GameState, country: str, to: str, kind: str, terms: dict) -> list[Event]:
    """Make an offer. A human is left to answer it; anyone else answers at once."""
    offer = _new_proposal(state, kind, country, to, terms)
    sender, receiver = state.countries[country], state.countries[to]
    if receiver.controller == "human":
        state.proposals.append(offer)
        return [_private(state, "proposal", [country, to],
                         f"{sender.name} has sent {receiver.name} {_OFFERS[kind]}.",
                         proposal=offer["id"])]
    if _responder(state, to, offer):
        return _carry_out(state, offer)
    return [_declined(state, offer)]


def why_not_respond(state: GameState, country: str, proposal_id: str, accept: bool) -> str | None:
    offer = _waiting(state, proposal_id)
    if offer is None or offer["to"] != country:
        return "There is no such offer waiting for you."
    if accept and not _still_stands(state, offer):
        return "That offer is no longer possible."
    return None


def respond(state: GameState, proposal_id: str, accept: bool) -> list[Event]:
    offer = _waiting(state, proposal_id)
    state.proposals.remove(offer)
    if accept:
        return _carry_out(state, offer)
    if offer["kind"] != "alliance_call":
        return [_declined(state, offer)]
    if _still_stands(state, offer):
        return break_alliance(state, offer["to"], offer["from"])
    return []


def _still_stands(state: GameState, offer: dict) -> bool:
    sender, receiver = offer["from"], offer["to"]
    if offer["kind"] != "alliance_call":
        return _why_not_offer(state, sender, receiver, offer["kind"], offer["terms"]) is None
    against = offer["terms"]["against"]
    ally = state.countries[receiver]
    return (sender in ally.allies and against in state.countries[sender].at_war_with
            and against not in ally.at_war_with | ally.ceasefires)


def _carry_out(state: GameState, offer: dict) -> list[Event]:
    a, b = offer["from"], offer["to"]
    first, second = state.countries[a], state.countries[b]
    match offer["kind"]:
        case "alliance_call":
            return [_join(state, b, offer["terms"]["against"], a)]
        case "alliance":
            first.allies.add(b)
            second.allies.add(a)
            return [_public(state, "alliance", f"{first.name} and {second.name} are now allies.",
                            countries=[a, b])]
        case "ceasefire":
            _stop_war(state, a, b)
            first.ceasefires.add(b)
            second.ceasefires.add(a)
            state.agreed_ceasefires.append(_pair(a, b))
            return [_public(state, "ceasefire",
                            f"{first.name} and {second.name} have agreed a ceasefire.",
                            countries=[a, b])]
        case "peace":
            return make_peace(state, a, b, offer["terms"])
    # A promise or a request binds no one by rule: the record of it is the point.
    return [_private(state, "proposal_accepted", [a, b],
                     f"{second.name} has agreed to {_OFFERS[offer['kind']]} from {first.name}.",
                     proposal=offer["id"], offer=offer["kind"], terms=offer["terms"])]


def _declined(state: GameState, offer: dict) -> Event:
    sender, receiver = state.countries[offer["from"]], state.countries[offer["to"]]
    return _private(state, "proposal_declined", [sender.id, receiver.id],
                    f"{receiver.name} has turned down {_OFFERS[offer['kind']]} from {sender.name}.",
                    proposal=offer["id"])


def _new_proposal(state: GameState, kind: str, sender: str, to: str, terms: dict) -> dict:
    state.proposals_made += 1
    return {"id": f"p{state.proposals_made}", "kind": kind, "from": sender, "to": to,
            "terms": {key: list(v) if isinstance(v, list) else v for key, v in terms.items()},
            "turn": state.turn}


def _waiting(state: GameState, proposal_id: str) -> dict | None:
    return next((p for p in state.proposals if p["id"] == proposal_id), None)


# Ceasefire and peace


def why_not_end_ceasefire(state: GameState, country: str, target: str) -> str | None:
    if target not in state.countries[country].ceasefires:
        return "You have no ceasefire with that country."
    if _pair(country, target) in state.ceasefire_notices:
        return "Notice to end this ceasefire has already been given."
    return None


def end_ceasefire(state: GameState, country: str, target: str) -> list[Event]:
    """Give notice. The fighting resumes when the notice has run out."""
    state.ceasefire_notices[_pair(country, target)] = state.turn
    return [_public(state, "ceasefire_ending",
                    f"{state.countries[country].name} has given notice that its ceasefire with "
                    f"{state.countries[target].name} will end.", country=country, target=target)]


def month_end_diplomacy(state: GameState) -> list[Event]:
    """Drop the offers no one answered, restart the wars whose notice has run out,
    and count a long ceasefire as a separate peace.

    An offer lapses at the end of the turn after it was made, so that one made
    after the player's own turn can still be answered. Not answering a call to
    arms is refusing it.

    A country that agreed a ceasefire betrays an ally who fights on against that
    enemy, once the ally has done so through ceasefire_grace month ends in a row
    and then one more. Giving notice to end the ceasefire stops the count. A
    ceasefire that a revolution made never counts: the government that fell has
    paid for it.
    """
    events: list[Event] = []
    for offer in [p for p in state.proposals if p["turn"] < state.turn]:
        state.proposals.remove(offer)
        if offer["kind"] != "alliance_call":
            events.append(_private(state, "proposal_lapsed", [offer["from"], offer["to"]],
                                   "An offer between governments has lapsed unanswered.",
                                   proposal=offer["id"]))
        elif _still_stands(state, offer):
            events += break_alliance(state, offer["to"], offer["from"])
    rules = load_rules()["diplomacy"]
    for pair, given in list(state.ceasefire_notices.items()):
        a, b = pair.split("|")
        if b not in state.countries[a].ceasefires:
            del state.ceasefire_notices[pair]
        elif state.turn >= given + rules["ceasefire_notice_months"]:
            start_war(state, a, b)
            events.append(_public(
                state, "war_resumed",
                f"The ceasefire is over: {state.countries[a].name} and "
                f"{state.countries[b].name} are fighting again.", countries=[a, b]))
    events += _count_deserted_allies(state)
    return events


def _count_deserted_allies(state: GameState) -> list[Event]:
    """One more month for every ally left to fight on, and the betrayals that are
    now due. An ally not counted this month starts again from nothing."""
    grace = load_rules()["diplomacy"]["ceasefire_grace"]
    events: list[Event] = []
    months = {}
    for pair in state.agreed_ceasefires:
        a, b = pair.split("|")
        if b not in state.countries[a].ceasefires or pair in state.ceasefire_notices:
            continue
        for side, enemy, ally in _deserted_allies(state, a, b):
            key = f"{side}|{enemy}|{ally}"
            months[key] = state.deserted_months.get(key, 0) + 1
            if months[key] > grace:
                events += break_alliance(state, side, ally)
    state.deserted_months = months
    return events


def make_peace(state: GameState, a: str, b: str, terms: dict) -> list[Event]:
    """Peace between two countries at war or in a ceasefire.

    terms are a's: "cede" lists cities a gives to b, "gain" cities b gives to a.
    Land either has occupied and was not ceded goes back. A side that stops while
    an ally of its own still fights the other betrays that ally.
    """
    events = [event for side, _, ally in _deserted_allies(state, a, b)
              for event in break_alliance(state, side, ally)]
    first, second = state.countries[a], state.countries[b]
    _stop_war(state, a, b)
    first.ceasefires.discard(b)
    second.ceasefires.discard(a)
    _forget_ceasefire(state, a, b)

    cede, gain = terms.get("cede", []), terms.get("gain", [])
    changed = _return_occupied_land(state, a, b)
    changed |= _cede(state, a, b, cede) | _cede(state, b, a, gain)
    events += _withdraw_units(state, a, b, changed)

    for nation, seen in ((first, {"cede": cede, "gain": gain}),
                         (second, {"cede": gain, "gain": cede})):
        nation.stability = max(nation.stability - cost_of_peace(state, nation.id, seen), 0)
    events.append(_public(state, "peace", f"{first.name} and {second.name} have made peace.",
                          countries=[a, b], cede=list(cede), gain=list(gain)))
    return events


def _return_occupied_land(state: GameState, a: str, b: str) -> set:
    """Give each of the two back what the other holds of it; returns the hexes."""
    other = {a: b, b: a}
    changed = set()
    for place, tile in state.tiles.items():
        if tile.owner in other and tile.controller == other[tile.owner]:
            tile.controller = tile.owner
            changed.add(place)
    for city in state.cities.values():
        if city.owner in other and city.controller == other[city.owner]:
            _hand_over(city, city.owner)
    return changed


def _cede(state: GameState, giver: str, taker: str, city_ids: list[str]) -> set:
    """Pass the cities, and the giver's land around them, to the taker; returns
    the hexes. A city that is not named stays, with its hex."""
    radius = load_rules()["diplomacy"]["cede_radius"]
    cities = [state.cities[cid] for cid in city_ids]
    changed = {
        place for place, tile in state.tiles.items()
        if tile.terrain != SEA and tile.owner == giver and tile.city is None
        and any(distance(place, city.hex) <= radius for city in cities)
    } | {city.hex for city in cities}
    for place in changed:
        state.tiles[place].owner = state.tiles[place].controller = taker
    for city in cities:
        # A ceded city is neither lost nor taken: forget it, so that the home
        # front does not read the cession as a city won back.
        for nation in state.countries.values():
            nation.cities_lost.discard(city.id)
            nation.cities_taken.discard(city.id)
        city.owner = taker
        _hand_over(city, taker)
    return changed


def _hand_over(city: City, controller: str) -> None:
    """A city changes hands: its work in progress and its orders are lost."""
    city.controller = controller
    city.queue = []
    city.progress = 0


def _withdraw_units(state: GameState, a: str, b: str, changed: set) -> list[Event]:
    """Armies left on land that has changed hands and is now closed to them go to
    the nearest free hex their country holds, or are disbanded."""
    events = []
    stranded = []
    for unit in state.units.values():
        if unit.hex not in changed:
            continue
        tile = state.tiles[unit.hex]
        partner = {a: b, b: a}.get(unit.owner)
        if tile.controller == partner or not is_open(state, unit.owner, tile):
            stranded.append(unit)
    for unit in sorted(stranded, key=lambda u: u.id):
        free = [place for place, tile in state.tiles.items()
                if tile.terrain != SEA and tile.controller == unit.owner
                and not unit_at(state, place)]
        if free:
            unit.hex = min(free, key=lambda place: (distance(unit.hex, place), place))
            unit.entrench = 0
            continue
        del state.units[unit.id]
        events.append(_private(state, "unit_disbanded", [unit.owner],
                               "An army with nowhere to withdraw to has been disbanded.",
                               unit=unit.id, hex=list(unit.hex)))
    return events


def _deserted_allies(state: GameState, a: str, b: str) -> list[tuple[str, str, str]]:
    """(country, enemy, ally) for each ally still at war with the one of the two
    that the other is stopping its fight with."""
    return [(side, enemy, ally) for side, enemy in ((a, b), (b, a))
            for ally in sorted(state.countries[side].allies)
            if enemy in state.countries[ally].at_war_with]


def _forget_ceasefire(state: GameState, a: str, b: str) -> None:
    if _pair(a, b) in state.agreed_ceasefires:
        state.agreed_ceasefires.remove(_pair(a, b))
    state.ceasefire_notices.pop(_pair(a, b), None)


def _pair(a: str, b: str) -> str:
    return "|".join(sorted((a, b)))


def _public(state: GameState, kind: str, text: str, **data) -> Event:
    return Event(kind, state.turn, ["*"], text, data)


def _private(state: GameState, kind: str, to: list[str], text: str, **data) -> Event:
    return Event(kind, state.turn, to, text, data)
