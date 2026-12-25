"""What the cities make."""

from collections.abc import Iterator

from obc.engine import economy, research
from obc.engine.actions import Action, SetQueue
from obc.engine.content import load_json, load_rules
from obc.engine.state import City, GameState


def orders_for_cities(state: GameState, country: str, emphasis: str) -> list[Action]:
    """Orders for every city: first enough food, then new units as far as there are
    men and food for them, and for the rest what the emphasis asks."""
    rules = load_rules()
    output = {city.id: effort for city, effort in economy.city_efforts(state, country)}
    cities = sorted((c for c in state.cities.values() if c.controller == country),
                    key=lambda c: (-output[c.id], c.id))
    industry = sum(output.values())
    orders: dict[str, list[str]] = {}

    food = _food_wanted(state, country, emphasis) * rules["economy"]["costs"]["food"]
    for city in sorted(cities, key=lambda c: c.queue[:1] != ["food"]):  # those on it already
        if food > 0 and output[city.id]:
            orders[city.id] = ["food"]
            food -= output[city.id]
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
        if city.id in orders or not output[city.id] or room <= 0 or effort <= 0:
            continue
        orders[city.id] = [_unit_in_work(city) or next(kinds)]
        room -= 1
        effort -= output[city.id]
    # With shells enough, the rest goes into food, from which more armies can live.
    enough = state.countries[country].munitions >= rules["bots"]["shells_enough"]
    stock = "food" if enough else "munitions"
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
    from_cities = sum(effort for city, effort in economy.city_efforts(state, country)
                      if city.queue[:1] == ["food"])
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
