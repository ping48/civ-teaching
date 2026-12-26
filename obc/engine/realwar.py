"""What really happened, month by month, and where this game has gone another way.

obc/data/realwar holds one file for every month of the war, named after it, with

    general, by_country   a "summary" and a "why" each: the world, and each great power
    atrocity_notes        [{"countries", "text"}]: every atrocity of the month, shown to
                          every reader. "countries": who did it, and where it was done.
                          "genocide": true on one that tells of a part of the genocide of
                          the Armenians and the other Christians of the Ottoman Empire
    facts                 how things stood at the end of the month: "belligerents",
                          "truces" (countries whose fighting had been stopped by an
                          armistice, fully or in part), "controllers" (city -> who
                          held it, or null for a state that is not in the game),
                          "governments_fallen" and "us_at_war"
    because               why something stood as it did: "war:<country>" (why it had come
                          in, or left, or was still neutral), "fighting:<country>" (why it
                          fought on), "government:<country>" and "city:<city>". A reason
                          holds until a later month gives another. It reads on after the
                          word "because"

and two files besides: prologue.json, on the July Crisis and, as "closing", on how the war
began; and ending.json, on how it ended. The player reads of a month only when it is over in
the game: what the real governments chose must not be told while the player still has to
choose. This module only reads. Nothing here has any effect on the game.
"""

from collections.abc import Callable
from functools import cache

from obc.engine import crisis
from obc.engine.content import DATA_DIR, load_json
from obc.engine.dates import month_after, month_in_words
from obc.engine.state import GameState, in_text, listed

FIRST_MONTH, LAST_MONTH = "1914-08", "1918-11"
MOST_DIVERGENCES = 3
CENTRAL = frozenset({"germany", "austria", "ottoman", "bulgaria"})


def months() -> list[str]:
    """Every month of the war, whether or not an account of it has been written."""
    dates = [FIRST_MONTH]
    while dates[-1] < LAST_MONTH:
        dates.append(month_after(dates[-1]))
    return dates


def months_over(state: GameState) -> list[str]:
    """The months of the war that are over in this game: those that may be read about."""
    if state.phase == "crisis" or state.ending == "peace_1914":
        return []
    # The war ends with the end of a month; only the player can stop in the middle of one.
    is_last_over = state.phase == "ended" and state.ending != "player_stopped"
    return [date for date in months()
            if date < state.date or (date == state.date and is_last_over)]


def account_for(state: GameState, country: str) -> dict:
    """What to tell the player now: what had happened before this step of the crisis, or in
    the month just past, or how the war began or ended. "month" is the last that is over."""
    past = months_over(state)
    if state.phase == "crisis":
        account = prologue_for(state, country)
    elif state.phase == "ended":
        account = ending_for(state, country)
    elif past:
        account = realwar_for(past[-1], country)
    else:
        account = _account(load_json("realwar/prologue.json")["closing"], country)
    return account | {"month": past[-1] if past else None}


def _account(entry: dict, country: str) -> dict:
    return {"label": entry["label"], "general": entry["general"],
            "yours": entry["by_country"][country], "atrocity_notes": []}


def realwar_for(date: str, country: str) -> dict:
    """The account of a month for a reader of this country. "general" and "yours" are
    None if none has been written."""
    account = {"label": month_in_words(date), "general": None, "yours": None, "atrocity_notes": []}
    if date not in _written():
        return account
    entry = _month(date)
    return account | {
        "general": entry["general"],
        "yours": entry["by_country"][country],
        "atrocity_notes": [note["text"] for note in entry["atrocity_notes"]],
    }


def has_atrocity_concerning(date: str, country: str) -> bool:
    """Whether the account of the month tells of an atrocity that the country committed or
    that happened in it."""
    return date in _written() and any(country in note["countries"]
                                      for note in _month(date)["atrocity_notes"])


