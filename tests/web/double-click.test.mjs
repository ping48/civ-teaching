// The second click of a double-click falls on whatever the first one has put under the
// pointer. Where a click decides something for good, it must decide nothing.

import assert from "node:assert/strict";
import { test } from "node:test";

import { beginningPage, crisisPage } from "../../obc/web/js/crisis.js";
import { homefrontPanel } from "../../obc/web/js/panels/homefront.js";
import { openStart } from "../../obc/web/js/start.js";

/** As much of a page as finding and clicking its buttons needs. */
class Node {
  style = { setProperty() {} };
  children = [];
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  addEventListener(_, listener) { this.click = (detail) => listener({ detail }); }
}
const byId = {};
globalThis.Node = Node;
globalThis.document = {
  createElement: () => new Node(),
  getElementById: (id) => (byId[id] ??= new Node()),
};

const buttonsIn = (nodes) => nodes.flatMap((node) => (node instanceof Node
  ? [...(node.click ? [node] : []), ...buttonsIn(node.children)] : []));

const account = { label: "1914", month: null, general: { summary: "S", why: "W" },
  yours: { summary: "S", why: "W" }, atrocity_notes: [], divergences: [] };
const view = {
  date: "1914-08", country: "germany", you: { name: "Germany" }, events: [], realwar: account,
  countries: { germany: { id: "germany", name: "Germany", playable: true, at_war_with: [],
    allies: [] } },
  crisis: { date: "28 June 1914", title: "A shot", narrative: "N", options: [
    { id: "back", label: "Back them", description: "D", trust: {} }] },
};

/** Only a first click, or a key (which counts as no click), does what the button says. */
function assertDoubleClickIsSafe(button, times) {
  button.click(2);
  assert.equal(times(), 0);
  button.click(1);
  button.click(0);
  assert.equal(times(), 2);
}

test("a double-click takes only one decision in the July Crisis", () => {
  const chosen = [];
  const [option] = buttonsIn(crisisPage(view, (id) => chosen.push(id)));
  assertDoubleClickIsSafe(option, () => chosen.length);
  assert.equal(chosen[0], "back");
});

test("the second click on the last option does not skip how the war began", () => {
  let opened = 0;
  const [open] = buttonsIn(beginningPage(
    { ...view, countries: { ...view.countries,
      france: { id: "france", name: "France", playable: true, at_war_with: ["germany"], allies: [] } } },
    () => { opened += 1; }));
  assertDoubleClickIsSafe(open, () => opened);
});

test("a double-click takes only one decision of the government", () => {
  const sent = [];
  const context = { locked: false, messageAt: () => "", send: (action) => sent.push(action),
    view: { ...view, policy_options: {}, decisions: [{ id: "bread", title: "Bread", text: "T",
      options: [{ id: "ration", label: "Ration it", consequences: ["food rises"] }] }] } };
  const [option] = buttonsIn(homefrontPanel(context));
  assertDoubleClickIsSafe(option, () => sent.length);
  assert.deepEqual(sent[0], { type: "answer_decision", decision_id: "bread", option_id: "ration" });
});

test("a double-click that ends on the start screen starts no game", async () => {
  let started = 0;
  globalThis.location = { hash: "" };
  globalThis.fetch = async (path, { method = "GET" } = {}) => {
    if (method === "POST") started += 1;
    const body = path.endsWith("/countries") ? [{ id: "italy", name: "Italy", briefing: "B" }]
      : method === "POST" ? { id: "abc" } : [];
    return { ok: true, status: 200, json: async () => body };
  };
  await openStart();
  const [choose] = buttonsIn(byId.countries.children);
  choose.click(2);
  assert.equal(started, 0);
  choose.click(1);
  assert.equal(started, 1);
});
