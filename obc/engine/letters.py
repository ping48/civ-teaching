"""The two people each great power follows through the war, a soldier and someone at
home, and the letters that come from them.

Who they are is in people.json, and what they write in letters/<country>.json. A letter
says when it may be sent: between two dates, and only in a month of which all its tags
hold. The tags are worked out here from what the month did to the person. Further marks:

    "fits_grave_months" of a soldier's: whether it may come in a month in which his army
                        lost heavily, or in the month after; and of either's, whether it may
                        come in the same month or the next as one that tells of an atrocity
    "safe_after_death"  of a home person's: whether it may come once the soldier is dead
    "requires"          ids of letters of the pair without which it makes no sense
    "excludes"          ids of other versions of it: only one of them is ever sent
    "see_realwar"       it tells of an atrocity, of which this month's real history gives
                        the account
    "establishes"       others require it, or it must not be missed: it goes before anything
                        else that fits
    "peacetime"         nothing in it needs a war
    "reader_note"       for the letter card: what in it is invented and what is recorded

Every number is in rules.json -> people.
"""

from random import Random

from obc.engine import realwar
from obc.engine.combat import nearest_city
from obc.engine.content import load_json, load_rules
from obc.engine.fog import visible_hexes
from obc.engine.hexgrid import Hex, distance, neighbors
from obc.engine.homefront import is_in_mutiny, is_on_strike
from obc.engine.state import Country, Event, GameState, Unit

# Of two letters with equally many tags the one with the tag named first here is sent.
# "neutral" (the country has not fought yet) and "peace" (it no longer does) also shut
# out every letter that does not name them: all the others are about a war going on.
SOLDIER_TAGS = ("peace_news", "peace", "neutral", "first_month", "home_lost", "unit_attacked_heavy_loss",
                "unit_defended_heavy_loss", "heavy_loss", "mutiny", "retreating",
                "unit_attacked", "took_ground", "gained_nothing", "unit_defended", "advancing",
                "transferred", "hungry", "in_mountains", "entrenched_long", "winter", "quiet",
                *(f"against_{country}" for country in load_json("countries.json")["countries"]),
                *(f"near_{city['id']}" for city in load_json("cities.json")["cities"]))
HOME_TAGS = ("newly_bereaved", "revolution", "peace_news", "peace", "neutral", "first_month",
             "city_threatened", "hunger_severe", "strikes", "bereaved", "casualty_lists_long",
             "hunger_mild", "rationing_strict")
_SITUATIONS = {"neutral", "peace"}
# Not worth a letter of their own at once.
_NO_NEWS = {"quiet", "winter", "entrenched_long", "in_mountains"}
_WINTER = ("12", "01", "02")

NOTICE = "notice"  # in an inbox, stands for the official news of the soldier's death


def people() -> dict[str, dict]:
    return {person["id"]: person for person in load_json("people.json")["people"]}


def letters_of(person: dict) -> list[dict]:
    return [letter for letter in load_json(f"letters/{person['country']}.json")["letters"]
            if letter["person"] == person["id"]]


def assign_people(state: GameState) -> None:
    """Give every followed person a place in the war as it begins: the soldiers an army,
    those at home their city."""
    for pid, person in people().items():
        state.people[pid] = {
            "alive": True,
            "unit": None, "hex": None,  # where the soldier's army stood at the last month end
            "dug_in_months": 0,
            "at_war_since": None,  # the turn
            "awaits_mourning": False,  # the news of the death is not yet answered
            "tags": [],  # of the last month
            "untold": [],  # tags of the first month's battle, which the first letter left out
            # what has been sent: {"letter", "turn", "date", "place", "near", "see_realwar"}
            "inbox": [],
        }
        if person["role"] == "soldier":
            _join_army(state, person, person["starts_with"])


