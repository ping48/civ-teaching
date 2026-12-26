import json
import random
import re

import pytest

from obc.engine import letters, realwar
from obc.engine.combat import nearest_city
from obc.engine.content import MONTH, load_json, load_rules
from obc.engine.dates import month_after
from obc.engine.letters import (assign_people, letters_for_player, letters_of, letters_received,
                                month_end_people, people)
from obc.engine.state import Event, GameState
from obc.engine.turn import continue_crisis, end_turn, new_game
from tests.helpers import POWERS, war_start

MONTHS = realwar.months()


def at_war(player="germany", enemy="france", seed=1):
    """August 1914 with these two at war, and everyone followed in their places."""
    state = war_start(player, seed)
    state.date, state.turn = "1914-08", 1
    for one, other in ((player, enemy), (enemy, player)):
        nation = state.countries[one]
        nation.at_war_with.add(other)
        nation.belligerent = nation.has_fought = True
    assign_people(state)
    return state


def pair(country):
    own = [p for p in people().values() if p["country"] == country]
    return (next(p["id"] for p in own if p["role"] == "soldier"),
            next(p["id"] for p in own if p["role"] == "home"))


def battle(state, unit, enemy, *, loss=30, attacking=True, outcome="held", took_hex=False,
           destroyed=False):
    """A battle of this army in the state's month, already fought."""
    sides = (unit, enemy) if attacking else (enemy, unit)
    losses = (loss, 5) if attacking else (5, loss)
    countries = [uid.split("_")[0] for uid in sides]
    state.events.append(Event("battle", state.turn, countries, "A battle.", {
        "attacker": countries[0], "defender": countries[1],
        "attacker_unit": sides[0], "defender_unit": sides[1], "target": [0, 0],
        "commitment": "all_out", "outcome": outcome, "attacker_loss": losses[0],
        "defender_loss": losses[1], "took_hex": took_hex,
        "attacker_destroyed": attacking and destroyed,
        "defender_destroyed": not attacking and destroyed}))
    if destroyed:
        del state.units[unit]


def close(state):
    """One month end for the followed people alone; the events, which are logged."""
    state.events_at_end_turn = len(state.events)
    events = month_end_people(state)
    state.events += events
    state.turn += 1
    state.date = month_after(state.date)
    return events


def is_heavy(letter):
    return any("heavy_loss" in tag for tag in letter["when"])


def record_of(pid, letter_id):
    return next(one for one in letters_of(people()[pid]) if one["id"] == letter_id)


def sent(state, pid):
    return [entry["letter"] for entry in state.people[pid]["inbox"]]


def spare_everyone(monkeypatch):
    monkeypatch.setattr(letters, "_fate", lambda state, person: 1.0)


# ---- The content


def test_people_and_letters_content_valid():
    cities = {c["id"]: c for c in load_json("cities.json")["cities"]}
    units = {u["id"]: u for u in load_json("start_units.json")["units"]}
    assert len(people()) == 14
    assert {(p["country"], p["role"]) for p in people().values()} == {
        (power, role) for power in POWERS for role in ("soldier", "home")}
    ids = []
    for person in people().values():
        assert person["composite"] is True and person["bio"] and person["occupation"]
        assert person["review"] in ("unreviewed", "checked") and person["sources"]
        assert cities[person["home_city"]]["owner"] == person["country"]
        assert cities[person["home_city"]]["name"] == person["from"]
        if person["role"] == "soldier":
            assert units[person["starts_with"]]["owner"] == person["country"]
        own = letters_of(person)
        assert len(own) >= 16
        known = set(letters.SOLDIER_TAGS if person["role"] == "soldier" else letters.HOME_TAGS)
        for letter in own:
            where = letter["id"]
            ids.append(where)
            assert set(letter["when"]) <= known, where
            assert MONTH.fullmatch(letter["earliest"]) and MONTH.fullmatch(letter["latest"])
            assert letter["earliest"] <= letter["latest"], where
            assert letter["form"] in ("letter", "diary", "postcard"), where
            words = len(letter["text"].split())
            assert words <= 40 if letter["form"] == "postcard" else 60 <= words <= 125, where
            assert letter["review"] in ("unreviewed", "checked") and letter["sources"], where
            assert not any(source.startswith("As above") for source in letter["sources"]), where
            if person["role"] == "soldier":
                assert (type(letter.get("fits_grave_months")) is bool) != is_heavy(letter), where
            else:
                assert (type(letter.get("safe_after_death")) is bool) != (
                    "bereaved" in letter["when"]), where
    assert len(set(ids)) == len(ids)
    for power in POWERS:
        content = load_json(f"letters/{power}.json")
        assert {letter["person"] for letter in content["letters"]} == set(pair(power))
        assert content["notice"]["review"] in ("unreviewed", "checked")
        assert content["notice"]["text"] and content["notice"]["sources"]


def test_every_placeholder_is_one_the_engine_fills():
    fillings = set(letters._fillings({"from": "", "name": ""}, {"near": ""}))
    for power in POWERS:
        content = load_json(f"letters/{power}.json")
        for text in [content["notice"]["text"], *(one["text"] for one in content["letters"])]:
            assert set(re.findall(r"\{(.*?)\}", text)) <= fillings
            assert not re.search(r"[{}]", re.sub(r"\{\w+\}", "", text))


