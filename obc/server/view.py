"""Everything the browser needs to draw one game, as the player's country knows it.

It starts from fog.view_for and adds what the screens and panels show, so that
the client needs no rules of its own. Only the player's affairs go in, and the
judgement only once the game is over.
"""

from hashlib import sha256
from math import ceil

from obc.engine import crisis, economy, homefront, judgement, letters, realwar, research
from obc.engine.actions import why_not_entrench, why_not_stop
from obc.engine.content import load_json, load_rules, policies_of
from obc.engine.fog import view_for
from obc.engine.state import City, Event, GameState, in_text

# What of an event's data goes to the browser, by kind. An event carries more than
# its readers may know: which option another government took, what a country's
# research has done for it, where an army out of sight is. What is not listed here
# is not sent, and a kind that is not listed sends nothing.
_EVENT_DATA = {
    "alliance": ("countries",),
    "alliance_broken": ("country", "ally"),
    "alliance_lapsed": ("countries",),
    "battle": ("attacker", "defender", "target", "outcome", "took_hex", "attacker_destroyed",
               "defender_destroyed"),
    "blockade": ("country",),
    "building_built": ("country", "city", "building"),
    "ceasefire": ("countries",),
    "ceasefire_ending": ("country", "target"),
    "city_taken": ("city", "from", "holder"),
    "crisis_move": ("country", "step"),
    "death_notice": ("person", "letter"),  # of the player's own people only, like "letter"
    "decision": ("country", "decision", "option"),  # the player's own only
    "decision_due": ("country", "decision"),  # the player's own only
    "hunger": ("country", "dead"),  # the player's own only
    "left_war": ("country",),
    "letter": ("person", "letter"),
    "minor_joins": ("country", "allies"),
    "minor_news": ("country",),
    "move_stopped": ("unit", "hex"),
    "mutiny": ("country",),
    "outrage": ("country", "invaders"),
    "peace": ("countries", "cede", "gain"),
    "proposal": ("proposal",),
    "proposal_accepted": ("proposal", "offer", "terms"),
    "proposal_declined": ("proposal",),
    "proposal_lapsed": ("proposal",),
    "research_done": ("country", "tech_id"),
    "revolution": ("country", "ceasefires"),
    "strike": ("country",),
    "unit_built": ("country", "city", "unit", "hex"),
    "unit_disbanded": ("unit", "from", "hex"),
    "unit_lost": ("country", "unit", "hex"),
    "unit_withdrawn": ("unit", "from", "hex"),
    "us_army_landed": ("city",),
    "us_joined": ("country", "target"),
    "war_declared": ("country", "target"),
    "war_news": ("countries",),
    "war_resumed": ("countries",),
    "war_spreads": ("countries",),
}

# What the figures on the screens are counted in, to be read after the number.
_MEASURED_IN = {"manpower": "thousand men", "industry": "work a month", "munitions": "shell loads",
                "food": "of 100", "army_morale": "of 100", "will": "of 100", "stability": "of 100",
                "strength": "thousand men", "work": "work"}

# A decision's effects on the tracked figures, as a figure with "rises" or "falls".
_FIGURES = {"manpower": ("manpower", "rises", "falls"),
            "munitions": ("munitions", "rise", "fall"),
            "food": ("food", "rises", "falls"),
            "army_morale": ("army morale", "rises", "falls"),
            "will": ("will at home", "rises", "falls"),
            "stability": ("government stability", "rises", "falls")}

# How to speak of policies and settings whose names say too little by themselves.
_POLICY_WORDS = {"submarines": "submarine warfare", "regulars": "the peacetime call-up",
                 "general": "the general call-up", "total": "the total call-up"}


def game_view(state: GameState) -> dict:
    player = state.player
    view = view_for(state, player)
    view |= {
        "phase": state.phase,
        "date": state.date,
        "turn": state.turn,
        # All of last month, the player's own orders included, and this month so far.
        "events": visible_events(state, state.events[
            state.events_at_end_turn if state.events_at_last_opening is None
            else state.events_at_last_opening:]),
        # Those of the month that has just ended, and all since the war began.
        "letters": letters.letters_for_player(state),
        "letters_received": letters.letters_received(state),
        "people": _people(state),
        "realwar": _realwar(state),
        "decisions": _decisions(state),
        "proposals": [p for p in state.proposals if player in (p["from"], p["to"])],
        "research": _research(state),
        "policy_options": _policy_options(state),
        # What each way to attack uses of the munitions.
        "attack_shells": {name: way["munitions"] for name, way
                          in load_rules()["combat"]["commitment"].items()},
        "measured_in": _MEASURED_IN,
        "can_stop": state.phase == "war" and why_not_stop(state, player) is None,
    }
    view["units"] = _units(state, view["units"])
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
        view["crisis"]["options"] = _shuffled(state, view["crisis"]["step"],
                                              view["crisis"]["options"])
        for option in view["crisis"]["options"]:
            option["trust"] = {cid: "rises" if change > 0 else "falls"
                               for cid, change in option["trust"].items()}
    if state.phase == "ended":
        verdict = judgement.judge(state, player)
        view["verdict"] = {"country": verdict.country, "measures": verdict.measures,
                           "how_it_fought": verdict.how_it_fought, "summary": verdict.summary}
    return view


def visible_events(state: GameState, events: list[Event]) -> list[dict]:
    """The events the player hears of, each with only the data listed for its kind.
    Of a war of its own the player has better news than the newspapers'."""
    seen = []
    for event in events:
        if event.kind == "war_news" and state.player in event.data["countries"]:
            continue
        if {"*", state.player} & set(event.visible_to):
            data = {key: event.data[key] for key in _EVENT_DATA.get(event.kind, ())
                    if key in event.data}
            # Not who else was told: that is for them to say.
            seen.append({"kind": event.kind, "turn": event.turn, "text": event.text,
                         "data": data})
    return seen


