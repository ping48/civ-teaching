# Over by Christmas (single-player WW1 POC) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A single-player, browser-played, hex-map WW1 strategy game served from a local Python server, in which the player runs one of seven powers from the July Crisis to November 1918 against scripted computer powers, with letters, a real-history panel each month and a hidden end judgement.

**Architecture:** A pure Python rules engine (`obc.engine`) mutates a `GameState` through one entry point for in-turn actions and one for ending the month; computer powers (`obc.bots`) produce the same actions a human does, from per-nation historical scripts. A FastAPI server keeps one `GameState` per saved game in SQLite and exposes a fog-of-war view; a plain-JavaScript canvas client draws it. All history and balance lives in JSON under `obc/data/`.

**Tech Stack:** Python 3.11+ (machine has 3.14), FastAPI, uvicorn, pytest, httpx (test client), stdlib `sqlite3`, `json`, `dataclasses`, `random`. Browser: ES modules, Canvas 2D, no build step, no framework.

**Spec:** `docs/superpowers/specs/2026-12-24-ww1-history-game-design.md`

## Global Constraints

- All player-facing text in English.
- Runs on localhost only: `python -m obc` starts uvicorn on `127.0.0.1:8000`. No nginx, no accounts.
- No JavaScript build step, bundler, or framework. No language model at runtime.
- Human and computer powers act only through `apply_action` with the same action types.
- Same seed + same actions = same result. All chance goes through `GameState.rng()`.
- No score, rank or victory condition is shown before the ending screen.
- Real history is always labelled "In the real war" and styled differently from game events.
- Atrocities appear only in real-war text, never as an action, decision option or rule.
- Followed people are labelled composites; real quotations carry a source.
- Every content item (real-war text, letter, outcome figure, decision) has `"review": "unreviewed" | "checked"` and `"sources": [...]`.
- Original names, art and text. Nothing copied from any existing game.
- Content fit for ages 14–18: honest about cost, no gore.
- Balance numbers live in `obc/data/rules.json`, never as literals in engine code.

## Departures from the spec's wording (decided here)

- Turns are Civilization-style and sequential: the player acts with immediate results, presses End Turn, then each other country acts in a fixed order, then the month closes. The spec's "state + every power's orders → next state" is met by `apply_action` + `end_turn`.
- The war at sea is abstract: blockade and submarine *policies* and a US-entry track. No ships on the map. Armies cross sea only port-to-port between friendly ports.
- A unit is a field army; one unit per hex.

## Stage gate (owner's instruction, applies at the end of every stage)

Each stage ends with a gate task. It is not optional and is done before the next stage starts:

- [ ] Run `pytest -q`. All pass.
- [ ] Read the whole stage diff (`git diff <stage-start>..HEAD`).
- [ ] Cut slop: dead code, unused fields in dataclasses or JSON, options nothing reads, duplicated helpers, comments that restate code, filler sentences in content.
- [ ] Re-run `pytest -q`; for stages 5–7 also start the server and exercise the stage's feature by hand in the browser.
- [ ] Commit `stage N gate: <what was cut>` and tell the owner what was cut and what was verified.

## Review Focus

1. **A stale or illegal action arrives from the browser** (unit already moved, wrong owner, double End Turn): the server answers 400 with a readable reason and the state is unchanged. → Task 3, Task 17.
2. **The script names something that no longer exists** (a destroyed unit, a captured city, a war that never started): the bot skips that intent and still returns legal actions; it never raises. → Task 14.
3. **The player's nation is gutted** (capital taken, no units, zero manpower, government fallen): the game keeps running to its end and the judgement still renders. → Task 12.
4. **A followed soldier's unit is destroyed, or the home town is captured**: the person is marked dead or silenced, no further letters arrive, nothing dangles. → Task 23.
5. **Save and resume at any point** (mid-crisis, mid-turn with a pending decision or proposal): the reloaded game is identical and the next result is the same as without the reload. → Task 2, Task 17.

## File Structure

```
pyproject.toml              deps, pytest config
README.md                   how to run and play
obc/__main__.py             starts uvicorn
obc/engine/hexgrid.py       axial hex maths, neighbours, distance, pathfinding
obc/engine/state.py         dataclasses + to_dict/from_dict + rng
obc/engine/content.py       load and validate obc/data, build the 1914 start state
obc/engine/actions.py       action dataclasses, parse, apply_action dispatch
obc/engine/movement.py      move, entrench, sea move, control, supply
obc/engine/fog.py           what a country can see; view_for
obc/engine/combat.py        attacks
obc/engine/economy.py       industry, queues, munitions, food, manpower
obc/engine/research.py      research tree
obc/engine/homefront.py     will, army morale, stability, unrest, revolution, policies, decisions
obc/engine/naval.py         blockade, submarines, US entry
obc/engine/diplomacy.py     alliances, war, proposals, peace, trust
obc/engine/minors.py        fixed rules for non-playable countries
obc/engine/crisis.py        July prologue
obc/engine/turn.py          new_game, end_turn, game end
obc/engine/judgement.py     the hidden verdict
obc/engine/letters.py       choose letters for followed people
obc/engine/realwar.py       real-history text and divergence notes
obc/bots/script.py          historical intents → actions
obc/bots/bot.py             take a turn; answer proposals and crisis steps
obc/server/store.py         SQLite save/load
obc/server/app.py           FastAPI routes, static files
obc/web/index.html, style.css
obc/web/js/api.js, hex.js, map.js, panels.js, crisis.js, ending.js, main.js
obc/data/rules.json, map.txt, map_owners.txt, cities.json, countries.json,
         units.json, buildings.json, start_units.json, research.json,
         crisis.json, decisions.json, minors.json, outcomes.json,
         people.json, scripts/<country>.json, letters/<country>.json,
         realwar/<YYYY-MM>.json, realwar/prologue.json
tests/                      mirrors obc/, plus tests/test_history_replay.py
```

Country ids, used everywhere: playable `germany, austria, ottoman, france, britain, russia, italy`; rule-run `serbia, belgium, bulgaria, romania, greece, usa`.

---

# Stage 1 — Map, state, movement

### Task 1: Project scaffold and hex maths

**Files:** Create `pyproject.toml`, `obc/__init__.py`, `obc/engine/__init__.py`, `obc/engine/hexgrid.py`, `tests/engine/test_hexgrid.py`, `.gitignore`

**Interfaces — Produces:**
```python
Hex = tuple[int, int]                      # axial (q, r), pointy-top
def neighbors(h: Hex) -> list[Hex]         # 6, fixed order E, NE, NW, W, SW, SE
def distance(a: Hex, b: Hex) -> int
def offset_to_axial(col: int, row: int) -> Hex   # odd-r offset, as used in map.txt
def axial_to_offset(h: Hex) -> tuple[int, int]
def find_path(start: Hex, goal: Hex, cost: Callable[[Hex, Hex], float | None]) -> list[Hex] | None
    # A*; cost returns None for impassable; result excludes start, includes goal
```

