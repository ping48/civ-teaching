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

/** A button that first asks, in its own place on the page, whether it is meant. The safe
 *  answer comes first and has the focus, and the second click of a double-click, which
 *  was meant for the button itself, answers nothing. */
export function confirmButton(label, question, yes, onYes, properties = {}) {
  const holder = element("div", { className: "confirm" });
  const ask = button(label, () => {
    const no = button("No, go back", (event) => {
      if (event.detail > 1) return;
      holder.classList.remove("open");
      holder.replaceChildren(ask);
      ask.focus();
    }, { className: "no" });
    holder.classList.add("open");
    holder.replaceChildren(element("p", {}, question),
      element("div", { className: "buttons" }, no,
        button(yes, (event) => event.detail > 1 || onYes())));
    no.focus();
  }, properties);
  holder.append(ask);
  return holder;
}

/** Whether such a button is waiting for its answer somewhere on the page. */
export function questionOpen() {
  return Boolean(document.querySelector(".confirm.open"));
}

/** Answer it with no. */
export function takeBackQuestion() {
  document.querySelector(".confirm.open .no")?.click();
}

/** "A", "A and B", "A, B and C" */
export function listed(words) {
  return words.length < 2 ? words.join("")
    : `${words.slice(0, -1).join(", ")} and ${words.at(-1)}`;
}

/** "1 city", "3 cities" */
export function counted(count, one, many = `${one}s`) {
  return `${count} ${count === 1 ? one : many}`;
}
