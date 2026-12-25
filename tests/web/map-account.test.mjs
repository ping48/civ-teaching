import assert from "node:assert/strict";
import { test } from "node:test";

import { byClaimToName, keepInside } from "../../obc/web/js/map.js";
import { describeArmy, homeOf } from "../../obc/web/js/places.js";
import { attackWarning, commitmentsAgainst } from "../../obc/web/js/selection.js";

const army = (strength, entrench = 0, more = {}) => (
  { kind: "army", strength, entrench, supplied: true, ...more });
const warn = (ours, theirs, more = {}) => attackWarning(
  { unit: ours, enemy: theirs, terrain: "p", cityName: null, ...more });
// As the view has them: the shells in store, and what each way to attack uses.
const stores = (munitions) => (
  { you: { munitions }, attack_shells: { probe: 1, assault: 3, all_out: 6 } });

test("a much weaker enemy in the open is not made out to be a bad bargain", () => {
  const text = warn(army(100), army(20));
  assert.match(text, /much weaker/);
  assert.match(text, /often/);
  assert.match(text, /cost lives/);
  assert.doesNotMatch(text, /more men than|as many men/);
});

test("an equal enemy in the open costs both sides much the same", () => {
  assert.match(warn(army(100), army(100)), /about as strong.*similar/);
});

test("a stronger enemy in the open is a bad bargain", () => {
  assert.match(warn(army(50), army(100)), /stronger than your army.*more men than/);
});

test("trenches are the worst, and new methods may change that", () => {
  for (const ours of [army(100), army(50)]) {
    const text = warn(ours, army(100, 3));
    assert.match(text, /well dug in/);
    assert.match(text, /many more men/);
    assert.match(text, /can change/);
  }
});

test("a weak enemy is not spoken of in the same way in a trench, a ditch and the open", () => {
  const texts = [0, 1, 3].map((level) => warn(army(100), army(30, level)));
  assert.equal(new Set(texts).size, 3);
  for (const text of texts) assert.doesNotMatch(text, /many more men/);
});

test("ground, city and supply are named only where they matter", () => {
  const plain = warn(army(100), army(100));
  assert.doesNotMatch(plain, /ground|fortress|supply/);
  const all = warn(army(100, 0, { supplied: false }), army(100),
    { terrain: "m", cityName: "Metz" });
  for (const word of [/mountains/, /If Metz has a fortress/, /supply/]) {
    assert.match(all, word);
  }
});

test("only against trenches is an all-out attack said to cost many times its gain", () => {
  const allOut = (enemy) => commitmentsAgainst(army(100), enemy, stores(50)).at(-1);
  assert.deepEqual(commitmentsAgainst(army(100), army(100), stores(50)).map(({ id }) => id),
    ["probe", "assault", "all_out"]);
  assert.match(allOut(army(100, 2)).meaning, /many times/);
  assert.doesNotMatch(allOut(army(100)).meaning, /many times/);
  assert.doesNotMatch(allOut(army(20, 2)).meaning, /many times/);
});

test("a way to attack that needs more shells than there are says so", () => {
  const short = (munitions) => commitmentsAgainst(army(100), army(100), stores(munitions))
    .filter(({ warning }) => /too few shells/.test(warning)).map(({ id }) => id);
  assert.deepEqual(short(6), []);
  assert.deepEqual(short(5), ["all_out"]);
  assert.deepEqual(short(0), ["probe", "assault", "all_out"]);
});

const city = (id, hex, owner, controller, capital = false) => ({ id, hex, owner, controller, capital });
const world = (cities, units = {}) => ({
  country: "serbia", cities, units, tiles: { "0,0": {}, "4,0": {}, "0,2": {}, "4,2": {} } });

test("the window onto the map stays inside the map, or shows all of it in the middle", () => {
  assert.equal(keepInside(50, 0, 100, 20), 50);
  assert.equal(keepInside(0, 0, 100, 20), 20);
  assert.equal(keepInside(99, 0, 100, 20), 80);
  assert.equal(keepInside(0, 0, 100, 60), 50);
});

test("the player's own cities are named before foreign ones, and capitals before all", () => {
  const cities = [{ id: "essen", controller: "germany", industry: 7 },
    { id: "lille", controller: "france", industry: 3 },
    { id: "lyon", controller: "france", industry: 4 },
    { id: "berlin", controller: "germany", industry: 5, capital: true }];
  assert.deepEqual(byClaimToName(cities, "france").map(({ id }) => id),
    ["berlin", "lyon", "lille", "essen"]);
});

test("home is the capital while the country owns it, even if it is occupied", () => {
  const cities = { nis: city("nis", [1, 1], "serbia", "serbia"),
    belgrade: city("belgrade", [2, 2], "serbia", "austria", true) };
  assert.deepEqual(homeOf(world(cities)), [2, 2]);
});

test("without its capital, home is a city it controls, then an army, then the map's middle", () => {
  const ceded = city("belgrade", [2, 2], "austria", "austria", true);
  const units = { a: { owner: "austria", hex: [9, 9] }, b: { owner: "serbia", hex: [3, 1] } };
  assert.deepEqual(homeOf(world({ ceded, nis: city("nis", [1, 1], "serbia", "serbia") }, units)),
    [1, 1]);
  assert.deepEqual(homeOf(world({ ceded }, units)), [3, 1]);
  assert.deepEqual(homeOf(world({ ceded })), [2, 1]);
});

test("an army is named by its country, with what can be seen of it", () => {
  const view = { countries: { germany: { name: "Germany" } },
    measured_in: { strength: "thousand men" } };
  assert.equal(describeArmy(view, { ...army(84, 2), owner: "germany" }),
    "Army of Germany, strength 84 thousand men, dug in to level 2");
  assert.equal(describeArmy(view, { ...army(84), kind: "tank_corps", owner: "germany" }),
    "Tank corps of Germany, strength 84 thousand men, not dug in");
});
