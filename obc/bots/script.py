"""What each great power really did, month by month, and what that means on this map.

obc/data/scripts/<country>.json holds under "months" a list of intents for every
month from August 1914 to November 1918. An intent has a "kind" and:

    offensive     toward (city), commitment, share: this share of the country's
                  armies, the nearest first, go for the city and attack what is
                  in their way (but from a city with an enemy beside it they only
                  attack that enemy); with "otherwise" (cities), for the first of these in
                  enemy hands if the city itself is not
    defend        front_city: an army in the city stays there all month; free armies man
                  it, fill the gaps in the line near it and stand in reserve behind it
    transfer      from_city, to_city, units: the nearest armies march from one to the
                  other; also how a retreat is written
    policy        name, value
    research      tech
    queue         emphasis: "armies", "munitions", "food" or "factory"; stands until the next
    declare_war   target: only to join friends who are fighting the target
    join_war      side ("entente" or "central"), against (countries; all its enemies if
                  left out): declare war, leave the alliances with the other side, and make
                  the alliances the script has offered this side, which the rules did not
                  allow while the country was allied to its enemies
    propose       to, kind of offer as "offer", terms; with "armistice" true, a ceasefire
                  the country wants even if it could fight on: it also takes one from
                  that enemy, once the enemy is ready to stop

intent_to_actions turns one into actions that fit the state of the game, or into
none if it no longer applies. Every number is in rules.json -> bots.
"""

from collections.abc import Collection, Iterable

from obc.bots.line import defend
from obc.bots.marching import transfer
from obc.bots.offensive import offensive
from obc.bots.peace import ready_to_stop
from obc.bots.production import orders_for_cities
from obc.engine import diplomacy, research
from obc.engine.actions import (Action, BreakAlliance, DeclareWar, Propose, SetPolicy,
                                SetResearch)
from obc.engine.content import load_json
from obc.engine.state import GameState

SIDES = {"entente": ("france", "britain", "russia"), "central": ("germany", "austria")}


def intents_for(country: str, date: str) -> list[dict]:
    return load_json(f"scripts/{country}.json")["months"].get(date, [])


def standing_intent(country: str, date: str, kind: str) -> dict | None:
    """The latest intent of this kind up to the date."""
    months = load_json(f"scripts/{country}.json")["months"]
    return next((intent for month in sorted(months, reverse=True) if month <= date
                 for intent in reversed(months[month]) if intent["kind"] == kind), None)


def planned_research(country: str, date: str) -> list[str]:
    """The technologies the script has asked for by this date, the first first."""
    months = load_json(f"scripts/{country}.json")["months"]
    return [intent["tech"] for month in sorted(months) if month <= date
            for intent in months[month] if intent["kind"] == "research"]


def peace_is_scripted(state: GameState, country: str, enemy: str) -> bool:
    """Whether the country's script has a peace with the enemy this month or later.
    A human government follows no script."""
    if state.countries[country].controller != "bot":
        return False
    months = load_json(f"scripts/{country}.json")["months"]
    return any(intent["kind"] == "propose" and intent["offer"] == "peace"
               and intent["to"] == enemy
               for month, intents in months.items() if month >= state.date for intent in intents)


def seeks_armistice(country: str, date: str, enemy: str) -> bool:
    """Whether the country's script has it wanting this enemy's surrender this month."""
    return any(intent["kind"] == "propose" and intent["to"] == enemy
               and intent.get("armistice", False) for intent in intents_for(country, date))


def intent_to_actions(state: GameState, country: str, intent: dict,
                      busy: Collection[str] = ()) -> list[Action]:
    """The actions as things stand now. An army gets one action at most, so that a
    march blocked by an army of its own country goes on when asked again. busy:
    armies with another task, which are left out."""
    match intent["kind"]:
        case "offensive":
            return offensive(state, country, intent, busy)
        case "defend":
            return defend(state, country, intent["front_city"], busy)
        case "transfer":
            return transfer(state, country, intent, busy)
        case "policy":
            unchanged = state.countries[country].policies.get(intent["name"]) == intent["value"]
            return [] if unchanged else [SetPolicy(intent["name"], intent["value"])]
        case "research":
            studying = state.countries[country].research_current is not None
            if studying or research.why_not_research(state, country, intent["tech"]):
                return []
            return [SetResearch(intent["tech"])]
        case "queue":
            return orders_for_cities(state, country, intent["emphasis"])
        case "declare_war":
            return _declare(state, country, [intent["target"]])
        case "join_war":
            return _join_war(state, country, intent)
        case "propose":
            return _propose(state, country, intent)
    raise ValueError(f"unknown intent {intent['kind']}")


def _declare(state: GameState, country: str, targets: Iterable[str]) -> list[Action]:
    """War on those of the targets whom friends are fighting. A script never starts
    a war of its own, and a new government is not bound by the plans of the old."""
    if state.countries[country].government == "successor":
        return []
    friends = state.side(country) - {country}
    return [DeclareWar(target) for target in targets
            if diplomacy.why_not_declare(state, country, target) is None
            and state.countries[target].at_war_with & friends]


def _join_war(state: GameState, country: str, intent: dict) -> list[Action]:
    """Leaving an old alliance comes after the declarations: an ally of both sides
    stays out of the war between them."""
    partners = SIDES[intent["side"]]
    if country in partners or state.countries[country].government == "successor":
        return []
    enemies = {enemy for partner in partners for enemy in state.countries[partner].at_war_with}
    others = SIDES["central" if intent["side"] == "entente" else "entente"]
    targets = [target for target in intent.get("against", others) if target in enemies
               and diplomacy.why_not_declare(state, country, target) is None]
    if not targets:
        return []
    old_allies = [ally for ally in others
                  if ally in state.countries[country].allies and ally not in targets]
    months = load_json(f"scripts/{country}.json")["months"]
    offered = {past["to"] for month, intents in months.items() if month <= state.date
               for past in intents if past["kind"] == "propose" and past["offer"] == "alliance"}
    new_allies = [partner for partner in partners
                  if partner in offered and partner not in state.countries[country].allies]
    return [*map(DeclareWar, targets), *map(BreakAlliance, old_allies),
            *(Propose(partner, "alliance", {}) for partner in new_allies)]


def _propose(state: GameState, country: str, intent: dict) -> list[Action]:
    to, offer = intent["to"], intent["offer"]
    terms = {key: list(value) for key, value in intent.get("terms", {}).items()}
    if offer == "peace":
        # Only land that is lost already is given up.
        terms["cede"] = [c for c in terms.get("cede", [])
                         if state.cities[c].owner == country != state.cities[c].controller]
    if offer in ("ceasefire", "peace") and to in state.countries[country].at_war_with:
        if not ready_to_stop(state, country, to, terms):
            return []
    if diplomacy.why_not_propose(state, country, to, offer, terms):
        return []
    return [Propose(to, offer, terms)]
