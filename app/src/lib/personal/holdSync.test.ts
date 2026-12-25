// 자가검사: npm test --prefix app — 보유 저절로 맞춤(holdSync.ts). 가짜 서버 · 가짜 저장소, 암호는 진짜(e2e.ts).
// 새 입장 서버 우선 · 서버 비면 올림 · 둘 다 바뀌면 나중 것 + 진 쪽 portfolioV1:prev · 옛 hold:false 무시 · 예비 앱키는 덮어쓰지 않음
// · 이름을 고치면 한 번 올림 · 이미 들어와 있던 기기(옛 기록)가 옛 판으로 새 판을 덮지 않음 · 옛 형식 덩어리.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { decrypt, encrypt, encryptJson, entriesOf, fingerprint, type EncBlob, type Entry } from './e2e.ts'
import { HOLD_TEXT, makeHoldSync, nextHold, noteHoldEdit, noteHoldNames, readHoldRec, resetHoldRec, type HoldDeps } from './holdSync.ts'
import { read, readPortfolio, writePortfolio } from './scoped.ts'
import type { Holding } from './calc.ts'

const store = new Map<string, string>(), sess = new Map<string, string>()
const fakeStorage = (m: Map<string, string>) => ({ getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => { m.set(k, v) }, removeItem: (k: string) => { m.delete(k) },
  get length() { return m.size }, key: (i: number) => [...m.keys()][i] ?? null })
Object.assign(globalThis, { localStorage: fakeStorage(store), sessionStorage: fakeStorage(sess) })

const MAT = 'a'.repeat(64)        // 마스터 앱키에서 만든 재료(시험용 값)
const BACKUP = 'b'.repeat(64)     // 예비 앱키에서 만든 재료
const HASH = 'c'.repeat(64)

const row = (symbol: string, qty: number | null, name = symbol): Holding =>
  ({ id: `i_${symbol}`, symbol, market: 'KR', yahoo: null, name, secType: 'stock', ccy: 'KRW', avg: qty == null ? null : 1000, qty, fxBuy: null, group: 'g' } as Holding)
const setLocal = (items: Holding[]) => writePortfolio({ groups: [{ id: 'g', name: '기본' }], items, alerts: [] })
const ent = (s: string, q: number, n?: string): Entry => ({ s, m: 'KR', a: 1000, q, fx: null, ...(n ? { n } : {}) })
const qtyOf = (s: string) => readPortfolio().items.find(i => i.symbol === s)?.qty ?? null

function fresh(viaBackup = false) {
  store.clear(); sess.clear()
  store.set('econMe_v1', JSON.stringify({ uid: 'u0', name: '나', role: 'owner', viaBackup }))
}

function fakeServer(init: EncBlob | null, opt: { mat?: string; backup?: boolean; now?: () => number; onGet?: () => void } = {}) {
  const srv = { enc: init, posts: [] as EncBlob[], hash: HASH as string | null }
  const deps: HoldDeps = {
    hash: () => srv.hash, mat: () => opt.mat ?? MAT, backup: () => !!opt.backup,
    get: async () => { opt.onGet?.(); return { ok: true, status: 200, enc: srv.enc } },
    post: async (_h, e) => { srv.posts.push(e); srv.enc = e; return { ok: true, status: 200 } },
    now: opt.now,
  }
  return { srv, deps, sync: makeHoldSync(deps) }
}

test('새 입장: 서버 판이 있으면 받는다 — 기기에 있던 것은 portfolioV1:prev 에 한 벌, 아무것도 올리지 않는다', async () => {
  fresh()
  setLocal([row('005930', 1)])
  resetHoldRec()
  const { srv, sync } = fakeServer(await encrypt([ent('000660', 2, '하이닉스')], MAT, '2026-10-27T01:00:00.000Z'))
  const r = await sync.run()
  assert.equal(r.pulled, true)
  assert.equal(srv.posts.length, 0)
  assert.equal(qtyOf('000660'), 2)
  assert.equal(qtyOf('005930'), null)                                    // 서버에 없는 종목은 값만 비운다(줄은 남김)
  assert.equal(readPortfolio().items.find(i => i.symbol === '000660')?.name, '하이닉스')
  const prev = read<{ side: string; data: { items: Holding[] } } | null>('portfolioV1:prev', null)
  assert.equal(prev?.side, 'device')
  assert.equal(prev?.data.items[0].qty, 1)
  assert.equal(readHoldRec().base, await fingerprint([ent('000660', 2)]))
})

