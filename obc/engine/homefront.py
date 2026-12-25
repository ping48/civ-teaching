"""Will at home, hunger, the army's morale, strikes, mutiny, revolution, and the
decisions each government has to take.

Every number is in rules.json -> homefront, except those of cost_of_peace, which
are in rules.json -> peace. The decisions are in decisions.json; content.py says
what their conditions and effects may be.
"""

from obc.engine.content import DECISION_RATINGS, POLICIES, load_json, load_rules, policies_of
from obc.engine.movement import send_stranded_home
from obc.engine.state import Country, Event, GameState, in_range


def is_on_strike(nation: Country) -> bool:
    """Whether workers are striking, which cuts industry."""
    return nation.will < load_rules()["homefront"]["strike_will"]


def is_in_mutiny(nation: Country) -> bool:
    """Whether the soldiers refuse to attack."""
    return nation.army_morale < load_rules()["homefront"]["mutiny_morale"]


def cost_of_peace(state: GameState, country: str, terms: dict) -> int:
    """The stability a government loses by making peace. The dead demand a result:
    the more there are, the dearer a peace that does not gain anything.

    terms may hold "gain" and "cede", lists of city ids, as this country sees them.
    """
    rules = load_rules()["peace"]
    cost = (rules["base"]
            + rules["per_100k_dead"] * state.countries[country].dead_military / 100_000
            + rules["per_city_ceded"] * len(terms.get("cede", []))
            - rules["per_city_gained"] * len(terms.get("gain", [])))
    return max(round(cost), 0)


def month_end_homefront(state: GameState, country: str) -> list[Event]:
    """One month at home for one country, after its economy.

    The events are returned, not added to state.events: the month loop does that.
    """
    nation = state.countries[country]
    events = [take_decision(state, country, pending["id"], decisions()[pending["id"]]["default"],
                            unanswered=True)
              for pending in list(state.pending_decisions) if pending["country"] == country]
    hunger = _go_hungry(state, nation, events)
    nation.change("will", _will_change(state, nation) - hunger)
    nation.change("army_morale", _morale_change(state, nation))
    nation.change("stability", _stability_change(nation))
    has_fallen = nation.stability == 0
    if not nation.at_war_with and not has_fallen:
        _recover(nation)
    if is_on_strike(nation):
        events.append(_event(state, country, "strike",
                             f"Workers in {nation.in_text()} are on strike, and its factories "
                             "are making less."))
    if is_in_mutiny(nation):
        events.append(_event(state, country, "mutiny",
                             f"Soldiers of {nation.in_text()} are refusing to attack."))
    if has_fallen:
        events += _revolution(state, nation)
    nation.dead_military_at_month_start = nation.dead_military
    return events


def why_not_set_policy(state: GameState, country: str, name: str, value: str) -> str | None:
    """Why the country may not choose this policy now, or None if it may."""
    allowed = policies_of(country)
    if name not in allowed:
        return "Your government has no such policy."
    if value not in allowed[name]:
        return f"The choices for {name} are {', '.join(allowed[name])}."
    nation = state.countries[country]
    if value == nation.policies[name] or name not in nation.policies_changed:
        return None
    wait = (nation.policies_changed[name] + load_rules()["homefront"]["policy_change_cooldown"]
            - state.turn)
    if wait > 0:
        return (f"Your government has only just settled its policy on {name}. "
                f"Months to wait before changing it: {wait}.")
    return None


def set_policy(state: GameState, country: str, name: str, value: str) -> None:
    """Change a policy. People and parliament resent each step to a tighter one."""
    nation = state.countries[country]
    if value == nation.policies[name]:
        return
    steps = POLICIES[name].index(value) - POLICIES[name].index(nation.policies[name])
    price = load_rules()["homefront"]["policy_tightening"].get(name, {})
    for rating, cost in price.items():
        nation.change(rating, -cost * max(steps, 0))
    _put_in_force(state, nation, name, value)


def _put_in_force(state: GameState, nation: Country, name: str, value: str) -> None:
    nation.policies[name] = value
    nation.policies_changed[name] = state.turn


