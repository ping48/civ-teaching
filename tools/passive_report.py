"""Measures how well a player does who does little or nothing.

    .venv/bin/python -m tools.passive_report [country ...]

Plays whole games for each country and for seeds 1 to 3, with the player's seat run by
one of four policies, and prints what each came to beside the real war:

    P  gives no orders at all, and chooses the most restrained option in every step of
       the July Crisis. That can keep the peace of 1914.
    W  goes into the war as the real government did, and then gives no orders at all
    D  goes into the war as the real government did, and then only digs in
    H  the historical script: the computer power that would otherwise hold the seat

Every other seat is run as in a real game. This only measures; it changes no rules.
"""

import sys
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from itertools import product

from obc.bots.bot import crisis_choice, respond_to_proposal, take_bot_turn
from obc.engine import crisis, judgement
from obc.engine.actions import (CrisisChoice, Entrench, IllegalAction, Respond, SetQueue,
                                apply_action)
from obc.engine.content import load_json
from obc.engine.state import GameState
from obc.engine.turn import continue_crisis, end_turn, new_game
from tools.replay_report import great_powers

SEEDS = (1, 2, 3)
WORKERS = 8


@dataclass
class Run:
    country: str
    policy: str
    seed: int
    ending: str
    date: str
    measures: dict[str, dict]  # key -> the verdict's measure
    rank: float
    fell: str | None  # the month of the revolution
    lost_cities: list[str]
    hunger_dead: int
    months_at_war: int
    attacks: int  # made by the player
    lost_attacking: int  # thousand men
    attacked: int  # attacks on the player
    lost_defending: int  # thousand men; what is left of the dead was cut off from supplies
    ceasefires_offered: int

    def better(self) -> int:
        return sum(m["better"] for m in self.measures.values())

    def worse(self) -> int:
        return sum(m["yours"] != m["real"] and not m["better"] for m in self.measures.values())


def nothing(state: GameState) -> None:
    """Not even an answer: decisions take their default, offers lapse."""


def dig_in(state: GameState) -> None:
    for city in state.cities.values():
        if city.controller == state.player and city.queue:
            apply_action(state, state.player, SetQueue(city.id, []))
    for unit_id in [u.id for u in state.units.values() if u.owner == state.player]:
        try:
            apply_action(state, state.player, Entrench(unit_id))
        except IllegalAction:
            pass  # fully dug in


def historical_script(state: GameState) -> None:
    for offer in [p for p in state.proposals if p["to"] == state.player]:
        accept = respond_to_proposal(state, state.player, offer)
        try:
            apply_action(state, state.player, Respond(offer["id"], accept))
        except IllegalAction:
            pass  # no longer possible
    take_bot_turn(state, state.player)


def most_restrained(state: GameState, country: str) -> str:
    """The option of this step that holds back, and of two the one that calms most."""
    step = load_json("crisis.json")["steps"][state.crisis["step"]]
    restraint = [o for o in step["options"][country] if o.get("restraint")]
    return min(restraint, key=lambda o: o["effects"].get("tension", 0))["id"]


POLICIES: dict[str, tuple[Callable[[GameState, str], str], Callable[[GameState], None]]] = {
    "P": (most_restrained, nothing),
    "W": (crisis.historical_choice, nothing),
    "D": (crisis.historical_choice, dig_in),
    "H": (crisis_choice, historical_script),
}


def play(country: str, policy: str, seed: int,
         watch: Callable[[GameState], None] = lambda state: None) -> tuple[GameState, Run]:
    """watch sees the state at the end of every month."""
    choose, act = POLICIES[policy]
    state = new_game(country, seed)
    while state.phase == "crisis":
        apply_action(state, country, CrisisChoice(choose(state, country)))
        continue_crisis(state, crisis_choice)
    dates = {0: "1914-07"}
    months_at_war = 0
    while state.phase == "war":
        dates[state.turn] = state.date
        act(state)
        end_turn(state, take_bot_turn)
        months_at_war += state.countries[country].belligerent
        watch(state)
    return state, _summarize(state, policy, dates, months_at_war)


