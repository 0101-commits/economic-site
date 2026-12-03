import { test } from 'node:test'
import assert from 'node:assert/strict'
import { GLOSS, INDEX_GUIDE, glossGroup } from './glossary.ts'

// 판단하는 말 — 「커지면 ○○라는 뜻」까지만 쓴다(기획 판 2 과제 9 규칙). RSI 설명에 과매수 · 과매도가 잘 끼어든다.
const JUDGE = ['좋', '나쁘', '나빠', '과매수', '과매도', '매수 신호', '매도 신호', '저평가', '고평가', '싸', '비싸', '위험', '안전', '추천', '사야', '팔아', '사세요', '파세요', '유리', '불리', '주의하', '조심']

test('용어 사전: 판단하는 말이 없다', () => {
  const hits: string[] = []
  const texts = [...Object.values(GLOSS).flatMap(g => [g.name, g.short, g.easy, g.read]), ...Object.values(INDEX_GUIDE).flatMap(x => [x.q, x.body])]
  for (const t of texts) for (const w of JUDGE) if (t.includes(w)) hits.push(`「${w}」 ${t.slice(0, 40)}`)
  assert.deepEqual(hits, [])
})

test('용어 사전: 함께 볼 지표는 사전에 있는 것만 · 보조지표 고르기 목록(위 2 · 아래 3)', () => {
  for (const g of Object.values(GLOSS)) for (const s of g.see ?? []) assert.ok(GLOSS[s], `${g.id} → ${s}`)
  assert.deepEqual(glossGroup('top').map(g => g.id), ['ma', 'bb'])
  assert.deepEqual(glossGroup('low').map(g => g.id), ['vol', 'rsi', 'macd'])
  for (const id of ['per', 'pbr', 'mktcap', 'divYield', 'roe', 'opMargin', 'debtRatio', 'fhold', 'fear_greed', 'vix', 'vkospi', 'move', 'hy_spread']) assert.ok(GLOSS[id], id)
})