def test_a_letter_that_speaks_of_the_living_soldier_is_marked_so():
    """By the way it greets him, or by his name in a letter that is not one of mourning."""
    for power in POWERS:
        soldier, home = (people()[pid] for pid in pair(power))
        names = "|".join([soldier["name"].split()[0], "Staszek", "Papa"])
        for letter in letters_of(home):
            if "bereaved" in letter["when"] or not re.search(rf"\b({names})\b", letter["text"]):
                continue
            assert letter["safe_after_death"] is False or letter["id"] in MENTIONED_IN_PASSING, (
                letter["id"])


# These name him, and are as true once he is dead.
MENTIONED_IN_PASSING = {
    "antonin_beran_any2", "louise_vidal_mild2", "louise_vidal_severe2", "salma_nahhas_strikes",
}


def test_what_a_letter_requires_exists_and_can_have_come_before_it():
    for power in POWERS:
        texts = {one["id"]: one for one in load_json(f"letters/{power}.json")["letters"]}
        required = set()
        for letter in texts.values():
            for other in letter.get("requires", []):
                required.add(other)
                assert texts[other]["earliest"] <= letter["earliest"], (letter["id"], other)
        for letter in texts.values():
            assert (not letter.get("establishes") or letter["id"] in required
                    or "see_realwar" in letter), letter["id"]


def test_other_versions_of_a_letter_exclude_each_other():
    for power in POWERS:
        texts = {one["id"]: one for one in load_json(f"letters/{power}.json")["letters"]}
        for letter in texts.values():
            for other in letter.get("excludes", []):
                assert texts[other]["person"] == letter["person"], (letter["id"], other)
                assert letter["id"] in texts[other]["excludes"], (letter["id"], other)
                assert other not in letter.get("requires", []), (letter["id"], other)


def test_only_one_version_of_a_letter_is_sent():
    state = at_war("france", "germany")
    louise = people()["louise_vidal"]
    state.date = "1915-06"
    letters._send(state, louise, [], "louise_vidal_any2", "letter", "")
    versions = {"louise_vidal_threat", "louise_vidal_threat0"}
    for _ in range(2):
        state.turn += 3
        chosen = letters._choose(state, louise, {"city_threatened"})
        letters._send(state, louise, [], chosen["id"], "letter", "")
    assert len(versions & set(sent(state, "louise_vidal"))) == 1


SHARED_WORDS = 8


def passages(letter):
    """Every run of so many words in a letter, but for the line that says to whom it goes."""
    first, *rest = letter["text"].split("\n\n")
    text = " ".join(rest if len(first.split()) <= 14 else [first, *rest])
    words = re.findall(r"[^\W\d_]+", text.lower())
    return {" ".join(words[at:at + SHARED_WORDS]) for at in range(len(words) - SHARED_WORDS + 1)}


@pytest.mark.parametrize("pid", list(people()))
def test_no_one_uses_the_same_passage_in_two_letters(pid):
    seen = {}
    for letter in letters_of(people()[pid]):
        for passage in passages(letter):
            for other in seen.setdefault(passage, []):
                assert other in letter.get("excludes", []), (letter["id"], other, passage)
            seen[passage].append(letter["id"])


def test_nothing_overtakes_a_letter_that_others_build_on():
    assert next(one for one in letters_of(people()["louise_vidal"])
                if one["id"] == "louise_vidal_any2")["establishes"]
    state = at_war("france", "germany")
    while state.date <= "1915-03":
        close(state)
    assert "louise_vidal_any2" in sent(state, "louise_vidal")


def test_everyone_at_home_can_mourn_from_the_first_month_on():
    for power in POWERS:
        _, home = pair(power)
        for date in MONTHS[1:]:
            for situation in (set(), {"peace"}):
                fitting = [one["id"] for one in letters_of(people()[home])
                           if "bereaved" in one["when"]
                           and set(one["when"]) <= {"bereaved", "newly_bereaved"}
                           and (not situation or one.get("peacetime"))
                           and one["earliest"] <= date <= one["latest"]
                           and not one.get("requires")]
                assert fitting, (home, date, situation)


# ---- Who is where


def test_soldier_is_attached_to_an_existing_unit_of_their_country():
    for power in POWERS:
        state = war_start(power, 3)
        assign_people(state)
        soldier, home = pair(power)
        assert state.units[state.people[soldier]["unit"]].owner == power
        assert state.people[home]["unit"] is None


def test_nobody_is_followed_if_the_war_does_not_come():
    state = new_game("germany", 1)
    assert state.people == {} and letters_received(state) == [] == letters_for_player(state)
    assert month_end_people(state) == []


def test_people_are_assigned_as_the_war_begins():
    from obc.bots.bot import crisis_choice
    from obc.engine import crisis
    from obc.engine.actions import CrisisChoice, apply_action
    state = new_game("france", 1)
    while state.phase == "crisis":
        apply_action(state, "france",
                     CrisisChoice(crisis.historical_choice(state, "france")))
        continue_crisis(state, crisis_choice)
    assert set(state.people) == set(people())


