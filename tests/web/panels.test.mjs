import assert from "node:assert/strict";
import { test } from "node:test";

import { idleCities, losesWork, moveItem, queueNotes, removeItem } from "../../obc/web/js/panels/city.js";
import { citiesToPick, describeProposal, offersTo, standing } from "../../obc/web/js/panels/diplomacy.js";
import { groupEvents } from "../../obc/web/js/panels/feed.js";
import { sortTechs, techNote } from "../../obc/web/js/panels/research.js";
import { outstanding } from "../../obc/web/js/panels/strip.js";

// ---- What still needs attention

const quiet = () => ({
  phase: "war", country: "germany",
  units: {
    spent: { id: "spent", owner: "germany", moves_left: 0 },
    foreign: { id: "foreign", owner: "france" },
  },
  cities: {
    berlin: { id: "berlin", controller: "germany", queue: ["army"] },
    paris: { id: "paris", controller: "france" },
  },
  research: { current: "tanks", techs: [{ id: "tanks", status: "available" }] },
  decisions: [], proposals: [],
});

test("nothing is outstanding when everything has its orders", () => {
  assert.deepEqual(outstanding(quiet()), []);
});

test("each thing left undone is counted, the ones that settle themselves first", () => {
  const view = quiet();
  view.units.idle = { id: "idle", owner: "germany", moves_left: 2 };
  view.units.other = { id: "other", owner: "germany", moves_left: 1 };
  view.cities.berlin.queue = []; // makes munitions, and so is no loose end
  view.research.current = null;
  view.decisions = [{ id: "d" }];
  view.proposals = [{ id: "p1", from: "austria", to: "germany" },
    { id: "p2", from: "germany", to: "france" }];
  assert.deepEqual(outstanding(view).map(({ about, text }) => [about, text]), [
    ["decisions", "1 decision to take"],
    ["proposals", "1 offer to answer"],
    ["armies", "2 armies are waiting for orders"],
    ["research", "No research chosen"],
  ]);
});

test("an army that is dug in and has stayed there is not waiting for orders", () => {
  const armies = (more) => {
    const view = quiet();
    view.units.dug = { id: "dug", owner: "germany", moves_left: 2, entrench: 1, has_moved: false,
      ...more };
    return outstanding(view).length;
  };
  assert.equal(armies({}), 0);
  assert.equal(armies({ entrench: 0 }), 1);
  assert.equal(armies({ has_moved: true }), 1);
});

test("no research is asked for when there is none left, and nothing outside the war", () => {
  const view = quiet();
  view.research = { current: null, techs: [{ id: "tanks", status: "done" }] };
  assert.deepEqual(outstanding(view), []);
  assert.deepEqual(outstanding({ ...quiet(), decisions: [{}], phase: "ended" }), []);
});

// ---- The feed

const event = (kind, data = {}) => ({ kind, data, text: kind });

test("events are grouped by kind, in the order they came, without empty groups", () => {
  const events = [event("war_declared", { country: "germany" }), event("battle"),
    event("unit_built", { country: "germany" }), event("move_stopped"), event("proposal"),
    event("city_taken", { city: "metz", from: "germany", holder: "france" }),
    event("city_taken", { city: "lodz", from: "russia", holder: "austria" }),
    event("war_news", { countries: ["austria", "russia"] }), event("decision_due"),
    event("brand_new_kind")];
  assert.deepEqual(
    groupEvents(events, "germany").map(({ name, events: own }) => [name, own.map((e) => e.kind)]), [
      ["For you to decide", ["proposal", "decision_due"]],
      ["Battles and armies", ["battle", "move_stopped", "city_taken"]],
      ["At home", ["unit_built"]],
      ["Abroad", ["war_declared", "city_taken", "war_news", "brand_new_kind"]],
    ]);
  assert.deepEqual(groupEvents([], "germany"), []);
});

test("a revolution or a blockade is news from home only for the country it strikes", () => {
  for (const kind of ["revolution", "blockade", "crisis_move"]) {
    const [ours] = groupEvents([event(kind, { country: "germany" })], "germany");
    const [theirs] = groupEvents([event(kind, { country: "russia" })], "germany");
    assert.equal(ours.name, "At home");
    assert.equal(theirs.name, "Abroad");
  }
});

