"""Whole games with a player who orders whatever comes to mind, allowed or not.

Nothing the player does may break the engine or the view, and a game that is saved and
opened again every month has to go on exactly as it was.
"""

import json
import random

import pytest

from obc.bots.bot import crisis_choice, take_bot_turn
from obc.engine import crisis, homefront, turn
from obc.engine.actions import IllegalAction, apply_action, parse_action, why_not_stop
from obc.engine.content import load_json, load_rules, policies_of
from obc.engine.diplomacy import PROPOSAL_TERMS
from obc.engine.economy import STOCKS
from obc.engine.hexgrid import neighbors
from obc.engine.state import GameState
from obc.server.view import game_view
from tests.helpers import POWERS, assert_valid

ORDERS_A_MONTH = 25


@pytest.mark.slow
@pytest.mark.parametrize("country", POWERS)
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_random_orders_break_nothing(country, seed):
    chance = random.Random(f"{country}:{seed}")
    state = turn.new_game(country, seed)
    carried_out = refused = 0
    while state.phase == "crisis":
        options = game_view(state)["crisis"]["options"]
        apply_action(state, country, parse_action(
            {"type": "crisis_choice", "option_id": chance.choice(options)["id"]}))
        turn.continue_crisis(state, crisis_choice)
        state = reopened(state)
    while state.phase == "war":
        for _ in range(ORDERS_A_MONTH):
            order = random_order(chance, state, country)
            try:
                apply_action(state, country, parse_action(order))
                carried_out += 1
            except IllegalAction as refusal:
                assert str(refusal).endswith("."), order
                refused += 1
        turn.end_turn(state, take_bot_turn)
        state = reopened(state)
        assert_valid(state)
        for nation in state.countries.values():
            for ally in nation.allies:
                friend = state.countries[ally]
                assert nation.id in friend.allies
                assert not nation.at_war_with & friend.allies, (nation.id, ally)
    assert state.ending == "peace_1914" or carried_out and refused


def reopened(state: GameState) -> GameState:
    """The game as the store would give it back, which shows the player the same."""
    again = GameState.from_dict(json.loads(json.dumps(state.to_dict())))
    assert again == state
    assert json.dumps(game_view(again)) == json.dumps(game_view(state))
    return again


def random_order(chance: random.Random, state: GameState, country: str) -> dict:
    """Mostly about what the country has, so that many of the orders are allowed."""
    units, cities = list(state.units), list(state.cities)
    own = [u for u in units if state.units[u].owner == country] or units
    held = [c for c in cities if state.cities[c].controller == country] or cities
    other = chance.choice(list(state.countries))
    army = chance.choice(own if chance.random() < 0.95 else units)
    near = chance.choice(neighbors(state.units[army].hex))
    policies = policies_of(country)
    policy = chance.choice(list(policies))
    items = [*STOCKS, *load_json("units.json")["kinds"], *load_json("buildings.json")["buildings"]]

    def some_cities():
        return chance.sample(held if chance.random() < 0.5 else cities, k=chance.randint(0, 2))

    kind = chance.choice(list(PROPOSAL_TERMS))
    terms = ({"cede": some_cities(), "gain": some_cities()}
             if kind in ("peace", "territory_promise")
             else {"front_city": chance.choice(cities)} if kind == "help_request" else {})
    decision = chance.choice([d["id"] for d in state.pending_decisions]
                             or list(homefront.decisions()))
    offer = chance.choice([p["id"] for p in state.proposals] or ["none"])
    orders = {
        "move": (8, {"unit_id": army, "to": near}),
        "rail": (2, {"unit_id": army, "to": state.cities[chance.choice(held)].hex}),
        "entrench": (2, {"unit_id": army}),
        "attack": (8, {"unit_id": army, "target": near, "commitment": chance.choice(
            list(load_rules()["combat"]["commitment"]))}),
        "set_queue": (2, {"city_id": chance.choice(held), "items": chance.sample(items, k=2)}),
        "set_idle_cities": (0.3, {"item": chance.choice(list(STOCKS))}),
        "set_research": (1, {"tech_id": chance.choice(
            [t["id"] for t in load_json("research.json")["technologies"]])}),
        "set_policy": (0.3, {"name": policy, "value": chance.choice(policies[policy])}),
        "answer_decision": (1, {"decision_id": decision, "option_id": chance.choice(
            homefront.decisions()[decision]["options"])["id"]}),
        "declare_war": (0.1, {"target": other}),
        "break_alliance": (0.1, {"ally": other}),
        "propose": (2, {"to": other, "kind": kind, "terms": terms}),
        "respond": (1, {"proposal_id": offer, "accept": chance.random() < 0.5}),
        "end_ceasefire": (0.2, {"target": other}),
        # Almost always refused: a game that stops at once would test little.
        "stop": (0 if why_not_stop(state, country) is None else 0.1, {}),
    }
    [name] = chance.choices(list(orders), [weight for weight, _ in orders.values()])
    return json.loads(json.dumps({"type": name, **orders[name][1]}))
