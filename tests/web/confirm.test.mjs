import assert from "node:assert/strict";
import { test } from "node:test";

import { confirmButton } from "../../obc/web/js/dom.js";

/** As much of a page as a question needs. */
class Node {
  classList = { add() {}, remove() {} };
  children = [];
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  addEventListener(_, listener) { this.click = (detail = 1) => listener({ detail }); }
  focus() {}
}
globalThis.Node = Node;
globalThis.document = { createElement: () => new Node() };

/** A question that has been opened, and the count of times it was answered with yes. */
function opened() {
  const answers = { yes: 0 };
  const holder = confirmButton("End", "Sure?", "Yes", () => { answers.yes += 1; });
  const [ask] = holder.children;
  ask.click();
  const [no, yes] = holder.children[1].children;
  return { answers, holder, ask, no, yes };
}

test("the second click of a double-click never answers the question", () => {
  const { answers, holder, ask, no, yes } = opened();
  yes.click(2);
  no.click(2);
  assert.equal(answers.yes, 0);
  assert.notEqual(holder.children[0], ask); // still asking
});

test("a click or a key answers it, and the safe answer stands first", () => {
  for (const clicks of [1, 0]) {
    const { answers, yes } = opened();
    yes.click(clicks);
    assert.equal(answers.yes, 1);
  }
  const { answers, holder, ask, no } = opened();
  no.click();
  assert.equal(answers.yes, 0);
  assert.deepEqual(holder.children, [ask]);
});