- [ ] **Step 1:** `git init`; create venv; `pyproject.toml` with deps `fastapi`, `uvicorn`, dev `pytest`, `httpx`; `pip install -e ".[dev]"`. `.gitignore`: `.venv/`, `__pycache__/`, `saves.db`.
- [ ] **Step 2: Failing tests**
```python
def test_distance_and_neighbors():
    assert distance((0, 0), (3, -1)) == 3
    assert len(set(neighbors((2, 2)))) == 6
    assert all(distance((2, 2), n) == 1 for n in neighbors((2, 2)))
def test_offset_round_trip():
    for col in range(6):
        for row in range(6):
            assert axial_to_offset(offset_to_axial(col, row)) == (col, row)
def test_path_avoids_impassable():
    wall = {(1, 0), (1, -1), (0, 1)}
    cost = lambda a, b: None if b in wall else 1
    path = find_path((0, 0), (2, 0), cost)
    assert path[-1] == (2, 0) and not wall & set(path)
    assert find_path((0, 0), (2, 0), lambda a, b: None) is None
```
- [ ] **Step 3:** Run `pytest tests/engine/test_hexgrid.py -q` → fails on import.
- [ ] **Step 4:** Implement `hexgrid.py`.
- [ ] **Step 5:** Run → pass. Commit `scaffold and hex grid`. Also commit the spec and this plan by path.

### Task 2: State model, content loader, the 1914 map

**Files:** Create `obc/engine/state.py`, `obc/engine/content.py`, `obc/data/rules.json`, `map.txt`, `map_owners.txt`, `cities.json`, `countries.json`, `units.json`, `start_units.json`, `tests/engine/test_state.py`, `tests/engine/test_content.py`

**Map decision:** about 100 km per hex, 50 columns × 36 rows, from Ireland (west) to the Caucasus and Mesopotamia (east), Scotland/Baltic (north) to North Africa's coast and Suez (south). `map.txt` is 36 lines of 50 characters: `.` sea, `p` plain, `f` forest, `h` hills, `m` mountain, `s` marsh, `d` desert. `map_owners.txt` is the same shape, one letter per country (legend in `countries.json`), space for sea. Rivers are omitted (terrain carries the defensive effect). `cities.json` lists real cities with `col,row`, owner, `industry`, `port`, `capital`. Minimum cities: every capital of the 13 countries plus at least 40 others that mattered (e.g. Verdun, Liège, Antwerp, Warsaw, Lemberg, Przemyśl, Riga, Trieste, Gallipoli, Baghdad, Erzurum, Essen, Lille, Petrograd, Moscow, Kiev, Odessa, Salonika, Ypres, Metz, Strasbourg, Königsberg, Cracow, Budapest, Prague, Milan, Venice, Marseille, Manchester, Hamburg, Munich, Smyrna, Damascus, Jerusalem, Sarajevo, Bucharest, Sofia, Brussels).

**Interfaces — Produces:**
```python
@dataclass
class Tile:    terrain: str; owner: str | None; controller: str | None; city: str | None
@dataclass
class City:    id: str; name: str; hex: Hex; owner: str; controller: str; industry: int
               port: bool; capital: bool; buildings: list[str]; queue: list[str]; progress: int
@dataclass
class Unit:    id: str; owner: str; kind: str; hex: Hex; strength: int      # 0..100
               entrench: int   # 0..3
               experience: int; moves_left: int; supplied: bool; has_attacked: bool
@dataclass
class Country: id: str; name: str; playable: bool; controller: str   # "human" | "bot" | "rules"
               at_war_with: set[str]; allies: set[str]; belligerent: bool
               manpower: int; munitions: int; food: int               # food 0..100
               army_morale: int; will: int; stability: int            # each 0..100
               policies: dict[str, str]; research_current: str | None
               research_progress: int; research_done: set[str]
               trust: dict[str, int]                                   # toward each other country, 0..100
               dead_military: int; dead_civilian: int; hunger_months: int
               government: str                                         # "original" | "successor"
               readiness: int; aggressor: int                          # set by the crisis
@dataclass
class Event:   kind: str; turn: int; visible_to: list[str]             # ["*"] = public
               text: str; data: dict
@dataclass
class GameState:
    seed: int; rng_calls: int; turn: int; date: str        # "1914-08"
    phase: str                                              # "crisis" | "war" | "ended"
    ending: str | None                                      # "peace_1914" | "general_peace" | "armistice_1918" | "player_stopped"
    player: str
    tiles: dict[Hex, Tile]; cities: dict[str, City]; units: dict[str, Unit]
    countries: dict[str, Country]
    us_entry: int                                           # 0..100
    crisis: dict; proposals: list[dict]; pending_decisions: list[dict]
    people: dict[str, dict]; events: list[Event]
    def rng(self) -> random.Random     # Random(f"{seed}:{rng_calls}"), increments rng_calls
    def to_dict(self) -> dict
    @classmethod
    def from_dict(cls, d: dict) -> "GameState"

# content.py
class ContentError(Exception)
@dataclass
class Rules:   raw: dict;  def __getitem__(self, key: str)       # rules["combat"]["entrench_bonus"]
def load_rules() -> Rules                                         # cached
def load_json(name: str) -> Any                                   # from obc/data, cached
def build_start_state(player: str, seed: int) -> GameState        # July 1914, phase "crisis"
```
`build_start_state` raises `ContentError` if `player` is not playable.

- [ ] **Step 1: Failing tests**
```python
def test_round_trip_is_exact():
    s = build_start_state("germany", seed=7)
    assert GameState.from_dict(json.loads(json.dumps(s.to_dict()))).to_dict() == s.to_dict()
def test_rng_is_reproducible_across_reload():
    a = build_start_state("france", 3); b = GameState.from_dict(a.to_dict())
    assert [a.rng().random() for _ in range(3)] == [b.rng().random() for _ in range(3)]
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
        if cid == "usa": continue
        caps = [c for c in s.cities.values() if c.owner == cid and c.capital]
        assert len(caps) == 1 and s.tiles[caps[0].hex].owner == cid
def test_land_borders_match_1914():
    s = build_start_state("germany", 1)
    def touch(a, b): return any(s.tiles[h].owner == a and s.tiles.get(n) and s.tiles[n].owner == b
                                for h in s.tiles for n in neighbors(h))
    for a, b in [("germany","france"),("germany","russia"),("germany","belgium"),("austria","serbia"),
                 ("austria","russia"),("austria","italy"),("ottoman","russia"),("france","italy")]:
        assert touch(a, b), (a, b)
    assert not touch("germany", "serbia") and not touch("france", "austria")
def test_start_units_are_one_per_hex_on_own_land():
    s = build_start_state("germany", 1)
    hexes = [u.hex for u in s.units.values()]
    assert len(hexes) == len(set(hexes))
    assert all(s.tiles[u.hex].owner == u.owner for u in s.units.values())
def test_unknown_player_rejected():
    with pytest.raises(ContentError): build_start_state("belgium", 1)
```
- [ ] **Step 2:** Run → fail.
- [ ] **Step 3:** Implement `state.py` (sets serialise as sorted lists, hex keys as `"q,r"`). Draw `map.txt` and `map_owners.txt`; write `cities.json`, `countries.json` (starting manpower, munitions, food, morale, will, stability — Russia, Austria-Hungary and the Ottoman Empire start with stability at least 15 lower than the others), `units.json` (one kind `army` for now: `moves: 2`), `start_units.json` (field armies at their August 1914 deployment areas; Germany 8, France 5, Russia 6, Austria 6, Britain 1 at home, Italy 4, Ottoman 4, Serbia 3, Belgium 1, others 1–3). Implement `content.py` with validation of shapes and references.
- [ ] **Step 4:** Run → pass. Write a throwaway script printing the map as ASCII with city initials and eyeball it against a 1914 atlas; fix gross errors; delete the script.
- [ ] **Step 5:** Commit `state model and 1914 map`.

