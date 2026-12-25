// Building bits of the page. Text is always set as text, never as HTML.

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
  "September", "October", "November", "December"];

export const byId = (id) => document.getElementById(id);

/** An element with these properties, holding these elements or texts. */
export function element(tag, properties = {}, ...children) {
  const made = Object.assign(document.createElement(tag), properties);
  made.append(...children.map((child) => (child instanceof Node ? child : String(child))));
  return made;
}

export function button(label, onClick, properties = {}) {
  const made = element("button", { type: "button", ...properties }, ...[label].flat());
  made.addEventListener("click", onClick);
  return made;
}

/** A small table of [name, value] pairs. */
export function facts(entries) {
  return element("dl", { className: "facts" }, ...entries.flatMap(([name, value]) =>
    [element("dt", {}, name), element("dd", {}, value)]));
}

/** "1914-08" as "August 1914" */
export function monthName(date) {
  const [year, month] = date.split("-");
  return `${MONTHS[month - 1]} ${year}`;
}
