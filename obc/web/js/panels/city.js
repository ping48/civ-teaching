// The cities the player holds, and what each of them makes.

import { button, confirmButton, counted, element, facts } from "../dom.js";

const ENDLESS = ["munitions", "food"]; // made month after month
const PURPOSES = {
  army: "Holds the line, moves and attacks.",
  heavy_artillery: "Moves slowly, and helps an attack by an army next to it.",
  tank_corps: "Makes trenches count for less when it attacks.",
  factory: "The city gets more work done every month.",
  fortress: "Walls that shelter whoever defends the city.",
  rail_depot: "Armies that start the month here can move further.",
  munitions: "Shells, which every attack uses. Made month after month.",
  food: "Food for the country. Made month after month.",
};

/** The queue with the item at this place moved by one, up (-1) or down (1). */
export function moveItem(queue, from, by) {
  const to = from + by;
  const moved = [...queue];
  if (to >= 0 && to < queue.length) [moved[from], moved[to]] = [moved[to], moved[from]];
  return moved;
}

export function removeItem(queue, at) {
  return queue.filter((_, i) => i !== at);
}

/** Whether these new orders would throw away work that has been done. */
export function losesWork(city, items) {
  // With no orders a city makes munitions.
  return city.progress > 0 && (items[0] ?? "munitions") !== (city.queue[0] ?? "munitions");
}

/** For each item in the queue, when it will be finished. */
export function queueNotes({ queue, options }) {
  const endless = queue.findIndex((item) => ENDLESS.includes(item));
  return queue.map((item, i) => {
    if (endless >= 0 && i > endless) {
      return `never reached: ${queue[endless]} goes on without end`;
    }
    if (ENDLESS.includes(item)) return "every month, until you change it";
    if (i && item === queue[0]) return "then once more"; // its months are those of the first
    const option = options.find((entry) => entry.item === item);
    if (option?.blocked) return `waiting: ${blockedBy(option)}`;
    if (!option?.months) return "";
    const months = counted(option.months, "month");
    return i ? `then ${months}` : `${months} left`;
  });
}

function blockedBy({ blocked }) {
  return blocked === "manpower" ? "not enough men" : blocked;
}

/** ui.city is the id of the city whose orders are open, if one is. */
export function cityPanel(context, ui) {
  const { view } = context;
  const own = Object.values(view.cities).filter((city) => city.controller === view.country);
  const open = own.find((city) => city.id === ui.city);
  return open ? cityOrders(context, ui, open) : cityList(context, ui, own);
}

/** The player's cities that have no orders. */
export function idleCities({ country, cities }) {
  return Object.values(cities).filter((city) => city.controller === country && !city.queue.length);
}

/** One order for all the cities that have none. */
function idleOrder({ view, locked, send }) {
  const count = idleCities(view).length;
  if (!count) return "";
  const choice = element("select", { ariaLabel: "What the cities without orders should make" },
    ...ENDLESS.map((item) => element("option", { value: item },
      item[0].toUpperCase() + item.slice(1))));
  return element("div", { className: "all-idle" },
    element("p", {}, `${counted(count, "city has", "cities have")} no orders. Have `
      + `${count === 1 ? "it" : "them all"} make, month after month:`),
    element("div", { className: "buttons" }, choice, button("Give the order",
      () => send({ type: "set_idle_cities", item: choice.value }, "cities"),
      { disabled: locked })));
}

function cityList(context, ui, own) {
  const { refresh, messageAt } = context;
  return [
    element("h2", {}, "Cities"),
    element("p", { className: "hint" },
      "Choose a city to give it orders. A city without orders makes munitions, so you can "
      + "leave it as it is."),
    messageAt("cities"),
    idleOrder(context),
    element("ul", { className: "rows" }, ...own.sort((a, b) => b.effort - a.effort).map((city) =>
      element("li", {}, button([
        element("strong", {}, city.name),
        element("span", {}, city.queue.length
          ? `${itemName(city, city.queue[0])}: ${queueNotes(city)[0]}`
          : "No orders: makes munitions"),
      ], () => {
        ui.city = city.id;
        refresh("h2");
      })))),
  ];
}

function cityOrders({ view, locked, send, messageAt, refresh }, ui, city) {
  const setQueue = (items) => send({ type: "set_queue", city_id: city.id, items }, city.id);
  // A button for new orders, that asks first if they throw work away.
  const change = (label, items, properties = {}) => {
    const settings = { ...properties, disabled: properties.disabled || locked };
    if (!losesWork(city, items)) return button(label, () => setQueue(items), settings);
    return confirmButton(label,
      `This loses the work already done on ${inWords(city, city.queue[0])}.`,
      "Yes, lose the work", () => setQueue(items), settings);
  };
  const notes = queueNotes(city);
  const { queue } = city;
  const begun = city.options.find((option) => option.item === queue[0]);
  return [
    button("All cities", () => {
      ui.city = null;
      refresh("h2");
    }, { className: "back" }),
    element("h2", {}, city.name),
    facts([
      ["Done in a month", `${city.effort} ${view.measured_in.work}`],
      ["Buildings", city.buildings.map((item) => itemName(city, item)).join(", ") || "None"],
    ]),
    messageAt(city.id),
    element("h3", {}, "Orders"),
    queue.length ? element("ol", { className: "queue" }, ...queue.map((item, i) => {
      const name = itemName(city, item);
      return element("li", {},
        element("div", {}, element("strong", {}, name),
          element("span", { className: "hint" }, notes[i])),
        element("div", { className: "buttons" },
          change("Up", moveItem(queue, i, -1), { ariaLabel: `Move ${name} up`, disabled: !i }),
          change("Down", moveItem(queue, i, 1),
            { ariaLabel: `Move ${name} down`, disabled: i === queue.length - 1 }),
          change("Remove", removeItem(queue, i), { ariaLabel: `Remove ${name}` })));
    })) : element("p", {}, "None. The city makes munitions every month until you give it something "
      + "else to do."),
    city.progress > 0 && begun ? element("p", { className: "warning" },
      `${city.progress} of ${begun.cost} of the work on ${inWords(city, queue[0])} is done. `
      + "Putting something else first loses that work.") : "",
    element("h3", {}, "Add to the orders"),
    element("ul", { className: "rows" }, ...city.options.map((option) => element("li", {},
      change([
        element("strong", {}, option.name),
        element("span", {}, PURPOSES[option.item] ?? ""),
        element("span", { className: "hint" }, costOf(option)),
      ], [...queue, option.item], { ariaLabel: `Add ${option.name}` })))),
  ];
}

function costOf(option) {
  const work = `Work needed: ${option.cost}`;
  if (option.blocked) return `${work}. Cannot be raised now: ${blockedBy(option)}`;
  if (ENDLESS.includes(option.item)) return `${work} for each`;
  return option.months ? `${work}, ${counted(option.months, "month")} here` : work;
}

/** Buildings that stand already are not among the options, so their names come from the id. */
function itemName(city, item) {
  const name = item.replaceAll("_", " ");
  return city.options.find((option) => option.item === item)?.name
    ?? name[0].toUpperCase() + name.slice(1);
}

function inWords(city, item) {
  return `the ${itemName(city, item).toLowerCase()}`;
}