### Task 3: Actions, movement, control, supply, fog

**Files:** Create `obc/engine/actions.py`, `movement.py`, `fog.py`, `tests/engine/test_movement.py`, `tests/engine/test_fog.py`

**Interfaces — Consumes:** Task 1–2. **Produces:**
```python
class IllegalAction(Exception)            # str(e) is shown to the player
@dataclass
class Move:     unit_id: str; to: Hex                 # type "move"
@dataclass
class Entrench: unit_id: str                          # type "entrench"
def parse_action(d: dict) -> Action                   # by d["type"]; IllegalAction on unknown/malformed
def apply_action(state: GameState, country: str, action: Action) -> list[Event]
    # validates fully BEFORE mutating; on IllegalAction the state is unchanged
# movement.py
def move_cost(state, unit, frm: Hex, to: Hex) -> int | None
def reachable(state, unit_id: str) -> dict[Hex, int]  # hex -> moves left on arrival
def refresh_supply(state) -> None                     # sets Unit.supplied
def reset_moves(state, country: str) -> None
# fog.py
def visible_hexes(state, country: str) -> set[Hex]    # own land, own/allied units radius 2
def view_for(state, country: str) -> dict             # JSON-ready, enemy units only where visible
```
Rules (values in `rules.json` → `movement`): plain 1, forest/hills/marsh/desert 2, mountain 3 (all of a unit's moves if fewer remain and it has not moved this turn), sea impassable. Entering a hex adjacent to an enemy unit ends movement. A unit may not enter a hex holding another unit, or land of a country it is neither at war with nor allied to nor owned by. Moving into enemy-owned empty land sets `Tile.controller` to the mover and resets `entrench` to 0; entering an enemy city sets `City.controller`. Port-to-port sea move: from a friendly-controlled port city hex to another, costs all moves, needs full moves. `Entrench` needs full moves, uses them all, raises `entrench` by 1 up to 3. A unit is supplied if a path of hexes controlled by its owner or allies leads to a city its owner controls.

- [ ] **Step 1: Failing tests** (build small states with a test helper `tests/helpers.py: tiny_state(rows: list[str], owners: list[str], units: list[tuple]) -> GameState`)
```python
def test_move_spends_terrain_cost_and_takes_control()
    # army with 2 moves crosses border into enemy plain: moves_left == 1, tile.controller == mover
def test_cannot_move_twice_beyond_allowance_and_state_unchanged_on_error()
    before = s.to_dict()
    with pytest.raises(IllegalAction): apply_action(s, "germany", Move("g1", far_hex))
    assert s.to_dict() == before
def test_cannot_move_another_countrys_unit()           # IllegalAction
def test_cannot_enter_neutral_land()                   # IllegalAction
def test_enemy_adjacent_hex_ends_movement()            # moves_left == 0 on arrival
def test_one_unit_per_hex()                            # IllegalAction
def test_entrench_caps_at_three_and_moving_resets_it()
def test_sea_move_only_between_friendly_ports()
def test_cut_off_unit_is_unsupplied()
def test_view_hides_enemy_units_out_of_sight_and_shows_adjacent_ones()
def test_parse_action_rejects_unknown_type()           # IllegalAction, not KeyError
```
- [ ] **Step 2:** Run → fail. **Step 3:** Implement. **Step 4:** Run → pass. **Step 5:** Commit `movement, supply, fog`.

### Task 4: Stage 1 gate
Per "Stage gate" above.

---

# Stage 2 — Fighting and producing

### Task 5: Combat

**Files:** Create `obc/engine/combat.py`, `tests/engine/test_combat.py`; modify `actions.py`

**Interfaces — Produces:**
```python
@dataclass
class Attack:  unit_id: str; target: Hex; commitment: str   # "probe" | "assault" | "all_out"; type "attack"
@dataclass
class CombatResult: attacker_loss: int; defender_loss: int; took_hex: bool; defender_destroyed: bool
def resolve_attack(state, attacker: Unit, defender: Unit, commitment: str) -> CombatResult
def offensive_modifier(country: Country) -> float      # from research_done; 0.0 in 1914
```
Model (constants in `rules.json` → `combat`): attack power = strength × morale factor × readiness factor × commitment factor (probe 0.5, assault 1.0, all_out 1.5) × munitions factor (an attack spends munitions by commitment; with none it attacks at half and loses more). Defence power = strength × terrain factor × (1 + entrench × `entrench_bonus` × (1 − offensive_modifier of attacker)) × 0.5 if unsupplied. Losses are a function of the ratio and commitment with ±10% chance from `state.rng()`. Requirement the tests pin: at equal strength against entrench 3 in 1914, attacker losses ≥ 3× defender losses and the hex does not fall. The attacker advances only if the defender is destroyed or forced to retreat (ratio above `breakthrough_ratio`); a retreating defender moves to an adjacent hex it controls, or is destroyed if there is none. Strength lost × `men_per_strength` is added to the owner's `dead_military` and removed from nothing else (manpower is spent on reinforcement in Task 6). A unit attacks once per turn and needs `moves_left ≥ 1`. Experience +1 per battle survived, small bonus, cap 5.

- [ ] **Step 1: Failing tests**
```python
def test_entrenched_defence_is_murderous_in_1914()
    # equal strength 80 v 80, defender entrench 3, assault, seeds 0..19:
    # every seed: attacker_loss >= 3 * defender_loss and not took_hex
def test_overwhelming_attack_on_open_ground_takes_the_hex()   # 100 v 20, entrench 0, plain
def test_all_out_costs_more_than_probe_for_both_sides()
def test_no_munitions_is_worse_for_the_attacker()
def test_late_war_research_reduces_the_entrenchment_edge()
    # same fight with offensive_modifier 0.6: attacker/defender loss ratio strictly lower
def test_losses_are_counted_as_dead()
def test_retreat_or_destroy_when_surrounded()
def test_cannot_attack_ally_neutral_or_twice()                # IllegalAction
def test_same_seed_same_result()
```
- [ ] **Steps 2–5:** fail, implement, pass, commit `combat`.

### Task 6: Economy and production

**Files:** Create `obc/engine/economy.py`, `obc/data/buildings.json`, `tests/engine/test_economy.py`; modify `actions.py`, `units.json`

**Interfaces — Produces:**
```python
@dataclass
class SetQueue:  city_id: str; items: list[str]     # type "set_queue"; item ids from units.json / buildings.json / "munitions" / "food"
def industry_of(state, country: str) -> int         # sum over controlled cities incl. factories
def month_end_economy(state, country: str) -> list[Event]
```
Each controlled city adds `industry` (+ factory bonuses) production points a month to the head of its queue; `munitions` and `food` items are repeatable and convert points to stock; a finished `army` costs manpower and appears on the city hex or the nearest free owned hex (stays queued if none or if manpower is short); buildings: `factory` (+industry), `fortress` (city hex defends as entrench 3 minimum), `rail_depot` (units starting there get +1 move). Empty queue → the city makes munitions. Monthly: manpower grows by a per-country rate (`countries.json`) scaled by the conscription policy; food changes by farm base − army upkeep − blockade effect (hook `naval.food_modifier`, 0 until Task 9) + food production; supplied units below 100 strength reinforce by up to `reinforce_rate`, spending manpower; unsupplied units lose `attrition`. Unit kinds added to `units.json`: `army`, `heavy_artillery` (needs research; adds to adjacent friendly attacks), `tank_corps` (needs research; ignores half of entrenchment).

- [ ] **Step 1: Failing tests**
```python
def test_city_finishes_army_after_enough_months_and_spends_manpower()
def test_army_not_built_without_manpower_and_stays_queued()
def test_empty_queue_makes_munitions()
def test_captured_city_produces_for_its_controller()
def test_reinforcement_spends_manpower_and_stops_at_zero()
def test_unsupplied_unit_wastes_away()
def test_food_falls_when_armies_outgrow_farms()
def test_unknown_queue_item_rejected()                 # IllegalAction
def test_unresearched_unit_kind_rejected()             # IllegalAction
```
- [ ] **Steps 2–5:** fail, implement, pass, commit `economy and production`.

### Task 7: Research

**Files:** Create `obc/engine/research.py`, `obc/data/research.json`, `tests/engine/test_research.py`; modify `actions.py`

**Interfaces — Produces:**
```python
@dataclass
class SetResearch: tech_id: str                        # type "set_research"
def available_techs(state, country: str) -> list[str]
def month_end_research(state, country: str) -> list[Event]
```
`research.json`: 14–18 technologies of 1914–1918 only, each `{id, name, cost, requires: [...], earliest: "YYYY-MM", effects: {...}, blurb, review, sources}`. Must include: heavy artillery, creeping barrage, poison gas, gas masks, air reconnaissance, fighter aircraft, tanks, infiltration tactics, combined arms, convoy system, unrestricted-submarine doctrine, rationing administration, war industry boards, railway logistics. `earliest` stops any country finishing a technology before the month it first appeared in the real war. Effects are numeric keys read by other modules (`offensive_modifier`, `defensive_modifier`, `sub_effect`, `blockade_resist`, `food_efficiency`, `industry_bonus`, `unlock_unit`). Research points per month = `industry_of × rules.research.share`. Tuning target: combined `offensive_modifier` reaches about 0.6 for a country that prioritises it by early 1918, not before.

- [ ] **Step 1: Failing tests**
```python
def test_tree_is_valid()       # ids unique, requires exist, no cycles, every earliest within 1914-08..1918-11
def test_cannot_research_without_prerequisite()        # IllegalAction
def test_progress_accumulates_and_completes()
def test_not_completed_before_earliest_month()
def test_offensive_modifier_sums_completed_effects_and_caps_at_rule_max()
def test_tanks_unlock_tank_corps_in_queues()
```
- [ ] **Steps 2–5:** fail, implement, pass, commit `research`.

### Task 8: Stage 2 gate

---

# Stage 3 — The pressures

### Task 9: Home front and the war at sea

**Files:** Create `obc/engine/homefront.py`, `obc/engine/naval.py`, `obc/data/decisions.json`, `tests/engine/test_homefront.py`, `tests/engine/test_naval.py`; modify `actions.py`, `economy.py`

**Interfaces — Produces:**
```python
@dataclass
class SetPolicy:      name: str; value: str            # type "set_policy"
@dataclass
class AnswerDecision: decision_id: str; option_id: str # type "answer_decision"
POLICIES = {"rationing": ["none","moderate","strict"], "conscription": ["regulars","general","total"],
            "censorship": ["light","heavy"], "blockade": ["off","on"],              # britain only
            "submarines": ["none","restricted","unrestricted"]}                     # germany only
def month_end_homefront(state, country: str) -> list[Event]
def offer_decisions(state, country: str) -> None       # appends due items to state.pending_decisions
def cost_of_peace(state, country: str, terms: dict) -> int   # stability cost; used by diplomacy
# naval.py
def food_modifier(state, country: str) -> int
def month_end_naval(state) -> list[Event]              # blockade, submarine losses, us_entry, US joining
```
Home-front rules (constants in `rules.json` → `homefront`): each month `will` falls with that month's dead relative to population, with `food` below thresholds (each such month increments `hunger_months` and adds `dead_civilian`), with lost home cities; it rises slightly with captured enemy cities and with being seen as the defender (`aggressor` low). `army_morale` falls with losses in failed attacks and with low `will`; rests upward when a unit does not attack. Stability falls when `will` is under 40 and with broken alliances. Thresholds produce events: `will < 35` strikes (industry −20% that month); `army_morale < 30` mutiny (that country's units cannot attack next month); `stability ≤ 0` revolution: `government = "successor"`, all its wars become ceasefires, stability resets to 40, `belligerent = False`. Strict rationing slows food loss and costs will; heavy censorship slows will loss and costs stability slowly; total conscription raises manpower growth and cuts industry.
`cost_of_peace`: `rules.peace.base + rules.peace.per_100k_dead × dead_military/100000`, reduced if terms gain territory, increased if they cede it — the "dead demand a result" rule.
`decisions.json`: per country, 6–10 dated dilemmas `{id, country, from, until, condition?, title, text, options:[{id,label,effects}], review, sources}` drawn from that country's real choices (e.g. Germany: the turnip-winter food allocation, the Hindenburg Programme, the peace resolution of 1917; Russia: the Tsar taking personal command, the June 1917 offensive; Britain: introducing conscription 1916; France: response to the 1917 mutinies; Italy: Caporetto aftermath; Austria: Sixtus peace feelers; Ottoman: Arab revolt response). No option may be an atrocity. An unanswered decision takes its `default` option at month end.
Naval: blockade `on` gives Central Powers a monthly `food_modifier` that deepens over time, reduced by `blockade_resist`. Submarines `restricted`/`unrestricted` cut Britain's food and industry and raise `us_entry` (+2 / +8 a month, +15 once on the first month of unrestricted); convoy research cuts submarine effect by 60%. At `us_entry ≥ 100` the USA declares war on Germany and from 6 months later a US army appears each month at a French-controlled Atlantic port.

