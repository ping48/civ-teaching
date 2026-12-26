"""The texts on what really happened, and the comparison of a game with them."""

import json

import pytest

from obc.bots.script import SIDES
from obc.engine import realwar
from obc.engine.content import DATA_DIR, load_json
from obc.engine.letters import letters_of, people
from obc.engine.state import GameState
from obc.engine.turn import new_game
from tests.helpers import war_start
from tools.replay_report import august_1914, great_powers

POWERS = set(great_powers())
STEPS = [step["id"] for step in load_json("crisis.json")["steps"]]
MONTHS = realwar.months()
WRITTEN = [date for date in MONTHS if (DATA_DIR / "realwar" / f"{date}.json").exists()]
PROLOGUE = load_json("realwar/prologue.json")
ENDING = load_json("realwar/ending.json")
FILES = {"prologue": PROLOGUE, "ending": ENDING,
         **{date: load_json(f"realwar/{date}.json") for date in WRITTEN}}
COUNTRIES = load_json("countries.json")["countries"]
CITIES = {city["id"]: city for city in load_json("cities.json")["cities"]}
WITH_FACTS = ["prologue", *WRITTEN]


def sentences(text: str) -> int:
    """How many sentences, by a full stop, question mark or bracket before a capital."""
    for abbreviation in ("U.S.", "a.m.", "p.m.", "St."):
        text = text.replace(abbreviation, abbreviation.replace(".", ""))
    ends = [i for i, letter in enumerate(text) if letter in ".?!"
            and (i + 1 == len(text) or text[i + 1] == " ")]
    return len(ends)


# The texts


def test_every_month_and_prologue_present_with_all_seven_countries():
    assert len(MONTHS) == 52
    assert set(PROLOGUE["steps"]) == set(STEPS)
    for step in PROLOGUE["steps"].values():
        assert set(step["by_country"]) == POWERS
    assert set(ENDING["war"]["by_country"]) == POWERS
    assert [date for date in MONTHS if date not in WRITTEN] == [], "months without an account"
    for date in MONTHS:
        assert set(FILES[date]["by_country"]) == POWERS, date
        assert FILES[date]["date"] == date


def test_what_is_written_has_no_gaps():
    assert WRITTEN == MONTHS[:len(WRITTEN)]


@pytest.mark.parametrize("date", WRITTEN)
def test_text_lengths_and_review_fields(date):
    entry = FILES[date]
    assert 2 <= sentences(entry["general"]["summary"]) <= 3, entry["general"]["summary"]
    assert 3 <= sentences(entry["general"]["why"]) <= 6, entry["general"]["why"]
    for country, text in entry["by_country"].items():
        assert set(text) == {"summary", "why"}
        assert 1 <= sentences(text["summary"]) <= 2, (country, text["summary"])
        assert 1 <= sentences(text["why"]) <= 5, (country, text["why"])
    for note in entry["atrocity_notes"]:
        assert note["told_in"] in POWERS | {"general"} and note["text"].endswith(".")
        assert note["countries"] and set(note["countries"]) <= set(COUNTRIES)


@pytest.mark.parametrize("name", FILES)
def test_every_file_is_reviewed_or_says_that_it_is_not_and_has_sources(name):
    assert FILES[name]["review"] in ("unreviewed", "checked")
    assert len(FILES[name]["sources"]) >= 2
    for source in FILES[name]["sources"]:
        assert set(source) == {"title", "url", "seen", "for"}
        assert source["seen"] in ("page read", "passages read", "search summary only")
        assert source["title"] and source["for"] and source["url"].startswith("https://")


@pytest.mark.parametrize("name", WITH_FACTS)
def test_facts_reference_real_ids(name):
    facts = FILES[name]["facts"]
    for key in ("belligerents", "truces", "governments_fallen"):
        assert set(facts[key]) <= set(COUNTRIES) and len(set(facts[key])) == len(facts[key])
    assert set(facts["controllers"]) == set(PROLOGUE["facts"]["controllers"]) <= set(CITIES)
    assert len(facts["controllers"]) >= 25
    assert set(facts["controllers"].values()) <= {*COUNTRIES, None}
    assert facts["us_at_war"] == ("usa" in facts["belligerents"])
    for key, reason in FILES[name]["because"].items():
        kind, about = key.split(":")
        assert about in (CITIES if kind == "city" else COUNTRIES)
        assert kind in ("city", "war", "fighting", "government")
        assert not reason.endswith(".") and not reason.startswith("because")


def test_a_change_in_the_facts_comes_with_its_reason():
    def standing(facts):
        return ({f"war:{c}": c in facts["belligerents"] for c in COUNTRIES}
                | {f"government:{c}": c in facts["governments_fallen"] for c in POWERS}
                | {f"city:{c}": holder for c, holder in facts["controllers"].items()})

    for before, after in zip(WITH_FACTS, WITH_FACTS[1:]):
        was, now = standing(FILES[before]["facts"]), standing(FILES[after]["facts"])
        changed = {key for key in now if now[key] not in (was[key], None)}
        assert changed <= set(FILES[after]["because"]), after


