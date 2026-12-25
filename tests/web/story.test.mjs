import assert from "node:assert/strict";
import { test } from "node:test";

import { howItBegan, newsOfTheLastStep, optionConsequences } from "../../obc/web/js/crisis.js";
import { inWords, warsLeft } from "../../obc/web/js/ending.js";

const NAMES = { germany: "Germany", austria: "Austria-Hungary", ottoman: "Ottoman Empire",
  france: "France", britain: "Britain", russia: "Russia", italy: "Italy", serbia: "Serbia" };

/** A view of a world with these wars and alliances, both given as pairs. */
function world(country, wars, alliances) {
  const others = (pairs, id) => pairs.filter((pair) => pair.includes(id))
    .map(([a, b]) => (a === id ? b : a));
  const countries = Object.fromEntries(Object.entries(NAMES).map(([id, name]) => [id, { id, name,
    playable: id !== "serbia", at_war_with: others(wars, id), allies: others(alliances, id) }]));
  return { country, countries };
}

// ---- The crisis

test("the news is what the other powers did in the step before, and no older", () => {
  const move = (step, country, text) => ({ kind: "crisis_move", text, data: { step, country } });
  const events = [move("one", "russia", "old"), move("two", "germany", "own"),
    move("two", "france", "new"), { kind: "alliance", text: "secret", data: {} }];
  assert.deepEqual(newsOfTheLastStep({ country: "germany", events }), ["new"]);
  assert.deepEqual(newsOfTheLastStep({ country: "germany", events: [] }), []);
});

test("an option says in words what it does, without a number", () => {
  const { countries } = world("france", [], []);
  const option = { mobilizes: false, stability: -4, readiness: -25, unmobilized_cost: 2,
    trust: { russia: "rises", ottoman: "falls" } };
  const words = optionConsequences(option, countries);
  assert.deepEqual(words, [
    "Your government's stability falls", "Russia trusts you more",
    "The Ottoman Empire trusts you less", "Your armies will be less ready if war comes",
    "Your government loses stability for each neighbour that mobilizes now while you do not"]);
  assert.doesNotMatch(words.join(), /\d/);
  assert.deepEqual(optionConsequences({ mobilizes: true, stability: 1, readiness: 0,
    unmobilized_cost: 0, trust: {} }, countries),
  ["Your armies mobilize", "Your government's stability rises"]);
  assert.deepEqual(optionConsequences({ mobilizes: false, stability: 0, readiness: 0,
    unmobilized_cost: 0, trust: {} }, countries), []);
});

test("the war begins with enemies, friends and those who stayed out", () => {
  const view = world("france", [["france", "germany"], ["russia", "germany"],
    ["britain", "germany"], ["austria", "russia"]], [["france", "russia"], ["germany", "austria"]]);
  assert.deepEqual(howItBegan(view), [
    "France is at war with Germany.",
    "Its ally is Russia. Britain is fighting the same enemy.",
    "Of the great powers, the Ottoman Empire and Italy have stayed out so far."]);
});

test("an ally that stayed out is not said to be fighting", () => {
  const view = world("germany", [["germany", "france"], ["germany", "russia"],
    ["austria", "russia"], ["britain", "germany"]],
  [["germany", "austria"], ["germany", "italy"]]);
  assert.deepEqual(howItBegan(view), [
    "Germany is at war with France, Britain and Russia.",
    "Its allies are Austria-Hungary and Italy.",
    "Of the great powers, the Ottoman Empire and Italy have stayed out so far."]);
});

test("a country at peace is told who is fighting without it", () => {
  const view = world("ottoman", [["germany", "russia"]], []);
  assert.deepEqual(howItBegan(view), [
    "The Ottoman Empire is not at war. Germany and Russia are.",
    "It has no allies.",
    "Of the other great powers, Austria-Hungary, France, Britain and Italy have stayed out so far."]);
});

test("when every great power fights, no one is said to have stayed out", () => {
  const all = ["austria", "ottoman", "france", "britain", "russia", "italy"];
  assert.equal(howItBegan(world("germany", all.map((id) => ["germany", id]), [])).length, 2);
});

// ---- The ending

test("the measures are put as a reader would, and never as a score", () => {
  assert.equal(inWords({ key: "dead" }, 1398000), "1,398,000");
  assert.equal(inWords({ key: "dead" }, 0), "0");
  assert.deepEqual([0, 1, 2, 3, 4].map((level) => inWords({ key: "hunger" }, level)),
    ["Always enough to eat", "Short of food at times", "Short of food, the weakest suffering most",
      "Severe hunger", "Famine"]);
  assert.deepEqual([-3, -1, 0, 1, 2].map((cities) => inWords({ key: "territory" }, cities)),
    ["3 fewer", "1 fewer", "As many as in 1914", "1 more", "2 more"]);
  assert.deepEqual([true, false].map((survived) => inWords({ key: "government" }, survived)),
    ["Survived", "Did not survive"]);
});

test("a peace of 1914 does not hide a war that a small country is in", () => {
  assert.deepEqual(warsLeft(world("austria", [["austria", "serbia"]], [])),
    ["Austria-Hungary and Serbia"]);
  assert.deepEqual(warsLeft(world("austria", [], [])), []);
});
