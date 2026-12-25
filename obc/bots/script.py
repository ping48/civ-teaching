"""What each great power really did, month by month, and what that means on this map.

obc/data/scripts/<country>.json holds under "months" a list of intents for every
month from August 1914 to November 1918. An intent has a "kind" and:

    offensive     toward (city), commitment, share: this share of the country's
                  armies, the nearest first, go for the city and attack what is
                  in their way (but from a city with an enemy beside it they only
                  attack that enemy); with "otherwise" (cities), for the first of these in
                  enemy hands if the city itself is not
    defend        front_city: an army in the city stays there all month; free armies man
                  it, fill the gaps in the line near it and stand in reserve behind it
    transfer      from_city, to_city, units: the nearest armies march from one to the
                  other; also how a retreat is written
    policy        name, value
    research      tech
    queue         emphasis: "armies", "munitions", "food" or "factory"; stands until the next
    declare_war   target: only to join friends who are fighting the target
    join_war      side ("entente" or "central"), against (countries; all its enemies if
                  left out): declare war, and leave the alliances with the other side
    propose       to, kind of offer as "offer", terms

intent_to_actions turns one into actions that fit the state of the game, or into
none if it no longer applies. Every number is in rules.json -> bots.
"""

from collections.abc import Collection, Iterable, Iterator
from heapq import heappop, heappush

from obc.engine import diplomacy, economy, research
from obc.engine.actions import (Action, Attack, BreakAlliance, DeclareWar, Move, Propose, SetPolicy,
                                SetQueue, SetResearch)
from obc.engine.content import NEUTRAL, SEA, load_json, load_rules
from obc.engine.hexgrid import Hex, distance, neighbors
from obc.engine.homefront import cost_of_peace
from obc.engine.movement import full_moves, reachable, sea_around
from obc.engine.state import City, GameState, Unit

SIDES = {"entente": ("france", "britain", "russia"), "central": ("germany", "austria")}

# Every hex from which the goal can be reached -> (the price of the way, the goal it leads to)
Field = dict[Hex, tuple[int, Hex]]


def intents_for(country: str, date: str) -> list[dict]:
    return load_json(f"scripts/{country}.json")["months"].get(date, [])


def standing_intent(country: str, date: str, kind: str) -> dict | None:
    """The latest intent of this kind up to the date."""
    months = load_json(f"scripts/{country}.json")["months"]
    return next((intent for month in sorted(months, reverse=True) if month <= date
                 for intent in reversed(months[month]) if intent["kind"] == kind), None)


def planned_research(country: str, date: str) -> list[str]:
    """The technologies the script has asked for by this date, the first first."""
    months = load_json(f"scripts/{country}.json")["months"]
    return [intent["tech"] for month in sorted(months) if month <= date
            for intent in months[month] if intent["kind"] == "research"]


def peace_is_scripted(state: GameState, country: str, enemy: str) -> bool:
    """Whether the country's script has a peace with the enemy this month or later.
    A human government follows no script."""
    if state.countries[country].controller != "bot":
        return False
    months = load_json(f"scripts/{country}.json")["months"]
    return any(intent["kind"] == "propose" and intent["offer"] == "peace"
               and intent["to"] == enemy
               for month, intents in months.items() if month >= state.date for intent in intents)


def is_asked_for(country: str, date: str, by: str, offer: str) -> bool:
    """Whether the country's script makes the other this very offer this month."""
    return any(intent["kind"] == "propose" and (intent["to"], intent["offer"]) == (by, offer)
               for intent in intents_for(country, date))


def intent_to_actions(state: GameState, country: str, intent: dict,
                      busy: Collection[str] = ()) -> list[Action]:
    """The actions as things stand now. An army gets one action at most, so that a
    march blocked by an army of its own country goes on when asked again. busy:
    armies with another task, which are left out."""
    match intent["kind"]:
        case "offensive":
            return _offensive(state, country, intent, busy)
        case "defend":
            return _defend(state, country, intent["front_city"], busy)
        case "transfer":
            return _transfer(state, country, intent, busy)
        case "policy":
            unchanged = state.countries[country].policies.get(intent["name"]) == intent["value"]
            return [] if unchanged else [SetPolicy(intent["name"], intent["value"])]
        case "research":
            busy = state.countries[country].research_current is not None
            if busy or research.why_not_research(state, country, intent["tech"]):
                return []
            return [SetResearch(intent["tech"])]
        case "queue":
            return _production(state, country, intent["emphasis"])
        case "declare_war":
            return _declare(state, country, [intent["target"]])
        case "join_war":
            return _join_war(state, country, intent)
        case "propose":
            return _propose(state, country, intent)
    raise ValueError(f"unknown intent {intent['kind']}")