- [ ] **Step 1: Failing tests**
```python
def test_heavy_losses_and_hunger_erode_will()
def test_strikes_then_mutiny_then_revolution_in_that_order_under_sustained_pressure()
def test_revolution_ends_wars_as_ceasefires_and_installs_successor()
def test_fragile_empires_break_sooner_than_britain_under_identical_pressure()
def test_cost_of_peace_grows_with_the_dead()
    assert cost_of_peace(s_1916, "france", {}) > cost_of_peace(s_1914, "france", {})
def test_unanswered_decision_takes_default_at_month_end()
def test_decisions_content_valid()      # ids unique, dates in range, each has default, review+sources present
def test_policy_restricted_to_its_country()             # france setting "submarines" -> IllegalAction
def test_blockade_starves_central_powers_over_time_not_britain()
def test_unrestricted_submarines_bring_in_america_within_about_a_year()
def test_convoys_blunt_submarines()
```
- [ ] **Steps 2–5:** fail, implement, pass, commit `home front and naval war`.

### Task 10: Diplomacy and minor countries

**Files:** Create `obc/engine/diplomacy.py`, `obc/engine/minors.py`, `obc/data/minors.json`, `tests/engine/test_diplomacy.py`, `tests/engine/test_minors.py`; modify `actions.py`