test('서버가 비었으면 기기 것을 올린다 — 바뀐 시각(t)이 암호문 안에 실리고, Worker 가 받는 바깥 모양 그대로', async () => {
  fresh()
  setLocal([row('005930', 3)])
  resetHoldRec()
  noteHoldEdit('2026-10-27T05:06:07.000Z')
  const { srv, sync } = fakeServer(null)
  await sync.run()
  assert.equal(srv.posts.length, 1)
  const blob = srv.posts[0]
  assert.deepEqual(Object.keys(blob).sort(), ['alg', 'ciphertext', 'iter', 'iv', 'kdf', 'salt'])   // Worker _sanitizeEncHoldings 가 남기는 칸만
  assert.deepEqual(await decrypt(blob, MAT), { entries: entriesOf(readPortfolio().items), at: '2026-10-27T05:06:07.000Z' })
  assert.equal(readHoldRec().editAt, undefined)
  await sync.run()                                                        // 이제 같다 — 다시 올리지 않는다
  assert.equal(srv.posts.length, 1)
})

/** 서버와 한 번 맞춘 상태를 만든다(같은 판 → 기록만). */
async function agreed(items: Holding[], at = '2026-10-27T00:00:00.000Z') {
  setLocal(items)
  resetHoldRec()
  const s = fakeServer(await encrypt(entriesOf(items), MAT, at))
  await s.sync.run()
  assert.equal(s.srv.posts.length, 0)
  return s
}

test('둘 다 바뀌면 나중에 바꾼 쪽: 기기가 나중이면 올리고 서버 판을 portfolioV1:prev 에 남긴다', async () => {
  fresh()
  const { srv, sync } = await agreed([row('005930', 1)])
  setLocal([row('005930', 5)]); noteHoldEdit('2026-10-27T03:00:00.000Z')
  srv.enc = await encrypt([ent('005930', 9)], MAT, '2026-10-27T02:00:00.000Z')   // 다른 기기가 02시에 바꿈
  await sync.run()
  assert.equal(srv.posts.length, 1)
  assert.deepEqual((await decrypt(srv.posts[0], MAT)).entries.map(e => e.q), [5])
  assert.equal(qtyOf('005930'), 5)
  const prev = read<{ side: string; at: string; data: { items: Holding[] } } | null>('portfolioV1:prev', null)
  assert.equal(prev?.side, 'server')
  assert.equal(prev?.at, '2026-10-27T02:00:00.000Z')
  assert.equal(prev?.data.items[0].qty, 9)
})

test('둘 다 바뀌면 나중에 바꾼 쪽: 서버가 나중이면 받고 기기 판을 portfolioV1:prev 에 남긴다(올리지 않음)', async () => {
  fresh()
  const { srv, sync } = await agreed([row('005930', 1)])
  setLocal([row('005930', 5)]); noteHoldEdit('2026-10-27T03:00:00.000Z')
  srv.enc = await encrypt([ent('005930', 9)], MAT, '2026-10-27T04:00:00.000Z')
  const r = await sync.run()
  assert.equal(r.pulled, true)
  assert.equal(srv.posts.length, 0)
  assert.equal(qtyOf('005930'), 9)
  const prev = read<{ side: string; data: { items: Holding[] } } | null>('portfolioV1:prev', null)
  assert.equal(prev?.side, 'device')
  assert.equal(prev?.data.items[0].qty, 5)
})

type Prev = { side: string; at: string | null; data: { items: Holding[] } } | null
const prevHold = () => read<Prev>('portfolioV1:prev', null)

test('ecom 판이 이 기기가 마지막에 본 판보다 옛것이면 받지 않는다 — 이 기기 것을 그 판의 바뀐 때 그대로 다시 올리고, 옛것은 portfolioV1:prev 에', async () => {
  fresh()
  const { srv, sync } = await agreed([row('005930', 5)], '2026-10-27T05:00:00.000Z')
  srv.enc = await encrypt([ent('005930', 1)], MAT, '2026-10-27T01:00:00.000Z')
  const r = await sync.run()
  assert.equal(r.pulled, false)
  assert.equal(qtyOf('005930'), 5)
  assert.equal(srv.posts.length, 1)
  const d = await decrypt(srv.posts[0], MAT)
  assert.deepEqual([d.entries[0].q, d.at], [5, '2026-10-27T05:00:00.000Z'])
  assert.equal(r.state.text, HOLD_TEXT.serverOld)
  assert.deepEqual([prevHold()?.side, prevHold()?.at, prevHold()?.data.items[0].qty], ['server', '2026-10-27T01:00:00.000Z', 1])
  await sync.run()
  assert.equal(srv.posts.length, 1)                                       // 한 번으로 끝난다
})

