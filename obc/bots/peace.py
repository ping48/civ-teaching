"""When a government is ready to stop fighting."""

from obc.engine.content import load_rules
from obc.engine.homefront import cost_of_peace
from obc.engine.state import GameState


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
