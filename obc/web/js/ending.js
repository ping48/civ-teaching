// The ending: the player's country beside the real one. Everything it says of how the
// war went comes from the server's verdict.

import { button, element, monthName } from "./dom.js";
import { letterList } from "./letters.js";
import { inText } from "./places.js";
import { realWarButton, realWarPanel } from "./realwar.js";

/** The wars still going on, as "A is at war with B, and C is at war with D", or "". */
export function warsLeft({ countries }) {
  return Object.values(countries).flatMap((one) => one.at_war_with
    .filter((other) => one.id < other)
    .map((other) => `${inText(one.name)} is at war with ${inText(countries[other].name)}`))
    .join(", and ");
}

/** For a player who kept the peace of 1914. The figures of each country begin and end with
 *  its own part in the war, not with the war. */
export const REAL_FIGURES = "The figures below for the real country cover its whole part in the "
  + "real war.";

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
    ...(verdict.how_it_fought ? [element("p", { className: "narrative" }, verdict.how_it_fought)]
      : []),
    element("h2", {}, "In short"),
    element("p", { className: "narrative" }, verdict.summary),
    ...(view.letters_received.length ? [element("h2", {}, "The letters you received"),
      letterList(view.letters_received)] : []),
    ...(isPeace ? [] : [realWarPanel(view.realwar, you.name,
      ...(view.realwar.month ? [realWarButton(`Read of ${monthName(view.realwar.month)}, the last `
        + "month of your game", view.realwar.month)] : []))]),
    button("Play again", playAgain, { className: "main" }),
  ];
}

function peaceOf1914(view) {
  const wars = warsLeft(view);
  return [
    element("p", { className: "narrative" }, "In this game the great powers did not go to war with "
      + "each other in the summer of 1914."
      + (wars ? ` The fighting stayed small: ${wars}.` : "")),
    realWarPanel(view.realwar, view.you.name, element("p", {}, REAL_FIGURES)),
  ];
}
