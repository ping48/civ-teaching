"""Alliances, war, offers between governments, ceasefire and peace.

The why_not_ functions say why an action is not allowed; the functions that
change the state assume that has been asked. They return their events and do not
add them to state.events: apply_action and the month loop do that.

Alliances are defensive: a country that is attacked calls its allies, a country
that attacks does not. No country is the ally of both sides of a war: such an
alliance cannot be made (_why_not_offer), and one that a new war puts between two
sides lapses (lapse_alliances). Every number is in rules.json -> diplomacy.
"""

from collections.abc import Callable, Collection
from hashlib import sha256

from obc.engine.content import SEA, load_rules
from obc.engine.fog import is_secret_alliance
from obc.engine.hexgrid import distance
from obc.engine.homefront import cost_of_peace
from obc.engine.movement import hand_over, send_stranded_home
from obc.engine.state import Event, GameState, pair_key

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

_NOT_BOTH_SIDES = "You cannot be the ally of both sides of a war."

Responder = Callable[[GameState, str, dict], bool]

# Why a computer power turns an offer down, as the end of a sentence about it: "does not
# trust you enough". obc/bots/__init__.py points this at bot.py. It only explains the
# responder's answer and does not change it.
refusal_reason_hook: Callable[[GameState, str, dict], str | None] = (
    lambda state, country, proposal: None)


def _default_responder(state: GameState, country: str, proposal: dict) -> bool:
    """Honour alliances and turn everything else down."""
    return proposal["kind"] == "alliance_call"


_responder: Responder = _default_responder


def set_responder(fn: Responder | None) -> Responder:
    """Who answers for the countries no human plays: fn(state, country, proposal)
    is True to accept. None brings back the default. Returns who did so before."""
    global _responder
    before, _responder = _responder, fn or _default_responder
    return before


def all_at_peace(state: GameState) -> bool:
    """Whether no one is fighting. A ceasefire counts as not fighting."""
    return not any(nation.at_war_with for nation in state.countries.values())


# Declaring war


def why_not_declare(state: GameState, attacker: str, target: str) -> str | None:
    if target not in state.countries:
        return "There is no such country."
    if target == attacker:
        return "You cannot declare war on your own country."
    name = state.countries[target].in_text()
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
    # What a declaration in the crisis counts for is in crisis.json.
    if state.phase == "war" and not _answers_invasion(state, attacker, target):
        aggressor.change("aggressor", load_rules()["diplomacy"]["declare_aggressor"])
    events = break_alliance(state, attacker, target) if target in aggressor.allies else []
    start_war(state, attacker, target)
    events.append(_public(state, "war_declared",
                          f"{aggressor.in_text(True)} has declared war on {victim.in_text()}.",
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
                f"{victim.in_text(True)} has been attacked by {aggressor.in_text()} and calls on "
                f"{nation.in_text()} to honour their alliance.", proposal=call["id"]))
        elif (responder or _responder)(state, ally, call):
            events += _join(state, ally, attacker, target)
        else:
            events += break_alliance(state, ally, target)
    return events + lapse_alliances(state, attacker, target)


def _answers_invasion(state: GameState, country: str, target: str) -> bool:
    """Whether the target is at war with a neutral that the country has guaranteed.
    Such a neutral never starts a war, so the target invaded it or helps an invader."""
    return any(country in guarantors and target in state.countries[neutral].at_war_with
               for neutral, guarantors in load_rules()["diplomacy"]["guarantors"].items())


def why_not_break_alliance(state: GameState, country: str, ally: str) -> str | None:
    if ally not in state.countries[country].allies:
        return "You have no alliance with that country."
    return None


def break_alliance(state: GameState, country: str, ally: str) -> list[Event]:
    """End an alliance in bad faith: the one who breaks it loses stability at
    home and the trust of every other government."""
    rules = load_rules()["diplomacy"]
    breaker, left = state.countries[country], state.countries[ally]
    audience = _end_alliance(state, country, ally)
    breaker.change("stability", -rules["betrayal_stability"])
    for other in state.countries.values():
        if other is not breaker:
            other.change_trust(country, -rules["betrayal_trust"])
    return [Event("alliance_broken", state.turn, audience,
                  f"{breaker.in_text(True)} has broken its alliance with {left.in_text()}.",
                  {"country": country, "ally": ally}), *send_stranded_home(state)]