def _summarize(state: GameState, policy: str, dates: dict[int, str], months_at_war: int) -> Run:
    country = state.player
    verdict = judgement.judge(state, country)
    battles = [e.data for e in state.events if e.kind == "battle"]
    ours = [b for b in battles if b["attacker"] == country]
    theirs = [b for b in battles if b["defender"] == country]
    return Run(
        country, policy, state.seed, state.ending, state.date,
        {m["key"]: m for m in verdict.measures}, verdict.rank_value,
        fell=next((dates[e.turn] for e in state.events
                   if e.kind == "revolution" and e.data["country"] == country), None),
        lost_cities=sorted(c["id"] for c in load_json("cities.json")["cities"]
                           if c["owner"] == country
                           and state.cities[c["id"]].controller != country),
        hunger_dead=state.countries[country].dead_civilian,
        months_at_war=months_at_war,
        attacks=len(ours), lost_attacking=sum(b["attacker_loss"] for b in ours),
        attacked=len(theirs), lost_defending=sum(b["defender_loss"] for b in theirs),
        ceasefires_offered=sum(e.kind == "proposal" and e.visible_to[1:] == [country]
                               and "a ceasefire" in e.text for e in state.events))


def _played(job: tuple[str, str, int]) -> Run:
    return play(*job)[1]


# The report


def table(country: str, runs: list[Run]) -> str:
    real = {key: m["real"] for key, m in runs[0].measures.items()}
    lines = [
        f"{country}: in the real war {real['dead'] // 1000}k dead, hunger {real['hunger']}, "
        f"cities {real['territory']:+}, government {'stood' if real['government'] else 'fell'}",
        "     ends in         men lost   hunger   cities  gov. fell  better worse   rank"
        "  war months  attacks (lost k)  attacked (lost k)  ceasefires offered  cities lost"]
    for run in runs:
        m = run.measures

        def cell(key: str, text: str) -> str:
            return text + ("+" if m[key]["better"] else "=" if m[key]["yours"] == m[key]["real"]
                           else "-")
        lines.append(
            f"  {run.policy}{run.seed} {run.date}{'*' if run.ending == 'peace_1914' else ' '}"
            f"{cell('dead', str(m['dead']['yours'] // 1000) + 'k'):>16}"
            f"{cell('hunger', str(m['hunger']['yours'])):>9}"
            f"{cell('territory', format(m['territory']['yours'], '+')):>9}"
            f"{cell('government', run.fell or 'stood'):>11}"
            f"{run.better():>8}{run.worse():>6}{run.rank:>7.1f}{run.months_at_war:>12}"
            f"{run.attacks:>9} ({run.lost_attacking:>4})"
            f"{run.attacked:>12} ({run.lost_defending:>4})"
            f"{run.ceasefires_offered:>20}  {', '.join(run.lost_cities) or '-'}")
    return "\n".join(lines)


def summary(runs: list[Run]) -> str:
    """Where a passive policy beats the historical script, and by how much history."""
    of = {(r.country, r.policy, r.seed): r for r in runs}
    lines = ["Seeds in which the policy ranks above H, and the measures on which it is better "
             "than / worse than the real war, seed by seed"]
    passive = [p for p in POLICIES if p != "H"]
    lines.append(f"  {'':8}" + "".join(f"{p:>22}" for p in POLICIES))
    beaten = dict.fromkeys(passive, 0)
    for country in dict.fromkeys(r.country for r in runs):
        row = f"  {country:8}"
        for policy in POLICIES:
            mine = [of[country, policy, seed] for seed in SEEDS]
            against = " ".join(f"{r.better()}/{r.worse()}" for r in mine)
            wins = ""
            if policy != "H":
                won = sum(r.rank > of[country, "H", r.seed].rank for r in mine)
                beaten[policy] += won
                wins = f"{won} of {len(SEEDS)}: "
            row += f"{wins + against:>22}"
        lines.append(row)
    games = len(runs) // len(POLICIES)
    lines.append("  Above H in all: " + ", ".join(f"{p} {n} of {games}" for p, n in beaten.items()))
    return "\n".join(lines)


def main() -> None:
    countries = sys.argv[1:] or great_powers()
    with ProcessPoolExecutor(WORKERS) as pool:
        runs = list(pool.map(_played, product(countries, POLICIES, SEEDS)))
    print("After each figure: + better than in the real war, - worse, = the same. "
          "* the general war did not come.\n")
    for country in countries:
        print(table(country, [r for r in runs if r.country == country]), end="\n\n")
    print(summary(runs))


if __name__ == "__main__":
    main()