# ---- What they write


def test_attack_with_heavy_loss_selects_a_matching_letter(monkeypatch):
    spare_everyone(monkeypatch)
    state = at_war()
    soldier, _ = pair("germany")
    close(state)
    battle(state, state.people[soldier]["unit"], "france_3")
    close(state)
    (letter,) = [one for one in letters_for_player(state) if one["person"] == soldier]
    tags = next(one["when"] for one in letters_of(people()[soldier])
                if one["id"] == letter["letter"])
    assert "unit_attacked_heavy_loss" in tags
    # The battle helper's target is the hex (0, 0), not where the army stands.
    assert letter["place"].endswith(f"near {nearest_city(state, (0, 0)).name}")
    assert "{" not in letter["text"]


@pytest.mark.parametrize("fought, expected, excluded", [
    (dict(attacking=True), {"unit_attacked", "gained_nothing"}, {"took_ground", "heavy_loss"}),
    (dict(attacking=True, took_hex=True), {"unit_attacked", "took_ground"}, {"gained_nothing"}),
    (dict(attacking=True, loss=30), {"heavy_loss", "unit_attacked_heavy_loss"}, set()),
    (dict(attacking=False), {"unit_defended"}, {"unit_attacked", "retreating"}),
    (dict(attacking=False, loss=30), {"heavy_loss", "unit_defended_heavy_loss"}, set()),
    (dict(attacking=False, loss=30, outcome="retreated"), {"retreating", "heavy_loss"},
     {"unit_defended", "unit_defended_heavy_loss"}),
    (dict(attacking=True), {"against_france"}, {"quiet"})])
def test_a_battle_leaves_its_mark_on_the_soldier(monkeypatch, fought, expected, excluded):
    spare_everyone(monkeypatch)
    state = at_war()
    soldier, _ = pair("germany")
    close(state)
    battle(state, state.people[soldier]["unit"], "france_3", **{"loss": 3} | fought)
    close(state)
    tags = set(state.people[soldier]["tags"])
    assert expected <= tags and not excluded & tags


@pytest.mark.parametrize("power", POWERS)
def test_the_first_letter_comes_first_and_the_battle_after_it(monkeypatch, power):
    spare_everyone(monkeypatch)
    enemy = "france" if power != "france" else "germany"
    state = at_war(power, enemy)
    soldier, home = pair(power)
    battle(state, state.people[soldier]["unit"], f"{enemy}_3")
    close(state)
    assert [record_of(pid, sent(state, pid)[0])["when"] for pid in (soldier, home)] == [
        ["first_month"], ["first_month"]]
    close(state)
    assert is_heavy(record_of(soldier, sent(state, soldier)[1]))


def test_a_soldier_lost_with_his_army_in_the_first_month_has_still_been_heard_from():
    state = at_war()
    soldier, _ = pair("germany")
    battle(state, state.people[soldier]["unit"], "france_3", destroyed=True)
    close(state)
    assert sent(state, soldier) == ["paul_hentschel_first", "notice"]


@pytest.mark.parametrize("fought", [
    {"attacking": True}, {"attacking": False}, {"attacking": False, "outcome": "retreated"}])
@pytest.mark.parametrize("power", POWERS)
def test_no_unfitting_letter_comes_out_of_a_war_of_slaughter(monkeypatch, power, fought):
    """An army that loses heavily every month, from the first to the last."""
    spare_everyone(monkeypatch)
    enemy = "france" if power != "france" else "germany"
    state = at_war(power, enemy)
    soldier, _ = pair(power)
    for _ in MONTHS:
        battle(state, state.people[soldier]["unit"], f"{enemy}_3", **fought)
        close(state)
    letters_sent = [record_of(soldier, one) for one in sent(state, soldier)]
    assert all(is_heavy(one) or one["fits_grave_months"] for one in letters_sent)
    assert len({one["id"] for one in letters_sent}) == len(letters_sent) >= 14


def test_no_unsafe_letter_in_the_month_after_a_heavy_loss(monkeypatch):
    spare_everyone(monkeypatch)
    for seed in range(8):
        rng = random.Random(seed)
        state = at_war(seed=seed)
        soldier, _ = pair("germany")
        heavy = []
        for _ in MONTHS:
            heavy.append(rng.random() < 0.3)
            if heavy[-1]:
                battle(state, state.people[soldier]["unit"], "france_3")
            close(state)
        for entry in state.people[soldier]["inbox"]:
            letter = record_of(soldier, entry["letter"])
            month = entry["turn"] - 1
            assert letter["earliest"] <= entry["date"] <= letter["latest"]
            assert "winter" not in letter["when"] or entry["date"][-2:] in ("12", "01", "02")
            if heavy[month] or month and heavy[month - 1]:
                assert is_heavy(letter) or letter["fits_grave_months"], letter["id"]


def test_the_letter_with_the_most_tags_is_preferred():
    state = at_war()
    person = people()["paul_hentschel"]
    state.people[person["id"]]["inbox"].append({"letter": "paul_hentschel_first", "turn": -9})
    state.date = "1916-06"
    chosen = letters._choose(state, person, {"quiet", "entrenched_long"})
    assert set(chosen["when"]) == {"quiet", "entrenched_long"}


