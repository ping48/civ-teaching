// The map on its canvas: drawing, panning, zooming, and telling which hex the
// pointer is on. It draws what the last view says and decides nothing.
//
// World coordinates are pixels at hex size 1. The camera is the world point in the
// middle of the canvas and the hex size on screen.

import { hexToPixel, pixelToHex } from "./hex.js";
import { canAct } from "./places.js";

// Chosen, as they look on the map, to stay apart from each other, from the sea and from
// neutral land for people with each kind of colour blindness. Counters carry the
// country's letters as well.
export const COUNTRY_COLOURS = {
  germany: "#2f5454",
  austria: "#e4d275",
  ottoman: "#451818",
  france: "#5566c4",
  britain: "#785418",
  russia: "#91cd8c",
  italy: "#388959",
  serbia: "#402b5f",
  belgium: "#d9843f",
  bulgaria: "#b45f8f",
  romania: "#5cb1cb",
  greece: "#8690e8",
  usa: "#181878",
};

const COUNTRY_CODES = {
  germany: "GE", austria: "AH", ottoman: "OT", france: "FR", britain: "GB", russia: "RU",
  italy: "IT", serbia: "SE", belgium: "BE", bulgaria: "BU", romania: "RO", greece: "GR", usa: "US",
};

const INK = "#2f2a22";
const PAPER = "#f3ecdc";
const COAST = "#24414f";
const SEA_COLOUR = "#e3ecef"; // paler than any land
const NEUTRAL_COLOUR = "#cbc7bd";
const SELECTED_COLOUR = "#fff6c8";
const TARGET_COLOUR = "#b3261e";
const RAIL_COLOUR = "#0b4a8f";
const LAND_COLOURS = {
  p: "#ece4d2", f: "#ccd0b0", h: "#dccfae", m: "#bdb09a", s: "#c6d0c4", d: "#f0dfae",
};
const FOG_COLOUR = "#5c5a54";
const COUNTRY_TINT = 0.72; // how much of the country's colour covers the land's
const FOG_VEIL = 0.2; // how much of the fog's colour covers what is out of sight

const MIN_SIZE = 10;
const MAX_SIZE = 64;
const DEFAULT_SIZE = 25;
const SOME_LABELS_SIZE = 20; // from this hex size on, cities are named where there is room
const ALL_LABELS_SIZE = 32; // and from this one on, every city is
const TERRAIN_MARKS_SIZE = 18;
const COUNTER_ROWS_SIZE = 17; // from here on a counter has room for two rows
const DRAG_THRESHOLD = 5; // pixels the pointer may slip in a click

const FONT = "system-ui, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif";

// Corner i of a pointy-top hex of size 1, clockwise from the upper right.
const CORNERS = [-30, 30, 90, 150, 210, 270].map((degrees) => {
  const angle = (degrees * Math.PI) / 180;
  return [Math.cos(angle), Math.sin(angle)];
});
// The neighbour across the edge from corner i to corner i + 1.
const EDGE_NEIGHBOURS = [[1, 0], [0, 1], [-1, 1], [-1, 0], [0, -1], [1, -1]];

// Terrain marks as strokes, in hex sizes from the hex's centre.
const TERRAIN_MARKS = {
  m: [[[-0.5, 0.2], [-0.2, -0.35], [0.1, 0.2]], [[0.05, 0.1], [0.25, -0.2], [0.5, 0.2]]],
  h: [[[-0.5, 0.15], [-0.35, -0.05], [-0.15, -0.05], [0, 0.15]],
    [[0.05, 0.25], [0.2, 0.05], [0.4, 0.05], [0.55, 0.25]]],
  f: [[[-0.35, 0.2], [-0.35, -0.15]], [[-0.45, 0], [-0.35, -0.15], [-0.25, 0]],
    [[0.05, 0.35], [0.05, 0]], [[-0.05, 0.15], [0.05, 0], [0.15, 0.15]],
    [[0.4, 0.15], [0.4, -0.2]], [[0.3, -0.05], [0.4, -0.2], [0.5, -0.05]]],
  s: [[[-0.5, -0.1], [-0.1, -0.1]], [[0.1, 0.05], [0.5, 0.05]], [[-0.35, 0.25], [0.05, 0.25]]],
  d: [[[-0.4, 0], [-0.34, 0]], [[0, -0.2], [0.06, -0.2]], [[0.35, 0.05], [0.41, 0.05]],
    [[-0.05, 0.25], [0.01, 0.25]]],
};

