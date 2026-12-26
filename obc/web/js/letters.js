// A letter from someone the player's country follows, as a sheet of paper, and the card
// over the map on which the letters of a month arrive.

import { button, byId, element, monthName, onFirstClick } from "./dom.js";
import { realWarButton } from "./realwar.js";

const COMPOSITE = "Composite character \u2013 written for this game in the spirit of real letters "
  + "and diaries";

/** What a letter is called in a list: "Letter from Paul Hentschel". */
export function letterTitle({ kind, name }) {
  if (kind === "notice") return `Official notice: ${name}`;
  if (kind === "postcard") return `Postcard from ${name}`;
  return kind === "diary" ? `From the diary of ${name}` : `Letter from ${name}`;
}

/** "Dresden, September 1914" */
export function dateline({ place, date }) {
  return `${place[0].toUpperCase()}${place.slice(1)}, ${monthName(date)}`;
}

/** The letter that an event of the month tells of. */
export function letterOf(event, view) {
  return view.letters_received.find(({ person, letter }) =>
    person === event.data.person && letter === event.data.letter);
}

/** The sheet itself. An official notice is a form: it looks like no one's hand. */
export function letterPaper(letter) {
  const { kind, name, role, age, from, text, quotation, reader_note: note,
    see_realwar: month } = letter;
  const isNotice = kind === "notice";
  return element("article", { className: `paper ${kind}` },
    element("h2", { tabIndex: -1 }, letterTitle(letter)),
    isNotice ? "" : element("p", { className: "who" },
      `${role === "soldier" ? "Soldier" : "At home"}, ${age} years old in 1914, from ${from}`),
    element("p", { className: "place" }, isNotice ? monthName(letter.date) : dateline(letter)),
    element("div", { className: "words" }, ...text.split("\n\n").map((part) =>
      element("p", {}, part))),
    month ? element("p", { className: "real-context" },
      month === letter.date ? "What was really happening this month: "
        : "What had really happened: ",
      realWarButton(`See "In the real war", ${monthName(month)}`, month)) : "",
    element("footer", {},
      element("p", {}, COMPOSITE),
      note ? element("p", {}, note) : "",
      quotation ? element("p", {}, `Real words quoted here: ${quotation.source}`) : ""));
}

/** A list of letters, each of which opens. */
export function letterList(letters) {
  return element("ul", { className: "rows" }, ...letters.map((letter) =>
    element("li", {}, button([element("strong", {}, letterTitle(letter)),
      element("span", {}, monthName(letter.date))], () => openLetters([letter])))));
}

/** The letters one after the other over the page. They close with Escape or the button,
 *  and never with the Enter that ended the month: the focus begins on the heading. */
export function openLetters(letters) {
  if (!letters.length) return;
  const card = byId("letter-card");
  let at = 0;
  const turnTo = (index) => {
    at = index;
    const isLast = at === letters.length - 1;
    card.replaceChildren(letterPaper(letters[at]), element("div", { className: "buttons" },
      letters.length > 1 ? element("span", { className: "hint" },
        `${at + 1} of ${letters.length}`) : "",
      button(isLast ? "Put it away" : "Next letter",
        onFirstClick(() => (isLast ? card.close() : turnTo(at + 1))))));
    card.scrollTop = 0;
    card.querySelector("h2").focus({ preventScroll: true });
  };
  if (!card.open) card.showModal();
  turnTo(0);
}

export function closeLetters() {
  byId("letter-card").close();
}

/** Whether the player is reading. The game's own keys then do nothing. */
export function isReading() {
  return byId("letter-card").open;
}