def _realwar(state: GameState) -> dict:
    """What really happened, and where the player's war had gone another way by then."""
    differences = state.divergences if state.phase == "war" else None
    if differences is None:  # at the end, or in a game saved before they were kept
        differences = realwar.divergences(state, state.player)
    return realwar.account_for(state, state.player) | {"divergences": differences}


def _people(state: GameState) -> list[dict]:
    """The people the player's country follows. Whether one is dead is known here only
    since the notice came: until then the state has him living too."""
    return [{key: person[key] for key in ("id", "role", "name", "age", "from", "occupation",
                                          "bio")}
            | {"alive": record["alive"],
               "unit": record["unit"] if record["unit"] in state.units else None,
               "cut_off": letters.is_cut_off(state, person)}
            for person in letters.followed(state) for record in [state.people[person["id"]]]]


def _units(state: GameState, units: dict[str, dict]) -> dict[str, dict]:
    """The armies in sight, the foreign ones under other ids and sorted by them. The real
    ids, and the order of the armies in the state, tell when each was raised. Only the
    player's own armies are ever named in an order, so no id needs to be read back."""
    own = {uid: unit | {"can_entrench": state.phase == "war"
                        and why_not_entrench(state.units[uid]) is None}
           for uid, unit in units.items() if unit["owner"] == state.player}
    foreign = {}
    for uid in units.keys() - own.keys():
        alias = sha256(f"{state.seed}:unit:{uid}".encode()).hexdigest()[:12]
        foreign[alias] = units[uid] | {"id": alias}
    return own | dict(sorted(foreign.items()))


def _shuffled(state: GameState, occasion: str, options: list[dict]) -> list[dict]:
    """The options of a crisis step or a decision in an order of their own. The data
    files list what the real government did first, which must not show. The order
    differs from game to game and stays the same within one; state.rng() is not used,
    so that looking changes nothing."""
    return sorted(options, key=lambda option: sha256(
        f"{state.seed}:{occasion}:{option['id']}".encode()).digest())


def _queue_options(state: GameState, city: City, effort: int) -> list[dict]:
    """What the city may be given to make. "months" counts from where the work on
    it stands; munitions and food are made month after month and have none."""
    names = load_json("units.json")["kinds"] | load_json("buildings.json")["buildings"]
    options = []
    for item, cost in load_rules()["economy"]["costs"].items():
        if economy.why_not_queue(state, city, [item]):
            continue
        name = names[item]["name"] if item in names else item.title()
        option = {"item": item, "name": name, "cost": cost, "months": None}
        men = load_rules()["economy"]["manpower_cost"].get(item, 0)
        if men > state.countries[city.controller].manpower:
            option["blocked"] = "manpower"
        elif item not in economy.STOCKS and effort:
            done = city.progress if city.queue[:1] == [item] else 0
            option["months"] = max(ceil((cost - done) / effort), 1)
        options.append(option)
    return options


def _research(state: GameState) -> dict:
    """"months" is how long a technology that can be worked on would take from now, and
    "far_off" marks those that cannot be finished for a long time, however hard one works."""
    nation = state.countries[state.player]
    available = set(research.available_techs(state, state.player))
    techs = []
    for tech_id, tech in research.technologies().items():
        done = tech_id in nation.research_done
        progress = nation.research_progress if tech_id == nation.research_current else 0
        is_open = tech_id in available
        techs.append({
            **{key: tech[key] for key in ("id", "name", "blurb", "cost", "requires", "earliest")},
            "status": "done" if done else "available" if is_open else "locked",
            "months": research.months_to_finish(state, state.player, tech_id) if is_open else None,
            "far_off": not done and research.is_far_off(state, tech_id),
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
    """The decisions waiting for the player, with what the options do in words. Which
    of them the real government took is never sent."""
    policies = state.countries[state.player].policies
    waiting = []
    for pending in state.pending_decisions:
        if pending["country"] == state.player:
            entry = homefront.decisions()[pending["id"]]
            waiting.append({
                "id": entry["id"], "title": entry["title"], "text": entry["text"],
                "options": _shuffled(state, entry["id"], [
                    {"id": o["id"], "label": o["label"],
                     "consequences": consequences(o["effects"], policies)}
                    for o in entry["options"]]),
            })
    return waiting


def consequences(effects: dict, policies: dict[str, str]) -> list[str]:
    """What an option of a decision does, as directions without numbers. policies are
    those in force, so that one the option leaves as it is does not read as a change."""
    names = load_json("countries.json")["countries"]
    words = []
    for key, value in effects.items():
        if key == "set_policy":
            for policy, setting in value.items():
                verb, at = ("keeps", "at") if policies.get(policy) == setting else ("sets", "to")
                words.append(f"{verb} {_POLICY_WORDS.get(policy, policy)} {at} "
                             f"{_POLICY_WORDS.get(setting, setting)}")
        elif key == "trust":
            words += [f"{in_text(names[other]['name'])} trusts you "
                      f"{'more' if change > 0 else 'less'}"
                      for other, change in value.items() if change]
        elif value and key == "us_entry":
            words.append(f"{'angers' if value > 0 else 'calms'} the United States")
        elif value:
            figure, rises, falls = _FIGURES[key]
            words.append(f"{figure} {rises if value > 0 else falls}")
    return words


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
