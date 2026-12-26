"""The run of a game: the crisis, then month after month until it ends.

A month belongs to the player first. end_turn lets every other country act, in a
fixed order, and then closes the month for all of them together. Every number is
in rules.json -> turn.
"""

from collections.abc import Callable

from obc.engine import (crisis, diplomacy, economy, homefront, judgement, letters, minors,
                        movement, naval, news, realwar, research)
from obc.engine.actions import Entrench, IllegalAction, apply_action
from obc.engine.content import build_start_state, load_rules
from obc.engine.dates import month_after
from obc.engine.state import Event, GameState

TURN_ORDER = ["germany", "austria", "ottoman", "france", "britain", "russia", "italy",
              "serbia", "belgium", "bulgaria", "romania", "greece", "usa"]


def new_game(player: str, seed: int) -> GameState:
    """July 1914, with the player's first choice of the crisis to be made."""
    return build_start_state(player, seed)


def continue_crisis(state: GameState,
                    bot_choice: Callable[[GameState, str], str]) -> list[Event]:
    """Carry out one step of the crisis, as crisis.advance_crisis does, and set up
    August 1914 if that step brought the war."""
    state.events_at_end_turn = len(state.events)
    events = crisis.advance_crisis(state, bot_choice)
    if state.phase == "war":
        letters.assign_people(state)
        events += _open_month(state)
    return events


def end_turn(state: GameState, take_bot_turn: Callable[[GameState, str], None]) -> list[Event]:
    """Let the other countries act, close the month, and open the next one or end
    the game. take_bot_turn acts for a great power through apply_action.

    The events since the player pressed End Turn are returned; they are all in
    state.events already.
    """
    if state.phase == "crisis":
        raise IllegalAction("The July Crisis comes first. Decide what your government will do.")
    if state.phase == "ended":
        raise IllegalAction("The game is over.")
    already_logged = state.events_at_end_turn = len(state.events)
    state.events_at_last_opening = state.events_at_opening
    for country in TURN_ORDER:
        match state.countries[country].controller:
            case "bot":
                take_bot_turn(state, country)
            case "rules":
                _dig_in(state, country)
    _close_month(state)
    if diplomacy.all_at_peace(state):
        _end_game(state, "general_peace", "The last of the fighting has stopped. "
                                          "There is a general peace.")
    elif state.date >= load_rules()["turn"]["last_month"]:
        _end_game(state, "armistice_1918", "In this game too the war ends in "
                  "November 1918: an armistice has been signed, and the guns fall silent.")
    else:
        state.date = month_after(state.date)
        state.turn += 1
        _open_month(state)
    return state.events[already_logged:]


def _dig_in(state: GameState, country: str) -> None:
    """The whole turn of a small country: every army that can dig in does."""
    for unit_id in [u.id for u in state.units.values() if u.owner == country]:
        try:
            apply_action(state, country, Entrench(unit_id))
        except IllegalAction:
            pass  # fully dug in


def _close_month(state: GameState) -> None:
    movement.refresh_supply(state)
    for month_end in (economy.month_end_economy, research.month_end_research):
        for country in TURN_ORDER:
            state.events.extend(month_end(state, country))
    judgement.record_month(state)  # the last men are lost, and the count begins anew below
    for country in TURN_ORDER:
        state.events.extend(homefront.month_end_homefront(state, country))
    # Diplomacy may restart a war, and the small countries go by who is at war.
    for month_end in (naval.month_end_naval, diplomacy.month_end_diplomacy,
                      minors.month_end_minors):
        state.events.extend(month_end(state))
    state.events.extend(news.month_end_news(state))
    state.events.extend(letters.month_end_people(state))
    recovery = load_rules()["turn"]["readiness_recovery"]
    for nation in state.countries.values():
        if nation.belligerent:
            nation.change("readiness", recovery)


def _open_month(state: GameState) -> list[Event]:
    """Everyone's armies are made ready here, together and only here. Guns that
    support an ally's attack are then spent for the month, whoever acts first."""
    movement.refresh_supply(state)
    events = []
    for country in TURN_ORDER:
        movement.reset_moves(state, country)
        nation = state.countries[country]
        nation.fighting_at_month_start = nation.belligerent
        nation.enemies_this_month = set(nation.at_war_with)
        events += homefront.offer_decisions(state, country)
    state.events += events
    state.events_at_opening = len(state.events)
    state.divergences = realwar.divergences(state, state.player)
    return events


def _end_game(state: GameState, ending: str, text: str) -> None:
    state.phase, state.ending = "ended", ending
    state.events.append(Event(ending, state.turn, ["*"], text, {}))
