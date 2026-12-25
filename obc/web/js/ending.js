// The ending: the player's country beside the real one. Everything it says of how the
// war went comes from the server's verdict.

import { button, element, listed, monthName } from "./dom.js";
import { inText } from "./places.js";
import { realWarPanel } from "./realwar.js";

const HUNGER = ["Always enough to eat", "Short of food at times",
  "Short of food, the weakest suffering most", "Severe hunger", "Famine"];

/** A measure's value as a reader would put it. */
export function inWords({ key }, value) {
  switch (key) {
    case "hunger": return HUNGER[value];
    case "territory":
      return value ? `${Math.abs(value)} ${value > 0 ? "more" : "fewer"}` : "As many as in 1914";
    case "government": return value ? "Survived" : "Did not survive";
    default: return value.toLocaleString("en-GB");
  }
}

/** The wars still going on, as "A and B". */
export function warsLeft({ countries }) {
  return Object.values(countries).flatMap((one) => one.at_war_with
    .filter((other) => one.id < other)
    .map((other) => listed([inText(one.name, true), inText(countries[other].name)])));
}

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
    ...verdict.measures.map((measure) => element("section", { className: "measure" },
      element("h3", {}, measure.label),
      element("dl", {},
        element("div", {}, element("dt", {}, "You"),
          element("dd", {}, inWords(measure, measure.yours))),
        element("div", { className: "real" }, element("dt", {}, real),
          element("dd", {}, inWords(measure, measure.real)))),
      element("p", {}, measure.sentence))),
    element("h2", {}, "In short"),
    element("p", { className: "narrative" }, verdict.summary),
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
      + (wars.length ? ` The fighting stayed small: ${wars.join("; ")} are at war.` : "")),
    element("section", { className: "real-war" },
      element("h2", {}, "In the real war"),
      // Why it came is for the real-history texts to say.
      element("p", {}, "It did come, in the first days of August 1914.")),
  ];
}
