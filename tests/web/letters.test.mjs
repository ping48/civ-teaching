import assert from "node:assert/strict";
import { test } from "node:test";

import { dateline, letterList, letterOf, letterPaper, letterTitle } from "../../obc/web/js/letters.js";
import { groupEvents } from "../../obc/web/js/panels/feed.js";
import { whereabouts } from "../../obc/web/js/panels/letters.js";

/** As much of a page as a sheet of paper needs. */
class Node {
  children = [];
  append(...children) { this.children.push(...children); }
  addEventListener() {}
  get textContent() {
    return this.children.map((child) => child.textContent ?? child).join("\n");
  }
}
globalThis.Node = Node;
globalThis.document = { createElement: () => new Node() };

const letter = (more) => ({ person: "paul", letter: "one", kind: "letter", name: "Paul Hentschel",
  role: "soldier", age: 22, from: "Dresden", date: "1914-09", place: "at the front near Lille",
  text: "Dear Mother,\n\nI am well.", quotation: null, ...more });

test("a letter says who writes, from where and when, and that the writer is made up", () => {
  const text = letterPaper(letter()).textContent;
  assert.equal(dateline(letter()), "At the front near Lille, September 1914");
  for (const part of ["Letter from Paul Hentschel", "At the front near Lille, September 1914",
    "I am well.", "Composite character"]) assert.ok(text.includes(part), part);
  assert.ok(!text.includes("Real words"));
});

test("real words are shown with their source", () => {
  const text = letterPaper(letter({ quotation: { source: "A real book, 1916" } })).textContent;
  assert.ok(text.includes("A real book, 1916"));
});

test("a note on what is invented stands under the letter, if there is one", () => {
  const note = "The <i>headman</i> is invented.";
  assert.ok(letterPaper(letter({ reader_note: note })).textContent.includes(note));
  assert.ok(!letterPaper(letter()).textContent.includes("null"));
});

test("text from the server stays text", () => {
  assert.ok(letterPaper(letter({ text: "<b>no</b>" })).textContent.includes("<b>no</b>"));
});

test("a notice is a form and not a letter", () => {
  const paper = letterPaper(letter({ kind: "notice" }));
  assert.equal(paper.className, "paper notice");
  assert.equal(letterTitle(letter({ kind: "notice" })), "Official notice: Paul Hentschel");
  assert.equal(letterTitle(letter({ kind: "diary" })), "From the diary of Paul Hentschel");
});

test("a letter may point to what really happened, and most do not", () => {
  const text = letterPaper(letter({ see_realwar: "1914-08" })).textContent;
  assert.match(text, /What had really happened:\s+See "In the real war", August 1914/);
  assert.ok(!letterPaper(letter()).textContent.includes("In the real war"));
});

test("a letter that points to its own month says so", () => {
  const text = letterPaper(letter({ see_realwar: "1914-09" })).textContent;
  assert.match(text, /What was really happening this month:\s+See "In the real war", September 1914/);
});

test("a postcard is called one", () => {
  assert.equal(letterTitle(letter({ kind: "postcard" })), "Postcard from Paul Hentschel");
});

test("a list of letters names each with its month", () => {
  const list = letterList([letter(), letter({ kind: "notice", date: "1914-11" })]).textContent;
  for (const part of ["Letter from Paul Hentschel", "September 1914",
    "Official notice: Paul Hentschel", "November 1914"]) assert.ok(list.includes(part), part);
});

test("letters have their own place in the news, and each leads to its text", () => {
  const event = { kind: "letter", text: "A letter", data: { person: "paul", letter: "two" } };
  assert.deepEqual(groupEvents([event], "germany").map(({ name }) => name), ["Letters"]);
  const view = { letters_received: [letter(), letter({ letter: "two" })] };
  assert.equal(letterOf(event, view), view.letters_received[1]);
});

test("what is known of someone is said in a sentence", () => {
  const paul = { role: "soldier", name: "Paul", from: "Dresden", alive: true, unit: "g_1" };
  assert.match(whereabouts(paul), /one of your armies/);
  assert.match(whereabouts({ ...paul, alive: false, unit: null }), /dead/);
  assert.match(whereabouts({ ...paul, role: "home", unit: null, cut_off: true }), /enemy hands/);
});
