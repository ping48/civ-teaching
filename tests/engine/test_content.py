import copy

import pytest

from obc.engine import content
from obc.engine.content import ContentError, build_start_state, load_json
from obc.engine.hexgrid import neighbors, offset_to_axial


def test_map_shape_and_countries():
    s = build_start_state("russia", 1)
    assert len(s.tiles) == 50 * 36
    assert {c for c, v in s.countries.items() if v.playable} == {
        "germany", "austria", "ottoman", "france", "britain", "russia", "italy"}
    assert s.countries["russia"].controller == "human"
    assert s.countries["serbia"].controller == "rules"


def test_every_country_has_a_capital_on_its_own_land():
    s = build_start_state("germany", 1)
    for cid in s.countries:
        if cid == "usa":
            continue
        caps = [c for c in s.cities.values() if c.owner == cid and c.capital]
        assert len(caps) == 1 and s.tiles[caps[0].hex].owner == cid


def test_land_borders_match_1914():
    s = build_start_state("germany", 1)

    def touch(a, b):
        return any(s.tiles[h].owner == a and s.tiles.get(n) and s.tiles[n].owner == b
                   for h in s.tiles for n in neighbors(h))

    for a, b in [("germany", "france"), ("germany", "russia"), ("germany", "belgium"),
                 ("austria", "serbia"), ("austria", "russia"), ("austria", "italy"),
                 ("ottoman", "russia"), ("france", "italy")]:
        assert touch(a, b), (a, b)
    assert not touch("germany", "serbia") and not touch("france", "austria")
    assert not touch("britain", "france") and not touch("britain", "belgium")


def test_start_units_are_one_per_hex_on_own_land():
    s = build_start_state("germany", 1)
    hexes = [u.hex for u in s.units.values()]
    assert len(hexes) == len(set(hexes))
    assert all(s.tiles[u.hex].owner == u.owner for u in s.units.values())


def test_unknown_player_rejected():
    with pytest.raises(ContentError):
        build_start_state("belgium", 1)
    with pytest.raises(ContentError):
        build_start_state("atlantis", 1)


def test_start_is_july_1914_with_everyone_at_peace():
    s = build_start_state("italy", 1)
    assert (s.phase, s.date, s.ending, s.player) == ("crisis", "1914-07", None, "italy")
    assert {v.controller for c, v in s.countries.items() if v.playable and c != "italy"} == {"bot"}
    assert not any(v.at_war_with or v.belligerent for v in s.countries.values())
    assert set(s.countries["serbia"].trust) == set(s.countries) - {"serbia"}


def test_fragile_empires_start_less_stable():
    s = build_start_state("germany", 1)
    fragile = {"russia", "austria", "ottoman"}
    others = min(v.stability for c, v in s.countries.items() if c not in fragile)
    assert all(s.countries[c].stability <= others - 15 for c in fragile)


def test_start_army_counts():
    s = build_start_state("germany", 1)
    count = {c: sum(u.owner == c for u in s.units.values()) for c in s.countries}
    assert count == {"germany": 8, "france": 5, "russia": 6, "austria": 6, "britain": 1,
                     "italy": 4, "ottoman": 4, "serbia": 3, "belgium": 1, "bulgaria": 3,
                     "romania": 3, "greece": 2, "usa": 0}


def test_an_army_may_start_below_full_strength():
    """The Belgian field army and the British Expeditionary Force were small."""
    s = build_start_state("germany", 1)
    assert 0 < s.units["belgium_1"].strength < s.units["germany_1"].strength == 100


def test_neutral_land_is_owned_but_is_not_a_country():
    s = build_start_state("germany", 1)
    assert any(t.owner == "neutral" for t in s.tiles.values())
    assert "neutral" not in s.countries


def test_content_files_carry_review_and_sources():
    for name in ("countries", "cities", "units", "start_units"):
        data = load_json(f"{name}.json")
        assert data["review"] in ("unreviewed", "checked") and data["sources"], name


def test_games_do_not_share_state():
    a = build_start_state("germany", 1)
    a.countries["germany"].allies.clear()
    a.cities["berlin"].queue.append("army")
    b = build_start_state("germany", 1)
    assert b.countries["germany"].allies and not b.cities["berlin"].queue