test('옛것이 이 기기에서 바꾼 것과 겹쳐도 이 기기 것이 남는다', async () => {
  fresh()
  const { srv, sync } = await agreed([row('005930', 5)], '2026-10-27T05:00:00.000Z')
  setLocal([row('005930', 6)])                                            // 바꾼 때를 모르는 변경
  srv.enc = await encrypt([ent('005930', 1)], MAT, '2026-10-27T01:00:00.000Z')
  await sync.run()
  assert.equal(qtyOf('005930'), 6)
  assert.deepEqual((await decrypt(srv.posts[0], MAT)).entries.map(e => e.q), [6])
})

test('내용이 같은 옛 판을 봐도 「마지막에 본 때」는 뒤로 가지 않는다', async () => {
  fresh()
  const { srv, sync } = await agreed([row('005930', 5)], '2026-10-27T05:00:00.000Z')
  srv.enc = await encrypt([ent('005930', 5)], MAT, '2026-10-27T01:00:00.000Z')
  await sync.run()
  assert.equal(srv.posts.length, 0)
  srv.enc = await encrypt([ent('005930', 1)], MAT, '2026-10-27T02:00:00.000Z')
  await sync.run()
  assert.equal(qtyOf('005930'), 5)
})

test('방금 올린 판보다 옛것이 보이면(저장이 늦게 퍼짐) 그냥 두고, 2분이 지나도 그러면 다시 올린다', async () => {
  fresh()
  let now = Date.parse('2026-10-27T06:00:00.000Z')
  setLocal([row('005930', 5)]); resetHoldRec(); noteHoldEdit('2026-10-27T05:59:58.000Z')
  const { srv, sync } = fakeServer(null, { now: () => now })
  await sync.run()
  assert.equal(srv.posts.length, 1)
  srv.enc = await encrypt([ent('005930', 1)], MAT, '2026-10-27T05:58:00.000Z')
  now += 30_000
  const r = await sync.run()
  assert.deepEqual([r.pulled, r.pushed, qtyOf('005930'), srv.posts.length], [false, false, 5, 1])
  now += 120_000
  await sync.run()
  assert.deepEqual([qtyOf('005930'), srv.posts.length], [5, 2])
})

test('시계가 느린 기기가 올려도 바뀐 때는 앞 판보다 뒤다 — 다른 기기가 옛 판으로 보지 않고 받는다', async () => {
  fresh()
  const { srv, sync } = await agreed([row('005930', 1)], '2026-10-27T05:00:00.000Z')
  const other = new Map(store)                                            // 같은 판까지 맞춘 다른 기기
  setLocal([row('005930', 7)]); noteHoldEdit('2026-10-27T04:50:00.000Z')  // 이 기기 시계가 10분 느리다
  await sync.run()
  assert.equal(srv.posts.length, 1)
  assert.ok(Date.parse((await decrypt(srv.posts[0], MAT)).at!) > Date.parse('2026-10-27T05:00:00.000Z'))
  store.clear(); other.forEach((v, k) => store.set(k, v))
  await sync.run()
  assert.equal(qtyOf('005930'), 7)
  assert.equal(srv.posts.length, 1)
})

test('다른 기기 것만 바뀌어 받을 때도 이 기기에 있던 것을 한 벌 남긴다', async () => {
  fresh()
  const { srv, sync } = await agreed([row('005930', 1)], '2026-10-27T00:00:00.000Z')
  srv.enc = await encrypt([ent('005930', 9)], MAT, '2026-10-27T02:00:00.000Z')
  const r = await sync.run()
  assert.deepEqual([r.pulled, r.state.text, qtyOf('005930')], [true, '', 9])   // 고른 것이 아니라 안내 글은 없다
  assert.deepEqual([prevHold()?.side, prevHold()?.at, prevHold()?.data.items[0].qty], ['device', '2026-10-27T00:00:00.000Z', 1])
})

