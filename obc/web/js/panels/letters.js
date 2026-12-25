// "Letters": the two people the country follows, and all that has come from them.

import { button, element, monthName } from "../dom.js";
import { letterTitle, openLetters } from "../letters.js";

/** What is known of someone, in a sentence. */
export function whereabouts({ role, name, alive, unit, cut_off: cutOff, from }) {
  if (!alive) return `${name} is dead.`;
  if (cutOff) return `${from} is in enemy hands. No post comes from there.`;
  if (role === "home") return `At home in ${from}.`;
  return unit ? "Serving in one of your armies." : "Not with any of your armies now.";
}

export function lettersPanel({ view, showArmy }) {
  if (!view.people.length) {
    return [element("h2", {}, "Letters"), element("p", {}, "Nobody has written yet.")];
  }
  const received = view.letters_received;
  return [
    element("h2", {}, "Letters"),
    element("p", { className: "hint" }, "Your country follows two people through the war. They "
      + "are composite characters, made up for this game. What you order decides what happens "
      + "to them."),
    element("ul", { className: "cards" }, ...view.people.map((person) => element("li", {},
      element("h3", {}, person.name),
      element("p", { className: "hint" }, `${person.occupation}, ${person.from}, `
        + `${person.age} years old in 1914`),
      element("p", {}, person.bio),
      element("p", {}, element("strong", {}, whereabouts(person))),
      person.unit ? button("Show the army", () => showArmy(person.unit)) : ""))),
    element("h3", {}, "All letters so far"),
    received.length ? element("ul", { className: "rows" }, ...received.map((letter) =>
      element("li", {}, button([element("strong", {}, letterTitle(letter)),
        element("span", {}, monthName(letter.date))], () => openLetters([letter])))))
      : element("p", {}, "None yet."),
  ];
}