def month_end_people(state: GameState) -> list[Event]:
    """What the month did to the people followed, and what they write about it.

    The events are returned, not added to state.events: the month loop does that.
    """
    month = [event for event in state.events if event.turn == state.turn]
    events, fallen = [], set()
    for pid, record in state.people.items():
        person = people()[pid]
        nation = state.countries[person["country"]]
        if record["at_war_since"] is None and (nation.belligerent or nation.has_fought):
            record["at_war_since"] = state.turn
        if person["role"] == "soldier" and record["alive"] and _falls(state, person, month):
            fallen.add(nation.id)
            if not record["inbox"]:  # the one letter he had posted comes with the notice
                events += _write(state, person, month, {"first_month"})
            events.append(_send_notice(state, person, month))
    # Those at home first: what they have seen decides what the soldier's letter may be.
    for pid, record in sorted(state.people.items(),
                              key=lambda item: people()[item[0]]["role"] == "soldier"):
        person = people()[pid]
        if record["alive"]:
            tags = (_soldier_tags if person["role"] == "soldier" else _home_tags)(
                state, person, month)
            events += _write(state, person, month, tags)
            record["tags"] = sorted(tags - set(record["untold"]))
        if person["role"] == "home" and person["country"] in fallen:
            record["awaits_mourning"] = True
    return events


def letters_for_player(state: GameState) -> list[dict]:
    """The letters that came when the player last ended a month."""
    came = [(event.data["person"], event.data["letter"])
            for event in state.events[state.events_at_end_turn:]
            if event.kind in ("letter", "death_notice")]
    return [letter for letter in letters_received(state)
            if (letter["person"], letter["letter"]) in came]


def letters_received(state: GameState) -> list[dict]:
    """Everything the player's country has been sent in this game, in order. Within a month
    those at home come first and an official notice last."""
    received = []
    for person in followed(state):
        texts = {letter["id"]: letter for letter in letters_of(person)}
        for sent in state.people[person["id"]]["inbox"]:
            is_notice = sent["letter"] == NOTICE
            source = _notice(person) if is_notice else texts[sent["letter"]]
            received.append({
                "person": person["id"], "letter": sent["letter"],
                "kind": "notice" if is_notice else source["form"],
                **{key: person[key] for key in ("name", "role", "age", "from")},
                "turn": sent["turn"], "date": sent["date"], "place": sent["place"],
                "text": source["text"].format(**_fillings(person, sent)),
                "composite": True, "quotation": source.get("quotation"),
                "reader_note": source.get("reader_note"),
                # A game saved before the pointer was stored has only what the record says.
                "see_realwar": sent.get("see_realwar", source.get("see_realwar")),
            })
    return sorted(received, key=lambda one: (one["turn"], one["kind"] == "notice",
                                             one["role"] == "soldier"))


def followed(state: GameState) -> list[dict]:
    """The people the player's country follows, none before the war."""
    return [person for pid, person in people().items()
            if pid in state.people and person["country"] == state.player]


def is_cut_off(state: GameState, person: dict) -> bool:
    """Whether the person lives in a city that others now hold, from which no post comes."""
    return (person["role"] == "home"
            and state.cities[person["home_city"]].controller != person["country"])


# The soldier


def _join_army(state: GameState, person: dict, wanted: str | None = None) -> None:
    armies = sorted(u.id for u in state.units.values()
                    if u.owner == person["country"] and u.kind == "army")
    record = state.people[person["id"]]
    record["unit"] = wanted if wanted in armies else next(iter(armies), None)
    unit = state.units.get(record["unit"])
    record["hex"] = list(unit.hex) if unit else None
    record["dug_in_months"] = 0


def _falls(state: GameState, person: dict, month: list[Event]) -> bool:
    """Whether the soldier dies this month. Chance spares him for the first months of his
    war, so that he has been heard from, but nothing saves him if his whole army is
    destroyed. If it was only sent home for good, he is put into another."""
    record = state.people[person["id"]]
    if record["unit"] is None:
        _join_army(state, person)
        return False
    unit = state.units.get(record["unit"])
    if unit is None:
        if any(event.kind == "unit_disbanded" and event.data["unit"] == record["unit"]
               for event in month):
            _join_army(state, person)
            return False
        return True
    since = record["at_war_since"]
    if since is None or state.turn - since < load_rules()["people"]["spared_months"]:
        return False
    lost = sum(loss for _, loss in _battles(record["unit"], month))
    if not unit.supplied:
        lost += load_rules()["economy"]["attrition"]
    return _fate(state, person) < lost / 100 * load_rules()["people"]["risk"]


def _fate(state: GameState, person: dict) -> float:
    """The person's luck in this month, 0 to 1. It comes from the seed and not from
    state.rng(), so that following people changes nothing else in the war."""
    return Random(f"{state.seed}:fate:{person['id']}:{state.turn}").random()


