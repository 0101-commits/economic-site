// 자가검사: npm test --prefix app — 바텀 시트 끌기: 누가 손짓을 가져가는지, 놓으면 닫는지
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { dragOffset, sheetTakes, shouldClose, SLOP, speedOf, TAP_SLOP } from './sheetDrag.ts'

test('sheetTakes: 움직인 폭이 모자라면 기다린다(버튼 위는 10px)', () => {
  assert.equal(sheetTakes(0, 3, SLOP, false, true), 'wait')
  assert.equal(sheetTakes(0, 9, TAP_SLOP, false, true), 'wait')
  assert.equal(sheetTakes(0, 10, TAP_SLOP, false, true), 'take')
})

test('sheetTakes: 손잡이, 머리는 아래로 끌면 가져간다. 옆, 위로 밀면 놓는다', () => {
  assert.equal(sheetTakes(0, 5, SLOP, false, false), 'take')
  assert.equal(sheetTakes(20, 5, SLOP, false, true), 'leave')
  assert.equal(sheetTakes(0, -20, SLOP, false, true), 'leave')
})

test('sheetTakes: 본문은 맨 위에서 아래로 당길 때만', () => {
  assert.equal(sheetTakes(0, 20, SLOP, true, true), 'take')
  assert.equal(sheetTakes(0, 20, SLOP, true, false), 'leave')
  assert.equal(sheetTakes(0, -20, SLOP, true, true), 'leave')
})

test('dragOffset: 위로는 따라가지 않는다', () => {
  assert.equal(dragOffset(-30), 0)
  assert.equal(dragOffset(30), 30)
})

test('shouldClose: 높이의 3분의 1 넘게 내렸거나 아래로 튕기면 닫는다', () => {
  assert.equal(shouldClose(201, 600, 0), true)
  assert.equal(shouldClose(200, 600, 0), false)
  assert.equal(shouldClose(30, 600, 0.31), true)
  assert.equal(shouldClose(30, 600, 0.3), false)
  assert.equal(shouldClose(400, 600, -0.31), false)   // 많이 내렸어도 위로 튕기면 제자리
  assert.equal(shouldClose(0, 600, 1), false)
})

test('speedOf: 마지막 0.1초만 잰다. 멈췄다 떼면 0', () => {
  assert.equal(speedOf([{ y: 0, t: 0 }, { y: 100, t: 950 }], 130, 1000), 0.6)
  assert.equal(speedOf([{ y: 0, t: 0 }], 100, 500), 0)
})
