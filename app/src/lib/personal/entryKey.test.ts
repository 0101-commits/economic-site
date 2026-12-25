// 자가검사: npm test --prefix app — 입장 키 정규화(Worker test_users.mjs 의 normalizeEntryKey 행과 같은 입력 · 기대)
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { KEY_MIN, newEntryKey, normalizeEntryKey, strongEntryKey } from './entryKey.ts'

const rows: [string, string, string][] = [
  ['공백·소문자 정리', ' ecom-7kq3 px9m-2hta ', 'ECOM-7KQ3-PX9M-2HTA'],
  ['옛 키 그대로', 'My-Key 2026 Pass', 'My-Key 2026 Pass'],
  ['11자 → trim', 'ECOM-7KQ3-PX9M-2HT ', 'ECOM-7KQ3-PX9M-2HT'],
  ['O 포함 → trim', ' ECOM-OKQ3-PX9M-2HTA', 'ECOM-OKQ3-PX9M-2HTA'],
]

for (const [label, input, want] of rows) {
  test(`normalizeEntryKey: ${label}`, () => assert.equal(normalizeEntryKey(input), want))
}

test('newEntryKey: 발급 앱키와 같은 모양 · 겹치지 않음 · 글자마다 고르게', () => {
  const keys = Array.from({ length: 400 }, newEntryKey)
  for (const k of keys) {
    assert.match(k, /^ECOM(?:-[23456789ABCDEFGHJKMNPQRSTUVWXYZ]{4}){3}$/)
    assert.equal(normalizeEntryKey(k), k)
    assert.equal(strongEntryKey(k), true)
  }
  assert.equal(new Set(keys).size, keys.length)
  const n = new Map<string, number>()
  for (const c of keys.map(k => k.slice(5).replaceAll('-', '')).join('')) n.set(c, (n.get(c) ?? 0) + 1)
  assert.equal(n.size, 31)
  assert.ok(Math.min(...n.values()) > 80 && Math.max(...n.values()) < 250, `한쪽으로 쏠림: ${[...n.values()]}`)   // 글자마다 기대 155
})

test('strongEntryKey: 직접 정하는 새 앱키는 16자 이상(앞뒤 공백은 빼고 센다) — 만들어 준 모양은 하이픈 없이 넣어도 된다', () => {
  assert.equal(KEY_MIN, 16)
  assert.equal(strongEntryKey('a'.repeat(15)), false)
  assert.equal(strongEntryKey(` ${'a'.repeat(15)} `), false)
  assert.equal(strongEntryKey('a'.repeat(16)), true)
  assert.equal(strongEntryKey(' ecom 7kq3 px9m 2hta '), true)
  assert.equal(strongEntryKey(''), false)
})

// 화면 · sync.ts 는 node 에서 못 불러온다 — 글로 확인한다.
test('앱키 바꾸기: 규칙은 strongEntryKey 하나 · 화면에서 앱키를 만들 수 있고, 만든 앱키는 바꾼 뒤에도 닫을 때까지 보인다', () => {
  const src = (f: string) => readFileSync(new URL(f, import.meta.url), 'utf8')
  const change = src('./sync.ts').match(/export async function changeKey[\s\S]*?\n\}\n/)![0]
  assert.match(change, /if \(!strongEntryKey\(next\)\) return/)
  const ui = src('../../components/personal/DeviceLink.tsx')
  assert.match(ui, /newEntryKey\(\)/)
  assert.match(ui, /if \(n1 === made\) \{ setChanged\(true\); return \}/)
  for (const [f, s] of [['sync.ts', change], ['DeviceLink.tsx', ui], ['remote.ts', src('./remote.ts')]]) assert.doesNotMatch(s, /12자/, f)
})