def test_frost_is_for_cold_places(monkeypatch):
    spare_everyone(monkeypatch)
    state = at_war("ottoman", "russia")
    soldier, _ = pair("ottoman")
    unit = state.units[state.people[soldier]["unit"]]
    state.date = "1914-12"
    for city, is_cold in (("basra", False), ("kiev", True)):
        unit.hex = state.cities[city].hex
        close(state)
        assert ("winter" in state.people[soldier]["tags"]) is is_cold


def test_the_soldier_hears_that_his_home_has_fallen(monkeypatch):
    spare_everyone(monkeypatch)
    state = at_war("russia", "germany")
    close(state)
    close(state)
    state.cities["warsaw"].controller = "germany"
    for _ in range(3):
        close(state)
    assert "stanislaw_wojcik_lost" in sent(state, "stanislaw_wojcik")


def test_hunger_strikes_and_rationing_reach_the_person_at_home():
    state = at_war()
    _, home = pair("germany")
    germany = state.countries["germany"]
    germany.food, germany.will, germany.policies["rationing"] = 10, 10, "strict"
    close(state)
    assert {"hunger_mild", "hunger_severe", "strikes", "rationing_strict"} <= set(
        state.people[home]["tags"])
    germany.food = 30
    close(state)
    tags = set(state.people[home]["tags"])
    assert "hunger_mild" in tags and "hunger_severe" not in tags


def test_a_long_move_is_told_as_one(monkeypatch):
    state = at_war()
    soldier, _ = pair("germany")
    close(state)
    unit = state.units[state.people[soldier]["unit"]]
    unit.hex = state.cities["breslau"].hex
    close(state)
    assert "transferred" in state.people[soldier]["tags"]
    assert state.people[soldier]["inbox"][-1]["place"] == "near Breslau"


def _month_tags(kind, role, date, rng):
    """What a month of this kind might do to someone, for wars nobody would really have."""
    if kind == "mixed":
        kind = rng.choice(["quiet", "rear", "attacked", "attacking", "ruined"])
    if role == "soldier":
        tags = {"quiet": {"quiet", "entrenched_long"}, "rear": set(),
                "attacked": {"unit_defended", "entrenched_long"},
                "attacking": {"unit_attacked", "gained_nothing"},
                "ruined": {"mutiny", "hungry", "unit_defended"}}[kind]
        return tags | ({"winter"} if date[-2:] in ("12", "01", "02") else set())
    return {"attacking": {"casualty_lists_long"}, "attacked": {"casualty_lists_long"},
            "ruined": {"hunger_mild", "hunger_severe", "strikes"}}.get(kind, set())


@pytest.mark.parametrize("kind", ["quiet", "rear", "attacked", "attacking", "ruined", "mixed"])
@pytest.mark.parametrize("pid", list(people()))
def test_no_person_writes_twice_in_a_month_and_none_silent_over_three_months(
        monkeypatch, pid, kind):
    """Through the whole war, whatever it is like, and for those at home whether the
    soldier lives or dies."""
    person = people()[pid]
    rng = random.Random(f"{pid}{kind}")
    for death in ([None, 3, 20, 40] if person["role"] == "home" else [None]):
        state = war_start(person["country"], 1)
        assign_people(state)
        record = state.people[pid]
        for turn, date in enumerate(MONTHS):
            state.turn, state.date = turn, date
            tags = _month_tags(kind, person["role"], date, rng)
            tags |= {"first_month"} if turn == 0 else set()
            if turn == death:
                state.people[letters._soldier_of(person)]["alive"] = False
            elif death is not None and turn > death:
                tags |= {"bereaved"} | ({"newly_bereaved"} if turn == death + 1 else set())
            if chosen := letters._choose(state, person, tags):
                letters._send(state, person, [], chosen["id"], "letter", "")
            record["tags"] = sorted(tags)
            record["awaits_mourning"] = turn == death
        turns = [entry["turn"] for entry in record["inbox"]]
        assert turns[0] == 0 and len(set(turns)) == len(turns)
        gaps = [b - a for a, b in zip(turns, [*turns[1:], len(MONTHS)])]
        assert max(gaps) <= load_rules()["people"]["longest_silence"], (death, turns)
        ids = [entry["letter"] for entry in record["inbox"]]
        assert len(set(ids)) == len(ids)


def test_no_letter_is_sent_twice(monkeypatch):
    spare_everyone(monkeypatch)
    state = at_war()
    for _ in MONTHS[:-1]:
        close(state)
    for pid in pair("germany"):
        assert len(sent(state, pid)) == len(set(sent(state, pid))) >= 16


# ---- Death, and what comes after