test('받는 사이 · 푸는 사이 로그아웃했으면 이 기기에 아무것도 쓰지 않는다 — 지운 보유가 되살아나지 않게', async () => {
  fresh()
  const blob = await encrypt([ent('005930', 9)], MAT, '2026-10-27T01:00:00.000Z')
  const leave = () => { a.srv.hash = null; store.clear() }
  const a = fakeServer(blob, { onGet: () => leave() })
  await a.sync.run()
  assert.deepEqual([[...store.keys()], a.srv.posts.length], [[], 0])
  // 이 기기가 나중에 바꿔 이기는 경우 — 암호를 푸는 동안 나갔으면 진 쪽(portfolioV1:prev)도 남기지 않는다
  fresh()
  const b = await agreed([row('005930', 1)], '2026-10-27T00:00:00.000Z')
  setLocal([row('005930', 5)]); noteHoldEdit('2026-10-27T03:00:00.000Z')
  b.srv.enc = blob
  const run = b.sync.run()
  setTimeout(() => { b.srv.hash = null; store.clear() }, 20)
  await run
  assert.deepEqual([[...store.keys()], b.srv.posts.length], [[], 0])
})

test('둘 다 같은 값으로 바뀌었으면 할 일 없음 — 「바꾼 때」 기록도 푼다(다음 판정에 낡은 시각이 끼지 않게)', async () => {
  fresh()
  const { srv, sync } = await agreed([row('005930', 1)])
  setLocal([row('005930', 5)]); noteHoldEdit('2026-10-27T03:00:00.000Z')
  srv.enc = await encrypt([ent('005930', 5)], MAT, '2026-10-27T02:00:00.000Z')
  await sync.run()
  assert.equal(srv.posts.length, 0)
  assert.equal(readHoldRec().editAt, undefined)
  assert.equal(read('portfolioV1:prev', null), null)
})

test('옛 범위 기록 hold:false 는 보지 않는다 — 그래도 맞춘다', async () => {
  fresh()
  const { srv, sync } = await agreed([row('005930', 1)])
  store.set('econSyncScope_v1', JSON.stringify({ prefs: false, hold: false }))
  srv.enc = await encrypt([ent('005930', 7)], MAT, '2026-10-27T02:00:00.000Z')
  const r = await sync.run()
  assert.equal(r.pulled, true)
  assert.equal(qtyOf('005930'), 7)
})

test('예비 앱키로 들어와 보유를 못 열면: 올리지 않고(덮어쓰기 금지) 한 줄만 — 버리고 올리기도 막는다', async () => {
  fresh(true)
  setLocal([row('005930', 4)]); noteHoldEdit('2026-10-27T09:00:00.000Z')
  const master = await encrypt([ent('005930', 1), ent('000660', 2)], MAT, '2026-10-27T01:00:00.000Z')
  const { srv, sync } = fakeServer(master, { mat: BACKUP, backup: true })
  const r = await sync.run()
  assert.equal(srv.posts.length, 0)
  assert.equal(r.state.kind, 'backup')
  assert.equal(r.state.text, '예비 앱키로는 보유를 열 수 없습니다. 마스터 앱키로 로그인해 주세요')
  assert.equal(HOLD_TEXT.backup, r.state.text)
  assert.equal(qtyOf('005930'), 4)                                        // 이 기기 것도 그대로
  await sync.run({ drop: true })
  assert.equal(srv.posts.length, 0)
  assert.equal(srv.enc, master)
})

test('예비 앱키 기기는 서버가 비어 있어도 올리지 않는다(마스터가 못 여는 판을 만들지 않게)', async () => {
  fresh(true)
  setLocal([row('005930', 4)]); noteHoldEdit('2026-10-27T09:00:00.000Z')
  const { srv, sync } = fakeServer(null, { mat: BACKUP, backup: true })
  const r = await sync.run()
  assert.equal(srv.posts.length, 0)
  assert.equal(r.state.kind, 'backup')
})

