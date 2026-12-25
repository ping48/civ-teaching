import assert from "node:assert/strict";
import { test } from "node:test";

import { distance, hexToPixel, pixelToHex } from "../../obc/web/js/hex.js";

const block = [];
for (let q = -5; q < 5; q++) {
  for (let r = 0; r < 10; r++) block.push({ q, r });
}

test("the centre of a hex leads back to the hex", () => {
  for (const size of [1, 17.5, 60]) {
    for (const { q, r } of block) {
      const { x, y } = hexToPixel(q, r, size);
      assert.deepEqual(pixelToHex(x, y, size), { q, r });
    }
  }
});

test("any point well inside a hex leads back to the hex", () => {
  const size = 20;
  const inside = size * 0.85; // the edges are at 0.866 of the size
  for (const { q, r } of block) {
    const { x, y } = hexToPixel(q, r, size);
    for (let angle = 0; angle < 360; angle += 15) {
      const a = (angle * Math.PI) / 180;
      const hex = pixelToHex(x + inside * Math.cos(a), y + inside * Math.sin(a), size);
      assert.deepEqual(hex, { q, r });
    }
  }
});

test("hexes are pointy-top: rows are level, and each is shifted by half a hex", () => {
  assert.deepEqual(hexToPixel(0, 0, 10), { x: 0, y: 0 });
  const east = hexToPixel(1, 0, 10);
  assert.ok(Math.abs(east.x - 10 * Math.sqrt(3)) < 1e-9);
  assert.equal(east.y, 0);
  const southEast = hexToPixel(0, 1, 10);
  assert.ok(Math.abs(southEast.x - 5 * Math.sqrt(3)) < 1e-9);
  assert.equal(southEast.y, 15);
});

test("distance counts steps, and all six neighbours are one step away", () => {
  const neighbours = [[1, 0], [1, -1], [0, -1], [-1, 0], [-1, 1], [0, 1]];
  for (const [dq, dr] of neighbours) assert.equal(distance([3, 4], [3 + dq, 4 + dr]), 1);
  assert.equal(distance([0, 0], [1, 1]), 2);
  assert.equal(distance([2, 2], [2, 2]), 0);
});