def test_destroyed_unit_kills_soldier_once_and_stops_letters():
    state = at_war()
    soldier, home = pair("germany")
    close(state)
    battle(state, state.people[soldier]["unit"], "france_3", destroyed=True)
    events = close(state)
    assert [e.kind for e in events if e.data["person"] == soldier] == ["death_notice"]
    assert not any("bereaved" in record_of(home, one)["when"] for one in sent(state, home))
    assert letters_for_player(state)[-1]["kind"] == "notice"
    assert state.people[soldier]["alive"] is False and state.people[soldier]["unit"] is None
    before = sent(state, soldier)
    events = close(state)
    (answer,) = [e.data["letter"] for e in events if e.data["person"] == home]
    assert "bereaved" in next(one["when"] for one in letters_of(people()[home])
                              if one["id"] == answer)
    for _ in range(30):
        close(state)
    assert sent(state, soldier) == before and before.count("notice") == 1
    for one in sent(state, home)[sent(state, home).index(answer):]:
        letter = record_of(home, one)
        assert "bereaved" in letter["when"] or letter["safe_after_death"], one


def test_losses_can_kill_the_soldier_and_the_same_seed_kills_him_again(monkeypatch):
    def deaths(seed):
        state = at_war(seed=seed)
        soldier, _ = pair("germany")
        for _ in range(20):
            if state.people[soldier]["alive"]:
                battle(state, state.people[soldier]["unit"], "france_3", loss=30)
            close(state)
            state = GameState.from_dict(json.loads(json.dumps(state.to_dict())))
        return [e["turn"] for e in state.people[soldier]["inbox"] if e["letter"] == "notice"]

    results = [deaths(seed) for seed in range(12)]
    assert results == [deaths(seed) for seed in range(12)]
    assert len({str(one) for one in results}) > 3  # it is chance, not a fixed month


def test_chance_spares_the_soldier_at_first(monkeypatch):
    monkeypatch.setattr(letters, "_fate", lambda state, person: 0.0)
    state = at_war()
    soldier, _ = pair("germany")
    fallen = []
    for _ in range(4):
        battle(state, state.people[soldier]["unit"], "france_3")
        close(state)
        fallen.append(not state.people[soldier]["alive"])
    assert fallen == [False, False, False, True]


def test_following_people_uses_none_of_the_games_chance():
    state = at_war()
    battle(state, state.people[pair("germany")[0]]["unit"], "france_3")
    before = state.rng_calls
    close(state)
    assert state.rng_calls == before


def test_an_army_that_is_disbanded_does_not_kill_its_soldier():
    state = at_war()
    soldier, _ = pair("germany")
    unit = state.people[soldier]["unit"]
    del state.units[unit]
    state.events.append(Event("unit_disbanded", state.turn, ["germany"], "", {
        "unit": unit, "from": [0, 0], "hex": [0, 0]}))
    close(state)
    record = state.people[soldier]
    assert record["alive"] and record["unit"] in state.units


def test_a_soldier_whose_country_has_no_army_left_still_does_no_harm():
    state = at_war()
    soldier, _ = pair("germany")
    for unit in [u for u in state.units.values() if u.owner == "germany"]:
        del state.units[unit.id]
        state.events.append(Event("unit_disbanded", state.turn, ["germany"], "", {
            "unit": unit.id, "from": [0, 0], "hex": [0, 0]}))
    for _ in range(4):
        close(state)
    assert state.people[soldier]["alive"] and state.people[soldier]["unit"] is None


def test_a_threat_the_player_cannot_see_is_not_told(monkeypatch):
    state = at_war()
    _, home = pair("germany")
    dresden = state.cities["dresden"].hex
    enemy = state.units["france_3"]
    enemy.hex = min((place for place, tile in state.tiles.items()
                     if tile.owner == "austria" and tile.terrain != "."),
                    key=lambda place: letters.distance(place, dresden))
    close(state)
    assert letters.distance(enemy.hex, dresden) <= load_rules()["people"]["threat_distance"]
    monkeypatch.setattr(letters, "visible_hexes", lambda state, country: set())
    close(state)
    assert "city_threatened" not in state.people[home]["tags"]
    monkeypatch.setattr(letters, "visible_hexes", lambda state, country: {enemy.hex})
    close(state)
    assert "city_threatened" in state.people[home]["tags"]


def test_captured_home_city_silences_home_person_until_retaken():
    state = at_war()
    _, home = pair("germany")
    close(state)
    count = len(sent(state, home))
    state.cities["dresden"].controller = "france"
    for _ in range(6):
        close(state)
    assert len(sent(state, home)) == count
    state.cities["dresden"].controller = "germany"
    close(state)
    assert len(sent(state, home)) == count + 1


def test_mourning_waits_for_the_post_to_come_through_again():
    state = at_war()
    soldier, home = pair("germany")
    close(state)
    battle(state, state.people[soldier]["unit"], "france_3", destroyed=True)
    state.cities["dresden"].controller = "france"
    for _ in range(4):
        close(state)
    state.cities["dresden"].controller = "germany"
    close(state)
    latest = sent(state, home)[-1]
    assert "newly_bereaved" in next(one["when"] for one in letters_of(people()[home])
                                    if one["id"] == latest)


# ---- War, peace and revolution


def stop_the_war(state):
    state.stop_fighting("germany", "france")