def decisions() -> dict[str, dict]:
    """Decisions by id, in the order of the file."""
    return {entry["id"]: entry for entry in load_json("decisions.json")["decisions"]}


def offer_decisions(state: GameState, country: str) -> list[Event]:
    """Put the country's decisions that are due by state.date before its government.
    Each comes up once. The events are returned, not added to state.events."""
    events = []
    for did, entry in decisions().items():
        pending = {"id": did, "country": country}
        if (entry["country"] == country and entry["from"] <= state.date <= entry["until"]
                and did not in state.countries[country].decisions
                and pending not in state.pending_decisions
                and _holds(state, state.countries[country], entry.get("condition", {}))):
            state.pending_decisions.append(pending)
            events.append(_event(state, country, "decision_due",
                                 f"Your government has to decide: {entry['title']}", decision=did))
    return events


def take_decision(state: GameState, country: str, decision_id: str, option_id: str, *,
                  unanswered: bool = False) -> Event:
    """Carry out one option of a pending decision. If the government left it
    unanswered, a policy it has itself set this month stays as it is."""
    nation = state.countries[country]
    entry = decisions()[decision_id]
    option = next(o for o in entry["options"] if o["id"] == option_id)
    state.pending_decisions.remove({"id": decision_id, "country": country})
    nation.decisions[decision_id] = option_id
    # A decision is pending for one month only, the one in which it was offered.
    settled = {name for name, turn in nation.policies_changed.items()
               if unanswered and turn == state.turn}
    _apply_effects(state, nation, option["effects"], settled)
    return _event(state, country, "decision",
                  f"{nation.in_text(True)} has decided on \"{entry['title']}\": {option['label']}.",
                  decision=decision_id, option=option_id)


def _event(state: GameState, country: str, kind: str, text: str, *,
           public: bool = False, **data) -> Event:
    return Event(kind, state.turn, ["*"] if public else [country], text,
                 {"country": country, **data})


def _whole_points(nation: Country, rating: str, change: float) -> int:
    """The whole points of a slow change that have built up; the rest is kept
    for the coming months."""
    total = getattr(nation, f"{rating}_fraction") + change
    whole = int(total)
    setattr(nation, f"{rating}_fraction", round(total - whole, 6))
    return whole


def _policy_cost(nation: Country, rating: str) -> float:
    """What the policies in force cost each month."""
    costs = load_rules()["homefront"]["policy_costs"]
    return sum(costs.get(name, {}).get(value, {}).get(rating, 0)
               for name, value in nation.policies.items())


def _go_hungry(state: GameState, nation: Country, events: list[Event]) -> int:
    """The deaths of a month without enough food; returns what it costs in will."""
    levels = [level for level in load_rules()["homefront"]["hunger"]
              if nation.food < level["food_below"]]
    if not levels:
        return 0
    worst = min(levels, key=lambda level: level["food_below"])
    dead = round(_population_thousands(nation) * worst["dead_per_thousand"])
    nation.hunger_months += 1
    nation.dead_civilian += dead
    events.append(_event(state, nation.id, "hunger",
                         f"Hunger and the illnesses it brings killed about {dead:,} people "
                         f"in {nation.in_text()} this month.", dead=dead))
    return worst["will"]


def _will_change(state: GameState, nation: Country) -> int:
    """What the month's dead, the cities lost and taken, the policies and the
    country's cause do to will at home."""
    rules = load_rules()["homefront"]
    per_dead = rules["will_per_dead_per_thousand"] / _population_thousands(nation)
    if nation.policies["censorship"] == "heavy":
        per_dead *= rules["heavy_censorship_dead"]
    slow = -per_dead * (nation.dead_military - nation.dead_military_at_month_start)
    slow -= _policy_cost(nation, "will")
    if nation.at_war_with and nation.aggressor < rules["defender_aggressor_below"]:
        slow += rules["defender_will_per_month"]
    change = _whole_points(nation, "will", slow)

    lost = {c.id for c in state.cities.values() if c.owner == nation.id != c.controller}
    taken = {c.id for c in state.cities.values() if c.controller == nation.id != c.owner}
    change -= rules["will_per_city_lost"] * (len(lost) - len(nation.cities_lost))
    change += rules["will_per_city_taken"] * (len(taken) - len(nation.cities_taken))
    nation.cities_lost, nation.cities_taken = lost, taken
    return change


