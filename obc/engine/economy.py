"""Industry and city queues, manpower, food, reinforcement and attrition.

Manpower growth and farm output are per country, in countries.json; every other
number is in rules.json -> economy.
"""

from collections.abc import Callable

from obc.engine import research
from obc.engine.content import SEA, load_json, load_rules
from obc.engine.hexgrid import Hex, neighbors
from obc.engine.homefront import is_on_strike
from obc.engine.movement import full_moves
from obc.engine.state import City, Event, GameState, Unit

STOCKS = ("munitions", "food")  # queue items that are never finished

# What the war at sea adds to a country's food each month, and to its industry as
# a share of the whole (both negative when it hurts). obc/engine/__init__.py
# points these at naval.py, which cannot be imported here: it imports this module.
food_modifier_hook: Callable[[GameState, str], int] = lambda state, country: 0
industry_modifier_hook: Callable[[GameState, str], float] = lambda state, country: 0.0


def industry_of(state: GameState, country: str) -> int:
    """The production points the country's cities make in a month."""
    return sum(effort for _, effort in _city_efforts(state, country))


def why_not_queue(state: GameState, city: City, items: list[str]) -> str | None:
    """Why the city's controller may not set this queue, or None if it may."""
    for position, item in enumerate(items):
        if item not in load_rules()["economy"]["costs"]:
            return f"There is nothing called {item!r} to produce."
        if item in load_json("buildings.json")["buildings"]:
            if item in city.buildings or item in items[:position]:
                return f"{city.name} can have only one {_name(item).lower()}."
        elif not _is_researched(state, city.controller, item):
            return f"Your researchers have not yet made {_name(item).lower()} possible."
    return None


def set_queue(city: City, items: list[str]) -> None:
    """Give the city new orders. Putting another item at the head loses the work so far."""
    before = _in_work(city)
    city.queue = list(items)
    if _in_work(city) != before:
        city.progress = 0


def lose_strength(state: GameState, unit: Unit, strength: int) -> None:
    """Take strength from a unit and count the men among its country's dead."""
    unit.strength -= strength
    state.countries[unit.owner].dead_military += (
        strength * load_rules()["combat"]["men_per_strength"])


def month_end_economy(state: GameState, country: str) -> list[Event]:
    """One month for one country: reinforcement and attrition, city production,
    food, then new manpower.

    Unit.supplied is taken as it stands, so call movement.refresh_supply first.
    The events are returned, not added to state.events: the month loop does that.
    """
    events: list[Event] = []
    _reinforce_and_starve(state, country, events)
    food_made = sum(_produce(state, city, effort, events)
                    for city, effort in _city_efforts(state, country))
    _feed(state, country, food_made, events)
    _raise_manpower(state, country)
    return events


def _event(state: GameState, country: str, kind: str, text: str, **data) -> Event:
    return Event(kind, state.turn, [country], text, {"country": country, **data})


def _name(item: str) -> str:
    entries = load_json("units.json")["kinds"] | load_json("buildings.json")["buildings"]
    return entries[item]["name"]


def _in_work(city: City) -> str:
    """The item the city is working on. With nothing queued it makes munitions."""
    return city.queue[0] if city.queue else "munitions"


def _is_researched(state: GameState, country: str, item: str) -> bool:
    kind = load_json("units.json")["kinds"].get(item, {})
    return (not kind.get("needs_research")
            or item in research.unlocked_units(state.countries[country]))


def _city_industry(city: City) -> int:
    bonus = load_rules()["economy"]["factory_industry"]
    return city.industry + (bonus if "factory" in city.buildings else 0)


def _industry_modifier(state: GameState, country: str) -> float:
    """The share that research, conscription, strikes and submarines add or cut."""
    nation = state.countries[country]
    rules = load_rules()
    return (research.effect_total(nation, "industry_bonus")
            + rules["economy"]["conscription_industry"][nation.policies["conscription"]]
            + (rules["homefront"]["strike_industry"] if is_on_strike(nation) else 0)
            + industry_modifier_hook(state, country))


def _city_efforts(state: GameState, country: str) -> list[tuple[City, int]]:
    """Each of the country's cities with its work for the month: its industry,
    raised or cut by the same share everywhere.

    Points are whole. Those left over from rounding down go one each to the
    cities that came closest to earning another.
    """
    factor = max(1 + _industry_modifier(state, country), 0)
    earned = {city.id: _city_industry(city) * factor
              for city in state.cities.values() if city.controller == country}
    left = round(sum(earned.values())) - sum(map(int, earned.values()))
    closest = sorted(earned, key=lambda cid: (int(earned[cid]) - earned[cid], cid))[:left]
    return [(state.cities[cid], int(points) + (cid in closest))
            for cid, points in earned.items()]