def test_after_a_revolution_the_home_person_tells_of_it_and_the_soldier_of_the_peace():
    state = at_war()
    soldier, home = pair("germany")
    close(state)
    close(state)
    stop_the_war(state)
    state.events.append(Event("revolution", state.turn, ["*"], "",
                              {"country": "germany", "ceasefires": ["france"]}))
    close(state)
    said = {one["person"]: one["letter"] for one in letters_for_player(state)}
    tags = {one["id"]: set(one["when"]) for pid in (soldier, home)
            for one in letters_of(people()[pid])}
    assert tags[said[home]] == {"revolution", "peace"}
    assert tags[said[soldier]] == {"peace", "peace_news"}
    count = len(sent(state, soldier))
    for _ in range(20):
        close(state)
    after = [tags[one] for one in sent(state, soldier)[count:]]
    assert all("peace" in one for one in after)  # he is on his way home, and then silent


@pytest.mark.parametrize("power", POWERS)
def test_a_death_followed_by_peace_is_mourned_in_peace(power):
    enemy = "france" if power != "france" else "germany"
    state = at_war(power, enemy)
    soldier, home = pair(power)
    close(state)
    battle(state, state.people[soldier]["unit"], f"{enemy}_3", destroyed=True)
    close(state)
    state.stop_fighting(power, enemy)
    close(state)
    assert "bereaved" in record_of(home, sent(state, home)[-1])["when"]
    count = len(sent(state, home))
    for _ in range(12):
        close(state)
    later = [record_of(home, one) for one in sent(state, home)[count:]]
    assert later and not any("peace_news" in one["when"] for one in later)  # old news by now
    assert all("bereaved" in one["when"] or one["safe_after_death"] for one in later)


def test_a_country_at_peace_gets_no_letters_about_a_war():
    state = war_start("italy", 1)
    state.date, state.turn = "1914-08", 1
    assign_people(state)
    for _ in range(9):
        close(state)
    received = letters_received(state)
    assert {one["person"] for one in received} == set(pair("italy"))
    for one in received:
        letter = next(x for x in letters_of(people()[one["person"]]) if x["id"] == one["letter"])
        assert "neutral" in letter["when"] or letter.get("peacetime"), letter["id"]


# ---- Who hears of it


def test_only_the_players_people_are_delivered():
    state = at_war("france", "germany")
    close(state)
    assert {one["person"] for one in letters_for_player(state)} == set(pair("france"))
    assert {one["person"] for one in letters_received(state)} == set(pair("france"))
    for event in state.events:
        if event.kind in ("letter", "death_notice"):
            assert event.visible_to == [people()[event.data["person"]]["country"]]


def test_letters_for_player_are_only_those_of_the_last_month():
    state = at_war()
    close(state)
    first = letters_for_player(state)
    assert first
    state.turn += 1
    state.events_at_end_turn = len(state.events)
    assert letters_for_player(state) == [] and letters_received(state) == first


def test_the_followed_people_survive_saving():
    state = at_war()
    battle(state, state.people[pair("germany")[0]]["unit"], "france_3", destroyed=True)
    for _ in range(3):
        close(state)
    assert GameState.from_dict(json.loads(json.dumps(state.to_dict()))) == state


def test_end_turn_brings_letters():
    state = at_war()
    end_turn(state, lambda state, country: None)
    assert letters_for_player(state)
    assert all(one["date"] == "1914-08" for one in letters_for_player(state))


# What Salma and Yusuf write of the deportation of the Armenians

WITNESS = ["road1", "road2", "post", "road3", "road4"]
SALMA = "salma_nahhas"


def ottoman_war(monkeypatch, months, *, dead_from=None, war_from="1914-11", held_until="9999",
                army_at="damascus"):
    """These months for the Ottoman pair in a war with Russia that nothing else disturbs."""
    spare_everyone(monkeypatch)
    state = war_start("ottoman", 1)
    state.date, state.turn = "1914-08", 1
    assign_people(state)
    state.units[state.people["yusuf_nahhas"]["unit"]].hex = state.cities[army_at].hex
    while state.date <= months:
        if state.date == war_from:
            for one, other in (("ottoman", "russia"), ("russia", "ottoman")):
                nation = state.countries[one]
                nation.at_war_with.add(other)
                nation.belligerent = nation.has_fought = True
        if state.date == dead_from:
            battle(state, state.people["yusuf_nahhas"]["unit"], "russia_5", destroyed=True)
        if state.date == held_until:
            state.cities["damascus"].controller = "russia"
        close(state)
    return state


def dated(state, pid):
    return {entry["letter"].removeprefix(f"{pid}_"): entry["date"]
            for entry in state.people[pid]["inbox"]}


@pytest.mark.parametrize("dead_from", [None, "1915-06", "1916-02"])
def test_salma_tells_of_the_deportations_in_their_time(monkeypatch, dead_from):
    came = dated(ottoman_war(monkeypatch, "1917-12", dead_from=dead_from), SALMA)
    pages = [page for page in WITNESS if dead_from != "1915-06" or page != "post"]
    assert [one for one in came if one in WITNESS] == pages  # to a dead man goes no letter
    assert (came["road1"], came["road2"], came["road3"], came["road4"]) == (
        "1915-08", "1915-09", "1916-01", "1916-09")
    assert "any8" in came and "any6" not in came