def _battles(unit_id: str, month: list[Event]) -> list[tuple[Event, int]]:
    """The month's battles of an army, each with the strength it lost."""
    return [(event, event.data[f"{side}_loss"]) for event in month if event.kind == "battle"
            for side in ("attacker", "defender") if event.data[f"{side}_unit"] == unit_id]


def _soldier_tags(state: GameState, person: dict, month: list[Event]) -> set[str]:
    rules, record = load_rules()["people"], state.people[person["id"]]
    nation = state.countries[person["country"]]
    tags = _common_tags(state, record, nation)
    if state.cities[person["home_city"]].controller != nation.id:
        tags.add("home_lost")
    if is_in_mutiny(nation):
        tags.add("mutiny")
    unit = state.units.get(record["unit"])
    if unit is None:
        return tags

    city = nearest_city(state, unit.hex)
    if city.controller == nation.id and unit.hex in (city.hex, *neighbors(city.hex)):
        tags.add(f"near_{city.id}")
    in_mountains = state.tiles[unit.hex].terrain == "m"
    if in_mountains:
        tags.add("in_mountains")
    # The letters of winter are about frost and snow. unit.hex[1] is the row of the map.
    if state.date[-2:] in _WINTER and (in_mountains or unit.hex[1] <= rules["frost_row"]):
        tags.add("winter")
    at_front = _is_at_front(state, unit)
    battle_tags = _battle_tags(unit, month)
    if "first_month" in tags:
        record["untold"] = sorted(battle_tags)
    else:
        battle_tags = battle_tags or set(record["untold"])
        record["untold"] = []
    tags |= battle_tags or ({"quiet"} if at_front else set())

    moved = distance(tuple(record["hex"]), unit.hex)
    if ("retreating" not in tags and moved
            and state.tiles[unit.hex].owner in nation.at_war_with):
        tags.add("advancing")
    if moved >= rules["transfer_distance"]:
        tags.add("transferred")
    if not unit.supplied or nation.food < rules["hungry_food_below"]:
        tags.add("hungry")
    record["dug_in_months"] = (record["dug_in_months"] + 1
                               if at_front and unit.entrench and not moved else 0)
    if record["dug_in_months"] >= rules["entrenched_long_months"]:
        tags.add("entrenched_long")
    record["hex"] = list(unit.hex)
    return tags


def _battle_tags(unit: Unit, month: list[Event]) -> set[str]:
    heavy, tags = load_rules()["people"]["heavy_loss"], set()
    battles = _battles(unit.id, month)
    attacks = [(event, loss) for event, loss in battles if event.data["attacker_unit"] == unit.id]
    defences = [(event, loss) for event, loss in battles if event.data["defender_unit"] == unit.id]
    driven_back = any(event.data["outcome"] == "retreated" for event, _ in defences)
    tags |= {f"against_{event.data['defender']}" for event, _ in attacks}
    tags |= {f"against_{event.data['attacker']}" for event, _ in defences}
    if sum(loss for _, loss in battles) >= heavy:
        tags.add("heavy_loss")
    if attacks:
        tags.add("unit_attacked")
        if sum(loss for _, loss in attacks) >= heavy:
            tags.add("unit_attacked_heavy_loss")
        if not driven_back:
            tags.add("took_ground" if any(event.data["took_hex"] for event, _ in attacks)
                     else "gained_nothing")
    if driven_back:
        tags.add("retreating")
    elif defences:
        tags.add("unit_defended")
        if sum(loss for _, loss in defences) >= heavy:
            tags.add("unit_defended_heavy_loss")
    return tags


def _is_at_front(state: GameState, unit: Unit) -> bool:
    enemies = state.countries[unit.owner].at_war_with
    return any(other.owner in enemies
               and distance(other.hex, unit.hex) <= load_rules()["people"]["front_distance"]
               for other in state.units.values())


# The person at home