def _end_alliance(state: GameState, a: str, b: str) -> list[str]:
    """Returns who is to hear of it: everyone, or only the two if it was secret."""
    audience = [a, b] if is_secret_alliance(state, a, b) else ["*"]
    state.countries[a].allies.discard(b)
    state.countries[b].allies.discard(a)
    if pair_key(a, b) in state.secret_alliances:
        state.secret_alliances.remove(pair_key(a, b))
    return audience


def _join(state: GameState, ally: str, attacker: str, target: str) -> list[Event]:
    start_war(state, ally, attacker)
    nation = state.countries[ally]
    return [_public(state, "war_declared",
                    f"{nation.in_text(True)} stands by {state.countries[target].in_text()} and is "
                    f"now at war with {state.countries[attacker].in_text()}.",
                    country=ally, target=attacker), *lapse_alliances(state, ally, attacker)]


def lapse_alliances(state: GameState, a: str, b: str) -> list[Event]:
    """Two countries have gone to war, a against b, and some are allied to both. Such a
    country cannot stay the friend of both: it keeps the alliance with the one it is
    already fighting beside, and otherwise with b. The other alliance lapses. That is no
    betrayal and costs nothing."""
    one, other = state.countries[a], state.countries[b]
    events = []
    for ally in sorted(one.allies & other.allies):
        wars = state.countries[ally].at_war_with
        left = b if wars & one.at_war_with and not wars & other.at_war_with else a
        events.append(Event(
            "alliance_lapsed", state.turn, _end_alliance(state, left, ally),
            f"The alliance between {state.countries[left].in_text()} and "
            f"{state.countries[ally].in_text()} is over, now that {one.in_text()} and "
            f"{other.in_text()} are at war.", {"countries": [left, ally]}))
    return events + (send_stranded_home(state) if events else [])


def start_war(state: GameState, a: str, b: str) -> None:
    """Put the two at war, and nothing more: no calls to arms and no events. An
    alliance or a ceasefire between them is over."""
    for one, other in ((a, b), (b, a)):
        nation = state.countries[one]
        nation.at_war_with.add(other)
        nation.enemies_this_month.add(other)
        nation.ceasefires.discard(other)
        nation.allies.discard(other)
        nation.belligerent = nation.has_fought = True
    _forget_ceasefire(state, a, b)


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
    nation, name = state.countries[country], state.countries[to].in_text()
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
            if friends_at_war_with(state, country, to):
                return _friend_of_the_enemy(state, to)
            # A secret alliance of theirs must not show here: propose sees to it.
            if any(not is_secret_alliance(state, to, friend)
                   for friend in friends_at_war_with(state, to, country)):
                return (f"{state.countries[to].in_text(True)} is allied to a country at war with "
                        f"you. {_NOT_BOTH_SIDES}")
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
            if nation.controller == "human":
                return (_why_not_held(state, terms.get("cede", []), {country, to},
                                      "You cannot give up {city}")
                        or _why_not_held(state, terms.get("gain", []), {country, to},
                                         "You cannot ask for {city}"))
        case "territory_promise":
            if not terms.get("cede") and not terms.get("gain"):
                return "A promise of territory must name a city."
            # The computer powers' scripts hold promises of conquests still to be made,
            # as the real governments did. The player deals in what is there.
            if nation.controller == "human":
                return (_why_not_held(state, terms.get("cede", []), {country},
                                      "You cannot promise {city}")
                        or _why_not_held(state, terms.get("gain", []), {to},
                                         f"You cannot ask {name} for {{city}}"))
        case "help_request":
            front = terms.get("front_city")
            if not isinstance(front, str) or front not in state.cities:
                return "Say which city's front needs help."
    return None


def friends_at_war_with(state: GameState, country: str, other: str) -> set[str]:
    """The allies of the country, secret ones too, that are at war with the other."""
    return state.countries[country].allies & state.countries[other].at_war_with


def _friend_of_the_enemy(state: GameState, other: str) -> str:
    """For the eyes of the one whose ally it is: the alliance may be a secret one."""
    return (f"You are allied to a country at war with {state.countries[other].in_text()}. "
            f"{_NOT_BOTH_SIDES}")


def _why_not_held(state: GameState, city_ids: list[str], holders: set[str],
                  refusal: str) -> str | None:
    """The refusal for the first of the cities that none of the holders holds."""
    for city in (state.cities[c] for c in city_ids):
        if city.controller not in holders:
            holder = state.countries[city.controller].in_text()
            return f"{refusal.format(city=city.name)}: it is held by {holder}."
    return None