def _city(data, cid):
    return next(c for c in data["cities.json"]["cities"] if c["id"] == cid)


def _tech(data, tid):
    return next(t for t in data["research.json"]["technologies"] if t["id"] == tid)


def _decision(data, did):
    return next(d for d in data["decisions.json"]["decisions"] if d["id"] == did)


def _swap_char(data, name, col, row, char):
    line = data[name][row]
    data[name][row] = line[:col] + char + line[col + 1:]


def _crisis(data):
    return data["crisis.json"]["steps"][0]


@pytest.mark.parametrize("message, damage", [
    ("36 lines", lambda d: d["map.txt"].pop()),
    ("50 characters", lambda d: d["map.txt"].__setitem__(3, "p" * 49)),
    ("unknown terrain", lambda d: _swap_char(d, "map.txt", 18, 9, "x")),
    ("unknown owner letter", lambda d: _swap_char(d, "map_owners.txt", 18, 9, "?")),
    ("sea", lambda d: _swap_char(d, "map_owners.txt", 0, 0, "G")),
    ("berlin", lambda d: _city(d, "berlin").update(owner="france")),
    ("berlin", lambda d: _city(d, "berlin").update(col=99)),
    ("berlin", lambda d: _city(d, "berlin").update(port=True)),
    ("dresden", lambda d: _city(d, "dresden").update(col=18, row=9)),
    ("duplicate city id", lambda d: _city(d, "dresden").update(id="berlin")),
    ("one capital", lambda d: _city(d, "berlin").update(capital=False)),
    ("allies", lambda d: d["countries.json"]["countries"]["germany"].update(allies=["narnia"])),
    ("allies", lambda d: d["countries.json"]["countries"]["germany"].update(allies=["france"])),
    ("unknown kind", lambda d: d["start_units.json"]["units"][0].update(kind="tank")),
    ("strength must be", lambda d: d["start_units.json"]["units"][0].update(strength=0)),
    ("strength must be", lambda d: d["start_units.json"]["units"][0].update(strength=101)),
    ("strength must be", lambda d: d["start_units.json"]["units"][0].update(strength="50")),
    ("own land", lambda d: d["start_units.json"]["units"][0].update(col=0, row=0)),
    ("known country", lambda d: d["start_units.json"]["units"][0].update(owner="narnia")),
    ("known country", lambda d: d["start_units.json"]["units"][0].update(owner="neutral", col=2, row=20)),
    ("already holds", lambda d: d["start_units.json"]["units"].append(
        d["start_units.json"]["units"][0] | {"id": "extra"})),
    ("duplicate unit id", lambda d: d["start_units.json"]["units"].append(
        d["start_units.json"]["units"][0])),
    # malformed entries: the message names the file and the entry
    ("countries.json.*germany.*will is missing",
     lambda d: d["countries.json"]["countries"]["germany"].pop("will")),
    ("countries.json.*germany.*allies", lambda d: d["countries.json"]["countries"]["germany"].update(allies=[[]])),
    ("countries.json.*germany.*object", lambda d: d["countries.json"]["countries"].update(germany=7)),
    ("cities.json.*berlin.*industry.*int", lambda d: _city(d, "berlin").update(industry="6")),
    ("cities.json.*berlin.*col.*int", lambda d: _city(d, "berlin").update(col=True)),
    ("cities.json.*entry 1: id is missing", lambda d: d["cities.json"]["cities"][0].pop("id")),
    ("units.json.*army.*moves is missing", lambda d: d["units.json"]["kinds"]["army"].pop("moves")),
    ("start_units.json.*germany_1.*owner.*str",
     lambda d: d["start_units.json"]["units"][0].update(owner=None)),
    ("units.json.*army.*cost", lambda d: d["rules.json"]["economy"]["costs"].pop("army")),
    ("buildings.json.*factory.*name is missing",
     lambda d: d["buildings.json"]["buildings"]["factory"].pop("name")),
    ("buildings.json.*fortress.*cost", lambda d: d["rules.json"]["economy"]["costs"].pop("fortress")),
    ("research.json.*tanks.*cost.*int", lambda d: _tech(d, "tanks").update(cost="30")),
    ("research.json.*tanks.*blurb is missing", lambda d: _tech(d, "tanks").pop("blurb")),
    ("research.json.*duplicate.*tanks", lambda d: _tech(d, "gas_masks").update(id="tanks")),
    ("research.json.*tanks.*zeppelins", lambda d: _tech(d, "tanks").update(requires=["zeppelins"])),
    ("research.json.*heavy_artillery.*itself",
     lambda d: _tech(d, "heavy_artillery").update(requires=["tanks"])),
    ("research.json.*tanks.*earliest", lambda d: _tech(d, "tanks").update(earliest="Sept 1916")),
    ("research.json.*tanks.*luck", lambda d: _tech(d, "tanks").update(effects={"luck": 1})),
    ("research.json.*tanks.*industry_bonus.*number",
     lambda d: _tech(d, "tanks").update(effects={"industry_bonus": "much"})),
    ("research.json.*tanks.*zeppelin",
     lambda d: _tech(d, "tanks").update(effects={"unlock_unit": "zeppelin"})),
    ("countries.json.*germany.*policies must be",
     lambda d: d["countries.json"]["countries"]["germany"]["policies"].pop("submarines")),
    ("countries.json.*france.*rationing cannot be severe",
     lambda d: d["countries.json"]["countries"]["france"]["policies"].update(rationing="severe")),
    ("countries.json.*france.*population",
     lambda d: d["countries.json"]["countries"]["france"].update(population_thousands=0)),
    ("decisions.json.*russia_vodka.*sources is missing",
     lambda d: _decision(d, "russia_vodka").pop("sources")),
    ("decisions.json.*russia_vodka.*sources are missing",
     lambda d: _decision(d, "russia_vodka").update(sources=[])),
    ("decisions.json.*russia_vodka.*review", lambda d: _decision(d, "russia_vodka").update(review="yes")),
    ("decisions.json.*russia_land.*duplicate", lambda d: _decision(d, "russia_vodka").update(id="russia_land")),
    ("decisions.json.*russia_vodka.*narnia", lambda d: _decision(d, "russia_vodka").update(country="narnia")),
    ("decisions.json.*russia_vodka.*months", lambda d: _decision(d, "russia_vodka").update(until="1914-07")),
    ("decisions.json.*russia_vodka.*default", lambda d: _decision(d, "russia_vodka").update(default="x")),
    ("decisions.json.*russia_vodka.*historical",
     lambda d: _decision(d, "russia_vodka")["options"][0].pop("historical")),
    ("decisions.json.*russia_vodka.*condition weather",
     lambda d: _decision(d, "russia_vodka").update(condition={"weather": "cold"})),
    ("decisions.json.*russia_vodka.*unknown country narnia",
     lambda d: _decision(d, "russia_vodka").update(condition={"at_war_with": "narnia"})),
    ("decisions.json.*russia_vodka.*city of russia",
     lambda d: _decision(d, "russia_vodka").update(condition={"city_lost": "berlin"})),
    ("decisions.json.*russia_vodka.*ban.*effect luck",
     lambda d: _decision(d, "russia_vodka")["options"][0].update(effects={"luck": 1})),
    ("decisions.json.*russia_vodka.*ban.*will.*number",
     lambda d: _decision(d, "russia_vodka")["options"][0].update(effects={"will": "up"})),
    ("decisions.json.*russia_vodka.*ban.*no policy blockade",
     lambda d: _decision(d, "russia_vodka")["options"][0].update(effects={"set_policy": {"blockade": "on"}})),
    ("decisions.json.*russia_vodka.*ban.*trust",
     lambda d: _decision(d, "russia_vodka")["options"][0].update(effects={"trust": {"narnia": 1}})),
    ("crisis.json.*blank_cheque.*every great power",
     lambda d: _crisis(d)["options"].pop("italy")),
    ("crisis.json.*blank_cheque, germany.*historical",
     lambda d: _crisis(d)["options"]["germany"][0].pop("historical")),
    ("crisis.json.*blank_cheque, germany.*2 to 4",
     lambda d: _crisis(d)["options"].update(germany=_crisis(d)["options"]["germany"][:1])),
    ("crisis.json.*full_support.*effect luck",
     lambda d: _crisis(d)["options"]["germany"][0]["effects"].update(luck=1)),
    ("crisis.json.*full_support.*sources",
     lambda d: _crisis(d)["options"]["germany"][0].update(sources=[])),
    ("crisis.json.*treaty_only.*restraint must cost",
     lambda d: _crisis(d)["options"]["germany"][1]["effects"].update(stability=0)),
    ("crisis.json.*full_support.*honour",
     lambda d: _crisis(d)["options"]["germany"][0]["effects"].update(honour=True)),
    ("crisis.json.*declarations, austria, with_germany.*declaration",
     lambda d: d["crisis.json"]["steps"][-1]["options"]["austria"][0]["effects"]["declare"][0]
     .update(when={"at_war": ["germany"]})),
    ("rules.json.*neighbours.*mutual",
     lambda d: d["rules.json"]["crisis"]["neighbours"]["russia"].remove("ottoman")),
    ("outcomes.json.*each great power", lambda d: d["outcomes.json"]["countries"].pop("italy")),
    ("outcomes.json.*italy.*military_range",
     lambda d: d["outcomes.json"]["countries"]["italy"].update(military_dead=1)),
    ("outcomes.json.*italy.*civilian_range",
     lambda d: d["outcomes.json"]["countries"]["italy"].update(civilian_range=[1])),
    ("outcomes.json.*italy.*hunger_range",
     lambda d: d["outcomes.json"]["countries"]["italy"].update(hunger_range=["few", "many"])),
    ("outcomes.json.*italy.*its own cities",
     lambda d: d["outcomes.json"]["countries"]["italy"].update(cities_lost=["berlin"])),
])
def test_broken_content_is_rejected(monkeypatch, message, damage):
    data = {n: copy.deepcopy(load_json(n)) for n in
            ("rules.json", "countries.json", "cities.json", "units.json", "start_units.json",
             "buildings.json", "research.json", "decisions.json", "minors.json",
             "crisis.json", "outcomes.json")}
    data |= {n: list(content.load_lines(n)) for n in ("map.txt", "map_owners.txt")}
    damage(data)
    monkeypatch.setattr(content, "load_json", data.__getitem__)
    monkeypatch.setattr(content, "load_lines", data.__getitem__)
    monkeypatch.setattr(content, "load_rules", lambda: content.Rules(data["rules.json"]))
    with pytest.raises(ContentError, match=message):
        build_start_state("germany", 1)