# Finding the way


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


# Offensives


def can_attack(unit: Unit) -> bool:
    """Guns support the attacks of others and make none themselves."""
    return (unit.kind != "heavy_artillery" and not unit.has_attacked and unit.moves_left >= 1
            and unit.strength >= load_rules()["bots"]["attack_strength"])


def commitment_for(state: GameState, country: str, wanted: str) -> str | None:
    """The heaviest attack up to the one wanted for which there are shells."""
    kinds = load_rules()["combat"]["commitment"]
    stock = state.countries[country].munitions
    affordable = [name for name, kind in kinds.items()
                  if kind["munitions"] <= min(stock, kinds[wanted]["munitions"])]
    return max(affordable, key=lambda name: kinds[name]["munitions"], default=None)


def _offensive(state: GameState, country: str, intent: dict,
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
              and not _on_the_line(state, place, enemies)]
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


# Holding the line


def facing_enemy(state: GameState, unit: Unit) -> bool:
    """Whether the unit stands next to an enemy army or to land an enemy holds."""
    return _on_the_line(state, unit.hex, state.countries[unit.owner].at_war_with)


def _on_the_line(state: GameState, place: Hex, enemies: set[str]) -> bool:
    return any(step in state.tiles and state.tiles[step].controller in enemies
               for step in neighbors(place))


def has_front(state: GameState, country: str, city_id: str) -> bool:
    """Whether an enemy holds land near the city."""
    enemies, radius = state.countries[country].at_war_with, load_rules()["bots"]["front_radius"]
    return any(tile.controller in enemies and distance(place, state.cities[city_id].hex) <= radius
               for place, tile in state.tiles.items())


def garrisons(state: GameState, country: str, intents: list[dict]) -> set[str]:
    """The country's armies in the cities it is to defend, where there is a front or the
    city stands on a border: the army at Kars waits there for its war."""
    foreign = set(state.countries) - state.side(country)
    named = {state.cities[i["front_city"]].hex: i["front_city"] for i in intents
             if i["kind"] == "defend"}
    return {u.id for u in armies_of(state, country)
            if u.hex in named and (has_front(state, country, named[u.hex])
                                   or _on_the_line(state, u.hex, foreign))}


def gaps(state: GameState, country: str, near: Hex | None = None) -> list[Hex]:
    """Hexes of the line that no army holds, and land of the country's side that the
    enemy has taken but does not guard: on the country's own land, or near a place."""
    enemies = state.countries[country].at_war_with
    if not enemies:
        return []
    side = state.side(country)
    held = {u.hex for u in state.units.values()}
    radius = load_rules()["bots"]["front_radius"]
    found = []
    for place, tile in state.tiles.items():
        if tile.terrain == SEA or tile.owner == NEUTRAL or place in held:
            continue
        if near is None:
            if country not in (tile.owner, tile.controller):
                continue
        elif distance(place, near) > radius:
            continue
        lost = tile.controller in enemies and tile.owner in side
        if lost or tile.controller in side and _on_the_line(state, place, enemies):
            found.append(place)
    return found


def fill_gaps(state: GameState, country: str, places: list[Hex],
              busy: Collection[str] = ()) -> list[Action]:
    """Send the armies that are free towards the places, one to each. An empty city
    is worth more than the line beside it, and is manned from there."""
    ready = [u for u in armies_of(state, country)
             if u.id not in busy and not u.has_moved and not u.has_attacked
             and u.moves_left >= full_moves(u)]
    actions: list[Action] = []
    taken: set[Hex] = set()
    open_places = set(places)
    for place in places:
        if state.tiles[place].city is None:
            continue
        guard = next((u for u in ready if distance(u.hex, place) == 1
                      and state.tiles[u.hex].city is None
                      and place in reachable(state, u.id)), None)
        if guard:
            ready.remove(guard)
            open_places.discard(place)
            actions.append(Move(guard.id, place))
            taken.add(place)

    free = [u for u in ready if not facing_enemy(state, u)]
    for _ in range(load_rules()["bots"]["passes"]):
        if not free or not open_places:
            break
        field = ways_to(state, country, open_places)
        waiting = []
        for unit in sorted((u for u in free if u.hex in field),
                           key=lambda u: (field[u.hex], u.id)):
            goal = field[unit.hex][1]
            if goal not in open_places:
                waiting.append(unit)  # another is on its way there: look again
                continue
            open_places.discard(goal)
            step = march(state, unit, field, taken)
            if step:
                actions.append(Move(unit.id, step))
                taken.add(step)
        free = waiting
    return actions