/**
 * onSelectUnit(unit): one of the player's own armies was clicked.
 * onHexClick({q, r}): any other hex on the map was clicked.
 * onHover({q, r} | null, {x, y}): the pointer is over this hex, at this place on the page.
 */
export function createMap(canvas, { onSelectUnit, onHexClick, onHover = () => {} }) {
  const context = canvas.getContext("2d");
  const camera = { x: 0, y: 0, size: DEFAULT_SIZE };
  let width = 0;
  let height = 0;
  let ratio = 1; // screen pixels to a page pixel
  let pixelQuery = null;
  let view = null;
  let tiles = []; // what drawing needs of each hex, worked out once per view
  let bounds = null;
  let unitsByHex = new Map();
  let names = {}; // the last answer of citiesToName
  let highlights = [];
  let targets = [];
  let stations = [];
  let selected = null;
  let frameWaiting = false;

  /** Show this view of the game. */
  function render(newView) {
    view = newView;
    tiles = prepareTiles(view);
    bounds = boundsOf(tiles);
    unitsByHex = new Map(Object.values(view.units).map((unit) => [unit.hex.join(","), unit]));
    redraw();
  }

  /** Mark the hexes [q, r] the selected army can go to, the cities it can reach only by
   *  rail, the armies it can attack, and the hex it stands on itself. */
  function setHighlights(hexes, { attack = [], rail = [], from = null } = {}) {
    highlights = hexes;
    stations = rail;
    targets = attack;
    selected = from;
    redraw();
  }

  /** Bring a hex to the middle, at the usual zoom. */
  function centreOn(hex) {
    camera.size = DEFAULT_SIZE;
    lookAt(hex);
  }

  /** Bring a hex to the middle, or as near to it as the edge of the map allows. */
  function lookAt([q, r]) {
    const { x, y } = hexToPixel(q, r, 1);
    moveCamera(x, y);
  }

  function redraw() {
    if (frameWaiting) return;
    frameWaiting = true;
    requestAnimationFrame(() => {
      frameWaiting = false;
      if (view && width && height) draw();
    });
  }

  // ---- Drawing

  function draw() {
    if (window.devicePixelRatio !== ratio) setPixels();
    // One hex beyond the outermost centres, so that nothing of the map is out of reach.
    camera.x = keepInside(camera.x, bounds.left - 1, bounds.right + 1, width / 2 / camera.size);
    camera.y = keepInside(camera.y, bounds.top - 1, bounds.bottom + 1, height / 2 / camera.size);
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.fillStyle = PAPER; // beyond the edge of the map
    context.fillRect(0, 0, width, height);
    context.lineJoin = "round";
    context.lineCap = "round";
    const { size } = camera;
    const shown = tiles.filter((tile) => isOnScreen(tile.x, tile.y));
    drawTiles(shown, size);
    if (size >= TERRAIN_MARKS_SIZE) drawTerrainMarks(shown, size);
    drawEdges(shown, "coast", COAST, Math.max(1.6, size / 12));
    drawEdges(shown, "border", INK, Math.max(1.8, size / 9));
    drawHighlights(size);
    const cities = Object.values(view.cities).filter((city) => isHexOnScreen(city.hex));
    cities.forEach((city) => drawCity(city, size));
    for (const unit of Object.values(view.units)) {
      if (isHexOnScreen(unit.hex)) drawUnit(unit, size);
    }
    // Labels last, so that no counter hides a name.
    const named = citiesToName(size);
    cities.filter((city) => named.has(city.id)).forEach((city) => drawCityName(city, size));
  }

  function drawTiles(shown, size) {
    for (const tile of shown) {
      context.fillStyle = tile.fill;
      context.beginPath();
      addHex(tile.x, tile.y, size + 0.6); // a little over, to leave no gaps
      context.fill();
    }
  }

  function drawTerrainMarks(shown, size) {
    context.beginPath();
    for (const tile of shown) {
      if (!tile.marks) continue;
      const [x, y] = toScreen(tile.x, tile.y);
      for (const stroke of tile.marks) {
        stroke.forEach(([dx, dy], i) => {
          if (i) context.lineTo(x + dx * size, y + dy * size);
          else context.moveTo(x + dx * size, y + dy * size);
        });
      }
    }
    context.strokeStyle = "rgba(47, 42, 34, 0.38)";
    context.lineWidth = Math.max(1, size / 24);
    context.stroke();
  }

  function drawEdges(shown, kind, colour, lineWidth) {
    context.beginPath();
    for (const tile of shown) {
      for (const edge of tile[kind]) {
        context.moveTo(...cornerOnScreen(tile, edge));
        context.lineTo(...cornerOnScreen(tile, (edge + 1) % 6));
      }
    }
    context.strokeStyle = colour;
    context.lineWidth = lineWidth;
    context.stroke();
  }

  function drawHighlights(size) {
    context.beginPath();
    for (const [q, r] of highlights) addHexAt(q, r, size * 0.9);
    context.fillStyle = "rgba(255, 246, 200, 0.5)";
    context.fill();
    context.strokeStyle = INK;
    context.lineWidth = 1.2;
    context.setLineDash([4, 3]);
    context.stroke();
    context.setLineDash([]);

    context.beginPath();
    for (const [q, r] of targets) addHexAt(q, r, size * 0.9);
    context.strokeStyle = TARGET_COLOUR;
    context.lineWidth = 3;
    context.stroke();

    drawStations(size);

    if (!selected) return;
    context.beginPath();
    addHexAt(...selected, size * 0.92);
    context.fillStyle = "rgba(255, 246, 200, 0.65)";
    context.fill();
    context.strokeStyle = INK;
    context.lineWidth = 5;
    context.stroke();
    context.strokeStyle = SELECTED_COLOUR;
    context.lineWidth = 2.5;
    context.stroke();
  }

  /** Cities to be reached by rail: a ring of railway track, where a march has a pale hex. */
  function drawStations(size) {
    context.strokeStyle = PAPER;
    context.lineWidth = Math.max(5, size * 0.26);
    ringStations(size);
    context.strokeStyle = RAIL_COLOUR;
    context.lineWidth = Math.max(4, size * 0.2);
    context.lineCap = "butt";
    context.setLineDash([size * 0.08, size * 0.14]); // the sleepers
    ringStations(size);
    context.setLineDash([]);
    context.lineWidth = Math.max(1.5, size * 0.07); // and the rail
    ringStations(size);
    context.lineCap = "round";
  }

  function ringStations(size) {
    context.beginPath();
    for (const hex of stations) {
      const [x, y] = hexOnScreen(hex);
      context.moveTo(x + size * 0.72, y);
      context.arc(x, y, size * 0.72, 0, 2 * Math.PI);
    }
    context.stroke();
  }

  function drawCity(city, size) {
    const [x, y] = hexOnScreen(city.hex);
    const radius = Math.max(2, size * (city.capital ? 0.2 : 0.13));
    context.beginPath();
    context.arc(x, y, radius, 0, 2 * Math.PI);
    context.fillStyle = city.capital ? INK : PAPER;
    context.fill();
    context.strokeStyle = city.capital ? PAPER : INK;
    context.lineWidth = 1.5;
    context.stroke();
  }

  /** The ids of the cities whose names are shown at this zoom: all of them close by, the
   *  capitals always, and in between those whose names cover no counter and no other
   *  name. Worked out anew only when the zoom or the view changes, for the whole map, so
   *  that names do not come and go as it is moved. */
  function citiesToName(size) {
    if (names.view === view && names.size === size) return names.ids;
    const taken = Object.values(view.units).map(({ hex: [q, r] }) => {
      const { x, y } = hexToPixel(q, r, size);
      return { left: x - size * 0.75, right: x + size * 0.75, top: y - size * 0.5,
        bottom: y + size * 0.5 };
    });
    const ids = new Set();
    for (const city of byClaimToName(Object.values(view.cities), view.country)) {
      const { points, below } = setNameFont(city, size);
      const { x, y } = hexToPixel(...city.hex, size);
      const half = context.measureText(city.name).width / 2 + 3;
      const box = { left: x - half, right: x + half, top: y + below, bottom: y + below + points };
      const free = size >= SOME_LABELS_SIZE && taken.every((other) => box.right < other.left
        || other.right < box.left || box.bottom < other.top || other.bottom < box.top);
      if (city.capital || size >= ALL_LABELS_SIZE || free) {
        ids.add(city.id);
        taken.push(box);
      }
    }
    names = { view, size, ids };
    return ids;
  }

  /** Set the font for a city's name, and say how tall it is and how far below the city
   *  it goes. */
  function setNameFont(city, size) {
    const points = city.capital ? clamp(size * 0.5, 12, 17) : clamp(size * 0.36, 11, 15);
    context.font = `${city.capital ? 700 : 500} ${points}px ${FONT}`;
    const below = Math.max(5, size * (unitsByHex.has(city.hex.join(",")) ? 0.56 : 0.26));
    return { points, below };
  }

  function drawCityName(city, size) {
    const [x, y] = hexOnScreen(city.hex);
    const { below } = setNameFont(city, size);
    context.textAlign = "center";
    context.textBaseline = "top";
    context.strokeStyle = "rgba(243, 236, 220, 0.9)";
    context.lineWidth = 3.5;
    context.strokeText(city.name, x, y + below);
    context.fillStyle = INK;
    context.fillText(city.name, x, y + below);
  }

  /** A counter: the country's colour and letters, a pip for each level of digging in,
   *  the strength, a letter for guns and tanks, and a dot on one's own that can still
   *  act. Far out there is room for the country's letters only. */
  function drawUnit(unit, size) {
    const [x, y] = hexOnScreen(unit.hex);
    const w = size * 1.45;
    const h = size * 0.98;
    const left = x - w / 2;
    const top = y - h / 2;
    const colour = COUNTRY_COLOURS[unit.owner];
    context.fillStyle = colour;
    context.fillRect(left, top, w, h);
    context.strokeStyle = PAPER;
    context.lineWidth = Math.max(2.5, size / 9);
    context.strokeRect(left, top, w, h);
    context.strokeStyle = INK;
    context.lineWidth = Math.max(1, size / 22);
    context.strokeRect(left, top, w, h);

    context.fillStyle = isDark(colour) ? PAPER : INK;
    context.textAlign = "left";
    context.textBaseline = "middle";
    const code = COUNTRY_CODES[unit.owner];
    if (size < COUNTER_ROWS_SIZE) {
      context.textAlign = "center";
      context.font = `700 ${size * 0.8}px ${FONT}`;
      context.fillText(code, x, y + size * 0.05);
    } else {
      context.font = `700 ${size * 0.38}px ${FONT}`;
      context.fillText(code, left + size * 0.13, top + size * 0.25);
      const pip = size * 0.16;
      for (let i = 0; i < unit.entrench; i++) {
        context.fillRect(left + size * 0.7 + i * pip * 1.4, top + size * 0.16, pip, pip);
      }
      const letter = { heavy_artillery: "G ", tank_corps: "T " }[unit.kind] ?? "";
      context.font = `700 ${size * 0.5}px ${FONT}`;
      context.textAlign = "center";
      context.fillText(letter + unit.strength, x, top + size * 0.69);
    }
    if (canAct(unit, view)) {
      context.beginPath();
      context.arc(left + w, top, Math.max(3, size * 0.17), 0, 2 * Math.PI);
      context.fillStyle = SELECTED_COLOUR;
      context.fill();
      context.strokeStyle = INK;
      context.lineWidth = 1.5;
      context.stroke();
    }
  }

  function addHexAt(q, r, size) {
    const { x, y } = hexToPixel(q, r, 1);
    addHex(x, y, size);
  }

  function addHex(worldX, worldY, size) {
    const [x, y] = toScreen(worldX, worldY);
    CORNERS.forEach(([cx, cy], i) => {
      if (i) context.lineTo(x + cx * size, y + cy * size);
      else context.moveTo(x + cx * size, y + cy * size);
    });
    context.closePath();
  }

  function cornerOnScreen(tile, corner) {
    return toScreen(tile.x + CORNERS[corner][0], tile.y + CORNERS[corner][1]);
  }

  // ---- The camera

  function toScreen(x, y) {
    return [(x - camera.x) * camera.size + width / 2, (y - camera.y) * camera.size + height / 2];
  }

  function toWorld(x, y) {
    return [(x - width / 2) / camera.size + camera.x, (y - height / 2) / camera.size + camera.y];
  }

  function hexOnScreen([q, r]) {
    const { x, y } = hexToPixel(q, r, 1);
    return toScreen(x, y);
  }

  function isHexOnScreen([q, r]) {
    const { x, y } = hexToPixel(q, r, 1);
    return isOnScreen(x, y);
  }

  function isOnScreen(worldX, worldY) {
    const [x, y] = toScreen(worldX, worldY);
    const margin = camera.size * 2;
    return x > -margin && y > -margin && x < width + margin && y < height + margin;
  }

  function moveCamera(x, y) {
    Object.assign(camera, { x, y });
    redraw();
  }

  function hexUnder(x, y) {
    const { q, r } = pixelToHex(...toWorld(x, y), 1);
    return view && `${q},${r}` in view.tiles ? { q, r } : null;
  }

  // ---- The pointer

  let drag = null;

  canvas.addEventListener("pointerdown", (event) => {
    if (event.button !== 0 || !view) return;
    canvas.setPointerCapture(event.pointerId);
    drag = { x: event.offsetX, y: event.offsetY, cameraX: camera.x, cameraY: camera.y,
      moved: false };
  });

  canvas.addEventListener("pointermove", (event) => {
    if (!drag) {
      onHover(hexUnder(event.offsetX, event.offsetY), { x: event.clientX, y: event.clientY });
      return;
    }
    const dx = event.offsetX - drag.x;
    const dy = event.offsetY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) < DRAG_THRESHOLD) return;
    if (!drag.moved) onHover(null);
    drag.moved = true;
    canvas.classList.add("dragging");
    moveCamera(drag.cameraX - dx / camera.size, drag.cameraY - dy / camera.size);
  });

  canvas.addEventListener("pointerup", (event) => {
    const clicked = drag && !drag.moved;
    endDrag();
    const hex = clicked && hexUnder(event.offsetX, event.offsetY);
    if (!hex) return;
    const unit = unitsByHex.get(`${hex.q},${hex.r}`);
    if (unit?.owner === view.country) onSelectUnit(unit);
    else onHexClick(hex);
  });

  canvas.addEventListener("pointercancel", endDrag);
  canvas.addEventListener("pointerleave", () => onHover(null));

  function endDrag() {
    drag = null;
    canvas.classList.remove("dragging");
  }

  canvas.addEventListener("wheel", (event) => {
    event.preventDefault();
    if (!view || drag) return;
    onHover(null); // until the pointer moves: another hex may be under it now
    const lines = event.deltaMode === WheelEvent.DOM_DELTA_LINE;
    const step = event.deltaY * (lines ? 33 : 1);
    // The point under the pointer stays where it is.
    const [x, y] = toWorld(event.offsetX, event.offsetY);
    camera.size = clamp(camera.size * Math.exp(-step * 0.0015), MIN_SIZE, MAX_SIZE);
    const [newX, newY] = toWorld(event.offsetX, event.offsetY);
    moveCamera(camera.x + x - newX, camera.y + y - newY);
  }, { passive: false });

  function setPixels() {
    ratio = window.devicePixelRatio;
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    // Another ratio, on another screen or with the page zoomed, needs another canvas:
    // draw sees to that. A query stands for one ratio, so each gets its own.
    pixelQuery?.removeEventListener("change", redraw);
    pixelQuery = window.matchMedia(`(resolution: ${ratio}dppx)`);
    pixelQuery.addEventListener("change", redraw);
  }

  function fitCanvas() {
    width = canvas.clientWidth;
    height = canvas.clientHeight;
    setPixels();
    // Resizing wipes the canvas, so draw now and not a frame later.
    if (view && width && height) draw();
  }

  new ResizeObserver(fitCanvas).observe(canvas);

  return { render, setHighlights, centreOn, lookAt };
}