def test_there_is_always_a_reason_why_a_city_was_held():
    given = set()
    for name in WITH_FACTS:
        given |= set(FILES[name]["because"])
        held = {f"city:{c}" for c, holder in FILES[name]["facts"]["controllers"].items() if holder}
        assert held <= given, name


def test_facts_agree_with_scripts():
    """A country whose script joins the war in a month is in it from that month on."""
    for country in POWERS:
        months = load_json(f"scripts/{country}.json")["months"]
        for date, intents in months.items():
            for intent in intents:
                if intent["kind"] == "join_war" and date in WRITTEN:
                    assert country in FILES[date]["facts"]["belligerents"], (country, date)
                    earlier = WRITTEN[:WRITTEN.index(date)]
                    assert intent["side"] in SIDES
                    if date == min(d for d, i in months.items()
                                   if any(x["kind"] == "join_war" for x in i)):
                        assert not any(country in FILES[d]["facts"]["belligerents"]
                                       for d in earlier), (country, date)


def test_atrocity_terms_absent_from_decisions_scripts_and_rules():
    # Letters are another matter, and outcomes.json is real history: the ending shows it
    # as what happened in the real war.
    files = [path for path in DATA_DIR.rglob("*.json")
             if path.parent.name not in ("realwar", "letters") and path.name != "outcomes.json"]
    assert {"decisions.json", "rules.json", "crisis.json", "russia.json"} <= {p.name for p in files}
    for path in files:
        text = path.read_text(encoding="utf-8").lower()
        for word in ("genocide", "massacre", "deportation"):
            assert word not in text, (path.name, word)


def test_no_letter_points_to_a_month_after_its_own():
    """That would tell the player what is still to come."""
    for person in people().values():
        for letter in letters_of(person):
            if letter.get("see_realwar"):
                assert MONTHS[0] <= letter["see_realwar"] <= letter["earliest"], letter["id"]


# What a reader is given


def test_a_reader_gets_the_world_and_the_own_country():
    entry = FILES["1914-08"]
    account = realwar.realwar_for("1914-08", "france")
    assert account["label"] == "August 1914"
    assert account["general"] == entry["general"] and account["yours"] == entry["by_country"]["france"]


def test_an_atrocity_told_in_another_countrys_text_is_noted_for_everyone_else(monkeypatch):
    notes = [{"told_in": "general", "text": "A."}, {"told_in": "germany", "text": "B."}]
    monkeypatch.setattr(realwar, "_month", lambda date: FILES["1914-08"] | {"atrocity_notes": notes})
    assert realwar.realwar_for("1914-08", "germany")["atrocity_notes"] == []
    assert realwar.realwar_for("1914-08", "france")["atrocity_notes"] == ["B."]


def test_whom_an_atrocity_concerns_is_said_in_the_data():
    assert realwar.has_atrocity_concerning("1914-08", "germany")
    assert not realwar.has_atrocity_concerning("1914-08", "italy")
    assert not realwar.has_atrocity_concerning("1919-01", "germany")


def test_a_month_without_an_account_says_so():
    assert realwar.realwar_for("1919-01", "france") == {
        "label": "January 1919", "general": None, "yours": None, "atrocity_notes": []}


def test_the_prologue_never_tells_ahead_of_its_step():
    """The step's own text is what had happened before it."""
    state = new_game("austria", 1)
    assert realwar.prologue_for(state, "austria")["general"] == PROLOGUE["steps"][STEPS[0]]["general"]
    state.crisis["step"] = 1
    before = realwar.prologue_for(state, "austria")
    assert "ultimatum" not in json.dumps(before)  # which is the choice about to be made


def test_the_ending_tells_how_the_war_ended_or_how_it_had_begun():
    state = war_start("italy", 1)
    state.phase, state.ending = "ended", "armistice_1918"
    assert realwar.ending_for(state, "italy")["yours"] == ENDING["war"]["by_country"]["italy"]
    state.ending = "peace_1914"
    peace = realwar.ending_for(state, "italy")
    assert peace["yours"] is None and "1914" in peace["general"]["summary"]


# Where the game differs


def as_it_was(date: str, player: str = "germany") -> GameState:
    """A game in which, as this month begins, everything stands as it really did."""
    state = august_1914(1)
    state.player, state.date = player, date
    before = MONTHS.index(date)
    facts = (FILES[MONTHS[before - 1]] if before else PROLOGUE)["facts"]
    central = {"germany", "austria", "ottoman", "bulgaria"}
    for cid, nation in state.countries.items():
        nation.belligerent = cid in facts["belligerents"] and cid not in facts["truces"]
        nation.has_fought = cid in facts["belligerents"] or cid in facts["truces"]
        nation.at_war_with = {c for c in facts["belligerents"]
                              if nation.belligerent and (c in central) != (cid in central)}
        nation.government = "successor" if cid in facts["governments_fallen"] else "original"
    for cid, holder in facts["controllers"].items():
        state.cities[cid].controller = holder
    return state