def _defend(state: GameState, country: str, city_id: str,
            busy: Collection[str]) -> list[Action]:
    """Man the city, fill the gaps near it, and keep a few armies in reserve behind the
    line."""
    if not has_front(state, country, city_id):
        return []
    rules, city = load_rules()["bots"], state.cities[city_id].hex
    places = gaps(state, country, city)
    if (state.cities[city_id].controller in state.side(country) and city not in places
            and all(u.hex != city for u in state.units.values())):
        places.insert(0, city)
    actions = fill_gaps(state, country, places, busy)
    busy = {action.unit_id for action in actions} | set(busy)
    free = [u for u in armies_of(state, country) if u.id not in busy and not u.has_moved
            and u.moves_left >= full_moves(u) and not facing_enemy(state, u)]
    field = ways_to(state, country, [city])
    free = sorted((u for u in free if u.hex in field), key=lambda u: (field[u.hex], u.id))
    near = sum(field[u.hex][0] <= rules["front_radius"] for u in free)  # across a sea is not near
    taken = {action.to for action in actions}
    for unit in free[near:rules["front_reserve"]]:
        step = march(state, unit, field, taken)
        if step:
            actions.append(Move(unit.id, step))
            taken.add(step)
    return actions


def _transfer(state: GameState, country: str, intent: dict,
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


# What the cities make


def _production(state: GameState, country: str, emphasis: str) -> list[Action]:
    """Orders for every city: first enough food, then new units as far as there are
    men and food for them, and for the rest what the emphasis asks."""
    rules = load_rules()
    cities = sorted((c for c in state.cities.values() if c.controller == country),
                    key=lambda c: (-c.industry, c.id))
    industry = sum(c.industry for c in cities)
    orders: dict[str, list[str]] = {}

    food = _food_wanted(state, country, emphasis) * rules["economy"]["costs"]["food"]
    for city in sorted(cities, key=lambda c: c.queue[:1] != ["food"]):  # those on it already
        if food > 0 and city.industry:
            orders[city.id] = ["food"]
            food -= city.industry
    if emphasis == "factory":
        site = next((c for c in cities if c.id not in orders and "factory" not in c.buildings),
                    None)
        if site:
            orders[site.id] = ["factory"]

    room = _room_for_units(state, country)
    effort = industry * rules["bots"]["army_share"][emphasis]
    kinds = _next_kinds(state, country)
    # A city already raising a unit goes on with it, or its work so far is lost.
    for city in sorted(cities, key=lambda c: _unit_in_work(c) is None):
        if city.id in orders or not city.industry or room <= 0 or effort <= 0:
            continue
        orders[city.id] = [_unit_in_work(city) or next(kinds)]
        room -= 1
        effort -= city.industry
    # With shells enough, the rest goes into food, from which more armies can live.
    stock = "food" if state.countries[country].munitions >= rules["bots"]["shells_enough"] else "munitions"
    return [SetQueue(city.id, orders.get(city.id, [stock])) for city in cities
            if city.queue != orders.get(city.id, [stock])]


def _unit_in_work(city: City) -> str | None:
    kinds = load_json("units.json")["kinds"]
    return city.queue[0] if city.queue and city.queue[0] in kinds else None


def _food_wanted(state: GameState, country: str, emphasis: str) -> int:
    """The food the cities should make this month."""
    rules = load_rules()["bots"]
    food = state.countries[country].food
    shortfall = max(-economy.food_change(state, country, 0), 0)
    if food < rules["food_alarm"]:
        return shortfall + 1
    if food < rules["food_comfort"] or emphasis == "food":
        return shortfall
    return 0


def _room_for_units(state: GameState, country: str) -> int:
    """How many more units there are men and food for."""
    rules = load_rules()
    nation = state.countries[country]
    spare = nation.manpower - rules["bots"]["manpower_reserve"]
    men = spare // rules["economy"]["manpower_cost"]["army"]
    if nation.food < rules["bots"]["food_comfort"]:
        return 0
    from_cities = sum(c.industry for c in state.cities.values()
                      if c.controller == country and c.queue[:1] == ["food"])
    made = from_cities // rules["economy"]["costs"]["food"]
    surplus = economy.food_change(state, country, made) + rules["bots"]["food_deficit"]
    return min(men, surplus // rules["economy"]["upkeep_food"])


def _next_kinds(state: GameState, country: str) -> Iterator[str]:
    """The kinds of the units to raise next, without end: guns and tanks, once they
    are known, in proportion to the armies."""
    rules = load_rules()["bots"]
    known = research.unlocked_units(state.countries[country])
    count = {"army": 0, "heavy_artillery": 0, "tank_corps": 0}
    for unit in state.units.values():
        if unit.owner == country:
            count[unit.kind] += 1
    while True:
        kind = "army"
        for special, per in (("heavy_artillery", rules["armies_per_gun"]),
                             ("tank_corps", rules["armies_per_tank"])):
            if special in known and (count[special] + 1) * per <= count["army"]:
                kind = special
        count[kind] += 1
        yield kind


# Between governments


def ready_to_stop(state: GameState, country: str, enemy: str, terms: dict) -> bool:
    """Whether the government would end its war with this enemy: it is exhausted, or
    it is weary, can bear what peace will cost it at home and would not leave an ally
    in the lurch who still has the will to fight this enemy. It tires sooner once an
    ally has stopped. A small country does not fight on when no great power
    does. terms are as this country sees them."""
    rules, nation = load_rules()["bots"], state.countries[country]
    foes = state.countries[enemy].at_war_with
    if not nation.playable and not any(state.countries[c].playable for c in foes):
        return True
    if nation.will < rules["peace_will"]:
        return True
    ally_stopped = nation.allies & state.countries[enemy].ceasefires
    ceiling = rules["weary_will_after_ally" if ally_stopped else "weary_will"]
    if any(state.countries[a].will >= ceiling for a in nation.allies & foes):
        return False
    return nation.will < ceiling and can_bear_peace(state, country, terms)


def can_bear_peace(state: GameState, country: str, terms: dict) -> bool:
    margin = load_rules()["bots"]["peace_stability_margin"]
    return cost_of_peace(state, country, terms) < state.countries[country].stability - margin


def _declare(state: GameState, country: str, targets: Iterable[str]) -> list[Action]:
    """War on those of the targets whom friends are fighting. A script never starts
    a war of its own, and a new government is not bound by the plans of the old."""
    if state.countries[country].government == "successor":
        return []
    friends = state.side(country) - {country}
    return [DeclareWar(target) for target in targets
            if diplomacy.why_not_declare(state, country, target) is None
            and state.countries[target].at_war_with & friends]


def _join_war(state: GameState, country: str, intent: dict) -> list[Action]:
    """Leaving an old alliance comes after the declarations: an ally of both sides
    stays out of the war between them."""
    partners = SIDES[intent["side"]]
    if country in partners or state.countries[country].government == "successor":
        return []
    enemies = {enemy for partner in partners for enemy in state.countries[partner].at_war_with}
    others = SIDES["central" if intent["side"] == "entente" else "entente"]
    targets = [target for target in intent.get("against", others) if target in enemies
               and diplomacy.why_not_declare(state, country, target) is None]
    if not targets:
        return []
    old_allies = [ally for ally in others
                  if ally in state.countries[country].allies and ally not in targets]
    return [*map(DeclareWar, targets), *map(BreakAlliance, old_allies)]


def _propose(state: GameState, country: str, intent: dict) -> list[Action]:
    to, offer = intent["to"], intent["offer"]
    terms = {key: list(value) for key, value in intent.get("terms", {}).items()}
    if offer == "peace":
        # Only land that is lost already is given up.
        terms["cede"] = [c for c in terms.get("cede", [])
                         if state.cities[c].owner == country != state.cities[c].controller]
    if offer in ("ceasefire", "peace") and to in state.countries[country].at_war_with:
        if not ready_to_stop(state, country, to, terms):
            return []
    if diplomacy.why_not_propose(state, country, to, offer, terms):
        return []
    return [Propose(to, offer, terms)]