**Interfaces — Produces:**
```python
@dataclass
class DeclareWar: target: str                           # type "declare_war"
@dataclass
class Propose:    to: str; kind: str; terms: dict       # type "propose"
    # kind: "alliance" | "ceasefire" | "peace" | "territory_promise" | "help_request"
    # terms: {"cede": [city_id...], "gain": [city_id...], "front_city": city_id}
@dataclass
class Respond:    proposal_id: str; accept: bool        # type "respond"
def declare_war(state, attacker: str, target: str) -> list[Event]   # pulls in allies of the target
def break_alliance(state, country: str, ally: str) -> list[Event]
def make_peace(state, a: str, b: str, terms: dict) -> list[Event]   # transfers cities/land, applies cost_of_peace
def all_at_peace(state) -> bool
def month_end_minors(state) -> list[Event]
```
Rules: declaring war on a country brings in its allies unless they break the alliance. Breaking an alliance or refusing its call costs `stability` (`rules.diplomacy.betrayal_stability`) and sets every other country's `trust` toward the breaker down by `betrayal_trust`. A separate peace while an ally still fights counts as breaking the alliance. Ceasefire: no attacks either way; either side may end it with one month's notice. Peace: wars end, ceded cities and their surrounding controlled hexes change owner, both sides pay `cost_of_peace`. Proposals from the player to a bot are answered immediately by `obc.bots.bot.respond_to_proposal` (Task 14; until then tests inject a responder via `diplomacy.set_responder(fn)`); proposals from bots to the player wait in `state.proposals` and lapse at month end.
`minors.json` rules, each `{country, when: condition, then: effect}` evaluated monthly: Belgium is neutral and resists any invader (invasion adds `rules.diplomacy.belgium_outrage` to Britain's pressure to join and lowers the invader's standing with the USA); Serbia fights Austria if attacked; Bulgaria joins the side occupying Serbian territory around late 1915 if Central Powers are advancing; Romania joins the Entente in 1916 if Russia is advancing; Greece joins the Entente in 1917; a neutral playable-but-bot Italy/Ottoman is handled by bots, not here.

- [ ] **Step 1: Failing tests**
```python
def test_declaring_war_calls_in_allies()
def test_refusing_the_call_costs_stability_and_everyones_trust()
def test_separate_peace_counts_as_betrayal()
def test_peace_transfers_ceded_city_and_charges_cost_of_peace()
def test_ceasefire_blocks_attacks_both_ways()          # Attack -> IllegalAction
def test_bot_proposal_waits_for_player_and_lapses()
def test_invading_belgium_makes_it_fight_and_raises_british_pressure()
def test_all_at_peace_true_only_when_no_wars_remain()
def test_minor_rules_content_valid()
```
- [ ] **Steps 2–5:** fail, implement, pass, commit `diplomacy and minors`.

### Task 11: The July Crisis prologue

**Files:** Create `obc/engine/crisis.py`, `obc/data/crisis.json`, `tests/engine/test_crisis.py`; modify `actions.py`

**Interfaces — Produces:**
```python
@dataclass
class CrisisChoice: option_id: str                      # type "crisis_choice"
def crisis_view(state, country: str) -> dict            # current step: date, narrative, this country's options
def apply_crisis_choice(state, country: str, option_id: str) -> list[Event]
def advance_crisis(state, bot_choice: Callable[[GameState, str], str]) -> list[Event]
    # called after the human chooses: collects bot choices, resolves the step, moves on or ends the prologue
```
Four steps in `crisis.json`: `blank_cheque` (5–6 July), `ultimatum` (23–25 July), `mobilization` (28–31 July), `declarations` (1–4 August). Each step gives each of the seven powers 2–4 options, one flagged `historical`. Options carry effects on `state.crisis`: `tension` (±), `mobilized` (ordered list), `backing` (who guaranteed whom), `declared` (pairs), and per-country `aggressor`, `stability`, `trust` changes. Restraint options cost stability and allies' trust (the pressure not to back down). Mobilizing raises each neighbour's cost of not mobilizing in the same step's resolution. Germany's `declarations` options include the historical attack through Belgium, a France-only attack on the common border (readiness −25), and an east-first stance (readiness −40).
End of prologue: if no pair of great powers is `declared`, `phase = "ended"`, `ending = "peace_1914"`. Otherwise wars are created via `declare_war`, `readiness` is 100 − 10 × (rank in mobilization order) and −30 if not mobilized, `aggressor` set, Italy and the Ottoman Empire start non-belligerent unless they declared, `phase = "war"`, `date = "1914-08"`, `turn = 1`.

- [ ] **Step 1: Failing tests**
```python
def test_all_historical_choices_produce_the_historical_war()
    # germany+austria at war with russia, france, britain, serbia, belgium; italy and ottoman neutral;
    # germany aggressor > france aggressor
def test_restraint_costs_stability_and_allied_trust()
def test_peace_only_if_every_power_stands_down()       # ending == "peace_1914"
def test_late_mobilizer_has_lower_readiness()
def test_east_first_germany_keeps_britain_out_but_pays_readiness()
def test_crisis_content_valid()       # 4 steps, each power has options each step, exactly one historical
def test_choice_outside_current_step_rejected()        # IllegalAction
```
- [ ] **Steps 2–5:** fail, implement, pass, commit `july crisis`.

### Task 12: The month loop, game end, and the judgement

**Files:** Create `obc/engine/turn.py`, `obc/engine/judgement.py`, `obc/data/outcomes.json`, `tests/engine/test_turn.py`, `tests/engine/test_judgement.py`