/** Cities in the order in which their names get a place on the map: the capitals, then the
 *  player's own, and of each those with most industry first. */
export function byClaimToName(cities, country) {
  const claim = (city) => (city.capital ? 200 : 0) + (city.controller === country ? 100 : 0)
    + city.industry;
  return [...cities].sort((a, b) => claim(b) - claim(a));
}

function prepareTiles(view) {
  const visible = new Set(view.visible.map((hex) => hex.join(",")));
  return Object.entries(view.tiles).map(([key, tile]) => {
    const [q, r] = key.split(",").map(Number);
    const prepared = { ...hexToPixel(q, r, 1), fill: SEA_COLOUR, marks: null,
      coast: [], border: [] };
    const neutral = tile.owner === "neutral";
    if (neutral) prepared.fill = NEUTRAL_COLOUR;
    else if (tile.controller) {
      prepared.fill = mix(LAND_COLOURS[tile.terrain], COUNTRY_COLOURS[tile.controller],
        COUNTRY_TINT);
    }
    if (tile.terrain === ".") return prepared; // never veiled, so as to look like no land
    if (!visible.has(key)) prepared.fill = mix(prepared.fill, FOG_COLOUR, FOG_VEIL);
    prepared.marks = neutral ? null : TERRAIN_MARKS[tile.terrain];
    EDGE_NEIGHBOURS.forEach(([dq, dr], edge) => {
      const other = view.tiles[`${q + dq},${r + dr}`];
      if (!other) return;
      if (other.terrain === ".") prepared.coast.push(edge);
      // Each border is seen from both its sides, and drawn from one.
      else if (edge < 3 && other.controller !== tile.controller) prepared.border.push(edge);
    });
    return prepared;
  });
}

function boundsOf(tiles) {
  const xs = tiles.map((tile) => tile.x);
  const ys = tiles.map((tile) => tile.y);
  return { left: Math.min(...xs), right: Math.max(...xs),
    top: Math.min(...ys), bottom: Math.max(...ys) };
}

/** Where to look along one axis so that a window reaching this far to each side shows
 *  nothing beyond the map, or, if the map is smaller than that, shows it in the middle. */
export function keepInside(value, low, high, reach) {
  return high - low <= 2 * reach ? (low + high) / 2 : clamp(value, low + reach, high - reach);
}

function clamp(value, least, most) {
  return Math.min(Math.max(value, least), most);
}

function channels(colour) {
  return [1, 3, 5].map((at) => parseInt(colour.slice(at, at + 2), 16));
}

function mix(base, colour, share) {
  const over = channels(colour);
  const mixed = channels(base).map((value, i) => Math.round(value + (over[i] - value) * share));
  return `#${mixed.map((value) => value.toString(16).padStart(2, "0")).join("")}`;
}

function isDark(colour) {
  const [red, green, blue] = channels(colour);
  return red * 0.299 + green * 0.587 + blue * 0.114 < 135;
}