def test_disputed_cities_have_their_1914_owners():
    """Spot checks: who held what in July 1914, and that the Channel is there."""
    s = build_start_state("germany", 1)
    for cid, owner in {"strasbourg": "germany", "posen": "germany", "warsaw": "russia",
                       "lemberg": "austria", "trieste": "austria", "sarajevo": "austria",
                       "uskub": "serbia", "salonika": "greece", "kars": "russia",
                       "adrianople": "ottoman", "baghdad": "ottoman", "dublin": "britain"}.items():
        assert s.cities[cid].owner == owner
    assert s.tiles[offset_to_axial(25, 5)].owner == "germany"  # Memel
    sarajevo = s.cities["sarajevo"]
    assert not sarajevo.port
    assert all(s.tiles[n].terrain != "." for n in neighbors(sarajevo.hex))  # Dalmatia lies between
    assert s.tiles[offset_to_axial(9, 10)].terrain == "."  # the Strait of Dover


@pytest.mark.parametrize("did", ["italy_unready_army", "italy_article_seven",
                                 "italy_message_to_london", "italy_two_offers", "ottoman_straits"])
def test_what_a_neutral_government_really_did_had_its_price_at_home(did):
    entry = _decision({"decisions.json": load_json("decisions.json")}, did)
    home = {"will", "stability", "munitions", "food", "army_morale", "manpower"}
    real = next(o for o in entry["options"] if o.get("historical"))
    at_home = {key: value for key, value in real["effects"].items() if key in home}
    if "secret" in real["label"]:  # nobody at home is told
        assert not at_home
    else:
        assert min(at_home.values()) < 0
    # Staying out is never made to look worse for people at home than the road to war.
    if entry["country"] == "italy":
        others = [o["effects"].get("will", 0) for o in entry["options"] if not o.get("historical")]
        assert max(others) >= real["effects"].get("will", 0) <= 0
    # The game may have gone another way: no decision can take this war for granted.
    assert "at war with Serbia" not in entry["text"]