**Interfaces — Produces:**
```python
TURN_ORDER = ["germany","austria","ottoman","france","britain","russia","italy",
              "serbia","belgium","bulgaria","romania","greece","usa"]
def new_game(player: str, seed: int) -> GameState
@dataclass
class Stop: pass                                        # type "stop"; player ends the game once out of the war
def end_turn(state, take_bot_turn: Callable[[GameState, str], None]) -> list[Event]
    # 1 every non-human country acts (bots via take_bot_turn, rules-run via minors)
    # 2 month end for all: economy, research, homefront, naval, minors, supply
    # 3 lapse proposals, default decisions, offer new decisions
    # 4 game-end check; else advance date/turn and reset moves
@dataclass
class Verdict:
    country: str
    measures: list[dict]   # exactly four: {"key","label","yours","real","better": bool, "sentence"}
    summary: str           # plain sentence, no number called a score
    rank_value: float      # hidden, for later cross-game ranking; never shown in this POC
def judge(state, country: str) -> Verdict
```
Game ends: after the month `1918-11` (`armistice_1918`); when `all_at_peace` (`general_peace`); or by the player's `Stop` action, allowed only when their country is non-belligerent (`player_stopped`). A non-belligerent human country still gets policies, queues, decisions and diplomacy each month.
`outcomes.json`: per playable country the real figures with `review`/`sources`: military dead, civilian dead, a hunger description and index, territory change (cities lost/gained by 1919–20), government survived (false for Germany, Austria-Hungary, Russia, Ottoman Empire). `judge` compares the four measures (`dead`, `hunger`, `territory`, `government`) with these. `rank_value` weights them so a state that won every battle but has dead ≥ the real figure and a fallen government ranks below a 1916 compromise peace with half the dead.

- [ ] **Step 1: Failing tests**
```python
def test_end_turn_advances_month_and_resets_moves()
def test_turn_52_is_november_1918_and_then_the_game_ends()
def test_general_peace_ends_the_game_early()
def test_gutted_player_nation_runs_to_the_end_without_error()      # Review Focus 3
    # capital captured, units = {}, manpower 0, government "successor": loop end_turn to "ended"; judge() returns 4 measures
def test_stop_only_when_out_of_the_war()               # IllegalAction while belligerent
def test_double_end_after_game_over_rejected()         # IllegalAction
def test_ruinous_victory_ranks_below_early_compromise()
def test_verdict_has_no_score_word()
    assert "score" not in (v.summary + " ".join(m["sentence"] for m in v.measures)).lower()
def test_outcomes_content_valid()
```
- [ ] **Steps 2–5:** fail, implement, pass, commit `month loop and judgement`.

### Task 13 (gate): Stage 3 gate

---

# Stage 4 — Computer powers and the history test

### Task 14: Scripts and bots

**Files:** Create `obc/bots/__init__.py`, `script.py`, `bot.py`, `obc/data/scripts/<country>.json` ×7, `tests/bots/test_script.py`, `tests/bots/test_bot.py`

**Interfaces — Produces:**
```python
# script.py
def intents_for(country: str, date: str) -> list[dict]
def intent_to_actions(state, country: str, intent: dict) -> list[Action]   # [] if it no longer applies
# bot.py
def take_bot_turn(state, country: str) -> None          # applies actions via apply_action; never raises
def respond_to_proposal(state, country: str, proposal: dict) -> bool
def crisis_choice(state, country: str) -> str
```
Script file: `{ "YYYY-MM": [intent, ...] }` for every month 1914-08..1918-11. Intent kinds: `offensive {toward: city_id, commitment, share}` (that share of units nearest the target advance on it and attack what blocks them), `defend {front_city}`, `transfer {from_city, to_city, units}`, `policy {name, value}`, `research {tech}`, `queue {emphasis: "armies"|"munitions"|"food"|"factory"}`, `declare_war {target}`, `propose {to, kind, terms}`, `join_war {side}` (Italy 1915-05 Entente; Ottoman 1914-11 Central Powers). Each file encodes the real sequence for that country (e.g. Germany: 1914-08 offensive toward Paris via Belgium, 1914-09 defend in the west, 1915 offensives toward Warsaw, 1916-02 Verdun assault, 1917-02 unrestricted submarines, 1918-03 spring offensive, etc.), with `review`/`sources` at file level.
Bot turn: (1) answer pending decisions with the option flagged `historical`; (2) run this month's intents through `intent_to_actions`, applying each action inside `try/except IllegalAction` and skipping failures; (3) departures, in order: any unit adjacent to an enemy city with ≥ 2:1 local strength attacks it; units with `strength < 40` do not attack; if an enemy unit is within 2 hexes of the capital, the 3 nearest units move toward it; if `army_morale < 35`, cancel offensives this month; (4) every idle unit facing an enemy entrenches. `respond_to_proposal`: accept an alliance only with a country it is not at war with and trusts ≥ 60; accept a ceasefire or peace when `will < 40` or `cost_of_peace < stability − 20`, and terms do not cede its capital; accept a territory promise as the price of joining a war only if trust ≥ 50 and it is neutral. `crisis_choice`: the `historical` option, except: stand down if every power that could threaten it has chosen restraint in the previous step.

- [ ] **Step 1: Failing tests**
```python
def test_scripts_cover_every_month_for_all_seven()
def test_script_intents_reference_real_ids()            # cities, techs, policies, countries exist
def test_intent_for_missing_target_yields_no_actions()  # Review Focus 2: city already held, unit gone
def test_bot_turn_never_raises_on_wrecked_state()       # Review Focus 2
    # delete half its units, capture its script target, end its wars; take_bot_turn returns; state valid
def test_bot_follows_script_when_it_applies()           # 1914-08 germany: some unit ends closer to paris
def test_bot_stops_attacking_when_morale_collapses()
def test_bot_defends_threatened_capital()
def test_bot_refuses_peace_when_strong_accepts_when_exhausted()
def test_bot_stands_down_in_crisis_only_if_others_did()
```
- [ ] **Steps 2–5:** fail, implement, pass, commit `scripts and bots`.

### Task 15: History replay and balance

**Files:** Create `tests/test_history_replay.py`, `tools/replay_report.py`; modify `obc/data/rules.json`, `countries.json`, `start_units.json`, scripts as needed

**Interfaces — Consumes:** `new_game`, `end_turn`, `take_bot_turn`, `crisis_choice`, `judge`.

`tools/replay_report.py [seed]` runs a game with all seven countries as bots and prints, per six months: front-line city ownership, each country's strength total, dead, food, will, stability, belligerence. This is the tuning instrument.