def _home_tags(state: GameState, person: dict, month: list[Event]) -> set[str]:
    rules = load_rules()["people"]
    nation = state.countries[person["country"]]
    tags = _common_tags(state, state.people[person["id"]], nation)
    mild, severe = sorted((level["food_below"] for level in load_rules()["homefront"]["hunger"]),
                          reverse=True)
    if nation.food < mild:
        tags.add("hunger_mild")
    if nation.food < severe:
        tags.add("hunger_severe")
    if is_on_strike(nation):
        tags.add("strikes")
    if nation.policies["rationing"] == "strict":
        tags.add("rationing_strict")
    home = state.cities[person["home_city"]].hex
    near = {u.hex for u in state.units.values() if u.owner in nation.at_war_with
            and distance(u.hex, home) <= rules["threat_distance"]}
    if near and near & visible_hexes(state, nation.id):  # no letter knows more than the player
        tags.add("city_threatened")
    lost = sum(event.data[f"{side}_loss"] for event in month if event.kind == "battle"
               for side in ("attacker", "defender") if event.data[side] == nation.id)
    if lost >= rules["long_casualty_list"]:
        tags.add("casualty_lists_long")
    # The letters tell of a revolution that also ends the war.
    if any(event.kind == "revolution" and event.data["country"] == nation.id
           and event.data["ceasefires"]
           and state.turn - event.turn < rules["revolution_months"] for event in state.events):
        tags.add("revolution")
    if _soldier_is_dead(state, person) and not _died_this_month(state, person):
        tags.add("bereaved")
        if state.people[person["id"]]["awaits_mourning"]:
            tags.add("newly_bereaved")
    return tags


def _soldier_of(person: dict) -> str:
    return next(pid for pid, other in people().items()
                if other["country"] == person["country"] and other["role"] == "soldier")


def _soldier_is_dead(state: GameState, person: dict) -> bool:
    return not state.people[_soldier_of(person)]["alive"]


def _died_this_month(state: GameState, person: dict) -> bool:
    return state.people[_soldier_of(person)]["inbox"][-1]["turn"] == state.turn


# Choosing and sending


def _common_tags(state: GameState, record: dict, nation: Country) -> set[str]:
    if record["at_war_since"] is None:
        return {"neutral"}
    if not nation.at_war_with:
        return {"peace"} if "peace" in record["tags"] else {"peace", "peace_news"}
    return {"first_month"} if record["at_war_since"] == state.turn else set()


def _write(state: GameState, person: dict, month: list[Event], tags: set[str]) -> list[Event]:
    """Send the letter that fits, if there is one: the news of it, or nothing."""
    letter = _choose(state, person, tags)
    if letter is None:
        return []
    state.people[person["id"]]["awaits_mourning"] = False
    what = {"letter": "A letter", "diary": "A page of a diary", "postcard": "A postcard"}
    return [_send(state, person, month, letter["id"], "letter",
                  f"{what[letter['form']]} has come from {person['name']}.")]


def _choose(state: GameState, person: dict, tags: set[str]) -> dict | None:
    """The letter that says most about this month, if the person writes at all: after a
    while without a word, or sooner if there is something to tell."""
    record = state.people[person["id"]]
    if is_cut_off(state, person):
        return None
    of_pair = {entry["letter"] for pid, other in people().items()
               if other["country"] == person["country"]
               for entry in state.people[pid]["inbox"]}
    is_dead = person["role"] == "home" and _soldier_is_dead(state, person)
    is_grave = "heavy_loss" in tags | set(record["tags"]) or any(
        "see_realwar" in letter for letter in _sent_by_pair(state, person, state.turn - 1))
    came_lightly = any(letter.get("fits_grave_months") is False
                       for letter in _sent_by_pair(state, person, state.turn))
    fitting = [letter for letter in letters_of(person)
               if letter["id"] not in of_pair
               and of_pair.issuperset(letter.get("requires", ()))
               and of_pair.isdisjoint(letter.get("excludes", ()))
               and letter["earliest"] <= state.date <= letter["latest"]
               and set(letter["when"]) <= tags
               and _suits_situation(person, letter, tags)
               and (not is_dead or letter.get("safe_after_death", True))
               and (not is_grave or letter.get("fits_grave_months", True))
               and not (came_lightly and "see_realwar" in letter)  # it waits for a month
               and (not record["awaits_mourning"] or "bereaved" in letter["when"])]
    # Whoever is at war for the first month introduces himself, whatever else happened.
    # And after a slaughter that comes before anything else there is to tell.
    fitting = ([one for one in fitting if "first_month" in one["when"]]
               or [one for one in fitting if _tells_of_heavy_loss(one)] or fitting)
    if not fitting:
        return None
    order = SOLDIER_TAGS if person["role"] == "soldier" else HOME_TAGS
    best = min(fitting, key=lambda letter: (
        not letter.get("establishes"), -len(letter["when"]),
        min(map(order.index, letter["when"]), default=len(order)),
        -len(letter.get("requires", ())),  # rather the version that builds on what was sent
        letter["latest"], letter["id"]))
    if not record["inbox"] or record["awaits_mourning"] or best.get("establishes"):
        return best
    rules = load_rules()["people"]
    silent = state.turn - record["inbox"][-1]["turn"]
    if silent >= rules["longest_silence"]:
        return best
    # In a slaughter that goes on month after month he writes seldom, and so to the end.
    goes_on = "heavy_loss" in tags & set(record["tags"])
    if silent >= rules["usual_silence"] and not goes_on and set(best["when"]) - _SITUATIONS:
        return best
    return best if set(best["when"]) - set(record["tags"]) - _NO_NEWS else None


