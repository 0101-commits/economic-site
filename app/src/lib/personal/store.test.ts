// 자가검사: npm test --prefix app — 사람별 기기 저장 이름(who.ts · scoped.ts · account.signIn).
// store.ts 는 화면 모듈을 끌고 와 node 에서 못 불러오므로, 읽고 쓰는 함수는 store.ts 가 다시 내보내는 scoped.ts 것을 그대로 쓴다.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { currentPerson, setPendingPerson, storeKey, type ScopedBase } from './who.ts'
import { read, readLedger, readPortfolio, readSnaps, scopedWipeNames, write, writeLedger, wipeAllPeople, writePortfolio, writeSnaps, type Portfolio } from './scoped.ts'
import { makeAccount, ME_KEY } from './account.ts'

const store = new Map<string, string>(), sess = new Map<string, string>()
const fakeStorage = (m: Map<string, string>) => ({ getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => { m.set(k, v) }, removeItem: (k: string) => { m.delete(k) },
  get length() { return m.size }, key: (i: number) => [...m.keys()][i] ?? null })
Object.assign(globalThis, { localStorage: fakeStorage(store), sessionStorage: fakeStorage(sess) })

const as = (p: { uid: string; role: 'owner' | 'member' } | null) => { setPendingPerson(null); if (p) store.set(ME_KEY, JSON.stringify({ ...p, name: 'x', viaBackup: false })); else store.delete(ME_KEY) }
const OWNER = { uid: 'u0', role: 'owner' as const }, X = { uid: 'uX1', role: 'member' as const }
const pf = (sym: string): Portfolio => ({ groups: [{ id: 'g', name: 'g' }], items: [{ symbol: sym } as never], alerts: [] })

test('storeKey: 없음 · owner = 옛 이름 그대로, member = 이름:uid, 깨진 저장은 없음 취급', () => {
  store.clear(); as(null)
  assert.equal(currentPerson(), null)
  assert.equal(storeKey('portfolioV1'), 'portfolioV1')
  as(OWNER); assert.equal(storeKey('pfLedgerV1'), 'pfLedgerV1')
  as(X); assert.equal(storeKey('econ_watch_v1'), 'econ_watch_v1:uX1')
  store.set(ME_KEY, '{깨짐'); assert.equal(storeKey('econPrefsV1'), 'econPrefsV1')
})

test('들어오는 사람(pending)이 저장된 사람보다 먼저', () => {
  store.clear(); as(OWNER)
  setPendingPerson(X); assert.equal(storeKey('pfLedgerV1'), 'pfLedgerV1:uX1')
  setPendingPerson(null); assert.equal(storeKey('pfLedgerV1'), 'pfLedgerV1')
})

test('실제 읽기 · 쓰기 함수: 보유 · 스냅샷 · 원장이 사람 바꿔도 안 섞인다', () => {
  store.clear()
  as(OWNER); writePortfolio(pf('A')); writeSnaps([{ d: '2026-10-01', ev: 1, ct: 1 }]); writeLedger([{ id: 'l1', d: '2026-10-01', kind: 'dep', amt: 1 }])
  as(X)
  assert.equal(readPortfolio().items.length, 0); assert.deepEqual(readSnaps(), []); assert.deepEqual(readLedger(), [])
  writePortfolio(pf('B')); writeSnaps([{ d: '2026-10-02', ev: 2, ct: 2 }]); writeLedger([{ id: 'l2', d: '2026-10-02', kind: 'wd', amt: 2 }])
  as(OWNER)
  assert.equal(readPortfolio().items[0].symbol, 'A'); assert.equal(readSnaps()[0].ev, 1); assert.equal(readLedger()[0].id, 'l1')
  as(X)
  assert.equal(readPortfolio().items[0].symbol, 'B'); assert.equal(readSnaps()[0].ev, 2); assert.equal(readLedger()[0].id, 'l2')
  assert.ok(store.has('portfolioV1:uX1') && store.has('pfLedgerV1:uX1') && store.has('pfSnapshotsV1:uX1'))
})

// 뒤 다섯 = 편의 기록(보유 맞춘 기록 · 옛 범위 기록 · 설정 맞춘 기록 · 최근 본 것 · 보유 시세 캐시) — 마스터는 옛 이름, 멤버는 이름:uid
for (const base of ['econ_watch_v1', 'econPrefsV1', 'econ_scenarios_v1', 'econHoldSync_v1', 'econSyncScope_v1', 'econPrefsSync_v1', 'econSearchRecentV1', 'econHoldQuotes_v1', 'econSnapSync_v1', 'econSearchHist_v1', 'econWatchGroups_v1'] as const) {
  test(`바꿔 써도 안 섞인다: ${base}`, () => {
    store.clear()
    const put = (b: ScopedBase, v: unknown) => write(storeKey(b), v)
    as(OWNER); put(base, ['A'])
    as(X); assert.equal(read(storeKey(base), null), null); put(base, ['B'])
    as(OWNER); assert.deepEqual(read(storeKey(base), null), ['A'])
    as(X); assert.deepEqual(read(storeKey(base), null), ['B'])
    as(null); assert.deepEqual(read(storeKey(base), null), ['A'])
  })
}

