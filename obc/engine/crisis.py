"""The July Crisis: four steps from the murder at Sarajevo to the outbreak of war.

In each step every great power chooses one option of crisis.json, and then the
choices of all of them take effect together. What the options may do is listed
in content.py. The pressure not to back down is in the rules here:

- a restraint option costs more stability the higher the tension has risen;
- every neighbour that mobilizes makes it dearer not to mobilize in that step,
  for a power that had the choice;
- a promise of support that is not kept costs stability and trust;
- Britain loses stability by staying out while it is pushed to join.

After the last step the declarations go through diplomacy.declare_war, so that
alliances work as they do in the war. Every number is in rules.json -> crisis or
in crisis.json.
"""

from collections.abc import Callable

from obc.engine import diplomacy, minors
from obc.engine.content import load_json, load_rules
from obc.engine.state import Event, GameState, in_range, pair_key


def crisis_view(state: GameState, country: str) -> dict:
    """The current step as the country sees it; only while the crisis lasts.

    "stability" and "trust" of an option are what it is sure to change at once;
    "readiness" is what it adds to the country's readiness if war comes, and
    "unmobilized_cost" the stability it also costs for each neighbour that
    mobilizes in this step.
    """
    step = _step(state)
    return {
        "step": step["id"],
        "date": step["date"],
        "title": step["title"],
        "narrative": step["narrative"],
        "tension": state.crisis["tension"],
        "mobilized": list(state.crisis["mobilized"]),
        "chosen": state.crisis["choices"].get(country),
        "options": [{
            "id": option["id"],
            "label": option["label"],
            "description": option["description"],
            "mobilizes": "mobilize" in option["effects"],
            "stability": _stability_change(state, option),
            "trust": dict(option["effects"].get("trust", {})),
            "readiness": option["effects"].get("readiness", 0),
            "unmobilized_cost": _unmobilized_cost(state, country, option),
        } for option in step["options"][country]],
    }


def historical_choice(state: GameState, country: str) -> str:
    """The option of the current step that the real government took."""
    return next(option["id"] for option in _step(state)["options"][country]
                if option.get("historical"))


def why_not_choose(state: GameState, country: str, option_id: str) -> str | None:
    options = _step(state)["options"].get(country)
    if options is None:
        return "Only the great powers take these decisions."
    if country in state.crisis["choices"]:
        return "You have already made this decision."
    if all(option["id"] != option_id for option in options):
        return "That is not one of the choices you have now."
    return None


def apply_crisis_choice(state: GameState, country: str, option_id: str) -> list[Event]:
    """Note the choice. It takes effect, and becomes news, when the step is resolved."""
    state.crisis["choices"][country] = option_id
    return []


def advance_crisis(state: GameState,
                   bot_choice: Callable[[GameState, str], str]) -> list[Event]:
    """Ask bot_choice for the powers no human plays, carry out the step, and go on
    to the next one or to the end of the crisis.

    The events are returned and also added to state.events.
    """
    waiting = [c for c in _step(state)["options"] if c not in state.crisis["choices"]]
    if any(state.countries[c].controller == "human" for c in waiting):
        raise ValueError("the player has to choose before the crisis goes on")
    answers = {country: bot_choice(state, country) for country in waiting}  # none sees another's
    for country, option_id in answers.items():
        reason = why_not_choose(state, country, option_id)
        if reason:
            raise ValueError(f"{country} chose {option_id}: {reason}")
        apply_crisis_choice(state, country, option_id)

    chosen = _chosen_options(state)
    events = _resolve_step(state, chosen)
    state.crisis["step"] += 1
    state.crisis["choices"] = {}
    if state.crisis["step"] == len(_steps()):
        events += _end_crisis(state, chosen)
    state.events.extend(events)
    return events


def _steps() -> list[dict]:
    return load_json("crisis.json")["steps"]


def _step(state: GameState) -> dict:
    return _steps()[state.crisis["step"]]


def _chosen_options(state: GameState) -> dict[str, dict]:
    return {country: next(o for o in options if o["id"] == state.crisis["choices"][country])
            for country, options in _step(state)["options"].items()}


# One step


