// The start screen: the seven countries, and the saved games to go on with.

import * as api from "./api.js";
import { byId, button, element, monthName, onFirstClick } from "./dom.js";
import { COUNTRY_COLOURS } from "./map.js";
import { inText } from "./places.js";

let starting = false; // a new game is being made

/** Show the start screen, with what went wrong if something did. */
export async function openStart(problem = null) {
  byId("start").hidden = false;
  showStartError(problem);
  try {
    const [countries, games] = await Promise.all([api.listCountries(), api.listGames()]);
    const names = Object.fromEntries(countries.map(({ id, name }) => [id, name]));
    byId("countries").replaceChildren(...countries.map(countryCard));
    byId("saved").hidden = !games.length;
    byId("saved-games").replaceChildren(...games.map((game) => element("li", {},
      element("a", { href: `#${game.id}` }, `${names[game.player]}, ${monthName(game.date)}`),
      element("span", { className: "hint" },
        ` last played ${new Date(game.updated).toLocaleString("en-GB",
          { dateStyle: "medium", timeStyle: "short" })}`))));
  } catch (error) {
    showStartError(error);
  }
}

function countryCard({ id, name, briefing }) {
  const card = element("li", {},
    element("h3", {}, name),
    element("p", {}, briefing),
    button(`Choose ${inText(name)}`, onFirstClick(() => startGame(id))));
  card.style.setProperty("--country", COUNTRY_COLOURS[id]);
  return card;
}

async function startGame(country) {
  if (starting) return;
  starting = true;
  try {
    location.hash = (await api.createGame(country)).id;
  } catch (error) {
    showStartError(error);
  } finally {
    starting = false;
  }
}

function showStartError(error) {
  byId("start-error").hidden = !error;
  byId("start-error").textContent = error?.message ?? "";
}
