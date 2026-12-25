import assert from "node:assert/strict";
import { test } from "node:test";

import { keyAction } from "../../obc/web/js/keys.js";
import { describeProposal } from "../../obc/web/js/panels/diplomacy.js";
import { isTighter } from "../../obc/web/js/panels/homefront.js";
import { endOfMonth } from "../../obc/web/js/panels/strip.js";

const press = (key, more = {}) => keyAction({ key, repeat: false, modified: false, playing: true,
  control: false, mapControl: false, question: false, choosingAttack: false, ...more });

// ---- The keys

test("Enter ends the month only from the open map", () => {
  assert.equal(press("Enter"), "end-month");
  for (const more of [{ control: true }, { question: true }, { choosingAttack: true },
    { playing: false }, { modified: true }]) {
    assert.equal(press("Enter", more), null, JSON.stringify(more));
  }
});

test("a key held down does nothing, and Enter held down presses no button either", () => {
  assert.equal(press("Enter", { repeat: true }), "swallow");
  assert.equal(press("Enter", { repeat: true, control: true }), "swallow");
  assert.equal(press("e", { repeat: true }), null);
});

test("E digs in unless the focus is in a panel or a question is open", () => {
  assert.equal(press("e"), "entrench");
  assert.equal(press("E"), "entrench");
  assert.equal(press("e", { control: true, mapControl: true }), "entrench");
  assert.equal(press("e", { control: true }), null);
  assert.equal(press("e", { question: true }), null);
  assert.equal(press("e", { playing: false }), null);
});

test("Escape takes back the nearest thing first", () => {
  assert.equal(press("Escape", { question: true, choosingAttack: true }), "take-back");
  assert.equal(press("Escape", { choosingAttack: true }), "cancel-attack");
  assert.equal(press("Escape"), "deselect");
  assert.equal(press("Escape", { playing: false }), null);
});

// ---- Ending the month

test("ending the month asks once, and only the answer ends it", () => {
  const some = [{ about: "armies" }];
  assert.equal(endOfMonth({ waiting: [], asking: false, clicks: 1 }), "end");
  assert.equal(endOfMonth({ waiting: some, asking: false, clicks: 1 }), "ask");
  assert.equal(endOfMonth({ waiting: some, asking: true, clicks: 1 }), "ignore");
  assert.equal(endOfMonth({ waiting: some, asking: true, clicks: 1, confirmed: true }), "end");
});

test("a question about things that have since been settled does not hold up the month", () => {
  assert.equal(endOfMonth({ waiting: [], asking: true, clicks: 0 }), "end");
});

test("the second click of a double-click never ends a month", () => {
  const some = [{ about: "armies" }];
  assert.equal(endOfMonth({ waiting: some, asking: true, clicks: 2, confirmed: true }), "ignore");
  assert.equal(endOfMonth({ waiting: [], asking: false, clicks: 2 }), "ignore");
  assert.equal(endOfMonth({ waiting: [], asking: false, clicks: 0 }), "end"); // by keyboard
});

// ---- What is asked before it is done

const world = (allies, enemiesOfAlly, government = "original") => ({
  country: "france", turn: 3, you: { allies, government },
  countries: { france: { name: "France" }, germany: { name: "Germany" },
    russia: { name: "Russia", at_war_with: enemiesOfAlly } },
  cities: { metz: { name: "Metz" } },
});
const offer = (kind, from, terms = {}) => ({ id: "p", kind, from, to: "france", terms, turn: 2 });

test("going to war, breaking an alliance and stopping a war are asked about", () => {
  const view = world(["russia"], ["germany"]);
  const call = describeProposal(view, offer("alliance_call", "russia", { against: "germany" }));
  assert.match(call.askAccept, /war with Germany/);
  assert.match(call.askDecline, /stability/);
  for (const kind of ["peace", "ceasefire"]) {
    const words = describeProposal(view, offer(kind, "germany"));
    assert.ok(words.askAccept, kind);
    assert.equal(words.askDecline, undefined);
  }
  assert.equal(describeProposal(view, offer("alliance", "germany")).askAccept, undefined);
});

test("stopping while an ally fights on is said to break that alliance, by name", () => {
  const peace = describeProposal(world(["russia"], ["germany"]), offer("peace", "germany")).terms;
  assert.match(peace, /Russia still fights Germany.*breaks your alliance with Russia.*stability/);
  const pause = describeProposal(world(["russia"], ["germany"]), offer("ceasefire", "germany"));
  assert.match(pause.terms, /some months.*alliance with Russia/);
  for (const view of [world(["russia"], []), world([], ["germany"])]) {
    assert.doesNotMatch(describeProposal(view, offer("peace", "germany")).terms, /alliance/);
  }
  assert.match(describeProposal(world(["russia"], ["germany"], "successor"),
    offer("peace", "germany")).terms, /can break your alliance/);
});

test("the Ottoman Empire has its article, also at the start of a sentence", () => {
  const view = world(["ottoman"], []);
  view.countries.ottoman = { name: "Ottoman Empire", at_war_with: ["germany"] };
  assert.match(describeProposal(view, offer("alliance", "ottoman")).title,
    /^The Ottoman Empire offers/);
  assert.match(describeProposal(view, offer("peace", "germany")).terms,
    /The Ottoman Empire still fights Germany.*alliance with the Ottoman Empire/);
});

test("giving up a city is said to give up its land", () => {
  const { terms } = describeProposal(world([], []), offer("peace", "germany", { gain: ["metz"] }));
  assert.match(terms, /You would give Germany Metz.*land around/);
});

test("only a step to a tighter policy is asked about", () => {
  const options = ["none", "moderate", "strict"].map((value) => ({ value }));
  assert.equal(isTighter(options, "moderate", "strict"), true);
  assert.equal(isTighter(options, "moderate", "none"), false);
  assert.equal(isTighter(options, "moderate", "moderate"), false);
});