const ALL_BASES = ['portfolioV1', 'pfSnapshotsV1', 'pfLedgerV1', 'econ_watch_v1', 'econPrefsV1', 'econ_scenarios_v1',
  'econHoldSync_v1', 'econSyncScope_v1', 'econPrefsSync_v1', 'econSearchRecentV1', 'econHoldQuotes_v1', 'econSnapSync_v1', 'econSearchHist_v1', 'econWatchGroups_v1']
// 둘 다 바뀌어 진 쪽 한 벌(syncRules · holdSync) — 이름 + ':prev'
const PREVS = ['portfolioV1', 'econPrefsV1']

test('wipe 이름: 지금 사람 것만 — econ_fav_v1 은 마스터 · 나간 상태에서만', () => {
  as(X)
  assert.deepEqual(scopedWipeNames(), [...ALL_BASES.map(b => `${b}:uX1`), ...PREVS.map(b => `${b}:uX1:prev`)])
  assert.equal(scopedWipeNames().includes('econ_fav_v1'), false)
  as(OWNER); assert.ok(scopedWipeNames().includes('econ_fav_v1')); assert.ok(scopedWipeNames().includes('portfolioV1'))
  assert.deepEqual(scopedWipeNames().filter(n => n !== 'econ_fav_v1'), [...ALL_BASES, ...PREVS.map(b => `${b}:prev`)], '마스터는 옛 이름 그대로')
  as(null); assert.ok(scopedWipeNames().includes('econ_fav_v1'))
})

test('wipeAllPeople(PIN 잊음): 모든 사람의 키 · 마스터 기본 키 · econMe_v1 · 덧붙인 키를 지우고 남의 키는 둔다', () => {
  store.clear(); sess.clear(); as(OWNER)
  for (const b of ALL_BASES) { store.set(b, '1'); store.set(`${b}:uX1`, '1'); store.set(`${b}:uY2`, '1') }
  store.set('econ_fav_v1', '1'); store.set('econ_usage_v1', '1'); store.set('unrelated', '1')
  for (const b of PREVS) { store.set(`${b}:prev`, '1'); store.set(`${b}:uX1:prev`, '1') }
  sess.set('econHoldQuotes_v1', '1'); sess.set('econHoldQuotes_v1:uX1', '1'); sess.set('sessUnrelated', '1')   // 시세 캐시는 sessionStorage
  setPendingPerson(X)
  assert.equal(wipeAllPeople(['econ_usage_v1']), true)
  assert.deepEqual([...store.keys()], ['unrelated'])
  assert.deepEqual([...sess.keys()], ['sessUnrelated'])
  assert.equal(currentPerson(), null)
})

// ── signIn 이 연결(connectSync)을 하는 동안의 저장 이름 ──
const HASH = 'a'.repeat(64)
async function signInWith(me: { uid: string; name: string; role: 'owner' | 'member' }, answer: 'ok' | 'fail') {
  store.clear(); as(OWNER_PREV)
  const used: string[] = []
  const g = globalThis as unknown as { fetch: unknown }, saved = g.fetch
  g.fetch = async () => new Response(JSON.stringify({ ...me, viaBackup: false }), { status: 200 })
  let hash: string | null = null
  const acct = makeAccount({
    getKeyHash: () => hash,
    connectSync: async () => {
      // 연결이 하는 일 흉내: 이 기기 문서를 읽고(matchPrefs/readLocal) 서버 것으로 쓰기(apply/writeLocal)
      for (const b of ['econ_watch_v1', 'econPrefsV1', 'econ_scenarios_v1', 'portfolioV1'] as const) used.push(storeKey(b))
      if (answer === 'ok') hash = HASH
      return answer !== 'fail'
    },
    disableSync: () => {}, forgetDevice: async () => {},
  })
  try { const r = await acct.signIn('ECOM-7KQ3-PX9M-2HTA'); return { r, used } } finally { g.fetch = saved }
}
const OWNER_PREV = OWNER   // 이 기기에 먼저 들어와 있던 사람 = 마스터