- [ ] **Step 1: Failing test** (marked `@pytest.mark.slow`; runs seeds 1–5 with every country `controller="bot"`)
```python
def test_all_bots_reproduce_the_shape_of_the_real_war(seed):
    s, snap = run_all_bots(seed)          # snap: dict date -> summary, recorded by the test harness, not the engine
    assert controller(snap["1914-12"], "paris") == "france"          # the Marne holds
    assert controller(snap["1914-12"], "brussels") == "germany"
    for d in ["1915-12", "1916-12", "1917-12"]:
        assert west_front_moved(snap["1914-12"], snap[d]) <= 3       # hexes: stalemate
    assert controller(snap["1915-12"], "warsaw") == "germany"
    assert out_of_war_by(s, "russia") in months("1917-03", "1918-06")
    assert joined(s, "italy") in months("1915-03", "1915-09")
    assert joined(s, "usa") in months("1917-01", "1917-09")
    assert out_of_war_by(s, "germany") in months("1918-07", "1918-11") or s.ending == "armistice_1918"
    assert snap["1917-06"]["food"]["germany"] < 40
    for c in PLAYABLE:
        assert 0.5 <= s.countries[c].dead_military / real_dead(c) <= 2.0
def test_replay_is_deterministic():
    assert run_all_bots(1)[0].to_dict() == run_all_bots(1)[0].to_dict()
```
- [ ] **Step 2:** Run → expect failures. Use `replay_report.py` to see why.
- [ ] **Step 3:** Tune data, not code, until all five seeds pass; change engine code only for a genuine rule fault, with its own failing unit test first. Record every changed constant and why in the commit message.
- [ ] **Step 4:** `pytest -q -m slow` and `pytest -q` → pass. Whole replay must run in under 60 s per seed; profile and fix if not.
- [ ] **Step 5:** Commit `history replay passes`.

### Task 16 (gate): Stage 4 gate

---

# Stage 5 — Server

### Task 17: Save store and HTTP API

**Files:** Create `obc/server/__init__.py`, `store.py`, `app.py`, `obc/__main__.py`, `tests/server/test_store.py`, `tests/server/test_api.py`

**Interfaces — Produces:**
```python
# store.py
class Store:
    def __init__(self, path: str = "saves.db")
    def create(self, state: GameState) -> str           # returns game id (short uuid)
    def load(self, game_id: str) -> GameState           # KeyError if missing
    def save(self, game_id: str, state: GameState) -> None
    def list(self) -> list[dict]                        # id, player, date, phase, updated
# app.py
def create_app(store: Store) -> FastAPI
```
Routes (JSON):
- `GET  /api/countries` → the seven playable, with name and a two-sentence 1914 briefing.
- `POST /api/games {player, seed?}` → `{id}`.
- `GET  /api/games` → list. `GET /api/games/{id}` → view: `view_for(state, player)` plus `phase`, `date`, `turn`, `crisis` (when in crisis), `events` since the player's last End Turn, `letters`, `realwar`, `decisions`, `proposals`, `verdict` (only when `phase == "ended"`). The verdict and `rank_value` are never present earlier.
- `GET  /api/games/{id}/reachable/{unit_id}` → hexes.
- `POST /api/games/{id}/actions {…action}` → `{events, view}`; `IllegalAction` → 400 `{error}` and nothing saved.
- `POST /api/games/{id}/end-turn {turn}` → `{events, view}`; 409 if `turn` is not the current turn (double click).
- Static: `/` serves `obc/web`.
The state is saved after every successful action and every end of turn.

- [ ] **Step 1: Failing tests**
```python
def test_store_round_trip_and_missing_game()
def test_create_then_view_is_crisis_for_chosen_country()
def test_illegal_action_is_400_with_reason_and_not_saved()          # Review Focus 1
def test_double_end_turn_is_409()                                    # Review Focus 1
def test_unknown_game_is_404()
def test_verdict_absent_until_ended_and_rank_value_never_sent()
def test_resume_mid_crisis_and_mid_turn_matches_uninterrupted_play() # Review Focus 5
    # play A straight through 3 turns; play B with a fresh Store/app object reloaded from the same db
    # between every request; final views equal
def test_view_never_contains_unseen_enemy_units()
```
- [ ] **Steps 2–5:** fail, implement, pass, commit `server and saves`.

### Task 18 (gate): Stage 5 gate — also `python -m obc`, create a game with `curl`, end a turn.

---

# Stage 6 — Browser client

No unit tests for canvas code. Each task ends with a scripted check through the server plus a by-hand check listed in the task; `hex.js` pure functions are checked with `node --test`.

### Task 19: Map, units, turn rhythm

**Files:** Create `obc/web/index.html`, `style.css`, `js/api.js`, `js/hex.js`, `js/map.js`, `js/main.js`, `tests/web/hex.test.mjs`

**Interfaces — Produces:**
```js
// hex.js
export function hexToPixel(q, r, size)          // -> {x, y}, pointy-top
export function pixelToHex(x, y, size)          // -> {q, r}, rounded
// api.js
export async function getView(id); export async function act(id, action)
export async function endTurn(id, turn); export async function reachable(id, unitId)
export async function listCountries(); export async function createGame(player)
// map.js
export function createMap(canvas, {onSelectUnit, onHexClick})   // -> {render(view), setHighlights(hexes)}
```
Behaviour: start screen lists the seven countries with briefings and saved games to resume. Map pans by drag and zooms by wheel. Terrain colours, country tint by controller, fog as a grey veil, cities as labelled dots, units as counters showing strength and entrench pips, own units that can still act marked. Click own unit → reachable hexes highlighted; click a highlighted hex → move; click an adjacent enemy → commitment chooser (probe/assault/all-out) with a plain warning of expected cost → attack; `E` entrenches; `Enter` or the button ends the turn. Top bar: date, country, the seven tracked figures. Errors from 400s appear as a dismissible line, never an alert box.

- [ ] **Step 1:** `tests/web/hex.test.mjs`: round trip `pixelToHex(hexToPixel(q,r))` for a 10×10 block; run `node --test tests/web` → fail.
- [ ] **Step 2:** Implement. Run → pass.
- [ ] **Step 3: By hand:** start as France; finish the crisis with temporary plain buttons (replaced in Task 21, crisis screens); move an army, entrench one, attack one, end the turn; reload the page mid-turn and confirm the same state.
- [ ] **Step 4:** Commit `client: map and turn rhythm`.

### Task 20: Panels

**Files:** Create `obc/web/js/panels.js`; modify `index.html`, `style.css`, `main.js`

Panels, each a side drawer: **City** (queue editor: add/remove/reorder from allowed items with months-to-finish), **Research** (tree with done/available/locked and the `earliest` date shown as "not before"), **Home front** (policy selectors, pending decisions with their options), **Diplomacy** (one row per country: relation, trust shown as a word not a number, buttons for the proposal kinds with a terms picker; incoming proposals with accept/decline), **This month** (event feed, grouped: battles, home, abroad), and a notification strip listing what still needs attention before End Turn (idle units, empty queues, no research, unanswered decisions/proposals). End Turn with outstanding items asks once.

- [ ] **Step 1:** Implement.
- [ ] **Step 2: By hand:** as Germany, queue a factory and an army, pick research, change rationing, answer a decision, propose a ceasefire and see it refused, end three turns and see the queue advance.
- [ ] **Step 3:** Commit `client: panels`.

### Task 21: Crisis screens and the ending