def propose(state: GameState, country: str, to: str, kind: str, terms: dict) -> list[Event]:
    """Make an offer. A human is left to answer it; anyone else answers at once."""
    offer = _new_proposal(state, kind, country, to, terms)
    sender, receiver = state.countries[country], state.countries[to]
    if receiver.controller == "human":
        state.proposals.append(offer)
        return [_private(state, "proposal", [country, to],
                         f"{sender.in_text(True)} has made {receiver.in_text()} an offer: "
                         f"{_OFFERS[kind]}.",
                         proposal=offer["id"])]
    if _responder(state, to, offer) and _still_stands(state, offer):
        return _carry_out(state, offer)
    return [_declined(state, offer)]


def why_not_respond(state: GameState, country: str, proposal_id: str, accept: bool) -> str | None:
    offer = _waiting(state, proposal_id)
    if offer is None or offer["to"] != country:
        return "There is no such offer waiting for you."
    if (accept and offer["kind"] == "alliance"
            and friends_at_war_with(state, country, offer["from"])):
        return _friend_of_the_enemy(state, offer["from"])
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
        if offer["kind"] == "alliance" and friends_at_war_with(state, receiver, sender):
            return False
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
            return _join(state, b, offer["terms"]["against"], a)
        case "alliance":
            if pair_key(a, b) in state.secret_alliances:  # an old one, made anew in the open
                state.secret_alliances.remove(pair_key(a, b))
            first.allies.add(b)
            second.allies.add(a)
            return [_public(state, "alliance",
                            f"{first.in_text(True)} and {second.in_text()} are now allies.",
                            countries=[a, b])]
        case "ceasefire":
            state.stop_fighting(a, b)
            return [_public(state, "ceasefire",
                            f"{first.in_text(True)} and {second.in_text()} have agreed a ceasefire.",
                            countries=[a, b]), *send_stranded_home(state)]
        case "peace":
            return make_peace(state, a, b, offer["terms"])
    # A promise or a request binds no one by rule: the record of it is the point.
    return [_private(state, "proposal_accepted", [a, b],
                     f"{second.in_text(True)} has agreed to {_OFFERS[offer['kind']]} from "
                     f"{first.in_text()}.",
                     proposal=offer["id"], offer=offer["kind"], terms=offer["terms"],
                     accepted_by=b)]


def _declined(state: GameState, offer: dict) -> Event:
    """A computer power tells a human why."""
    sender, receiver = state.countries[offer["from"]], state.countries[offer["to"]]
    reason = None
    if sender.controller == "human" and receiver.controller != "human":
        reason = refusal_reason_hook(state, receiver.id, offer)
    because = f": it {reason}" if reason else ""
    return _private(state, "proposal_declined", [sender.id, receiver.id],
                    f"{receiver.in_text(True)} has turned down {_OFFERS[offer['kind']]} from "
                    f"{sender.in_text()}{because}.",
                    proposal=offer["id"])


def _new_proposal(state: GameState, kind: str, sender: str, to: str, terms: dict) -> dict:
    state.proposals_made += 1
    # A plain number would tell the player how many offers the others have made.
    number = f"{state.seed}:proposal:{state.proposals_made}"
    return {"id": sha256(number.encode()).hexdigest()[:12], "kind": kind, "from": sender,
            "to": to, "turn": state.turn,
            "terms": {key: list(v) if isinstance(v, list) else v for key, v in terms.items()}}


def _waiting(state: GameState, proposal_id: str) -> dict | None:
    return next((p for p in state.proposals if p["id"] == proposal_id), None)


# Ceasefire and peace


def why_not_end_ceasefire(state: GameState, country: str, target: str) -> str | None:
    if target not in state.countries[country].ceasefires:
        return "You have no ceasefire with that country."
    if pair_key(country, target) in state.ceasefire_notices:
        return "Notice to end this ceasefire has already been given."
    return None