def prologue_for(state: GameState, country: str) -> dict:
    """What had really happened when this step of the July Crisis began. What the real
    governments did next is for the following step to tell: here it would give away
    which of the player's choices was theirs."""
    entry = load_json("realwar/prologue.json")["steps"][crisis.crisis_view(state, country)["step"]]
    return _account(entry, country)


def ending_for(state: GameState, country: str) -> dict:
    """How the real war ended, or how it began for a player who kept the peace of 1914."""
    endings = load_json("realwar/ending.json")
    if state.ending == "peace_1914":
        entry = endings["peace_1914"]
        return {"label": entry["label"], "general": entry["general"], "yours": None,
                "atrocity_notes": []}
    return _account(endings["war"], country)


@cache
def _written() -> frozenset[str]:
    return frozenset(path.stem for path in (DATA_DIR / "realwar").glob("19*.json"))


def _month(date: str) -> dict:
    return load_json(f"realwar/{date}.json")


# Where the game differs


def divergences(state: GameState, country: str) -> list[str]:
    """The biggest differences between this game and the real war, at most three, the
    most significant first: who is in the war, then whose government has fallen, then who
    holds which city, and in each the reader's own country before the others.

    The real war is taken as it stood at the end of the last month that is over in the game.
    So must the game be: turn.py asks as each month opens, before anyone has acted, and keeps
    the answer in state.divergences."""
    past = _facts_so_far(state)
    if not past:
        return []
    texts = [*_wars(state, country, past), *_governments(state, country, past),
             *_cities(state, country, past)]
    return texts[:MOST_DIVERGENCES]


def _facts_so_far(state: GameState) -> list[tuple[str, dict]]:
    """(month, file) for each month that is over, the latest last. The prologue stands
    for July 1914: its facts are those of the first days of August. Empty if there is
    nothing to compare the game with."""
    if state.phase == "crisis" or state.ending == "peace_1914":
        return []
    over = months_over(state)
    if not _written().issuperset(over):
        return []  # what is not written cannot be compared
    return [("1914-07", load_json("realwar/prologue.json")),
            *((date, _month(date)) for date in over)]


def _own_first(country: str, names: list[str]) -> list[str]:
    """The reader's country, then the great powers and the United States, then the rest."""
    entries = load_json("countries.json")["countries"]
    return sorted(names, key=lambda c: (c != country, not entries[c]["playable"] and c != "usa"))


def _because(past: list[tuple[str, dict]], key: str, date: str | None = None) -> str:
    """The latest reason given, as the end of a sentence. date: the month in which the
    sentence says that it came about; a reason given only later is about something else."""
    reason = next((entry["because"][key] for month, entry in reversed(past)
                   if key in entry["because"] and (date is None or month <= date)), None)
    return f", because {reason}." if reason else "."


def _when(date: str) -> str:
    return "when the war began" if date < FIRST_MONTH else f"at the end of {month_in_words(date)}"


def _since(past: list[tuple[str, dict]], is_so: Callable[[dict], bool]) -> str | None:
    """The month since which this has been true of the facts, or None if it always was."""
    since = None
    for date, entry in reversed(past):
        if not is_so(entry["facts"]):
            return since
        since = date
    return None


