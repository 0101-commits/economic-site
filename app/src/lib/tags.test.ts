import { test } from 'node:test'
import assert from 'node:assert/strict'
import { itemTags, monthAvgRef } from './tags.ts'

test('itemTags: 종류 · 비공식 · 판정 상태 · 이어 씀 — 없으면 빈 목록', () => {
  assert.deepEqual(itemTags(null), [])
  assert.deepEqual(itemTags({}), [])
  assert.deepEqual(itemTags({ flag: '기준일 없음' }), [{ text: '기준일 없음', warn: true }])
  assert.deepEqual(itemTags({ kind: '속보' }), [{ text: '속보', warn: false }])
  assert.deepEqual(itemTags({ revisedFrom: { value: 3.7 } }), [{ text: '수정', warn: false }])
  assert.deepEqual(itemTags({ unofficial: true, flag: '두 기간 섞임', carry: '이어 씀(3시간)' }).map(t => t.text), ['비공식', '두 기간 섞임', '이어 씀(3시간)'])
  assert.deepEqual(itemTags({ flag: '엉뚱한 말', carry: '아무 말' }), [])   // 모르는 글은 화면에 올리지 않는다
})

test('monthAvgRef: 월평균 보조선 이름', () => {
  assert.deepEqual(monthAvgRef({ monthlyAvg: { value: 3.87, period: '2026-11' } }), { value: 3.87, label: '11월 평균' })
  assert.deepEqual(monthAvgRef({ monthlyAvg: { value: 3.87 } }), { value: 3.87, label: '월평균' })
  assert.equal(monthAvgRef({}), null)
})