def needs(date: str):
    """Skip only while the accounts up to this month are still being written; that they
    are missing is what the test of completeness is for."""
    return pytest.mark.skipif(date not in WRITTEN, reason=f"nothing written for {date} yet")


def test_no_divergence_reported_for_a_historical_replay_state_on_belligerents():
    for player in sorted(POWERS):
        for date in WRITTEN:
            assert realwar.divergences(as_it_was(date, player), player) == [], date
    assert realwar.divergences(august_1914(1), "france") == []


@needs("1916-01")
def test_divergence_reported_when_italy_still_neutral_in_1916():
    state = as_it_was("1916-01")
    italy = state.countries["italy"]
    italy.belligerent = italy.has_fought = False
    italy.at_war_with = set()
    [text] = realwar.divergences(state, "germany")
    assert text.startswith("In your game Italy is still neutral. In reality it entered the war in "
                           "May 1915, because ")


def test_a_country_already_in_the_war_or_already_out_of_it_is_reported():
    state = as_it_was("1914-09")
    state.countries["italy"].belligerent = state.countries["italy"].has_fought = True
    state.countries["italy"].at_war_with = {"france"}
    state.countries["britain"].belligerent = False
    britain, italy = realwar.divergences(state, "britain")
    assert britain.startswith("In your game Britain has stopped fighting. In reality it was still "
                              "in the war at the end of August 1914, because ")
    assert italy.startswith("In your game Italy is already in the war. In reality it was still "
                            "neutral at the end of August 1914, because ")


def test_fighting_ones_real_allies_is_reported():
    state = as_it_was("1914-09")
    state.countries["russia"].at_war_with = {"france", "britain"}
    [text] = realwar.divergences(state, "france")
    assert text.startswith("In your game Russia is at war with Britain and France. In reality they "
                           "were on the same side, because ")


def test_a_government_that_fell_is_reported():
    state = as_it_was("1914-09")
    state.countries["russia"].government = "successor"
    [text] = realwar.divergences(state, "france")
    assert "revolution has overthrown the government of Russia" in text and ", because " in text


def test_a_city_counts_only_if_the_other_side_holds_it():
    state = as_it_was("1914-09")
    state.cities["paris"].controller = "germany"
    state.cities["warsaw"].controller = "austria"
    assert [text.split(" is ")[0] for text in realwar.divergences(state, "russia")] == [
        "In your game Warsaw", "In your game Paris"]  # the reader's own first
    state.cities["paris"].controller = "britain"
    assert len(realwar.divergences(state, "russia")) == 1


def test_wars_come_first_and_three_is_the_most():
    state = as_it_was("1914-09")
    for city in ("paris", "calais", "warsaw", "vilna"):
        state.cities[city].controller = "germany"
    state.countries["russia"].belligerent = False
    texts = realwar.divergences(state, "france")
    assert len(texts) == 3 and "Russia has stopped" in texts[0]
    assert not any(word in text for text in texts for word in ("should", "better", "worse"))


def test_a_game_is_compared_with_the_month_that_is_over():
    """Italy enters during May 1915: that it is neutral as the month begins is no difference."""
    state = as_it_was("1914-10")
    assert realwar.divergences(state, "germany") == []
    state.cities["lemberg"].controller = "austria"  # lost in September
    [text] = realwar.divergences(state, "germany")
    assert "since September 1914, because " in text
    state.phase, state.ending = "ended", "player_stopped"
    if "1914-10" in WRITTEN:  # the Ottoman Empire came in at the end of October
        assert any("Ottoman Empire is still neutral" in t for t in realwar.divergences(state, "italy"))


def test_the_first_month_is_compared_with_the_beginning_of_the_war():
    state = as_it_was("1914-08")
    ottoman = state.countries["ottoman"]
    ottoman.belligerent = ottoman.has_fought = True
    ottoman.at_war_with = {"russia"}
    [text] = realwar.divergences(state, "ottoman")
    assert "In reality it was still neutral when the war began, because " in text


def test_a_peace_of_1914_is_not_compared_with_the_war():
    state = as_it_was("1914-08")
    state.phase, state.ending = "ended", "peace_1914"
    assert realwar.divergences(state, "france") == []
    assert realwar.divergences(new_game("france", 1), "france") == []


def test_nothing_is_compared_with_what_is_not_written(monkeypatch):
    state = as_it_was("1914-09")
    state.cities["paris"].controller = "germany"
    monkeypatch.setattr(realwar, "_written", lambda: frozenset())
    assert realwar.divergences(state, "france") == []