def end_ceasefire(state: GameState, country: str, target: str) -> list[Event]:
    """Give notice. The fighting resumes when the notice has run out."""
    state.ceasefire_notices[pair_key(country, target)] = state.turn
    state.ceasefire_notices_by[pair_key(country, target)] = country
    return [_public(state, "ceasefire_ending",
                    f"{state.countries[country].in_text(True)} has given notice that its "
                    f"ceasefire with {state.countries[target].in_text()} will end.",
                    country=country, target=target)]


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
            sender, receiver = state.countries[offer["from"]], state.countries[offer["to"]]
            events.append(_private(state, "proposal_lapsed", [sender.id, receiver.id],
                                   f"{receiver.in_text(True)} has let an offer from "
                                   f"{sender.in_text()} lapse: {_OFFERS[offer['kind']]}.",
                                   proposal=offer["id"]))
        elif _still_stands(state, offer):
            events += break_alliance(state, offer["to"], offer["from"])
    rules = load_rules()["diplomacy"]
    for pair, given in list(state.ceasefire_notices.items()):
        a, b = pair.split("|")
        if b not in state.countries[a].ceasefires:
            del state.ceasefire_notices[pair]
            state.ceasefire_notices_by.pop(pair, None)
        elif state.turn >= given + rules["ceasefire_notice_months"]:
            if state.ceasefire_notices_by.get(pair) == b:
                a, b = b, a  # the one who gave notice first: it is the one going to war
            start_war(state, a, b)
            events.append(_public(
                state, "war_resumed",
                f"The ceasefire is over: {state.countries[a].in_text()} and "
                f"{state.countries[b].in_text()} are fighting again.", countries=[a, b]))
            events += lapse_alliances(state, a, b)
    events += _count_deserted_allies(state)
    return events


def _count_deserted_allies(state: GameState) -> list[Event]:
    """One more month for every ally left to fight on, and the betrayals that are
    now due. An ally not counted this month starts again from nothing."""
    grace = load_rules()["diplomacy"]["ceasefire_grace"]
    events: list[Event] = []
    months = {}
    for pair in state.ceasefire_causes:
        a, b = pair.split("|")
        if not is_agreed_ceasefire(state, a, b) or pair in state.ceasefire_notices:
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
    an ally of its own still fights the other betrays that ally, unless its own
    revolution stopped the war: the government that fell has paid for that.
    """
    had_revolution = state.ceasefire_causes.get(pair_key(a, b))
    events = [event for side, _, ally in _deserted_allies(state, a, b)
              if side != had_revolution
              for event in break_alliance(state, side, ally)]
    first, second = state.countries[a], state.countries[b]
    state.stop_fighting(a, b)
    first.ceasefires.discard(b)
    second.ceasefires.discard(a)
    _forget_ceasefire(state, a, b)

    cede, gain = terms.get("cede", []), terms.get("gain", [])
    _return_occupied_land(state, a, b)
    _cede(state, a, b, cede)
    _cede(state, b, a, gain)
    events += send_stranded_home(state)

    for nation, seen in ((first, {"cede": cede, "gain": gain}),
                         (second, {"cede": gain, "gain": cede})):
        nation.change("stability", -cost_of_peace(state, nation.id, seen))
    events.append(_public(state, "peace",
                          f"{first.in_text(True)} and {second.in_text()} have made peace.",
                          countries=[a, b], cede=list(cede), gain=list(gain)))
    return events


def _return_occupied_land(state: GameState, a: str, b: str) -> None:
    """Give each of the two back what the other holds of it."""
    other = {a: b, b: a}
    for tile in state.tiles.values():
        if tile.owner in other and tile.controller == other[tile.owner]:
            tile.controller = tile.owner
    for city in state.cities.values():
        if city.owner in other and city.controller == other[city.owner]:
            hand_over(city, city.owner)


def _cede(state: GameState, giver: str, taker: str, city_ids: list[str]) -> None:
    """Pass the cities, and the giver's land around them, to the taker. A city
    that is not named stays, with its hex."""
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
        hand_over(city, taker)


def _deserted_allies(state: GameState, a: str, b: str) -> list[tuple[str, str, str]]:
    """(country, enemy, ally) for each ally still at war with the one of the two
    that the other is stopping its fight with."""
    return [(side, enemy, ally) for side, enemy in ((a, b), (b, a))
            for ally in sorted(state.countries[side].allies)
            if enemy in state.countries[ally].at_war_with]


def is_agreed_ceasefire(state: GameState, a: str, b: str) -> bool:
    """Whether the two agreed to stop, rather than a revolution stopping them."""
    return (b in state.countries[a].ceasefires
            and state.ceasefire_causes[pair_key(a, b)] is None)


def _forget_ceasefire(state: GameState, a: str, b: str) -> None:
    state.ceasefire_causes.pop(pair_key(a, b), None)
    state.ceasefire_notices.pop(pair_key(a, b), None)
    state.ceasefire_notices_by.pop(pair_key(a, b), None)


def _public(state: GameState, kind: str, text: str, **data) -> Event:
    return Event(kind, state.turn, ["*"], text, data)


def _private(state: GameState, kind: str, to: list[str], text: str, **data) -> Event:
    return Event(kind, state.turn, to, text, data)