def test_salma_tells_nothing_of_it_in_a_game_without_an_ottoman_war(monkeypatch):
    state = ottoman_war(monkeypatch, "1918-11", war_from="never")
    assert not any("see_realwar" in record_of(pid, one)
                   for pid in pair("ottoman") for one in sent(state, pid))


@pytest.mark.parametrize("war_from, pages", [
    ("1915-11", {"road1": "1915-12", "road2": "1916-01", "road3": "1916-02", "road4": "1916-09"}),
    ("1915-12", {"late": "1916-01", "road3": "1916-02", "road4": "1916-09"}),
    ("1916-03", {"late": "1916-04", "road3": "1916-05", "road4": "1916-09"}),
    ("1916-09", {"road4": "1916-10"}),
    ("1917-02", {})])
def test_what_salma_tells_if_the_war_begins_late(monkeypatch, war_from, pages):
    """The girl who prays in Armenian comes in any case, in one of her two versions."""
    came = dated(ottoman_war(monkeypatch, "1917-12", war_from=war_from), SALMA)
    assert {page: date for page, date in came.items() if page in {*WITNESS, "late"}} == pages
    assert ("any8" in came, "any6" in came) == ("road3" in pages, "road3" not in pages)


def test_a_damascus_lost_and_retaken_tells_of_it_afterwards(monkeypatch):
    state = ottoman_war(monkeypatch, "1916-01", held_until="1915-08")
    assert not {*WITNESS, "late"} & set(dated(state, SALMA))
    state.cities["damascus"].controller = "ottoman"
    for _ in range(3):
        close(state)
    assert {"late", "road3"} <= set(dated(state, SALMA))


def test_a_damascus_retaken_after_the_first_page_still_gets_the_second(monkeypatch):
    state = ottoman_war(monkeypatch, "1916-04", held_until="1915-09")
    assert set(WITNESS) & set(dated(state, SALMA)) == {"road1"}
    state.cities["damascus"].controller = "ottoman"
    while state.date <= "1916-08":
        close(state)
    came = dated(state, SALMA)
    assert came["road2"] == "1916-05" and "road3" in came and "late" not in came


def test_nothing_is_told_of_it_after_an_early_peace(monkeypatch):
    state = ottoman_war(monkeypatch, "1915-06")
    state.stop_fighting("ottoman", "russia")
    while state.date <= "1917-12":
        close(state)
    assert not any("see_realwar" in record_of(SALMA, one) for one in sent(state, SALMA))


def test_a_costly_battle_and_such_a_page_can_share_a_month(monkeypatch):
    state = ottoman_war(monkeypatch, "1915-07")
    battle(state, state.people["yusuf_nahhas"]["unit"], "russia_5")
    close(state)
    assert is_heavy(record_of("yusuf_nahhas", sent(state, "yusuf_nahhas")[-1]))
    assert sent(state, SALMA)[-1] == "salma_nahhas_road1"


def test_no_page_comes_out_of_a_damascus_in_other_hands(monkeypatch):
    came = dated(ottoman_war(monkeypatch, "1917-12", held_until="1915-10"), SALMA)
    assert [one for one in came if one in WITNESS] == ["road1", "road2"]


@pytest.mark.parametrize("army_at", ["damascus", "erzurum"])
@pytest.mark.parametrize("dead_from", [None, "1916-02"])
def test_nothing_light_stands_beside_such_a_page(monkeypatch, dead_from, army_at):
    """In the same month or the next, from either of the two."""
    state = ottoman_war(monkeypatch, "1918-11", dead_from=dead_from, army_at=army_at)
    assert ("yusuf_nahhas_pots" in sent(state, "yusuf_nahhas")) is (army_at == "erzurum")
    entries = [(entry["turn"], record_of(pid, entry["letter"])) for pid in pair("ottoman")
               for entry in state.people[pid]["inbox"] if entry["letter"] != "notice"]
    witness = {turn for turn, letter in entries if "see_realwar" in letter}
    assert witness
    for turn, letter in entries:
        if turn in witness or turn - 1 in witness:
            assert letter.get("fits_grave_months", True), letter["id"]


def test_whoever_can_tell_of_an_atrocity_has_all_letters_marked():
    for power in POWERS:
        texts = load_json(f"letters/{power}.json")["letters"]
        if any("see_realwar" in one for one in texts):
            for letter in texts:
                assert (type(letter.get("fits_grave_months")) is bool) != (
                    is_heavy(letter) or "bereaved" in letter["when"]), letter["id"]
                assert "see_realwar" not in letter or letter["fits_grave_months"], letter["id"]


@pytest.mark.parametrize("steps, holder, is_told", [
    (0, "ottoman", True), (1, "ottoman", True), (2, "ottoman", False), (0, "russia", False)])
def test_yusuf_tells_of_the_road_only_beside_an_ottoman_erzurum(
        monkeypatch, steps, holder, is_told):
    spare_everyone(monkeypatch)
    state = at_war("ottoman", "russia")
    state.date = "1915-05"
    erzurum = state.cities["erzurum"]
    state.units[state.people["yusuf_nahhas"]["unit"]].hex = next(
        place for place, tile in state.tiles.items() if tile.terrain != "."
        and letters.distance(place, erzurum.hex) == steps
        and nearest_city(state, place) is erzurum)
    erzurum.controller = holder
    for _ in range(2):
        close(state)
    assert "yusuf_nahhas_pots" not in sent(state, "yusuf_nahhas")  # May and June
    for _ in range(2):
        close(state)
    assert ("yusuf_nahhas_pots" in sent(state, "yusuf_nahhas")) is is_told


