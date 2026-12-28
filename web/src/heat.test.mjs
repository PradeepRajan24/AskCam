// run with: node web/src/heat.test.mjs
import assert from 'node:assert/strict'
import { density, SIZE } from './heat.js'

const at = (x, y) => Math.floor(y * SIZE) * SIZE + Math.floor(x * SIZE)
const still = [[0, 0.1, 0.3, 0.2, 0.2], [1, 0.1, 0.3, 0.2, 0.2], [2, 0.1, 0.3, 0.2, 0.2], [3, 0.1, 0.3, 0.2, 0.2]]
const passing = [[0, 0.7, 0.7, 0.2, 0.2]]
const grid = density([{ tracks: [still, passing] }])
assert.equal(grid[at(0.2, 0.5)], 1, 'where something stayed, under its feet, is hottest')
assert.ok(grid[at(0.8, 0.9)] > 0 && grid[at(0.8, 0.9)] < 1, 'a brief visit shows, but fainter')
assert.equal(grid[at(0.5, 0.1)], 0)
assert.equal(density([{ tracks: [[[0, 0.9, 0.9, 0.2, 0.2]]] }]).filter(Boolean).length, 1, 'a box past the edge stays in the picture')
assert.ok(density([]).every((v) => v === 0))
console.log('ok')