def _sent_by_pair(state: GameState, person: dict, since: int) -> list[dict]:
    """What this person and the other of the country have sent since that turn."""
    return [letter for other in people().values() if other["country"] == person["country"]
            for entry in state.people[other["id"]]["inbox"] if entry["turn"] >= since
            for letter in letters_of(other) if letter["id"] == entry["letter"]]


def _tells_of_heavy_loss(letter: dict) -> bool:
    return any("heavy_loss" in tag for tag in letter["when"])


def _suits_situation(person: dict, letter: dict, tags: set[str]) -> bool:
    """Once the war is over a soldier has only that to write of, for he is on his way home."""
    situation, meant_for = tags & _SITUATIONS, set(letter["when"]) & _SITUATIONS
    if situation and not meant_for and letter.get("peacetime"):
        return person["role"] == "home" or situation == {"neutral"}
    return meant_for == situation


def _send(state: GameState, person: dict, month: list[Event], letter: str, kind: str,
          text: str) -> Event:
    record = state.people[person["id"]]
    place = near = person["from"]
    if person["role"] == "soldier" and record["hex"]:
        near = nearest_city(state, _scene(state, record, month)).name
        unit = state.units.get(record["unit"])
        place = f"{'at the front ' if unit and _is_at_front(state, unit) else ''}near {near}"
    record["inbox"].append({"letter": letter, "turn": state.turn, "date": state.date,
                            "place": place, "near": near,
                            "see_realwar": _real_month(state, person, letter)})
    return Event(kind, state.turn, [person["country"]], text,
                 {"person": person["id"], "letter": letter})


def _real_month(state: GameState, person: dict, letter: str) -> str | None:
    """The month of real history that the letter card points to: the one its record names, or
    its own if the country committed or suffered an atrocity in it. The letter says nothing
    of that, and must not stand alone. An official notice is not written by anyone."""
    if letter == NOTICE:
        return None
    named = next(one.get("see_realwar") for one in letters_of(person) if one["id"] == letter)
    if named or not realwar.has_atrocity_concerning(state.date, person["country"]):
        return named
    return state.date


def _scene(state: GameState, record: dict, month: list[Event]) -> Hex:
    """Where the soldier's month took place: where his army attacked, or else was
    attacked, or, if it fought no battle, where it is now or was lost."""
    for side in ("attacker_unit", "defender_unit"):
        for event in reversed(month):
            if event.kind == "battle" and event.data[side] == record["unit"]:
                return tuple(event.data["target"])
    for event in month:
        if event.kind == "unit_lost" and event.data["unit"] == record["unit"]:
            return tuple(event.data["hex"])
    unit = state.units.get(record["unit"])
    return unit.hex if unit else tuple(record["hex"])


def _send_notice(state: GameState, person: dict, month: list[Event]) -> Event:
    event = _send(state, person, month, NOTICE, "death_notice",
                  f"An official notice has come: {person['name']} is dead.")
    state.people[person["id"]] |= {"alive": False, "unit": None}
    return event


def _notice(person: dict) -> dict:
    return load_json(f"letters/{person['country']}.json")["notice"]


def _fillings(person: dict, sent: dict) -> dict[str, str]:
    """What may stand in braces in a letter, {near} and {home}, and in a notice."""
    return {"near": sent["near"], "home": person["from"], "name": person["name"]}