test('이름을 고치면(지문은 그대로) 한 번 올려 이름(n)이 다른 기기로 간다 — 바뀐 시각은 서버 판 그대로', async () => {
  fresh()
  const { srv, sync } = await agreed([row('005930', 1, '005930')], '2026-10-20T00:00:00.000Z')
  setLocal([row('005930', 1, '삼성전자')]); noteHoldNames()
  await sync.run()
  assert.equal(srv.posts.length, 1)
  const d = await decrypt(srv.posts[0], MAT)
  assert.equal(d.entries[0].n, '삼성전자')
  assert.equal(d.at, '2026-10-20T00:00:00.000Z')                        // 이름만 고친 판이 「더 새 판」인 척하지 않는다
  await sync.run()
  assert.equal(srv.posts.length, 1)                                       // 한 번만
})

test('앱키를 바꾸다 옛 재료로 남은 판(relock 표시): 맞춘 그 판이면 이 기기 보유를 새 재료로 한 번 올린다 · 그사이 바뀐 판이면 덮지 않고 바꾸기 전 앱키를 묻는다', async () => {
  const NEW = 'd'.repeat(64), T = '2026-10-27T00:00:00.000Z'
  for (const changed of [false, true]) {
    fresh()
    const { srv, sync } = await agreed([row('005930', 1), row('000660', 2)], T)
    const s = fakeServer(changed ? await encrypt([ent('005930', 7)], MAT, '2026-10-27T01:00:00.000Z') : srv.enc, { mat: NEW })   // 이제 새 재료를 쓴다
    sync.relockLater()
    const r = await s.sync.run()
    if (changed) { assert.deepEqual([r.state.kind, s.srv.posts.length, qtyOf('005930')], ['old', 0, 1]); continue }
    assert.deepEqual([r.state.kind, s.srv.posts.length, readHoldRec().relock], ['', 1, undefined])
    assert.deepEqual(await decrypt(s.srv.enc!, NEW), { entries: entriesOf(readPortfolio().items), at: T })       // 내용 · 바뀐 때는 그대로
    await s.sync.run()
    assert.equal(s.srv.posts.length, 1)
  }
  // 이 기기 보유가 비워졌으면(저장소가 지워짐) 올릴 것이 없다 — 서버 판은 그대로 두고 바꾸기 전 앱키를 묻는다
  fresh()
  const { srv, sync } = await agreed([row('005930', 1)], T)
  store.delete('portfolioV1')
  sync.relockLater()
  const s = fakeServer(srv.enc, { mat: NEW })
  assert.deepEqual([(await s.sync.run()).state.kind, s.srv.posts.length], ['old', 0])
  assert.deepEqual([(await s.sync.run({ old: MAT })).state.kind, qtyOf('005930')], ['', 1])
  assert.deepEqual((await decrypt(s.srv.enc!, NEW)).entries.map(e => e.q), [1])
})

test('이미 들어와 있던 기기(옛 기록 — 서버 판 지문만 있음)가 새 판을 처음 열 때: 서버만 바뀌었으면 받는다', async () => {
  fresh()
  setLocal([row('005930', 1)])
  store.set('econHoldSync_v1', JSON.stringify({ base: await fingerprint([ent('005930', 1)]), upAt: '2026-10-26T00:00:00.000Z', server: true }))
  store.set('econSyncScope_v1', JSON.stringify({ prefs: true, hold: false }))
  const { srv, sync } = fakeServer(await encrypt([ent('005930', 3)], MAT, '2026-10-27T01:00:00.000Z'))
  await sync.run()
  assert.equal(srv.posts.length, 0)
  assert.equal(qtyOf('005930'), 3)
})

test('이미 들어와 있던 기기: 둘 다 바뀌었는데 기기 쪽 바꾼 때를 모르면 서버 판을 받고 기기 판은 남긴다 — 옛 판으로 덮지 않는다', async () => {
  fresh()
  setLocal([row('005930', 2)])
  store.set('econHoldSync_v1', JSON.stringify({ base: await fingerprint([ent('005930', 1)]), upAt: '2026-10-26T00:00:00.000Z', server: true }))
  const { srv, sync } = fakeServer(await encrypt([ent('005930', 3)], MAT, '2026-10-27T01:00:00.000Z'))
  await sync.run()
  assert.equal(srv.posts.length, 0)
  assert.equal(qtyOf('005930'), 3)
  assert.equal(read<{ side: string; data: { items: Holding[] } } | null>('portfolioV1:prev', null)?.data.items[0].qty, 2)
})