def _resolve_step(state: GameState, chosen: dict[str, dict]) -> list[Event]:
    crisis = state.crisis
    events = []
    # The cost of restraint is taken from the tension the governments saw when choosing.
    stability = {country: _stability_change(state, option) for country, option in chosen.items()}
    for country, option in chosen.items():
        effects = option["effects"]
        nation = state.countries[country]
        nation.change("stability", stability[country])
        nation.change("aggressor", effects.get("aggressor", 0))
        for other, change in effects.get("trust", {}).items():
            state.countries[other].change_trust(country, change)
        for other in effects.get("back", []):
            if [country, other] not in crisis["backing"]:
                crisis["backing"].append([country, other])
        for declaration in effects.get("declare", []):
            if "when" not in declaration and [country, declaration["on"]] not in crisis["declared"]:
                crisis["declared"].append([country, declaration["on"]])
                nation.change("aggressor", declaration["aggressor"])
        crisis["readiness"][country] = (crisis["readiness"].get(country, 0)
                                        + effects.get("readiness", 0))
        audience = [country, *option["known_to"]] if "known_to" in option else ["*"]
        events.append(Event("crisis_move", state.turn, audience, option["news"],
                            {"country": country, "step": _step(state)["id"],
                             "option": option["id"]}))
    crisis["tension"] = in_range(
        crisis["tension"] + sum(o["effects"].get("tension", 0) for o in chosen.values()))
    _mobilize(state, chosen)
    return events


def _stability_change(state: GameState, option: dict) -> int:
    change = option["effects"].get("stability", 0)
    if option.get("restraint"):
        change -= state.crisis["tension"] // load_rules()["crisis"]["tension_per_stability"]
    return change


def _unmobilized_cost(state: GameState, country: str, option: dict) -> int:
    """The stability lost for each neighbour that mobilizes in this step. Only a
    power that could mobilize now, and does not, pays it."""
    could = any("mobilize" in o["effects"] for o in _step(state)["options"][country])
    if not could or "mobilize" in option["effects"] or country in state.crisis["mobilized"]:
        return 0
    return load_rules()["crisis"]["unmobilized_stability"]


def _mobilize(state: GameState, chosen: dict[str, dict]) -> None:
    """Note who mobilizes, the earliest first, and charge the neighbours that do not."""
    rules = load_rules()["crisis"]
    mobilized = state.crisis["mobilized"]
    costs = {country: _unmobilized_cost(state, country, option)
             for country, option in chosen.items()}
    dates = {country: option["effects"]["mobilize"] for country, option in chosen.items()
             if "mobilize" in option["effects"] and country not in mobilized}
    mobilized += sorted(dates, key=lambda c: (dates[c], rules["order"].index(c)))
    for country, cost in costs.items():
        alarming = sum(neighbour in dates for neighbour in rules["neighbours"][country])
        state.countries[country].change("stability", -alarming * cost)


# The end of the crisis


def _end_crisis(state: GameState, chosen: dict[str, dict]) -> list[Event]:
    events = _open_wars(state, chosen)
    if not any(state.countries[a].playable and state.countries[b].playable
               for a, b in state.crisis["declared"]):
        state.phase, state.ending = "ended", "peace_1914"
        text = "The great powers have stepped back, and there is no general war in 1914."
        return events + [Event("peace_1914", state.turn, ["*"], text, {})]
    _set_readiness(state)
    state.phase = "war"
    state.date = load_rules()["crisis"]["war_date"]
    state.turn = 1
    return events


def _open_wars(state: GameState, chosen: dict[str, dict]) -> list[Event]:
    """Carry out the declarations, power by power, and what follows from them."""
    rules = load_rules()["crisis"]
    crisis = state.crisis
    events = []
    for country in dict.fromkeys(attacker for attacker, _ in crisis["declared"]):
        targets = [target for attacker, target in crisis["declared"] if attacker == country]
        events += _declare(state, chosen, country, targets)
    if ["germany", "france"] in crisis["declared"]:
        crisis["british_pressure"] += rules["attack_on_france_pressure"]
        if ["britain", "france"] in crisis["backing"]:
            crisis["british_pressure"] += rules["backing_france_pressure"]
    # Lets Belgium answer an invasion now, so that the outrage weighs on Britain.
    events += minors.month_end_minors(state)
    for country in rules["order"]:
        targets = []
        for declaration in chosen[country]["effects"].get("declare", []):
            if ("when" in declaration and _holds(state, declaration["when"])
                    and declaration["on"] not in state.countries[country].at_war_with):
                targets.append(declaration["on"])
                crisis["declared"].append([country, declaration["on"]])
                state.countries[country].change("aggressor", declaration["aggressor"])
        events += _declare(state, chosen, country, targets)
    events += _share_enemies(state)
    _charge_broken_promises(state)
    _charge_british_neutrality(state)
    for country, option in chosen.items():
        effects = option["effects"]
        if "ally" in effects:
            events.append(_sign_alliance(state, country, effects["ally"]))
            if "declare" not in effects:  # one who declares for a partner hides nothing
                state.secret_alliances.append(pair_key(country, effects["ally"]))
    return events


