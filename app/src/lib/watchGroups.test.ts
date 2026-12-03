import { test } from 'node:test'
import assert from 'node:assert/strict'
import { addGroup, dropEverywhere, GROUP_MAX, nameProblem, normGroups, removeGroup, renameGroup, setMember } from './watchGroups.ts'

test('normGroups: 깨진 칸 · 빈 이름 · 겹친 이름은 빼고 10개 · 관심에 없는 id 는 뺀다', () => {
  const raw = [{ name: ' 반도체 ', ids: ['000660', '005930', '000660', 3, 'NVDA'] }, { name: '반도체', ids: [] }, { name: '  ' }, null, 'x',
    { name: '가'.repeat(25), ids: 'no' }, ...Array.from({ length: 12 }, (_, i) => ({ name: `g${i}`, ids: [] }))]
  const g = normGroups(raw, ['005930', '000660'])
  assert.equal(g.length, GROUP_MAX)
  assert.deepEqual(g[0], { name: '반도체', ids: ['000660', '005930'] })
  assert.deepEqual(g[1], { name: '가'.repeat(20), ids: [] })
  assert.deepEqual(normGroups(null), [])
  assert.deepEqual(normGroups([{ name: 'a', ids: ['X1'] }]), [{ name: 'a', ids: ['X1'] }])   // watch 를 안 주면 id 를 거르지 않는다
})

test('그룹 만들기 · 이름 고치기 · 지우기 · 넣고 빼기', () => {
  let g = addGroup([], '반도체')
  assert.equal(nameProblem(g, '반도체'), '같은 이름의 그룹이 있어요')
  assert.equal(nameProblem(g, ' '), '이름을 적어 주세요')
  assert.equal(nameProblem(g, '반도체', '반도체'), null)                                 // 제 이름 그대로 두기는 된다
  assert.deepEqual(addGroup(g, '반도체'), g)                                             // 안 되는 이름은 그대로
  g = setMember(g, '반도체', '000660')
  g = setMember(g, '반도체', '005930', true)
  g = setMember(g, '반도체', '005930', true)
  assert.deepEqual(g, [{ name: '반도체', ids: ['000660', '005930'] }])
  g = setMember(g, '반도체', '000660')
  assert.deepEqual(g[0].ids, ['005930'])
  g = renameGroup(addGroup(g, '배당'), '반도체', '칩')
  assert.deepEqual(g.map(x => x.name), ['칩', '배당'])
  assert.deepEqual(dropEverywhere(setMember(g, '배당', '005930', true), '005930').map(x => x.ids), [[], []])
  assert.deepEqual(removeGroup(g, '칩').map(x => x.name), ['배당'])
  const full = Array.from({ length: GROUP_MAX }, (_, i) => ({ name: `g${i}`, ids: [] }))
  assert.match(nameProblem(full, 'new') ?? '', /10개까지/)
})