def _morale_change(state: GameState, nation: Country) -> int:
    """Losses in attacks that failed and low will wear an army down; armies that
    did not attack recover."""
    rules = load_rules()["homefront"]
    units = [u for u in state.units.values() if u.owner == nation.id]
    lost = sum(event.data["attacker_loss"] for event in state.events
               if event.kind == "battle" and event.turn == state.turn
               and event.data["attacker"] == nation.id and event.data["outcome"] == "held")
    change = -rules["low_will_morale"] * _low_will_steps(nation)
    if lost:
        change -= round(rules["morale_failed_attack"] * lost
                        / (lost + sum(u.strength for u in units)))
    if nation.army_morale < rules["morale_rest_cap"]:
        rested = sum(not u.has_attacked for u in units) / len(units) if units else 1
        change += round(rules["morale_rest"] * rested)
    return change


def _stability_change(nation: Country) -> int:
    return (_whole_points(nation, "stability", -_policy_cost(nation, "stability"))
            - load_rules()["homefront"]["low_will_stability"] * _low_will_steps(nation))


def _low_will_steps(nation: Country) -> int:
    """How far will is below the danger line, in steps begun."""
    rules = load_rules()["homefront"]
    return -(-max(rules["low_will"] - nation.will, 0) // rules["low_will_step"])


def _recover(nation: Country) -> None:
    """At peace a tired country slowly settles down, up to a point."""
    rules = load_rules()["homefront"]
    for rating in ("will", "stability"):
        if getattr(nation, rating) < rules["peace_recovery_cap"]:
            nation.change(rating, rules["peace_recovery"])


def _revolution(state: GameState, nation: Country) -> list[Event]:
    """The government falls; the new one stops every war it was in."""
    enemies = sorted(nation.at_war_with)
    for enemy in enemies:
        state.stop_fighting(nation.id, enemy, revolution_in=nation.id)
    nation.government = "successor"
    nation.stability = load_rules()["homefront"]["revolution_stability"]
    ending = ", and the new government has stopped fighting" if enemies else ""
    return [_event(state, nation.id, "revolution",
                   f"Revolution in {nation.in_text()}: the government has fallen{ending}.",
                   public=True, ceasefires=enemies), *send_stranded_home(state)]


def _population_thousands(nation: Country) -> int:
    return load_json("countries.json")["countries"][nation.id]["population_thousands"]


def _holds(state: GameState, nation: Country, condition: dict) -> bool:
    """Whether all of a decision's condition is met."""
    def met(key: str, value) -> bool:
        match key:
            case "at_war":
                return bool(nation.at_war_with) == value
            case "at_war_with":
                return value in nation.at_war_with
            case "not_at_war_with":
                return value not in nation.at_war_with
            case "allied_with":
                return value in nation.allies
            case "government":
                return nation.government == value
            case "policies":
                return all(nation.policies[name] in values for name, values in value.items())
            case "army_morale_below":
                return nation.army_morale < value
            case "food_below":
                return nation.food < value
            case "city_lost":
                return state.cities[value].controller != nation.id
        raise ValueError(f"unknown condition {key}")
    return all(met(key, value) for key, value in condition.items())


def _apply_effects(state: GameState, nation: Country, effects: dict, settled: set[str]) -> None:
    """settled: the policies that set_policy must leave alone."""
    for name, value in effects.items():
        if name == "set_policy":
            for policy, setting in value.items():
                if policy not in settled:
                    _put_in_force(state, nation, policy, setting)
        elif name == "trust":
            for other, change in value.items():
                state.countries[other].change_trust(nation.id, change)
        elif name == "us_entry":
            state.us_entry = in_range(state.us_entry + value)
        elif name in DECISION_RATINGS:
            nation.change(name, value)
        else:
            setattr(nation, name, max(getattr(nation, name) + value, 0))
