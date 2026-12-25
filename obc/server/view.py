"""Everything the browser needs to draw one game, as the player's country knows it.

It starts from fog.view_for and adds what the screens and panels show, so that
the client needs no rules of its own. Only the player's affairs go in, and the
judgement only once the game is over.
"""

from dataclasses import asdict
from math import ceil

from obc.engine import crisis, economy, homefront, judgement, research
from obc.engine.actions import why_not_stop
from obc.engine.content import load_json, load_rules, policies_of
from obc.engine.fog import view_for
from obc.engine.state import City, Event, GameState


def game_view(state: GameState) -> dict:
    player = state.player
    view = view_for(state, player)
    view |= {
        "phase": state.phase,
        "date": state.date,
        "turn": state.turn,
        # This month and the last: what has happened since End Turn was pressed,
        # and what led up to it.
        "events": visible_events(state, [e for e in state.events if e.turn >= state.turn - 1]),
        "letters": [],
        "realwar": None,
        "decisions": _decisions(state),
        "proposals": [p for p in state.proposals if player in (p["from"], p["to"])],
        "research": _research(state),
        "policy_options": _policy_options(state),
        "can_stop": state.phase == "war" and why_not_stop(state, player) is None,
    }
    view["you"]["trust"] = {cid: _trust_word(trust)
                            for cid, trust in state.countries[player].trust.items()}
    for cid, entry in view["countries"].items():
        if cid != player:
            entry["relation"] = _relation(state, cid)
            entry["trust"] = _trust_word(state.countries[cid].trust[player])
    for city, effort in economy.city_efforts(state, player):
        view["cities"][city.id] |= {"effort": effort, "options": _queue_options(state, city, effort)}
    if state.phase == "crisis":
        view["crisis"] = crisis.crisis_view(state, player)
        for option in view["crisis"]["options"]:
            option["trust"] = {cid: "rises" if change > 0 else "falls"
                               for cid, change in option["trust"].items()}
    if state.phase == "ended":
        verdict = judgement.judge(state, player)
        view["verdict"] = {"country": verdict.country, "measures": verdict.measures,
                           "summary": verdict.summary}
    return view


def visible_events(state: GameState, events: list[Event]) -> list[dict]:
    return [asdict(e) for e in events if {"*", state.player} & set(e.visible_to)]


def _queue_options(state: GameState, city: City, effort: int) -> list[dict]:
    """What the city may be given to make. "months" counts from where the work on
    it stands; munitions and food are made month after month and have none."""
    names = load_json("units.json")["kinds"] | load_json("buildings.json")["buildings"]
    options = []
    for item, cost in load_rules()["economy"]["costs"].items():
        if economy.why_not_queue(state, city, [item]):
            continue
        months = None
        if item not in economy.STOCKS and effort:
            done = city.progress if city.queue[:1] == [item] else 0
            months = max(ceil((cost - done) / effort), 1)
        name = names[item]["name"] if item in names else item.title()
        options.append({"item": item, "name": name, "cost": cost, "months": months})
    return options


def _research(state: GameState) -> dict:
    nation = state.countries[state.player]
    available = set(research.available_techs(state, state.player))
    techs = []
    for tech_id, tech in research.technologies().items():
        done = tech_id in nation.research_done
        progress = nation.research_progress if tech_id == nation.research_current else 0
        techs.append({
            **{key: tech[key] for key in ("id", "name", "blurb", "cost", "requires", "earliest")},
            "status": "done" if done else "available" if tech_id in available else "locked",
            "progress": tech["cost"] if done else progress,
        })
    return {"current": nation.research_current, "techs": techs}


def _policy_options(state: GameState) -> dict:
    nation = state.countries[state.player]
    policies = {}
    for name, values in policies_of(state.player).items():
        options = []
        for value in values:
            reason = homefront.why_not_set_policy(state, state.player, name, value)
            options.append({"value": value, "allowed": reason is None, "reason": reason})
        policies[name] = {"current": nation.policies[name], "options": options}
    return policies


def _decisions(state: GameState) -> list[dict]:
    """The decisions waiting for the player, without what the options will do."""
    waiting = []
    for pending in state.pending_decisions:
        if pending["country"] == state.player:
            entry = homefront.decisions()[pending["id"]]
            waiting.append({
                "id": entry["id"], "title": entry["title"], "text": entry["text"],
                "options": [{"id": o["id"], "label": o["label"]} for o in entry["options"]],
            })
    return waiting


def _relation(state: GameState, other: str) -> str:
    nation = state.countries[state.player]
    if other in nation.at_war_with:
        return "war"
    if other in nation.ceasefires:
        return "ceasefire"
    return "ally" if other in nation.allies else "neutral"


def _trust_word(trust: int) -> str:
    """How far one government trusts another, in a word."""
    return [word for least, word in load_rules()["trust_bands"] if trust >= least][-1]