**Files:** Create `obc/web/js/crisis.js`, `ending.js`; modify `main.js`, `style.css`

Crisis: full-screen dated card per step with the narrative, what the other powers just did, and this country's options; no map behind it. If the crisis ends in peace, go to the ending. Ending: the four measures as rows "You / The real <country>" with one sentence each, then the summary, then the real-war account of how the war ended for that country. No number labelled as a score; no victory or defeat banner. A "Play again" button.

- [ ] **Step 1:** Implement.
- [ ] **Step 2: By hand:** play the crisis as Austria-Hungary choosing restraint throughout and read the result; use a debug-only query parameter `?fast=N` on the server (enabled only when env `OBC_DEBUG=1`) to auto-end N turns and reach the ending screen; read it.
- [ ] **Step 3:** Commit `client: crisis and ending`.

### Task 22 (gate): Stage 6 gate — by hand: play ten turns as two different countries.

---

# Stage 7 — Faces and the real war

### Task 23: Followed people and letters

**Files:** Create `obc/engine/letters.py`, `obc/data/people.json`, `obc/data/letters/<country>.json` ×7, `tests/engine/test_letters.py`; modify `turn.py`, `combat.py`, `app.py`, `panels.js`

**Interfaces — Produces:**
```python
def assign_people(state) -> None                 # at war start: soldier -> a unit id, civilian -> a home city
def month_end_people(state) -> list[Event]       # deaths, silencing, picks letters into state.people[pid]["inbox"]
def letters_for_player(state) -> list[dict]      # this month's, for the player's country only
```
`people.json`: 14 people, two per playable country: `{id, country, role: "soldier"|"home", name, age, from, occupation, home_city, composite: true, bio}`. Letters: `{id, person, earliest, latest, when: [tags], text, review, sources}`; at least 16 per person, 60–120 words, in the person's voice. Tags computed each month for a soldier: `unit_attacked`, `unit_attacked_heavy_loss`, `unit_defended`, `quiet`, `entrenched_long`, `advancing`, `retreating`, `hungry`, `mutiny`, `winter`, `first_month`, `transferred`; for a home person: `hunger_mild`, `hunger_severe`, `strikes`, `city_threatened`, `casualty_lists_long`, `rationing_strict`, `revolution`, `peace`, `first_month`. Selection: among unsent letters whose date window includes this month and whose `when` tags are all present, pick the one with the most tags; a person is heard from at most once a month and at least once every three months while alive (a `quiet`/untagged letter is always available). Soldier death: each month the soldier's unit takes losses, chance of death = strength lost / 100 × `rules.people.risk`; if the unit is destroyed, the soldier dies. On death an official notice (not a letter) is delivered once and that person is silent thereafter; if the home person lives they receive a `bereaved`-tagged letter next month. If the home city is captured, the home person is silent until it is retaken. Client: letters open as a paper-styled card marked "Composite character" with any real quotation's source beneath.

- [ ] **Step 1: Failing tests**
```python
def test_people_and_letters_content_valid()    # 14 people, >=16 letters each, all composite, review+sources, word counts
def test_soldier_is_attached_to_an_existing_unit_of_their_country()
def test_attack_with_heavy_loss_selects_a_matching_letter()
def test_no_person_writes_twice_in_a_month_and_none_silent_over_three_months()
def test_destroyed_unit_kills_soldier_once_and_stops_letters()      # Review Focus 4
def test_captured_home_city_silences_home_person_until_retaken()    # Review Focus 4
def test_only_the_players_people_are_delivered()
def test_no_letter_is_sent_twice()
```
- [ ] **Steps 2–5:** fail, implement (engine first, then write the letters), pass, commit `people and letters`.

### Task 24: "In the real war"

**Files:** Create `obc/engine/realwar.py`, `obc/data/realwar/prologue.json`, `obc/data/realwar/<YYYY-MM>.json` ×52, `tests/engine/test_realwar.py`; modify `app.py`, `panels.js`, `ending.js`

**Interfaces — Produces:**
```python
def realwar_for(date: str, country: str) -> dict     # {"general": {...}, "yours": {...}, "atrocity_notes": [...]}
def divergences(state, country: str) -> list[str]    # at most 3, most significant first
```
Each month file: `{date, general: {summary (2–3 sentences), why (3–6 sentences)}, by_country: {<7 ids>: {summary (1–2 sentences), why}}, facts: {...}, review, sources}`. `facts` are machine-readable truths for that month used by `divergences`: `belligerents` (list), `controllers` (city → country, for about 25 marker cities), `governments_fallen` (list), `us_at_war` (bool). Atrocity entries (the Armenian genocide from 1915-04, the German occupation of Belgium from 1914-08, and others of that scale) are written plainly in the relevant months' `general` or the responsible country's `by_country` text; they have no counterpart anywhere else in the data. `divergences` compares `facts` with the state and produces sentences from templates of the form "In your game X. In reality Y, because Z." where Z comes from a `because` map in the month file. Client: a visually distinct panel (own colour, "In the real war" heading, month label) shown every turn, collapsed "Why?" section, divergences listed under "Where your war differs".

- [ ] **Step 1: Failing tests**
```python
def test_every_month_and_prologue_present_with_all_seven_countries()
def test_text_lengths_and_review_fields()
def test_facts_reference_real_ids()
def test_facts_agree_with_scripts()       # a country in script "join_war" month appears in belligerents from that month
def test_divergence_reported_when_italy_still_neutral_in_1916()
def test_no_divergence_reported_for_a_historical_replay_state_on_belligerents()
def test_atrocity_terms_absent_from_decisions_scripts_and_rules()
    # the words "genocide", "massacre", "deportation" appear in no file outside obc/data/realwar
```
- [ ] **Steps 2–5:** fail, implement (engine, then write the 53 files in chronological order, checking each date and figure against at least two sources listed in `sources`), pass, commit `in the real war`.

### Task 25: Whole-game check and README

**Files:** Create `tests/test_playthrough.py`, `README.md`

- [ ] **Step 1: Failing test** (slow): for each of the seven countries, create a game through the HTTP API, let a test driver play the human seat by calling `take_bot_turn`'s action list through `/actions`, end every turn to the ending; assert: no non-2xx responses, `phase == "ended"`, verdict has four measures, at least 12 letters were delivered or both people died, a real-war panel was present every month.
- [ ] **Step 2:** Run → fix what breaks, each fix with its own unit test.
- [ ] **Step 3:** `README.md`: what this is (one paragraph), how to install and run (`python -m venv .venv`, `pip install -e .`, `python -m obc`, open `http://127.0.0.1:8000`), how to play in ten lines, how to run tests, where content lives and what `review: unreviewed` means, the statement that content must be checked by someone who knows the history before students use it.
- [ ] **Step 4:** Commit `whole-game check and readme`.

### Task 26 (gate): Stage 7 gate — by hand: play one whole war as any country to the ending. Report to the owner: what works, what was cut, what content remains unreviewed (count), and known weaknesses.