def _reinforce_and_starve(state: GameState, country: str, events: list[Event]) -> None:
    rules = load_rules()["economy"]
    nation = state.countries[country]
    full = load_rules()["start"]["unit_strength"]
    for unit in [u for u in state.units.values() if u.owner == country]:
        if unit.supplied:
            gain = max(min(rules["reinforce_rate"], full - unit.strength,
                           nation.manpower // rules["manpower_per_strength"]), 0)
            unit.strength += gain
            nation.manpower -= gain * rules["manpower_per_strength"]
            continue
        lost = min(rules["attrition"], unit.strength)
        lose_strength(state, unit, lost)
        if unit.strength == 0:
            del state.units[unit.id]
            events.append(_event(
                state, country, "unit_lost",
                f"Cut off from supplies, one of the units of {nation.name} has wasted away.",
                unit=unit.id, hex=list(unit.hex)))


def _produce(state: GameState, city: City, effort: int, events: list[Event]) -> int:
    """Put the city's month of work into the head of its queue, and return the
    food it made."""
    # A captured city may hold orders that its new controller cannot carry out.
    while city.queue and why_not_queue(state, city, city.queue[:1]):
        set_queue(city, city.queue[1:])
    item = _in_work(city)
    cost = load_rules()["economy"]["costs"][item]
    city.progress += effort
    if item in STOCKS:
        made, city.progress = divmod(city.progress, cost)
        if item == "food":
            return made
        state.countries[city.controller].munitions += made
    elif city.progress >= cost:
        if _finish(state, city, item, events):
            city.progress -= cost
            city.queue.pop(0)
        else:
            city.progress = cost  # finished and waiting: no saving up beyond that
    return 0


def _finish(state: GameState, city: City, item: str, events: list[Event]) -> bool:
    """Put up the building or raise the unit; False if the unit cannot be yet."""
    country = city.controller
    if item in load_json("buildings.json")["buildings"]:
        city.buildings.append(item)
        events.append(_event(state, country, "building_built",
                             f"{city.name} has finished a new {_name(item).lower()}.",
                             city=city.id, building=item))
        return True
    if state.countries[country].manpower < load_rules()["economy"]["manpower_cost"][item]:
        return False
    place = nearest_free_hex(state, country, city.hex)
    if place is None:
        return False
    unit = raise_unit(state, country, item, place)
    events.append(_event(state, country, "unit_built",
                         f"{city.name} has raised a new {_name(item).lower()}.",
                         city=city.id, unit=unit.id, hex=list(place)))
    return True


def nearest_free_hex(state: GameState, country: str, start: Hex) -> Hex | None:
    """The nearest hex with no unit, going from start over land the country holds."""
    occupied = {unit.hex for unit in state.units.values()}
    found = {start}
    queue = [start]
    for place in queue:  # grows as it is read: nearest first
        if place not in occupied:
            return place
        for step in neighbors(place):
            tile = state.tiles.get(step)
            if (step not in found and tile is not None and tile.terrain != SEA
                    and tile.controller == country):
                found.add(step)
                queue.append(step)
    return None


def raise_unit(state: GameState, country: str, kind: str, place: Hex) -> Unit:
    """Put a new unit on the map and take its men from the country's manpower."""
    state.countries[country].manpower -= load_rules()["economy"]["manpower_cost"][kind]
    number = 1
    while (uid := f"{country}-{kind}-{state.turn}-{number}") in state.units:
        number += 1
    unit = Unit(uid, country, kind, place, strength=load_rules()["start"]["unit_strength"],
                entrench=0, experience=0, moves_left=0, supplied=True, has_attacked=False)
    unit.moves_left = full_moves(unit)
    state.units[uid] = unit
    return unit


def _feed(state: GameState, country: str, food_made: int, events: list[Event]) -> None:
    rules = load_rules()["economy"]
    nation = state.countries[country]
    armies = (sum(u.strength for u in state.units.values() if u.owner == country)
              / load_rules()["start"]["unit_strength"])  # in armies of full strength
    before = nation.food
    farms = load_json("countries.json")["countries"][country]["farm_base"]
    change = (round(farms * (1 + research.effect_total(nation, "food_efficiency")))
              - round(armies * rules["upkeep_food"])
              + food_modifier_hook(state, country)
              + food_made)
    if change < 0:
        change = min(change + rules["rationing_saves"][nation.policies["rationing"]], 0)
    nation.food = min(max(before + change, 0), 100)
    if nation.food < rules["food_shortage"] <= before:
        events.append(_event(state, country, "food_shortage",
                             f"Food is running short in {nation.name}.", food=nation.food))


def _raise_manpower(state: GameState, country: str) -> None:
    rules = load_rules()["economy"]
    nation = state.countries[country]
    growth = load_json("countries.json")["countries"][country]["manpower_growth"]
    nation.manpower += round(growth * rules["conscription_growth"][nation.policies["conscription"]])
