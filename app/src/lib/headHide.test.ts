import { test } from 'node:test'
import assert from 'node:assert/strict'
import { headAt, HEAD_DOWN, HEAD_UP, type Head } from './headHide.ts'

const TOP = 56, MAX = 3000
const run = (ys: number[], h: Head = { off: false, mark: 0 }) => ys.reduce((s, y) => headAt(s, y, TOP, MAX), h)

test('맨 위(로고 줄 높이 안)에서는 늘 보인다', () => {
  assert.equal(run([10, 30, 56]).off, false)
  assert.equal(run([400, 900, 40]).off, false)
})

test('아래로 내리면 숨고, 위로 조금 올리면 다시 보인다', () => {
  const down = run([100, 200, 300])
  assert.equal(down.off, true)
  assert.equal(headAt(down, 300 - HEAD_UP, TOP, MAX).off, true)       // 손끝 흔들림
  assert.equal(headAt(down, 300 - HEAD_UP - 1, TOP, MAX).off, false)
})

test('올라간 폭은 가장 아래였던 자리부터 센다', () => {
  assert.equal(run([500, 490, 495, 480]).off, true)     // 500 에서 20 올라옴
  assert.equal(run([500, 490, 495, 475]).off, false)    // 25 올라옴
})

test('보이는 채로 아래로 조금 움직인 것은 숨기지 않는다', () => {
  const shown = run([500, 460])
  assert.equal(shown.off, false)
  assert.equal(headAt(shown, 460 + HEAD_DOWN, TOP, MAX).off, false)
  assert.equal(headAt(shown, 460 + HEAD_DOWN + 1, TOP, MAX).off, true)
})

test('아이폰 튕김(음수, 바닥 넘김)은 방향으로 치지 않는다', () => {
  assert.equal(run([0, -60, -10, 0]).off, false)
  assert.equal(run([2900, 3000, 3080, 3000]).off, true)   // 바닥을 넘겼다 돌아와도 위로 올린 것이 아니다
})

test('끝 자리가 줄어 지금 자리가 잘린 것은 위로 올린 것이 아니다', () => {
  const end = run([2900, 3080], { off: false, mark: 0 })
  assert.equal(headAt({ ...end, mark: 3080 }, 3000, TOP, 3000).off, true)     // 아이폰 주소 줄이 접히면 끝 자리가 80쯤 준다
  assert.equal(headAt({ off: true, mark: 3080 }, 3000 - HEAD_UP - 1, TOP, 3000).off, false)
})

test('화면이 짧아 내려갈 곳이 없으면 늘 보인다', () => {
  let h: Head = { off: false, mark: 0 }
  for (const y of [0, 20, 40, 60]) h = headAt(h, y, TOP, 40)
  assert.equal(h.off, false)
})
