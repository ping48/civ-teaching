// The ending: the player's country beside the real one. Everything it says of how the
// war went comes from the server's verdict.

import { button, element, monthName } from "./dom.js";
import { letterList } from "./letters.js";
import { inText } from "./places.js";
import { realWarPanel } from "./realwar.js";

/** The wars still going on, as "A is at war with B, and C is at war with D", or "". */
export function warsLeft({ countries }) {
  return Object.values(countries).flatMap((one) => one.at_war_with
    .filter((other) => one.id < other)
    .map((other) => `${inText(one.name)} is at war with ${inText(countries[other].name)}`))
    .join(", and ");
}

/** What a player who kept the peace of 1914 reads of the real war. The figures of each
 *  country begin and end with its own part in it, not with the war. */
export const REAL_WAR_CAME = "It did come, in the first days of August 1914, and it lasted until "
  + "November 1918. The figures below for the real country cover its whole part in that war.";

/** playAgain(): go back to the start screen. */
export function endingPage(view, playAgain) {
  const { verdict, you, events, date } = view;
  const isPeace = events.some((event) => event.kind === "peace_1914");
  const name = inText(you.name);
  const real = `The real ${you.name}`;
  return [
    element("p", { className: "dateline" }, monthName(date)),
    element("h1", { tabIndex: -1 }, isPeace ? "The war that did not come"
      : `How the war ended for ${name}`),
    ...(isPeace ? peaceOf1914(view) : []),
    element("h2", {}, `Your ${you.name} and the real one`),
    element("p", {}, `Here is ${name} at the end of your game beside the real country at the end `
      + "of the war: the men it lost, the hunger at home, the cities it held, and whether its "
      + "government survived. It shows what changed because of what you and the others decided."),
    ...verdict.measures.map((measure) => element("section", { className: "measure" },
      element("h3", {}, measure.label),
      element("dl", {},
        element("div", {}, element("dt", {}, "You"),
          element("dd", {}, measure.yours_text)),
        element("div", { className: "real" }, element("dt", {}, real),
          element("dd", {}, measure.real_text))),
      element("p", {}, measure.sentence))),
    element("h2", {}, "In short"),
    element("p", { className: "narrative" }, verdict.summary),
    ...(view.letters_received.length ? [element("h2", {}, "The letters you received"),
      letterList(view.letters_received)] : []),
    // Empty until the server sends the real history of the month.
    realWarPanel(view.realwar),
    button("Play again", playAgain, { className: "main" }),
  ];
}

function peaceOf1914(view) {
  const wars = warsLeft(view);
  return [
    element("p", { className: "narrative" }, "In this game the great powers did not go to war with "
      + "each other in the summer of 1914."
      + (wars ? ` The fighting stayed small: ${wars}.` : "")),
    element("section", { className: "real-war" },
      element("h2", {}, "In the real war"),
      // Why it came is for the real-history texts to say.
      element("p", {}, REAL_WAR_CAME)),
  ];
}
