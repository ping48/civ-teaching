"""The war at sea: Britain's blockade, Germany's submarines, and the American
answer to them. There are no ships on the map, only policies.

Every number is in rules.json -> naval.
"""

from obc.engine import diplomacy, economy
from obc.engine.content import load_json, load_rules
from obc.engine.hexgrid import axial_to_offset, neighbors
from obc.engine.movement import sea_around
from obc.engine.research import effect_total, technologies
from obc.engine.state import City, Country, Event, GameState, in_range


def food_modifier(state: GameState, country: str) -> int:
    """What the war at sea adds to the country's food each month: 0 or less."""
    if country == "britain":
        return -round(_submarine_damage(state, "food"))
    if not _is_blockaded(state, country):
        return 0
    nation = state.countries[country]
    relief = effect_total(nation, "blockade_resist")
    farms = load_json("countries.json")["countries"][country]["farm_base"]
    return -round(farms * _blockade_share(nation.blockaded_months) * max(1 - relief, 0))


def industry_modifier(state: GameState, country: str) -> float:
    """What the war at sea adds to the country's industry, as a share: 0 or less."""
    return -_submarine_damage(state, "industry") if country == "britain" else 0.0


def month_end_naval(state: GameState) -> list[Event]:
    """One month at sea, for all countries together, after their economies.

    The events are returned, not added to state.events: the month loop does that.
    """
    events: list[Event] = []
    _count_submarine_month(state, events)
    _count_blockade_month(state, events)
    _bring_in_america(state, events)
    _land_american_army(state, events)
    return events


def _submarine_policy(state: GameState) -> str:
    """What German submarines are doing to British trade: a policy, or "none"."""
    germany = state.countries["germany"]
    return germany.policies["submarines"] if "britain" in germany.at_war_with else "none"


def _submarine_damage(state: GameState, target: str) -> float:
    """The British food or industry that submarines cost each month.

    A sub_effect above 0 makes the submarines of the country that has it more
    dangerous; one below 0 protects the ships of the country that has it.
    """
    policy = _submarine_policy(state)
    if policy == "none":
        return 0.0
    skill = sum(e for e in _sub_effects(state.countries["germany"]) if e > 0)
    protection = -sum(e for e in _sub_effects(state.countries["britain"]) if e < 0)
    return (load_rules()["naval"]["submarines"][policy][target]
            * (1 + skill) * max(1 - protection, 0))


def _sub_effects(nation: Country) -> list[float]:
    """The sub_effect of each technology the country has finished, in file order."""
    return [tech["effects"].get("sub_effect", 0) for tid, tech in technologies().items()
            if tid in nation.research_done]


def _is_blockaded(state: GameState, country: str) -> bool:
    britain = state.countries["britain"]
    return britain.policies["blockade"] == "on" and country in britain.at_war_with


def _blockade_share(months: int) -> float:
    """What a blockade that has lasted this long costs, as a share of what the farms of
    1914 gave: fertiliser, fodder and seed came by sea too."""
    rules = load_rules()["naval"]
    steps = months // rules["blockade_deepens_every"]
    return min(rules["blockade_share"] + steps * rules["blockade_share_step"],
               rules["blockade_share_max"])


def _count_submarine_month(state: GameState, events: list[Event]) -> None:
    policy = _submarine_policy(state)
    if policy == "none":
        return
    rules = load_rules()["naval"]
    anger = rules["submarines"][policy]["us_entry"]
    events.append(Event(
        "submarines", state.turn, ["britain", "germany"],
        "German submarines have sunk ships bringing food and materials to Britain this month, "
        "and killed sailors on them.",
        {"policy": policy, "food": food_modifier(state, "britain")}))
    if policy == "unrestricted" and state.unrestricted_since is None:
        state.unrestricted_since = state.turn
        anger += rules["us_entry_first_unrestricted"]
        events.append(Event(
            "unrestricted_submarines", state.turn, ["*"],
            "Germany is sinking ships around Britain without warning, "
            "and anger is growing in the United States.", {}))
    state.us_entry = in_range(state.us_entry + anger)


def _count_blockade_month(state: GameState, events: list[Event]) -> None:
    for nation in state.countries.values():
        if not _is_blockaded(state, nation.id):
            nation.blockaded_months = 0
            continue
        before = nation.blockaded_months
        nation.blockaded_months += 1
        if before == 0:
            text = f"The British navy is stopping ships that carry food to {nation.in_text()}."
        elif _blockade_share(before + 1) > _blockade_share(before):
            text = f"The British blockade is cutting deeper into the food of {nation.in_text()}."
        else:
            continue
        events.append(Event("blockade", state.turn, [nation.id, "britain"], text,
                            {"country": nation.id}))


def _bring_in_america(state: GameState, events: list[Event]) -> None:
    """War over the submarines, or note that the two have come to war another way."""
    germany = state.countries["germany"]
    if state.us_war_since is not None:
        return
    if "usa" not in germany.at_war_with:
        if state.us_entry < 100 or not germany.at_war_with:
            return
        diplomacy.start_war(state, "usa", "germany")
        events.append(Event("us_joined", state.turn, ["*"],
                            "The United States has declared war on Germany.",
                            {"country": "usa", "target": "germany"}))
        events += diplomacy.lapse_alliances(state, "usa", "germany")
    state.us_war_since = state.turn


def _land_american_army(state: GameState, events: list[Event]) -> None:
    """A new American army each month, once the first have been trained and shipped."""
    usa = state.countries["usa"]
    rules = load_rules()
    if (state.us_war_since is None or "germany" not in usa.at_war_with
            or state.turn < state.us_war_since + rules["naval"]["us_army_delay"]
            or usa.manpower < rules["economy"]["manpower_cost"]["army"]):
        return
    for port in _landing_ports(state):
        place = economy.nearest_free_hex(state, port.controller, port.hex)
        if place is not None:
            unit = economy.raise_unit(state, usa.id, "army", place)
            events.append(Event("us_army_landed", state.turn, ["*"],
                                f"An American army has landed at {port.name}.",
                                {"unit": unit.id, "city": port.id, "hex": list(place)}))
            return


def _landing_ports(state: GameState) -> list[City]:
    """Where American armies can land: French-held ports on the sea around London,
    then foreign ports there that Britain holds. The most westerly come first, as
    the nearest to America. Neither country counts once it has left the war."""
    london = next((c for c in state.cities.values() if c.owner == "britain" and c.capital), None)
    if london is None:
        return []
    ocean, friends = sea_around(state, london.hex), state.side("usa")
    ports = [c for c in state.cities.values()
             if c.port and c.controller in friends and not ocean.isdisjoint(neighbors(c.hex))
             and (c.controller == "france" or c.controller == "britain" != c.owner)]
    return sorted(ports, key=lambda c: (c.controller != "france", axial_to_offset(c.hex)[0], c.id))