// ---- City queues

const city = (queue, progress = 0) => ({
  queue, progress, effort: 4, options: [
    { item: "army", name: "Army", cost: 12, months: 2 },
    { item: "heavy_artillery", name: "Heavy artillery", cost: 18, months: null, blocked: "manpower" },
    { item: "factory", name: "Factory", cost: 24, months: 1 },
    { item: "food", name: "Food", cost: 5, months: null },
  ],
});

test("a queue is edited without touching the one in the view", () => {
  const queue = ["army", "factory", "food"];
  assert.deepEqual(moveItem(queue, 2, -1), ["army", "food", "factory"]);
  assert.deepEqual(moveItem(queue, 0, 1), ["factory", "army", "food"]);
  assert.deepEqual(moveItem(queue, 0, -1), queue);
  assert.deepEqual(removeItem(queue, 1), ["army", "food"]);
  assert.deepEqual(queue, ["army", "factory", "food"]);
});

test("work is lost only when it has begun and something else comes first", () => {
  assert.equal(losesWork(city(["army", "food"], 8), ["food", "army"]), true);
  assert.equal(losesWork(city(["army"], 8), []), true);
  assert.equal(losesWork(city(["army", "food"], 8), ["army"]), false);
  assert.equal(losesWork(city(["army", "food"], 0), ["food"]), false);
  assert.equal(losesWork(city(["army", "army"], 8), ["army"]), false);
  assert.equal(losesWork(city([], 1), ["munitions"]), false); // it makes those anyway
});

test("each item in a queue says when it will be done, or why it will not", () => {
  assert.deepEqual(queueNotes(city(["army", "factory", "army"], 4)),
    ["2 months left", "then 1 month", "then once more"]);
  assert.deepEqual(queueNotes(city(["heavy_artillery"])), ["waiting: not enough men"]);
  assert.deepEqual(queueNotes(city(["food", "army"])),
    ["every month, until you change it", "never reached: food goes on without end"]);
});

test("the cities without orders are the player's own with an empty queue", () => {
  const cities = { a: { id: "a", controller: "germany", queue: [] },
    b: { id: "b", controller: "germany", queue: ["food"] }, c: { id: "c", controller: "france" } };
  assert.deepEqual(idleCities({ country: "germany", cities }).map(({ id }) => id), ["a"]);
});

// ---- Research

test("the note on a technology says what it waits for", () => {
  const names = { guns: "Heavy artillery" };
  const note = (tech, current = null) => techNote(
    { id: "x", cost: 20, progress: 0, requires: [], earliest: "1914-08", status: "available", ...tech },
    { current, date: "1915-01", names });
  assert.equal(note({}), "");
  assert.equal(note({ months: 1 }), "Would be ready in 1 month");
  assert.equal(note({ months: 4, earliest: "1915-03" }),
    "Would be ready in 4 months. Not before March 1915");
  assert.equal(note({ months: 21, earliest: "1916-09", far_off: true }),
    "Cannot be finished before September 1916");
  assert.equal(note({ earliest: "1916-09" }), "Not before September 1916");
  assert.equal(note({ progress: 5, months: 3 }, "x"), "5 of 20 done. Ready in 3 months");
  assert.equal(note({ progress: 5 }, "x"), "5 of 20 done");
  assert.equal(note({ progress: 5, earliest: "1916-09" }, "x"),
    "5 of 20 done. Not before September 1916");
  assert.match(note({ progress: 20, earliest: "1916-09" }, "x"),
    /^The work is done.*not be ready before September 1916/);
  assert.equal(note({ status: "locked", requires: ["guns"], earliest: "1916-09" }),
    "Needs heavy artillery first. Not before September 1916");
  assert.equal(note({ status: "locked", requires: ["guns"], earliest: "1916-09", far_off: true }),
    "Needs heavy artillery first. Cannot be finished before September 1916");
  assert.equal(note({ status: "done", progress: 20 }), "");
});

