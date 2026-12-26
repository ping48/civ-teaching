// The server's routes. Every call returns the answer or throws an ApiError whose
// message can be shown to the player.

class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status; // 0 if the server could not be reached
  }
}

/** [{id, name, briefing}] */
export async function listCountries() {
  return request("/api/countries");
}

/** [{id, player, date, phase, updated}], the latest played first */
export async function listGames() {
  return request("/api/games");
}

/** {id} */
export async function createGame(player) {
  return request("/api/games", { player });
}

export async function getView(id) {
  return request(gamePath(id));
}

/** The [q, r] of every hex the army could be ordered to. */
export async function reachable(id, unitId) {
  return request(`${gamePath(id)}/reachable/${encodeURIComponent(unitId)}`);
}

/** The [q, r] of every city the army could be sent to by rail. */
export async function railway(id, unitId) {
  return request(`${gamePath(id)}/rail/${encodeURIComponent(unitId)}`);
}

/** What really happened in a month that has begun in the game, like view.realwar. */
export async function getRealMonth(id, month) {
  return request(`${gamePath(id)}/realwar/${encodeURIComponent(month)}`);
}

/** {events, view} */
export async function act(id, action) {
  return request(`${gamePath(id)}/actions`, action);
}

/** {events, view}. turn is the month the player means to end: the server refuses
 *  if that month is already over. */
export async function endTurn(id, turn) {
  return request(`${gamePath(id)}/end-turn`, { turn });
}

function gamePath(id) {
  return `/api/games/${encodeURIComponent(id)}`;
}

async function request(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  let response;
  let answer;
  try {
    response = await fetch(path, options);
    answer = await response.json();
  } catch {
    if (response) throw new ApiError("The game server had a problem.", response.status);
    throw new ApiError("The game server does not answer. Is it still running?", 0);
  }
  if (!response.ok) {
    throw new ApiError(answer.error ?? "The game server had a problem.", response.status);
  }
  return answer;
}