test('기기가 비었는데 지운 기록이 없으면(저장소가 비워짐) 받는다 — 빈 판을 올리지 않는다', async () => {
  fresh()
  const { srv, sync } = await agreed([row('005930', 1)])
  setLocal([])
  const r = await sync.run()
  assert.equal(r.pulled, true)
  assert.equal(srv.posts.length, 0)
  assert.equal(qtyOf('005930'), 1)
})

test('옛 형식 덩어리(예전 암호로 잠금): 한 줄 안내만 · 올리지 않음 → 예전 암호를 넣으면 받아서 지금 앱키로 다시 잠근다', async () => {
  fresh()
  setLocal([row('005930', 1)])
  resetHoldRec()
  const { srv, sync } = fakeServer(await encrypt([ent('005930', 4)], 'old-pass-123', '2026-10-01T00:00:00.000Z'))
  const r = await sync.run()
  assert.equal(r.state.kind, 'old')
  assert.equal(srv.posts.length, 0)
  const bad = await sync.run({ old: 'wrong-pass' })
  assert.equal(bad.state.kind, 'old')
  assert.equal(srv.posts.length, 0)
  const ok = await sync.run({ old: ' old-pass-123 ' })
  assert.equal(ok.state.kind, 'info')                                     // 안내 칸은 닫히고 「받았고 한 벌 남김」 한 줄
  assert.equal(qtyOf('005930'), 4)                                        // 새 입장 규칙 그대로 — 서버 판 우선
  assert.equal(srv.posts.length, 1)
  assert.deepEqual((await decrypt(srv.posts[0], MAT)).entries.map(e => e.q), [4])   // 이제 지금 앱키로 열린다
  await sync.run()
  assert.equal(srv.posts.length, 1)
})

test('옛 형식 덩어리에서 「이 기기 보유로 새로 잠그기」: 기기 것을 올리고 서버에 있던 덩어리는 portfolioV1:prev 에 그대로 남긴다', async () => {
  fresh()
  setLocal([row('005930', 6)])
  resetHoldRec()
  const old = await encrypt([ent('005930', 4)], 'old-pass-123', '2026-10-01T00:00:00.000Z')
  const { srv, sync } = fakeServer(old)
  await sync.run({ drop: true })
  assert.equal(srv.posts.length, 1)
  assert.deepEqual((await decrypt(srv.posts[0], MAT)).entries.map(e => e.q), [6])
  assert.deepEqual(read<{ side: string; enc: EncBlob } | null>('portfolioV1:prev', null)?.enc, old)
})

test('「새로 잠그기」: 이 기기에 보유가 없으면 올리지 않고 한 줄로 이유를 말한다 — 서버 판을 빈 판으로 덮지 않는다', async () => {
  fresh()
  setLocal([])
  resetHoldRec()
  const old = await encrypt([ent('005930', 4)], 'old-pass-123', '2026-10-01T00:00:00.000Z')
  const { srv, sync } = fakeServer(old)
  const r = await sync.run({ drop: true })
  assert.equal(srv.posts.length, 0)
  assert.equal(srv.enc, old)
  assert.equal(r.state.kind, 'error')
  assert.equal(r.state.text, HOLD_TEXT.dropEmpty)
  assert.equal(read('portfolioV1:prev', null), null)                      // 한 벌도 만들지 않는다
})

test('둘 다 바뀌었는데 서버 판에 바꾼 때(t)가 없으면(옛 빌드가 올림): 기기 바꾼 때가 있어도 서버 판이 이기고 기기 판은 한 벌 남는다', async () => {
  fresh()
  const { srv, sync } = await agreed([row('005930', 1)])
  setLocal([row('005930', 5)]); noteHoldEdit('2026-10-27T03:00:00.000Z')
  srv.enc = await encryptJson([{ s: '005930', m: 'KR', a: 1000, q: 9, fx: null }], MAT)   // t 없는 판
  const r = await sync.run()
  assert.equal(srv.posts.length, 0)
  assert.equal(r.pulled, true)
  assert.equal(qtyOf('005930'), 9)
  const prev = read<{ side: string; data: { items: Holding[] } } | null>('portfolioV1:prev', null)
  assert.equal(prev?.side, 'device')
  assert.equal(prev?.data.items[0].qty, 5)
})

