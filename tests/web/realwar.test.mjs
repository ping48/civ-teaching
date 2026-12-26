import assert from "node:assert/strict";
import { test } from "node:test";

import { NOT_WRITTEN, realWarPanel } from "../../obc/web/js/realwar.js";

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
  assert.match(find(panel, "h2")[0].textContent, /^In the real war\s+August 1915$/);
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

test("text from the server stays text", () => {
  const panel = realWarPanel(account({ divergences: ["<img src=x>"] }), "France");
  assert.ok(panel.textContent.includes("<img src=x>"));
});