def test_the_players_card_says_what_is_invented(monkeypatch):
    received = {one["letter"]: one["reader_note"] for one in letters_received(
        ottoman_war(monkeypatch, "1916-09"))}
    assert "invented" in received["salma_nahhas_road3"]
    assert "invented" in received["salma_nahhas_road4"]
    assert "Araksi and her children are invented" in received["salma_nahhas_road2"]
    assert "pretext" in received["salma_nahhas_road1"]
    assert received["salma_nahhas_post"] is None


@pytest.mark.parametrize("pid", [person["id"] for person in people().values()
                                 if person["role"] == "soldier"])
def test_a_retreat_takes_no_river_and_no_trench_for_granted(pid):
    """Where the army was, and whether it had dug in, is not among the tags of a retreat."""
    for letter in letters_of(people()[pid]):
        if "retreating" in letter["when"] and "entrenched_long" not in letter["when"]:
            found = re.search(r"\b(river|the stream|bridge|trench|trenches|dugout)\b", letter["text"])
            assert not found, (letter["id"], found)


# The pointer to the real war


def delivered(country, enemy, date, monkeypatch):
    """What the country's people have been sent by the end of this month, as the player gets it."""
    spare_everyone(monkeypatch)
    state = at_war(country, enemy)
    state.date = date
    close(state)
    return state


def ottoman_august(date, country):
    """A stand-in for the data: one atrocity, that of August 1915."""
    return (date, country) == ("1915-08", "ottoman")


@pytest.mark.parametrize("country, enemy, date, pointer", [
    ("ottoman", "russia", "1915-08", "1915-08"),
    ("ottoman", "russia", "1914-12", None),
    ("britain", "germany", "1915-08", None),
])
def test_a_letter_from_a_month_with_an_atrocity_points_to_the_real_war(
        monkeypatch, country, enemy, date, pointer):
    monkeypatch.setattr(letters.realwar, "has_atrocity_concerning", ottoman_august)
    received = letters_received(delivered(country, enemy, date, monkeypatch))
    assert received and {one["see_realwar"] for one in received} == {pointer}


def test_the_pointer_is_stored_with_the_letter_and_survives_saving(monkeypatch):
    monkeypatch.setattr(letters.realwar, "has_atrocity_concerning", ottoman_august)
    state = delivered("ottoman", "russia", "1915-08", monkeypatch)
    # Whatever is written about the month later, a letter once delivered stays as it is.
    monkeypatch.setattr(letters.realwar, "has_atrocity_concerning", lambda date, country: False)
    again = GameState.from_dict(json.loads(json.dumps(state.to_dict())))
    assert {one["see_realwar"] for one in letters_received(again)} == {"1915-08"}


def test_a_letter_of_1914_from_a_german_soldier_points_to_the_real_august(monkeypatch):
    received = letters_received(delivered("germany", "france", "1914-08", monkeypatch))
    assert received and all(one["see_realwar"] == "1914-08" for one in received)


@pytest.mark.parametrize("country, enemy, date, pointer", [
    ("ottoman", "russia", "1915-08", "1915-08"),
    ("germany", "france", "1915-05", "1915-05"),  # the Lusitania
    ("italy", "austria", "1915-08", None),
])
def test_the_real_data_decide_which_letters_point_to_their_month(
        monkeypatch, country, enemy, date, pointer):
    received = letters_received(delivered(country, enemy, date, monkeypatch))
    assert received and {one["see_realwar"] for one in received} == {pointer}


def test_a_letter_from_an_older_save_has_the_pointer_of_its_record():
    """Before pointers were stored with a letter, the inbox had no such entry."""
    state = at_war("ottoman", "russia")
    state.date = "1917-10"
    letters._send(state, people()["salma_nahhas"], [], "salma_nahhas_any6", "letter", "A page has come.")
    [sent] = [one for one in state.people["salma_nahhas"]["inbox"]]
    del sent["see_realwar"]
    assert letters_received(state)[0]["see_realwar"] == "1915-08"


def test_a_pointer_set_by_hand_goes_before_the_months_own(monkeypatch):
    monkeypatch.setattr(letters.realwar, "has_atrocity_concerning", lambda date, country: True)
    state = at_war("ottoman", "russia")
    state.date = "1917-10"
    [salma] = [p for p in people().values() if p["id"] == "salma_nahhas"]
    letters._send(state, salma, [], "salma_nahhas_any6", "letter", "A page has come.")
    assert letters_received(state)[0]["see_realwar"] == "1915-08"


def test_an_official_notice_points_nowhere(monkeypatch):
    monkeypatch.setattr(letters.realwar, "has_atrocity_concerning", lambda date, country: True)
    state = at_war("germany", "france")
    letters._send_notice(state, people()[pair("germany")[0]], [])
    assert letters_received(state)[0]["see_realwar"] is None