test('기다리는 사이 다른 사람이 들어오면: 그 사람의 보유를 올리지 않고, 그 사람 칸에 맞춘 기록을 적지 않는다(받은 뒤 · 새로 잠금 · 올린 뒤 · 앱키 바꾼 뒤)', async () => {
  // 민수(uA)가 맞추는 사이 이 브라우저의 로그인이 영희(uB)로 바뀐다. 영희의 보유와 맞춘 기록은 그대로여야 한다.
  const A = { uid: 'uA', name: '민수', role: 'member', viaBackup: false }, B = { ...A, uid: 'uB', name: '영희' }
  const old = await encrypt([ent('005930', 9)], BACKUP, '2026-10-27T01:00:00.000Z')   // 지금 앱키로 못 여는 판(새로 잠금)
  for (const [what, enc, at, o] of [['받은 뒤', null, 'get', {}], ['새로 잠금', old, 'get', { drop: true }], ['올린 뒤', null, 'post', {}]] as const) {
    fresh()
    store.set('econMe_v1', JSON.stringify(B)); setLocal([row('000660', 7)])
    store.set('econMe_v1', JSON.stringify(A)); setLocal([row('005930', 1)])
    const { srv, sync, deps } = fakeServer(enc)
    const swap = () => { store.set('econMe_v1', JSON.stringify(B)); srv.hash = 'd'.repeat(64) }
    if (at === 'get') { const get = deps.get; deps.get = async h => { const r = await get(h); swap(); return r } }
    else { const post = deps.post; deps.post = async (h, e) => { const r = await post(h, e); swap(); return r } }
    await sync.run(o)
    assert.equal(srv.posts.length, at === 'get' ? 0 : 1, what)
    if (at === 'post') assert.deepEqual((await decrypt(srv.posts[0], MAT)).entries.map(e => e.s), ['005930'], what)   // 민수의 것을 민수 칸에
    assert.deepEqual([readHoldRec(), qtyOf('000660'), store.has('portfolioV1:uB:prev')], [{}, 7, false], what)
  }
  // 앱키 바꾼 뒤: 나갔거나, 다시 잠근 판이 마지막에 맞춘 판이 아니면(그사이 다른 탭이 올렸다) 적지 않는다 — 적으면 그 탭이 고친 것이 올라간 줄 안다
  fresh()
  const { srv, sync } = await agreed([row('005930', 1)]), rec = readHoldRec(), was = srv.enc!
  const p = sync.noteUploaded(old, was); srv.hash = null; await p
  assert.deepEqual(readHoldRec(), rec)
  srv.hash = HASH; await sync.noteUploaded(old, old)
  assert.deepEqual(readHoldRec(), rec)
  await sync.noteUploaded(old, was)
  assert.notEqual(readHoldRec().srv, rec.srv)
})

test('nextHold: 알린 한 줄은 뒤이은 「할 일 없음」에 지워지지 않는다 — 새로 받거나 올리거나 다른 일이 생기면 바뀐다', () => {
  const none = { kind: '', text: '' } as const, info = { kind: 'info', text: HOLD_TEXT.serverOld } as const, bad = { kind: 'error', text: HOLD_TEXT.saveFail } as const
  const r = (state: typeof none | typeof info | typeof bad | { kind: 'wait'; text: '' }, pulled = false, pushed = false) => ({ pulled, pushed, state })
  assert.deepEqual(nextHold(info, r(none)), info)                 // 앱을 열며 알린 것 — 내 자산을 열 때 또 맞춰도 남는다
  assert.deepEqual(nextHold(info, r(none, true)), none)
  assert.deepEqual(nextHold(info, r(none, false, true)), none)
  assert.deepEqual(nextHold(info, r(bad)), bad)
  assert.deepEqual(nextHold(bad, r(none)), none)                  // 풀린 문제는 지운다
  assert.deepEqual(nextHold(bad, r({ kind: 'wait', text: '' })), bad)
  assert.deepEqual(nextHold(none, r(info, false, true)), info)
  // 화면 상태는 sync.ts 가 이 규칙으로만 정하고, 새로 들어올 때는 비운다(앞사람 것이 남지 않게)
  const src = readFileSync(new URL('./sync.ts', import.meta.url), 'utf8')
  assert.match(src, /set\(\{ hold: nextHold\(st\.hold, r\),/)
  for (const f of ['function adopt', 'export async function connectSync']) assert.match(src.slice(src.indexOf(f)).split('\n}\n')[0], /set\(\{ msg: '', hold: \{ kind: '', text: '' \} \}\)/, f)
})