def _wars(state: GameState, country: str, past: list[tuple[str, dict]]) -> list[str]:
    date, entry = past[-1]
    facts = entry["facts"]
    texts = []
    for cid in _own_first(country, list(state.countries)):
        nation = state.countries[cid]
        if cid in facts["truces"]:
            continue  # neither quite in the war nor out of it
        name = in_text(nation.name)
        really_in = cid in facts["belligerents"]
        since = _since(past, lambda f: (cid in f["belligerents"]) == really_in)
        # Why it is in, or has left, was said when it did so; why it is still neutral, last.
        reason = _because(past, f"war:{cid}", since or (past[0][0] if really_in else None))
        if really_in and not nation.has_fought:
            entered = (f"it entered the war in {month_in_words(since)}" if since
                       else "it was in the war from the start")
            texts.append(f"In your game {name} is still neutral. In reality {entered}{reason}")
        elif really_in and not nation.belligerent:
            texts.append(f"In your game {name} has stopped fighting. In reality it was still in "
                         f"the war {_when(date)}"
                         f"{_because(past, f'fighting:{cid}')}")
        elif really_in and all(_same_side(cid, enemy, facts) for enemy in nation.at_war_with):
            enemies = listed([state.countries[c].in_text() for c in sorted(nation.at_war_with)])
            texts.append(f"In your game {name} is at war with {enemies}. In reality they were on "
                         f"the same side{reason}")
        elif not really_in and nation.belligerent:
            real = (f"it had left the war by the end of {month_in_words(since)}" if since
                    else f"it was still neutral {_when(date)}")
            verb = "is still fighting" if since else "is already in the war"
            texts.append(f"In your game {name} {verb}. In reality {real}{reason}")
    return texts


def _same_side(a: str, b: str, facts: dict) -> bool:
    """In the real war, and in that month: a neutral country was on no one's side."""
    return a == b or ({a, b} <= set(facts["belligerents"])
                      and (a in CENTRAL) == (b in CENTRAL))


def _governments(state: GameState, country: str, past: list[tuple[str, dict]]) -> list[str]:
    date, entry = past[-1]
    texts = []
    for cid in _own_first(country, [c for c, n in state.countries.items() if n.playable]):
        nation = state.countries[cid]
        name = in_text(nation.name)
        really_fell = cid in entry["facts"]["governments_fallen"]
        fell = nation.government != "original"
        if really_fell and not fell:
            since = _since(past, lambda f: cid in f["governments_fallen"])
            texts.append(f"In your game the government of {name} is still in power. In reality it "
                         f"fell in {month_in_words(since)}{_because(past, f'government:{cid}', since)}")
        elif fell and not really_fell:
            texts.append(f"In your game a revolution has overthrown the government of {name}. In "
                         f"reality it was still in power {_when(date)}"
                         f"{_because(past, f'government:{cid}')}")
    return texts


def _cities(state: GameState, country: str, past: list[tuple[str, dict]]) -> list[str]:
    """Cities held by the other side than in reality; which of the allies on a side holds
    a city matters less, and is left out, and so is a city that a new state held.

    What changed last, in the game or in the real war, comes first, so that a difference
    of long standing gives way to a new one."""
    date, entry = past[-1]
    facts = entry["facts"]
    entries = {c["id"]: c for c in load_json("cities.json")["cities"]}
    different = {}  # city -> the month since which its real holder had held it
    for cid, holder in facts["controllers"].items():
        if holder and not _same_side(state.cities[cid].controller, holder, facts):
            different[cid] = _since(past, lambda f: f["controllers"][cid] == holder)
    if not different:
        return []
    taken = _taken_in_game(state)

    def order(cid: str) -> tuple:
        changed = max(taken.get(cid, -1), months().index(different[cid]) if different[cid] else -1)
        return (-changed, country not in (entries[cid]["owner"], state.cities[cid].controller),
                not entries[cid]["capital"])

    texts = []
    for cid in sorted(different, key=order):
        city, since = state.cities[cid], different[cid]
        real = in_text(state.countries[facts["controllers"][cid]].name)
        really = (f"it had been in the hands of {real} since {month_in_words(since)}" if since
                  else f"{real} still held it {_when(date)}")
        texts.append(f"In your game {city.name} is in the hands of "
                     f"{in_text(state.countries[city.controller].name)}. In reality {really}"
                     f"{_because(past, f'city:{cid}', since)}")
    return texts


def _taken_in_game(state: GameState) -> dict[str, int]:
    """The month of the war, counted from 0, in which each city last changed hands by force."""
    now = months().index(state.date)
    return {event.data["city"]: now - (state.turn - event.turn)
            for event in state.events if event.kind == "city_taken"}