test("technologies are sorted into what is under way, open, closed and finished", () => {
  const techs = [{ id: "a", status: "done" }, { id: "b", status: "available" },
    { id: "c", status: "locked" }, { id: "d", status: "available" },
    { id: "e", status: "available", far_off: true }];
  const groups = sortTechs({ current: "d", techs });
  assert.deepEqual(Object.entries(groups).map(([k, own]) => [k, own.map(({ id }) => id)]),
    [["current", ["d"]], ["available", ["b"]], ["farOff", ["e"]], ["locked", ["c"]], ["done", ["a"]]]);
});

// ---- Diplomacy

const world = {
  country: "germany", turn: 3, you: { allies: [], government: "original" },
  countries: { germany: { name: "Germany" }, france: { name: "France" },
    austria: { name: "Austria-Hungary" } },
  cities: { metz: { name: "Metz" }, reims: { name: "Reims" }, lille: { name: "Lille" } },
};
const proposal = (kind, terms = {}, from = "france") => (
  { id: "p1", kind, from, to: "germany", terms, turn: 2 });

test("the terms of a peace are told from the player's side", () => {
  const { terms } = describeProposal(world, proposal("peace",
    { cede: ["reims", "lille"], gain: ["metz"] }));
  assert.match(terms, /France would give you Reims and Lille\./);
  assert.match(terms, /You would give France Metz\./);
  assert.match(describeProposal(world, proposal("peace")).terms, /No city changes owner/);
});

test("a call to arms names the enemy, and what refusing means", () => {
  const call = describeProposal(world, proposal("alliance_call", { against: "france" }, "austria"));
  assert.match(call.title, /Austria-Hungary.*alliance/);
  assert.match(call.terms, /attacked by France/);
  assert.match(call.accept, /war with France/);
  assert.match(call.decline, /break the alliance/);
  assert.match(call.deadline, /counts as refusing/);
});

test("every kind of offer can be put into words", () => {
  for (const [kind, terms] of [["alliance", {}], ["ceasefire", {}],
    ["territory_promise", { cede: ["lille"] }], ["help_request", { front_city: "reims" }]]) {
    const words = Object.values(describeProposal(world, proposal(kind, terms))).join(" ");
    assert.doesNotMatch(words, /undefined|_/);
    for (const id of [terms.cede?.[0], terms.front_city].filter(Boolean)) {
      assert.match(words, new RegExp(world.cities[id].name));
    }
  }
});

test("a country that fights the same enemy is not called neutral", () => {
  const serbia = { relation: "neutral", at_war_with: ["austria"] };
  const views = ["war", "neutral"].map((relation) => ({ countries: { austria: { relation } } }));
  assert.deepEqual(views.map((view) => standing(view, serbia)),
    ["Not your ally, but fighting an enemy of yours", "Neutral towards you"]);
  assert.equal(standing(views[0], { ...serbia, relation: "ally" }), "Your ally");
});

test("the offers on hand fit how the two countries stand", () => {
  assert.deepEqual(offersTo("war"), ["ceasefire", "peace"]);
  assert.deepEqual(offersTo("ceasefire"), ["peace"]);
  assert.deepEqual(offersTo("ally"), ["help_request", "territory_promise"]);
  assert.deepEqual(offersTo("neutral"), ["alliance", "territory_promise"]);
});

test("only cities that can really change hands are there to pick", () => {
  const at = (id, owner, controller) => ({ id, name: id, owner, controller });
  const cities = { metz: at("metz", "germany", "germany"), posen: at("posen", "germany", "france"),
    kiel: at("kiel", "germany", "russia"), lille: at("lille", "france", "germany"),
    reims: at("reims", "france", "france"), kiev: at("kiev", "russia", "russia") };
  const view = { country: "germany", cities };
  const ids = (kind) => Object.fromEntries(Object.entries(citiesToPick(view, "france", kind))
    .map(([side, own]) => [side, own.map(({ id }) => id)]));
  assert.deepEqual(ids("territory_promise"), { cede: ["lille", "metz"], gain: ["posen", "reims"] });
  assert.deepEqual(ids("peace"), { cede: ["metz", "posen"], gain: ["lille", "reims"] });
});