def _holds(state: GameState, when: dict) -> bool:
    a, b = when["at_war"]
    return b in state.countries[a].at_war_with


def _declare(state: GameState, chosen: dict[str, dict], attacker: str,
             targets: list[str]) -> list[Event]:
    """One power's declarations, made together. The last choice of each ally is
    its answer to the call; nothing is left waiting for the player."""
    events = []
    for target in targets:
        if target in state.countries[attacker].at_war_with:
            continue  # it had already come in against the attacker
        not_called = set(targets)
        if any(aggressor == target for aggressor, _ in state.crisis["declared"]):
            # The treaties are defensive: whoever went to war itself cannot
            # call on an ally, unless that ally gave its word during the crisis.
            not_called |= {ally for ally in state.countries[target].allies
                           if not _honours(chosen, ally)
                           and [ally, target] not in state.crisis["backing"]}
        events += diplomacy.declare_war(
            state, attacker, target, not_called=not_called,
            # One that is already fighting an ally of the attacker is in the war anyway.
            responder=lambda _state, ally, _call: (
                _honours(chosen, ally)
                or bool(state.countries[ally].at_war_with & state.countries[attacker].allies)))
    return events


def _honours(chosen: dict[str, dict], country: str) -> bool:
    return chosen[country]["effects"]["honour"]


def _share_enemies(state: GameState) -> list[Event]:
    """Allies already fighting a common enemy come to share all their enemies."""
    events = []
    spread = True
    while spread:
        spread = False
        for one in state.countries.values():
            for ally in sorted(one.allies):
                other = state.countries[ally]
                if not one.at_war_with & other.at_war_with:
                    continue
                for enemy in sorted(other.at_war_with - one.at_war_with - one.allies - {one.id}):
                    diplomacy.start_war(state, one.id, enemy)
                    events.append(Event(
                        "war_spreads", state.turn, ["*"],
                        f"The war has spread: {one.in_text()} and "
                        f"{state.countries[enemy].in_text()} are now at war as well.",
                        {"countries": [one.id, enemy]}))
                    events += diplomacy.lapse_alliances(state, one.id, enemy)
                    spread = True
    return events


def _charge_broken_promises(state: GameState) -> None:
    """A power that promised support and then left a country to its attacker. If
    the two were allies, breaking the alliance has been charged already."""
    cost = load_rules()["crisis"]["broken_backing"]
    for backer, backed in state.crisis["backing"]:
        attackers = {a for a, target in state.crisis["declared"] if target == backed}
        nation = state.countries[backer]
        broke_alliance = (backed in load_json("countries.json")["countries"][backer]["allies"]
                          and backed not in nation.allies)
        if attackers and not attackers & nation.at_war_with and not broke_alliance:
            nation.change("stability", -cost["stability"])
            for other in state.countries.values():
                if other is not nation:
                    other.change_trust(backer, -cost["trust"])


def _charge_british_neutrality(state: GameState) -> None:
    britain = state.countries["britain"]
    if not britain.at_war_with:
        britain.change("stability", -(state.crisis["british_pressure"]
                                      // load_rules()["crisis"]["pressure_per_stability"]))


def _sign_alliance(state: GameState, country: str, partner: str) -> Event:
    """A secret alliance: only the two of them hear of it."""
    first, second = state.countries[country], state.countries[partner]
    first.allies.add(partner)
    second.allies.add(country)
    return Event("alliance", state.turn, [country, partner],
                 f"{first.in_text(True)} and {second.in_text()} have signed a secret alliance.",
                 {"countries": [country, partner]})


def _set_readiness(state: GameState) -> None:
    """The earlier a power mobilized, the readier it is. One that has not
    mobilized comes behind all that have. The small countries have no such race."""
    rules = load_rules()["crisis"]
    mobilized = state.crisis["mobilized"]
    for nation in state.countries.values():
        if not nation.playable:
            nation.readiness = rules["minor_readiness"]
            continue
        late = nation.id not in mobilized
        rank = len(mobilized) if late else mobilized.index(nation.id)
        nation.readiness = in_range(
            rules["readiness_full"] - rules["readiness_per_rank"] * rank
            - (rules["readiness_unmobilized"] if late else 0)
            + state.crisis["readiness"].get(nation.id, 0))
