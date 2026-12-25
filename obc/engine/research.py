"""The research tree of 1914-1918 and what its finished technologies are worth.

The technologies are in research.json; rules.json -> research holds the share of
industry that becomes research points.
"""

# economy imports this module too, so only the module is imported here.
from obc.engine import economy
from obc.engine.content import load_json, load_rules
from obc.engine.state import Country, Event, GameState


def technologies() -> dict[str, dict]:
    """Technologies by id, in the order of the file."""
    return {entry["id"]: entry for entry in load_json("research.json")["technologies"]}


def effect_total(country: Country, key: str) -> float:
    """The sum of one numeric effect over the country's finished research.

    Added in a fixed order and rounded, so that float error cannot tip a later
    round() one way in one game and the other way in the next.
    """
    tree = technologies()
    return round(float(sum(tree[done]["effects"].get(key, 0)
                           for done in sorted(country.research_done))), 6)


def offensive_modifier(country: Country) -> float:
    """How far the country's finished research takes away the defender's gain
    from being dug in: 0.0 is none of it, as in 1914."""
    return min(effect_total(country, "offensive_modifier"),
               load_rules()["combat"]["max_offensive_modifier"])


def unlocked_units(country: Country) -> set[str]:
    """The unit kinds the country's finished research lets it raise."""
    tree = technologies()
    return {unlocked for done in country.research_done
            if (unlocked := tree[done]["effects"].get("unlock_unit"))}


def available_techs(state: GameState, country: str) -> list[str]:
    """What the country may work on now: not finished, everything it needs is."""
    return [tech_id for tech_id in technologies()
            if why_not_research(state, country, tech_id) is None]


def why_not_research(state: GameState, country: str, tech_id: str) -> str | None:
    """Why the country may not work on this technology, or None if it may."""
    tree = technologies()
    if tech_id not in tree:
        return "There is no such research."
    name = tree[tech_id]["name"].lower()
    done = state.countries[country].research_done
    if tech_id in done:
        return f"Your researchers have already finished {name}."
    missing = [tree[need]["name"].lower() for need in tree[tech_id]["requires"] if need not in done]
    if missing:
        return f"Before {name}, your researchers must finish {' and '.join(missing)}."
    return None


def set_research(state: GameState, country: str, tech_id: str) -> None:
    """Start on a technology. Changing to another one loses the work so far."""
    nation = state.countries[country]
    if nation.research_current != tech_id:
        nation.research_current = tech_id
        nation.research_progress = 0


def monthly_work(state: GameState, country: str) -> int:
    """The research done in a month, as the country's industry stands."""
    return round(economy.industry_of(state, country) * load_rules()["research"]["share"])


def months_to_finish(state: GameState, country: str, tech_id: str) -> int | None:
    """How many months the technology would still take at the present rate, waiting for
    its earliest month included. None if no research is being done at all."""
    nation, tech = state.countries[country], technologies()[tech_id]
    work = monthly_work(state, country)
    if work <= 0:
        return None
    done = nation.research_progress if nation.research_current == tech_id else 0
    # Work is counted at the end of a month, so this month is one of them.
    return max(-(-(tech["cost"] - done) // work), _months_until(state, tech["earliest"]) + 1, 1)


def is_far_off(state: GameState, tech_id: str) -> bool:
    """Whether it will be long before the technology can be finished at all."""
    return (_months_until(state, technologies()[tech_id]["earliest"])
            > load_rules()["research"]["far_off_months"])


def _months_until(state: GameState, date: str) -> int:
    (year, month), (now_year, now_month) = (map(int, d.split("-")) for d in (date, state.date))
    return (year - now_year) * 12 + month - now_month


def month_end_research(state: GameState, country: str) -> list[Event]:
    """One month of work. A technology is not finished before the month it first
    appeared in the real war, however much work has gone into it.

    The events are returned, not added to state.events: the month loop does that.
    """
    nation = state.countries[country]
    if nation.research_current is None:
        return []
    tech = technologies()[nation.research_current]
    nation.research_progress = min(nation.research_progress + monthly_work(state, country),
                                   tech["cost"])
    if nation.research_progress < tech["cost"] or state.date < tech["earliest"]:
        return []
    nation.research_done.add(tech["id"])
    nation.research_current = None
    nation.research_progress = 0
    text = f"Researchers in {nation.in_text()} have finished their work on {tech['name'].lower()}."
    return [Event("research_done", state.turn, [country], text,
                  {"country": country, "tech_id": tech["id"]})]
