import assert from "node:assert/strict";
import { test } from "node:test";

import { accountAtHand, lastMonth, NOT_WRITTEN, realWarPanel, shownInTheBox } from "../../obc/web/js/realwar.js";

/** As much of a page as the panel needs. */
class Node {
  children = [];
  append(...children) { this.children.push(...children); }
  addEventListener() {}
  get textContent() {
    return this.children.map((child) => child.textContent ?? child).join("\n");
  }
}
globalThis.Node = Node;
globalThis.document = { createElement: (tag) => Object.assign(new Node(), { tag }) };

const account = (more) => ({ label: "August 1915", general: { summary: "World.", why: "Cause." },
  yours: { summary: "Own.", why: "Own cause." }, atrocity_notes: [], divergences: [], ...more });

function find(node, tag) {
  return (node.children ?? []).flatMap((child) =>
    [...(child.tag === tag ? [child] : []), ...find(child, tag)]);
}

test("the panel says what it is and which month it tells of", () => {
  const panel = realWarPanel(account(), "France");
  assert.equal(panel.className, "real-war");
  assert.match(find(panel, "h2")[0].textContent, /^In the real war:\s+August 1915$/);
  for (const part of ["World.", "The real France", "Own."]) {
    assert.ok(panel.textContent.includes(part), part);
  }
});

test("every reason is folded away until it is asked for", () => {
  const folded = find(realWarPanel(account(), "France"), "details");
  assert.deepEqual(folded.map((one) => one.textContent), ["Why?\nCause.", "Why?\nOwn cause."]);
  assert.ok(folded.every((one) => !one.open));
});

test("differences and atrocities have headings, and only when there are any", () => {
  const plain = realWarPanel(account(), "France").textContent;
  assert.doesNotMatch(plain, /Where your war differs|Atrocities/);
  const full = realWarPanel(account({ divergences: ["In your game X."], atrocity_notes: ["Y."] }),
    "France").textContent;
  assert.match(full, /Where your war differs\nIn your game X\./);
  assert.match(full, /Atrocities and civilian suffering\nY\./);
});

test("a month without an account says so", () => {
  const text = realWarPanel(account({ general: null, yours: null }), "France").textContent;
  assert.ok(text.includes(NOT_WRITTEN));
  assert.equal(NOT_WRITTEN, "No account has been written for this month yet.");
  assert.doesNotMatch(text, /The real France/);
});

test("no atrocity is folded away: each is in the open, under its own heading", () => {
  const panel = realWarPanel(account({ atrocity_notes: ["Y.", "Z."] }), "France");
  const folded = find(panel, "details").map((one) => one.textContent).join();
  assert.doesNotMatch(folded, /[YZ]\./);
  assert.deepEqual(find(panel, "li").map((one) => one.textContent), ["Y.", "Z."]);
  assert.ok(find(panel, "h3").some((one) => one.textContent === "Atrocities and civilian suffering"));
});

test("the box is drawn again only for another game or another account, and only in the war", () => {
  const view = { phase: "war", date: "1915-08", realwar: account() };
  const shown = shownInTheBox("a", view);
  assert.ok(shown);
  assert.equal(shownInTheBox("a", { ...view, realwar: account() }), shown);
  assert.notEqual(shownInTheBox("b", view), shown);
  assert.notEqual(shownInTheBox("a", { ...view, realwar: account({ divergences: ["X."] }) }), shown);
  for (const phase of ["crisis", "ended"]) assert.equal(shownInTheBox("a", { ...view, phase }), "");
});

test("the box is headed as the month just past, or in the first month as how the war began", () => {
  const view = { phase: "war", date: "1915-09", realwar: account({ month: "1915-08" }) };
  assert.equal(lastMonth(view).label, "August 1915, the month just past");
  const began = account({ label: "How the war began", month: null });
  assert.equal(lastMonth({ ...view, realwar: began }), began);
});

test("the month just past is at hand, and for every other the server is asked", () => {
  const view = { phase: "war", date: "1917-10", realwar: account({ month: "1917-09" }) };
  assert.deepEqual(accountAtHand(view, "1917-09"), lastMonth(view));
  assert.equal(accountAtHand(view, "1917-10"), null);
  assert.equal(accountAtHand(view, "1915-08"), null);
  assert.equal(accountAtHand({ ...view, phase: "ended" }, "1917-09"), null); // that is the ending's
});

test("text from the server stays text", () => {
  const panel = realWarPanel(account({ divergences: ["<img src=x>"] }), "France");
  assert.ok(panel.textContent.includes("<img src=x>"));
});
