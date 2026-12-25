"""The fixed rules by which the smaller countries behave, from minors.json.

content.py says what a rule may check and do. Each rule fires at most once, at
the first month end at which all its checks hold.
"""

from obc.engine import diplomacy
from obc.engine.content import load_json, load_rules
from obc.engine.state import Event, GameState


def month_end_minors(state: GameState) -> list[Event]:
    """The events are returned, not added to state.events: the month loop does that."""
    events: list[Event] = []
    for rule in load_json("minors.json")["rules"]:
        country = rule["country"]
        if rule["id"] in state.minor_rules_fired:
            continue
        if not all(_holds(state, country, check, args) for check, args in rule["when"].items()):
            continue
        state.minor_rules_fired.append(rule["id"])
        for effect, args in rule["then"].items():
            events += _apply(state, country, effect, args)
    return events


def _holds(state: GameState, country: str, check: str, args: dict) -> bool:
    nation = state.countries[country]
    match check:
        case "date_at_least":
            return state.date >= args["date"]
        case "at_peace":
            return not nation.at_war_with and not nation.ceasefires
        case "invaded":
            return bool(nation.at_war_with)
        case "at_war_with":
            return args["country"] in nation.at_war_with
        case "anyone_at_war":
            return any(state.countries[c].at_war_with for c in args["countries"])
        case "side_advancing_in":
            return _advancing(state, set(args["side"]), set(args["against"]))
        case "country_occupied_share":
            land = [t for t in state.tiles.values() if t.owner == args["country"]]
            held = sum(t.controller in args["by"] for t in land)
            return bool(land) and held / len(land) >= args["at_least"]
    raise ValueError(f"unknown check {check}")


def _advancing(state: GameState, side: set[str], against: set[str]) -> bool:
    if not any(state.countries[c].at_war_with & against for c in side):
        return False
    won = sum(t.owner in against and t.controller in side for t in state.tiles.values())
    lost = sum(t.owner in side and t.controller in against for t in state.tiles.values())
    return won > lost


def _apply(state: GameState, country: str, effect: str, args: dict) -> list[Event]:
    nation = state.countries[country]
    match effect:
        case "news":
            return [Event("minor_news", state.turn, ["*"], args["text"], {"country": country})]
        case "outrage":
            return [_outrage(state, country)]
        case "join":
            return _join(state, country, args["allies"])
    raise ValueError(f"unknown effect {effect}")


def _outrage(state: GameState, country: str) -> Event:
    """Invading a neutral pushes Britain towards war and costs the invaders
    American trust."""
    rules = load_rules()["diplomacy"]
    nation = state.countries[country]
    invaders = sorted(nation.at_war_with)
    if set(invaders) - {"britain"}:
        state.crisis["british_pressure"] = (state.crisis.get("british_pressure", 0)
                                            + rules["belgium_outrage"])
    trust = state.countries["usa"].trust
    for invader in invaders:
        trust[invader] = max(trust[invader] - rules["belgium_usa_standing"], 0)
    where = "the United States" if "britain" in invaders else "Britain and the United States"
    return Event("outrage", state.turn, ["*"],
                 f"The invasion of neutral {nation.name} has caused outrage in {where}.", {"country": country, "invaders": invaders})


def _join(state: GameState, country: str, partners: list[str]) -> list[Event]:
    """Enter the war beside the partners that are fighting, against all their enemies."""
    nation = state.countries[country]
    fighting = [p for p in partners if state.countries[p].at_war_with]
    enemies = set().union(*(state.countries[p].at_war_with for p in fighting))
    enemies -= {country, *fighting}
    events = []
    for partner in fighting:
        nation.allies.add(partner)
        state.countries[partner].allies.add(country)
    names = " and ".join(state.countries[p].name for p in fighting)
    events.append(Event("minor_joins", state.turn, ["*"],
                        f"{nation.name} has joined the war on the side of {names}.",
                        {"country": country, "allies": fighting}))
    # Not declare_war: these countries are all in the war already, so no one is called.
    for enemy in sorted(enemies):
        diplomacy.start_war(state, country, enemy)
    return events
