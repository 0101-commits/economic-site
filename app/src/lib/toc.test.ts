import { test } from 'node:test'
import assert from 'node:assert/strict'
import { currentToc, inPageOrder, TOC_LINE, type Spot } from './toc.ts'

// 폰 해외 화면의 칸 차례와 높이(2026-12-29 에 390 폭에서 잰 값에 가깝게)
const GLOBAL: [string, number][] = [['big', 420], ['indices', 560], ['curve', 640], ['calendar', 470], ['fear', 400], ['compare', 430]]
const KR: [string, number][] = [['big', 420], ['rank', 640], ['halts', 590], ['sectors', 420], ['flows', 300], ['corp', 660]]
/** 첫 칸의 위가 start 일 때 칸마다의 자리 */
const stack = (cells: [string, number][], start: number): Spot[] => {
  let top = start
  return cells.map(([key, h]) => { const s = { key, top }; top += h; return s })
}
const LINE = 90 + TOC_LINE

test('어느 자리에서도 켜진 칩은 정확히 하나다(칩 없는 칸, 첫 칸 앞, 끝 칸 뒤까지)', () => {
  for (const [cells, chips] of [
    [GLOBAL, ['indices', 'curve', 'calendar', 'fear', 'compare']],
    [KR, ['big', 'rank', 'halts', 'sectors', 'flows', 'corp']],
    [KR, ['rank', 'sectors', 'flows']],                          // 칩이 없는 칸이 앞, 가운데, 끝에 있다
  ] as const) {
    for (let start = 900; start > -4200; start -= 11) {
      const now = currentToc(stack(cells as [string, number][], start), new Set<string>(chips), LINE)
      assert.ok(now && (chips as readonly string[]).includes(now), `start ${start} → ${now}`)
    }
  }
})

test('칩을 눌러 선 자리(줄 바닥에서 폰 46, PC 48)에서는 누른 칸이 켜진다', () => {
  for (const under of [46, 48]) {
    assert.equal(currentToc([{ key: 'a', top: -300 }, { key: 'b', top: 90 + under }, { key: 'c', top: 700 }], new Set(['a', 'b', 'c']), LINE), 'b')
  }
})

test('붙은 줄 아래 선에 걸린 칸이 켜진다', () => {
  const chips = new Set(['indices', 'curve', 'calendar', 'fear', 'compare'])
  // 미국 국채(curve) 머리가 선에 닿기 직전까지는 지수, 닿으면 국채
  const at = (curveTop: number) => currentToc(stack(GLOBAL, curveTop - 420 - 560), chips, LINE)
  assert.equal(at(LINE + 1), 'indices')
  assert.equal(at(LINE), 'curve')
  assert.equal(at(LINE - 600), 'curve')
})

test('칩이 없는 칸에 있으면 그 앞 칩, 앞에 칩이 없으면 첫 칩', () => {
  const chips = new Set(['rank', 'sectors', 'flows'])
  assert.equal(currentToc(stack(KR, LINE), chips, LINE), 'rank')                   // 큰 차트(칩 없음, 맨 앞)
  assert.equal(currentToc(stack(KR, LINE - 420 - 640 - 10), chips, LINE), 'rank')  // 매매 중단(칩 없음) → 앞의 순위
  assert.equal(currentToc(stack(KR, 700), chips, LINE), 'rank')                    // 아직 아무 칸도 선에 닿지 않음
})

test('맨 아래에 닿으면 마지막 칩', () => {
  assert.equal(currentToc(stack(KR, LINE - 1500), new Set(['big', 'rank', 'corp']), LINE, true), 'corp')
  assert.equal(currentToc(stack(KR, LINE - 1500), new Set(['big', 'rank']), LINE, true), 'rank')
})

test('PC 처럼 옆으로 나란한 칸은 그 줄에서 칩이 있는 첫 칸', () => {
  const row = (a: string, b: string, top: number): Spot[] => [{ key: a, top }, { key: b, top }]
  const spots = [...row('indices', 'fear', -300), ...row('curve', 'calendar', 100), ...row('compare', 'news', 600)]
  const chips = new Set(['indices', 'fear', 'curve', 'calendar', 'compare'])
  assert.equal(currentToc(spots, chips, 200), 'curve')
  assert.equal(currentToc([...row('big', 'indices', 100)], new Set(['indices']), 200), 'indices')
})

test('칸이나 칩이 없으면 아무것도 켜지 않는다', () => {
  assert.equal(currentToc([], new Set(['a']), LINE), null)
  assert.equal(currentToc([{ key: 'b', top: 0 }], new Set(['a']), LINE), null)
})

test('칩은 화면에 놓인 칸 차례대로, 같은 칸을 가리키는 칩은 적힌 차례 그대로', () => {
  const to = (o: { key: string; to?: string }) => o.to ?? o.key
  const items = [{ key: 'indices' }, { key: 'fear' }, { key: 'curve' }, { key: 'calendar' }, { key: 'compare' }]
  assert.deepEqual(inPageOrder(items, to, ['big', 'indices', 'curve', 'calendar', 'fear', 'compare']).map(o => o.key),
    ['indices', 'curve', 'calendar', 'fear', 'compare'])
  const flow = [{ key: 'daily', to: 'period' }, { key: 'weekly', to: 'period' }, { key: 'monthly', to: 'period' }, { key: 'stocks' }]
  assert.deepEqual(inPageOrder(flow, to, ['stocks', 'period']).map(o => o.key), ['stocks', 'daily', 'weekly', 'monthly'])
  assert.deepEqual(inPageOrder(items, to, []).map(o => o.key), items.map(o => o.key))     // 아직 못 쟀으면 적힌 차례
  assert.deepEqual(inPageOrder(items, to, ['fear', 'indices']).map(o => o.key), ['fear', 'indices', 'curve', 'calendar', 'compare'])   // 화면에 없는 칸은 뒤로
})