test('signIn(멤버): 연결 중 읽고 쓰는 이름이 모두 멤버 uid 꼬리, 기본 이름 없음 · 끝나면 pending 풀림', async () => {
  const t = await signInWith({ uid: 'uM9', name: '민수', role: 'member' }, 'ok')
  assert.equal(t.r, 'ok')
  assert.deepEqual(t.used, ['econ_watch_v1:uM9', 'econPrefsV1:uM9', 'econ_scenarios_v1:uM9', 'portfolioV1:uM9'])
  assert.equal(JSON.parse(store.get(ME_KEY)!).uid, 'uM9')
  assert.equal(storeKey('portfolioV1'), 'portfolioV1:uM9')   // 이제는 저장된 me 가 정한다
})

test('signIn(마스터): 기본 이름', async () => {
  const t = await signInWith({ uid: 'u0', name: '나', role: 'owner' }, 'ok')
  assert.equal(t.r, 'ok')
  assert.deepEqual(t.used, ['econ_watch_v1', 'econPrefsV1', 'econ_scenarios_v1', 'portfolioV1'])
})

test('signIn 실패(offline)면 pending 을 풀어 이전 사람 이름으로 돌아온다', async () => {
  const t = await signInWith({ uid: 'uM9', name: '민수', role: 'member' }, 'fail')
  assert.equal(t.r, 'offline')
  assert.deepEqual(t.used, ['econ_watch_v1:uM9', 'econPrefsV1:uM9', 'econ_scenarios_v1:uM9', 'portfolioV1:uM9'])
  assert.equal(storeKey('portfolioV1'), 'portfolioV1')        // 마스터 그대로
  assert.equal(JSON.parse(store.get(ME_KEY)!).uid, 'u0')
})

// ── 「이 기기 자료 지우기」 목록(store.ts wipeKeys) — store.ts 는 node 에서 못 불러와 글로 읽는다 ──
// 지우지 않는 이름은 여기에 이유와 함께 적는다. 새 저장 이름을 만들면 지우기 목록이나 이 표에 넣어야 한다.
const KEPT: Record<string, string> = {
  econLockPin_v2: '잠금 PIN — 지우기 화면이 남긴다고 말한다', econLockFail_v1: 'PIN 실패 횟수 — 지우면 대기가 풀린다',
  econLockOk_v1: 'PIN 을 푼 표시(이 탭)', econLockAt_v1: 'PIN 을 푼 때(이 탭)',
  econSyncHash_v1: '앱키 해시 — sync.ts disableSync 가 지운다', econSyncHashKeep_v1: '앱키 해시 — sync.ts disableSync 가 지운다',
  econPushWant_v1: '폰 알림 — push.ts unsubscribePush 가 지운다', econPushSyncedAt_v1: '폰 알림 — 같음', econPushSyncedEp_v1: '폰 알림 — 같음',
  econKeyLost_v1: '끊긴 표시(이 탭) — account.ts 가 지운다',
}
test('이 기기에 남기는 이름은 모두 지우기 목록에 있거나, 남기는 이유가 적혀 있다', () => {
  store.clear(); as(OWNER)
  const root = new URL('../../', import.meta.url)
  const files = (readdirSync(root, { recursive: true }) as string[]).filter(f => /\.tsx?$/.test(f) && !f.includes('.test.'))
  const src = readFileSync(new URL('lib/personal/store.ts', root), 'utf8')
  const KEYS = Object.fromEntries([...src.match(/export const KEYS = \{([\s\S]*?)\n\} as const/)![1].matchAll(/(\w+): '(\w+)'/g)].map(m => [m[1], m[2]]))
  const list = src.match(/export const wipeKeys = \(\) => \[([\s\S]*?)\]\n/)![1]
  const wiped = new Set([...scopedWipeNames(), ...[...list.matchAll(/KEYS\.(\w+)/g)].map(m => KEYS[m[1]]), ...[...list.matchAll(/'(\w+)'/g)].map(m => m[1])])
  const used = new Set(Object.values(KEYS))
  for (const f of files) for (const m of readFileSync(new URL(f.replaceAll('\\', '/'), root), 'utf8').matchAll(/'((?:econ|pf|portfolio)\w*?(?:_v|V)\d+)'/g)) used.add(m[1])
  assert.ok(used.size > 30 && used.has('econWatchView_v1'), `이름을 못 찾음: ${used.size}`)
  assert.deepEqual([...used].filter(k => !wiped.has(k) && !(k in KEPT)).sort(), [])
  // 지울 이름은 기다리기 전에 정한다 — 폰 알림을 끊는 사이 401 로 끊기면 멤버의 이름이 마스터 이름으로 바뀐다
  const fn = src.match(/export async function wipeDevice\([\s\S]*?\n\}/)![0]
  assert.ok(fn.indexOf('= wipeKeys()') > 0 && fn.indexOf('= wipeKeys()') < fn.indexOf('await '), fn)
})
