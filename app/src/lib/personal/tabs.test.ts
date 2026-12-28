// 자가검사: npm test --prefix app — 한 브라우저를 여러 사람이 여러 탭으로 쓸 때 자료가 섞이지 않는지. sync.ts · account.ts 를 그대로 돌린다.
// 탭마다 모듈을 따로 불러오고(?tab=n), 화면 · 저장소 · 시계는 가짜를 준다. 서버도 가짜다 — 앱키 하나에 사람 한 명과 설정 문서 하나.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { AsyncLocalStorage } from 'node:async_hooks'
import { readdirSync, readFileSync } from 'node:fs'
import { registerHooks } from 'node:module'
import { setImmediate as turn } from 'node:timers/promises'
import { decrypt, decryptJson, encrypt, holdKeyOf, type EncBlob } from './e2e.ts'
import { keyHash, type Me, type PrefsDoc } from './remote.ts'

registerHooks({
  resolve(s, ctx, next) {
    const tab = ctx.parentURL?.match(/\?tab=\d+$/)?.[0]
    if (!tab || !s.startsWith('.')) return next(s, ctx)
    const url = new URL(s, ctx.parentURL).href
    return { url: url + (/\.(ts|css)$/.test(url) ? '' : '.ts') + tab, shortCircuit: true }
  },
  load: (url, ctx, next) => (url.includes('.css?tab=') ? { format: 'module', source: '', shortCircuit: true } : next(url, ctx)),
})

// ── 시계 · 저장소 · 탭 ──
type Job = { at: number; every: number; f: () => void; tab: Tab }
const at = new AsyncLocalStorage<Tab>(), jobs = new Map<number, Job>(), tabs = new Set<Tab>(), kept = new Map<string, string>()
let now = Date.now(), n = 0, full: boolean | string = false   // full = 저장 공간이 꽉 찼다(이름이면 그 이름만 못 적는다)
const add = (f: () => void, ms = 0, every = 0) => { jobs.set(++n, { at: now + ms, every, f, tab: at.getStore()! }); return n }
const area = (m: Map<string, string>, tell = (_k: string, _v: string | null) => {}) => ({
  getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => { if (full === true || full === k) throw new Error('QuotaExceededError'); m.set(k, v); tell(k, v) }, removeItem: (k: string) => { if (m.delete(k)) tell(k, null) } })
class StorageEvent extends Event {
  key; newValue; storageArea
  constructor(t: string, i: { key: string; newValue?: string | null; storageArea?: unknown }) { super(t); this.key = i.key; this.newValue = i.newValue ?? null; this.storageArea = i.storageArea ?? null }
}
/** 다른 탭들에 알린다 — 잠든 탭은 깰 때 받는다. */
const localStorage = area(kept, (key, newValue) => { for (const t of tabs) if (t !== at.getStore()) at.run(t, () => add(() => t.window.dispatchEvent(new StorageEvent('storage', { key, newValue, storageArea: localStorage })))) })
class Tab {
  asleep = false; page: Promise<Tab> | null = null
  sync!: typeof import('./sync'); account!: typeof import('./account'); store!: typeof import('./store'); daily!: typeof import('./snapDaily')
  window = Object.assign(new EventTarget(), { setTimeout: add, setInterval: (f: () => void, ms: number) => add(f, ms, ms), PushManager: 1 })
  document = Object.assign(new EventTarget(), { visibilityState: 'visible', baseURI: 'https://x/', documentElement: { dataset: {} as Record<string, string | undefined>, style: { visibility: '' }, removeAttribute(n: string) { delete this.dataset[n.replace('data-', '')] } } })
  location = { reload: () => { this.close(); this.page = open(this.own) } }
  sessionStorage
  readonly own: Map<string, string>
  constructor(own: Map<string, string>) { this.own = own; this.sessionStorage = area(own); tabs.add(this) }
  close() { tabs.delete(this); for (const [k, j] of jobs) if (j.tab === this) jobs.delete(k) }
  do<T>(f: (t: Tab) => T): T { return at.run(this, () => f(this)) }
}
/** 탭 열기(own = 닫았던 탭의 sessionStorage) — main.tsx 와 같은 차례. */
async function open(own = new Map<string, string>()): Promise<Tab> {
  const t = new Tab(own), v = `?tab=${++n}`
  await t.do(async () => { t.sync = await import(`./sync.ts${v}`); t.account = await import(`./account.ts${v}`); t.store = await import(`./store.ts${v}`); t.daily = await import(`./snapDaily.ts${v}`); t.sync.startSync(); await t.account.refreshMe() })
  return t
}
/** 이 탭에 지금 열린 화면(새로 열렸으면 그것). */
const shown = async (t: Tab): Promise<Tab> => (t.page ? shown(await t.page) : t)
/** 하던 일이 가라앉을 때까지 — 암호 계산이 남아 있으면 다시 센다. 횟수로만 세면 바쁜 서버에서 계산보다 먼저 지나가 버린다. */
let busy = 0
const settle = async () => { for (let i = 0; i < 12; i++) { await turn(); if (busy) i = -1 } }
/** ok 가 될 때까지 — 끝내 안 되면 멈춰 있지 않고 실패한다. */
async function until(ok: () => unknown) { for (const end = performance.now() + 20_000; !ok(); await turn()) assert.ok(performance.now() < end, '기다리던 일이 오지 않았다') }
async function pass(sec: number) {
  for (; sec > 0; sec--) {
    now += 1000
    for (const [k, j] of [...jobs]) if (jobs.has(k) && j.at <= now && !j.tab.asleep) { if (j.every) j.at = now + j.every; else jobs.delete(k); at.run(j.tab, j.f) }
    await settle()
  }
}
/** 다른 탭의 저장소 알림만 받는다(시계는 그대로 — 1초마다 보는 것은 돌지 않는다). */
async function told() {
  for (const [k, j] of [...jobs]) if (!j.every && j.at <= now && !j.tab.asleep) { jobs.delete(k); at.run(j.tab, j.f) }
  await settle()
}
const real = globalThis.setTimeout
Date.now = () => now
Object.assign(globalThis, { StorageEvent, setTimeout: (f: () => void, ms?: number) => (at.getStore() ? add(f, ms) : real(f, ms)), clearTimeout: (k: number) => jobs.delete(k), clearInterval: (k: number) => jobs.delete(k) })
Object.defineProperty(globalThis, 'localStorage', { value: localStorage, configurable: true })
for (const k of ['window', 'document', 'location', 'sessionStorage'] as const) Object.defineProperty(globalThis, k, { get: () => at.getStore()?.[k], configurable: true })

// 앱키로 재료 · 열쇠를 만드는 60만 번 계산은 시험에서 몇 번만. 하는 중인 계산 수(busy)는 settle 이 본다
const subtle = Object.getPrototypeOf(crypto.subtle)
for (const m of ['digest', 'importKey', 'encrypt', 'decrypt', 'deriveBits', 'deriveKey']) {
  const f = subtle[m]
  subtle[m] = async function (a: { iterations?: number }, ...r: unknown[]) { busy++; try { return await f.call(this, a.iterations ? { ...a, iterations: 5 } : a, ...r) } finally { busy-- } }
}

// ── 서버 ──
type Person = { key: string; hash: string; me: Me; doc: PrefsDoc; hold?: EncBlob; snaps?: EncBlob }
let people: Person[] = [], puts: string[] = [], down = '', cut = 0   // cut = 앱키가 바뀐 뒤로 답하지 않는다(1 · 묻고 있으면 2)
let mute = ''   // 이 요청(방식 + 주소)은 처리하고 답만 잃는다
let asks: Tab[] = []   // 서버에 물은 탭들
let slow: Record<string, { at: number; wait: Promise<void> } | undefined> = {}   // 이 요청(방식 + 주소)은 wait 가 풀려야 처리한다. at = 그렇게 멈춘 요청 수. 「done」은 앱키를 바꾼 뒤 답하기 전
/** 요청 하나를 붙잡아 둔다 — [닿을 때까지 기다리기, 놓아주기]. */
function hold(what: string): [() => Promise<void>, () => void] {
  let go = () => {}
  const s = slow[what] = { at: 0, wait: new Promise<void>(ok => { go = ok }) }
  return [() => until(() => s.at), () => { slow[what] = undefined; go() }]
}
const stopped = async (what: string) => { const s = slow[what]; if (s) { s.at++; await s.wait } }
globalThis.fetch = (async (url: string, init: RequestInit) => {
  const p = new URL(url).pathname, out = (j: unknown, status = 200) => new Response(JSON.stringify(j), { status })
  const b = init.body ? JSON.parse(String(init.body)) : {}
  if (at.getStore()) asks.push(at.getStore()!)
  if (p === down) throw new TypeError('Failed to fetch')
  await stopped(`${init.method ?? 'GET'} ${p}`)
  const who = people.find(x => x.hash === (b.keyHash ?? (init.headers as Record<string, string> | undefined)?.['X-Sync-Key-Hash']))
  if (p.startsWith('/bundles/')) return out({})
  if (p === '/quotes') return out({ items: Object.fromEntries(new URL(url).searchParams.get('codes')!.split(',').map(c => [c, { price: 2000, prev: 1000, at: new Date(now).toISOString() }])) })
  if (p === '/sync-key') {
    const x = people.find(y => y.key === b.currentKey)!
    x.key = b.newKey; x.hash = await keyHash(b.newKey); await stopped('done')
    return out({ ok: true })
  }
  if (cut && !people.some(x => x.key === FIRST)) { cut = 2; return new Promise(() => {}) }
  if (!who) return out({ error: 'unauthorized' }, 401)
  if (p === '/me') return out(who.me)
  if (p === '/portfolio') { if (b.encHoldings) who.hold = b.encHoldings; return out({ ok: true, encHoldings: who.hold ?? null }) }
  if (p === '/snaps') { if (b.encSnaps) who.snaps = b.encSnaps; return out({ ok: true, encSnaps: who.snaps ?? null }) }
  if (p !== '/prefs') return out({ ok: true })
  if (init.method === 'PUT' && (init.headers as Record<string, string>)['If-Match'] !== String(who.doc.version)) return out({ error: 'conflict', doc: who.doc }, 409)
  if (init.method === 'PUT') { puts.push(who.me.uid); who.doc = { ...b, v: 2, version: who.doc.version! + 1, updatedAt: new Date(now).toISOString() } }
  if (mute === `${init.method ?? 'GET'} ${p}`) throw new TypeError('Failed to fetch')
  return out(who.doc)
}) as typeof fetch

const FIRST = 'ECOM-OWNR-AAAA-2222', NEXT = 'ECOM-NEWK-CCCC-4444'
/** 새 브라우저, 마스터(관심 KOSPI)와 멤버(관심 USDKRW). */
async function fresh(): Promise<[Person, Person]> {
  for (const t of tabs) t.close()
  full = false; kept.clear(); puts = []; asks = []; down = ''; mute = ''; slow = {}; cut = 0
  const one = async (key: string, uid: string, role: Me['role'], id: string): Promise<Person> => ({ key, hash: await keyHash(key), me: { uid, name: uid, role, viaBackup: false },
    doc: { v: 2, version: 1, updatedAt: '2026-12-01T00:00:00.000Z', watch: [{ id, kind: 'indicator', addedAt: null }], alerts: [], scenarios: [], settings: {} } as unknown as PrefsDoc })
  people = [await one(FIRST, 'u0', 'owner', 'KOSPI'), await one('ECOM-MEMB-BBBB-3333', 'u1', 'member', 'USDKRW')]
  return people as [Person, Person]
}
const signIn = async (t: Tab, p: Person) => assert.equal(await t.do(() => t.account.signIn(p.key)), 'ok')
const onServer = () => people.map(p => p.doc.watch.map(w => w.id))
const onDevice = () => ['econ_watch_v1', 'econ_watch_v1:u1'].map(k => JSON.parse(kept.get(k) ?? 'null'))
/** 마스터(또는 key 의 사람)의 이 기기 보유: 삼성전자 qty 주. */
const own = (qty: number, key = 'portfolioV1') => { localStorage.setItem(key, JSON.stringify({ groups: [{ id: 'g', name: '기본' }], items: [{ id: 'i1', symbol: '005930', market: 'KR', name: '삼성전자', secType: 'stock', ccy: 'KRW', avg: 1000, qty, fxBuy: null, group: 'g' }], alerts: [] })) }
/** 서버에 있는 보유(수량)를 이 앱키로 연다. */
const held = async (p: Person) => (await decrypt(p.hold!, await holdKeyOf(p.key))).entries.map(e => e.q)
const login = () => ['econSyncHashKeep_v1', 'econHoldKey_v1', 'econMe_v1'].map(k => kept.has(k))

for (const back of ['닫혔다가 다시 열려도', '쉬다가 깨어나도'] as const) {
  test(`마스터의 탭이 ${back}: 그사이 들어온 멤버를 따라가고, 두 사람의 관심은 각자의 칸에만 있다`, async () => {
    const [O, M] = await fresh()
    const t1 = await open(); await signIn(t1, O); await pass(3)
    if (back === '쉬다가 깨어나도') t1.asleep = true
    else t1.close()
    const t2 = await open()
    await t2.do(() => t2.account.signOut())
    await signIn(t2, M)
    localStorage.setItem('econ_watch_v1:u1', '["USDKRW","WTI"]')   // 멤버가 관심을 하나 더 담았다
    await pass(20)
    const again = t1.asleep ? t1 : await open(t1.own)
    again.asleep = false
    if (back === '쉬다가 깨어나도') {                              // 돌아온 그 순간 새로 연다
      again.do(() => again.document.dispatchEvent(new Event('visibilitychange')))
      assert.ok(again.page)
    }
    await pass(90)
    assert.deepEqual(onServer(), [['KOSPI'], ['USDKRW', 'WTI']])
    assert.deepEqual(onDevice(), [['KOSPI'], ['USDKRW', 'WTI']])
    const page = await shown(again)
    assert.equal(page.do(() => page.sync.getKeyHash()), M.hash)
    if (page !== again) assert.equal((again.location as { hash?: string }).hash, '#/')   // 앞사람이 보던 종목이 아니라 홈으로 연다
    assert.deepEqual(login(), [true, true, true])
  })
}

test('로그아웃은 누른 그 순간 끝나고, 열린 다른 탭도 내려간다', async () => {
  const [O] = await fresh()
  const t1 = await open(); await signIn(t1, O)
  const t2 = await open()
  assert.equal(t2.do(() => t2.sync.getKeyHash()), O.hash)
  void t1.do(() => t1.account.signOut())
  await settle()
  assert.deepEqual(login(), [false, false, false])
  assert.equal(t2.do(() => t2.sync.getKeyHash()), null)            // 알림이 오기 전에도 로그인된 것으로 보지 않는다
  await told()
  for (const t of [t1, t2]) assert.equal(t.own.has('econSyncHash_v1'), false)
})

test('「이 기기 자료도 지우기」로 나가던 중에 앱이 아무 신호 없이 꺼지면 다음에 열 때, 다른 탭이 열려 있으면 그 탭이 마저 지운다', async () => {
  const left = () => [...login(), ...['portfolioV1', 'econ_watch_v1', 'econLeaving_v1'].map(k => kept.has(k))], all = Array(6).fill(true), none = Array(6).fill(false)
  for (const other of [false, true]) {
    const [O, M] = await fresh()
    const t = await open(); await signIn(t, O); await t.do(() => t.sync.openSyncDone()); own(3)
    let t2 = other ? await open() : null
    const [asked] = hold('GET /portfolio')                          // 마지막으로 올려 보는데 서버가 답하지 않는다
    void t.do(() => t.account.signOut(true)); await asked()
    t.close()                                                      // pagehide · hidden 없이 끝났다
    assert.deepEqual(left(), all)
    if (t2) { await pass(4); assert.deepEqual(left(), all); await pass(4) }   // 누른 탭이 아직 하고 있을 수 있는 동안은 기다린다
    else t2 = await open()
    assert.deepEqual([left(), t2.do(() => t2!.sync.getKeyHash())], [none, null])
    slow = {}
    await signIn(t2, M); await pass(10)
    assert.deepEqual(login(), [true, true, true])
  }
})

test('지우다 만 표시는 그 사람이 로그인해 있을 때만 쓴다 — 뒤에 로그인한 사람도, 다시 로그인한 그 사람도 내보내지 않는다', async () => {
  const [O, M] = await fresh()
  const t = await open(); await signIn(t, O); await t.do(() => t.sync.openSyncDone())
  const t2 = await open(), [asked] = hold('GET /portfolio')
  void t.do(() => t.account.signOut(true)); await asked(); t.close(); slow = {}
  await t2.do(() => t2.account.signOut()); own(3); own(4, 'portfolioV1:u1')
  for (const p of [M, O]) {
    await signIn(t2, p); await pass(10)
    assert.deepEqual([login(), t2.do(() => t2.sync.getKeyHash()), kept.has('portfolioV1'), kept.has('portfolioV1:u1')], [[true, true, true], p.hash, true, true])
    await t2.do(() => t2.account.signOut())
  }
  await signIn(t2, O); await t2.do(() => t2.account.signOut(true))    // 끝까지 지우고 나가면 표시도 없다
  assert.equal(kept.has('econLeaving_v1'), false)
})

test('로그아웃하자마자 창이 닫혀 못 끊은 폰 알림 연결은 다음에 열 때 끊는다 · 로그인돼 있으면 그대로 둔다', async () => {
  const [O] = await fresh()
  const t = await open(); await signIn(t, O); t.close()
  let sub = true
  const reg = { pushManager: { getSubscription: async () => (sub ? { endpoint: 'https://push/x', unsubscribe: async () => { sub = false } } : null) } }
  const was = Object.getOwnPropertyDescriptor(globalThis, 'navigator')!
  Object.defineProperty(globalThis, 'navigator', { value: { serviceWorker: { getRegistration: async () => reg } }, configurable: true })
  Object.assign(globalThis, { Notification: { permission: 'granted' } })
  try {
    (await open()).close(); await settle()
    assert.equal(sub, true)
    for (const k of ['econSyncHashKeep_v1', 'econHoldKey_v1', 'econMe_v1']) kept.delete(k)   // 로그아웃은 누른 순간 끝났고, 폰 알림은 못 끊었다
    await open(); await settle()
    assert.equal(sub, false)
  } finally { Object.defineProperty(globalThis, 'navigator', was); delete (globalThis as { Notification?: unknown }).Notification }
})

test('기억한 앱키와 사람 기록이 어긋나면(예전 판이 남긴 것) 누구인지 서버에 다시 묻고, 알 때까지 아무것도 올리지 않는다', async () => {
  const [O, M] = await fresh()
  const t1 = await open(); await signIn(t1, O); await pass(3); t1.close()
  kept.set('econSyncHashKeep_v1', M.hash)                          // 해시는 멤버, 사람 기록과 기기 자료는 마스터
  kept.set('econ_watch_v1', '["KOSPI","GOLD"]')
  puts = []; down = '/me'
  const t2 = await open()
  await pass(30)
  assert.deepEqual([puts, onServer()], [[], [['KOSPI'], ['USDKRW']]])
  down = ''
  await pass(90)
  assert.deepEqual([JSON.parse(kept.get('econMe_v1')!).uid, onServer(), onDevice()], ['u1', [['KOSPI'], ['USDKRW']], [['KOSPI', 'GOLD'], ['USDKRW']]])
  const page = await shown(t2)
  assert.equal(page.do(() => page.sync.getKeyHash()), M.hash)
})

test('앱키를 바꾸는 사이 로그아웃하면 로그아웃된 채로 남는다', async () => {
  const [O] = await fresh()
  const t = await open(); await signIn(t, O); await pass(3)
  const [changed, go] = hold('done'), p = t.do(() => t.sync.changeKey(FIRST, NEXT))
  await changed()                                                  // 서버는 바꿨고 답은 아직 오지 않았다
  await t.do(() => t.account.signOut())
  go()
  assert.equal(await p, '')
  await pass(5)
  assert.deepEqual([login(), t.own.has('econSyncHash_v1')], [[false, false, false], false])
})

test('앱키를 바꾸는 사이 다른 탭에서 다른 사람이 로그인하면 그 로그인은 그대로고, 앞사람의 보유는 새 앱키로 옮겨진다', async () => {
  const [O, M] = await fresh()
  const t1 = await open(); await signIn(t1, O); await t1.do(() => t1.sync.openSyncDone())
  own(3); await t1.do(() => t1.sync.syncHoldings())
  const [changed, go] = hold('done'), p = t1.do(() => t1.sync.changeKey(FIRST, NEXT))
  await changed()
  const t2 = await open(); await t2.do(() => t2.account.signOut()); await signIn(t2, M)
  const mine = () => ['econSyncHashKeep_v1', 'econHoldKey_v1', 'econMe_v1'].map(k => kept.get(k)), was = mine()
  go()
  assert.equal(await p, '')
  assert.deepEqual([mine(), JSON.parse(was[2]!).uid, await held(O)], [was, 'u1', [3]])
})

test('서버 보유를 확인하지 못하면 앱키를 바꾸지 않는다', async () => {
  const [O] = await fresh()
  const t = await open(); await signIn(t, O); await t.do(() => t.sync.openSyncDone()); down = '/portfolio'
  assert.match(await t.do(() => t.sync.changeKey(FIRST, NEXT)), /보유를 확인하지 못해 앱키를 바꾸지 않았습니다/)
  assert.deepEqual([O.key, login()], [FIRST, [true, true, true]])
})

test('이어 로그인한 사람에게 앞사람의 늦은 답(401)이나 앞사람이 누른 「새로 잠그기」이 미치지 않는다', async () => {
  const [O, M] = await fresh(), lock = await encrypt([{ m: 'KR', s: '000660', a: 1, q: 1, fx: null }], await holdKeyOf('ECOM-OLDD-DDDD-5555'), new Date(now).toISOString())
  M.hold = lock; own(3); own(4, 'portfolioV1:u1')
  const t = await open(); await signIn(t, O); await t.do(() => t.sync.openSyncDone())
  const [asked, go] = hold('GET /portfolio')
  void t.do(() => t.sync.syncHoldings()); const p = t.do(() => t.sync.replaceHoldings())   // 앞의 것이 끝나기를 기다린다
  await asked()
  await t.do(() => t.account.signOut()); O.hash = 'f'.repeat(64)    // 다른 기기에서 앱키를 바꿨다 — 옛 앱키로 물은 것은 401
  await signIn(t, M); go(); await p; await pass(3)
  assert.deepEqual([t.do(() => t.sync.getKeyHash()), login(), M.hold], [M.hash, [true, true, true], lock])
})

test('이 탭에 로그인을 적을 수 없으면 로그인 화면에 두고, 화면을 되풀이해 새로 열지 않는다', async () => {
  const [O] = await fresh()
  const t1 = await open(); await signIn(t1, O); await pass(3)
  const own = new Map<string, string>(), put = own.set.bind(own)
  let full = 5
  own.set = (k, v) => { if (full-- > 0) throw new Error('QuotaExceededError'); return put(k, v) }
  const t2 = await open(own)
  await pass(5)
  assert.deepEqual([t2.page, t2.do(() => t2.sync.getKeyHash()), full], [null, null, 4])
  assert.deepEqual(login(), [true, true, true])                    // 다른 탭의 로그인은 그대로
})

test('새 화면이 늦게 와도(느린 통신) 새로 열기를 되풀이하지 않고, 그동안 앞사람 화면은 가린다', async () => {
  const [O, M] = await fresh()
  const t1 = await open(); await signIn(t1, O); await pass(3)
  let loads = 0
  t1.location.reload = () => { loads++ }                           // 아직 새 화면이 오지 않는다
  const t2 = await open()
  await t2.do(() => t2.account.signOut())
  await signIn(t2, M); asks = []
  await pass(20)
  assert.deepEqual([loads, t1.document.documentElement.style.visibility], [1, 'hidden'])
  await t1.do(() => t1.sync.syncHoldings())                        // 그 화면에서 「내 자산」을 열어도
  assert.deepEqual([asks.includes(t1), asks.includes(t2)], [false, true])   // 앞사람 화면은 뒷사람 로그인으로 서버에 묻지 않는다
  await pass(20)
  assert.equal(loads, 2)                                           // 30초가 지나도 그대로면 다시 해 본다
})

test('앱키가 바뀐 바로 그때 창이 닫혀도, 다시 열면 서버의 보유 · 하루 기록이 새 앱키로 열린다', async () => {
  const [O] = await fresh()
  const t = await open(); await signIn(t, O); await t.do(() => t.sync.openSyncDone())
  own(3)
  kept.set('pfSnapshotsV1', '[{"d":"2026-12-01","ev":100,"ct":90}]')
  await t.do(async () => { await t.sync.syncHoldings(); await t.sync.syncSnaps() })
  const has = async (key: string) => { const m = await holdKeyOf(key); return [(await decrypt(O.hold!, m)).entries.map(e => [e.s, e.q]), ((await decryptJson(O.snaps!, m)) as { snaps: { d: string }[] }).snaps.map(s => s.d)] }
  assert.deepEqual(await has(FIRST), [[['005930', 3]], ['2026-12-01']])
  cut = 1
  void t.do(() => t.sync.changeKey(FIRST, NEXT))
  await until(() => cut === 2)                                     // 앱키는 바뀌었고, 다시 잠근 보유는 아직 닿지 않았다
  t.close(); cut = 0
  const t2 = await open()
  await t2.do(() => t2.sync.openSyncDone())
  assert.deepEqual(await has(O.key), [[['005930', 3]], ['2026-12-01']])
})

test('앱키를 바꾸기 전에 하루 기록을 못 받아 왔고 그사이 로그아웃해도, 바뀐 뒤 새 앱키로 다시 잠가 둔다', async () => {
  const [O] = await fresh()
  const t = await open(); await signIn(t, O); await t.do(() => t.sync.openSyncDone())
  kept.set('pfSnapshotsV1', '[{"d":"2026-12-01","ev":100,"ct":90}]')
  await t.do(() => t.sync.syncSnaps())
  const [changed, go] = hold('done')
  down = '/snaps'
  const p = t.do(() => t.sync.changeKey(FIRST, NEXT))
  await changed(); down = ''
  await t.do(() => t.account.signOut())
  go()
  assert.equal(await p, '')
  assert.deepEqual([((await decryptJson(O.snaps!, await holdKeyOf(NEXT))) as { snaps: { d: string }[] }).snaps.map(s => s.d), login()], [['2026-12-01'], [false, false, false]])
})

for (const where of ['같은 탭', '다른 탭'] as const) {
  test(`앱키를 바꾸는 사이 ${where}에서 고친 보유도 새 앱키로 서버에 올라간다`, async () => {
    const [O] = await fresh()
    const t = await open(); await signIn(t, O); await t.do(() => t.sync.openSyncDone())
    own(3); await t.do(() => t.sync.syncHoldings())
    const u = where === '같은 탭' ? t : await open()
    await pass(3)
    const [asked, go] = hold('POST /sync-key'), p = t.do(() => t.sync.changeKey(FIRST, NEXT))
    await asked()                                                  // 서버 보유를 새 앱키로 다시 잠가 두고, 바꿔 달라는 요청이 가는 중이다
    own(5); u.do(() => u.sync.holdEdited())
    await pass(4)
    for (let i = 0; i < 300 && (await held(O))[0] !== 5; i++) await turn()
    if (u !== t) assert.deepEqual(await held(O), [5])              // 다른 탭은 옛 앱키로 먼저 올렸다
    go()
    assert.equal(await p, '')
    await pass(150)
    await t.do(() => t.sync.syncHoldings())
    assert.deepEqual([O.key, await held(O)], [NEXT, [5]])
  })
}

test('창 두 개를 띄워 둔 채 앱키를 바꿔도 둘 다 로그인된 채로 새 앱키를 쓴다 · 바꾸던 창이 닫히면 옛 앱키는 곧 로그아웃된다', async () => {
  for (const closed of [false, true]) {
    const [O] = await fresh()
    const t1 = await open(); await signIn(t1, O)
    const t2 = await open(); await pass(3)
    const [changed, go] = hold('done'), p = t2.do(() => t2.sync.changeKey(FIRST, NEXT))
    await changed()
    await open()                                                   // 그사이 새로 연 창도, 옆 창도 옛 앱키로 물어 401 을 받는다
    await pass(16)
    assert.deepEqual(login(), [true, true, true])
    if (closed) { t2.close(); await pass(40); assert.deepEqual(login(), [false, false, false]); continue }
    go()
    assert.equal(await p, '')
    await pass(3)
    for (const t of [t1, t2]) assert.equal(t.do(() => t.sync.getKeyHash()), O.hash)
  }
})

test('방금 고친 설정은 로그아웃할 때 서버에 올라간다 — 지울 때는 앞의 것을 보내는 중이어도 기다렸다가', async () => {
  for (const wipe of [false, true]) {
    const [O] = await fresh()
    const t = await open(); await signIn(t, O); await pass(10)
    const [sent, go] = hold('PUT /prefs'), [last, tell] = hold('GET /snaps')
    if (wipe) { localStorage.setItem('econ_watch_v1', '["KOSPI","WTI"]'); await pass(4); await sent() }
    localStorage.setItem('econ_watch_v1', '["KOSPI","WTI","GOLD"]')
    const p = t.do(() => t.account.signOut(wipe))
    if (wipe) { await last(); tell(); for (let i = 0; i < 100; i++) await turn() }   // 보유 · 하루 기록을 올려 보는 것은 먼저 끝났다
    await pass(1); go()
    for (let i = 0; i < 4; i++) await pass(1)
    assert.equal(await p, true)
    assert.deepEqual([onServer()[0], login(), kept.has('econ_watch_v1')], [['KOSPI', 'WTI', 'GOLD'], [false, false, false], !wipe])
  }
})

test('저장한 답을 못 받아 쉬는 사이 고친 설정도 바꾼 때가 남는다 — 그대로 닫았다가 나중에 열어도 서버에 있던 앞의 것에 덮이지 않는다', async () => {
  const [O] = await fresh()
  const t = await open(); await signIn(t, O); await pass(10)
  mute = 'PUT /prefs'
  localStorage.setItem('econ_watch_v1', '["KOSPI","WTI"]'); await pass(5)
  assert.deepEqual(onServer()[0], ['KOSPI', 'WTI'])
  localStorage.setItem('econ_watch_v1', '["KOSPI","WTI","GOLD"]'); await pass(2)
  t.close(); mute = ''; now += 3600_000
  await open(); await pass(10)
  assert.deepEqual([kept.get('econ_watch_v1'), onServer()[0]], ['["KOSPI","WTI","GOLD"]', ['KOSPI', 'WTI', 'GOLD']])
})

test('보유를 고친 바로 그때 통신이 끊겨도, 앱을 열어 둔 채 1분 안팎이면 저절로 서버에 올라간다', async () => {
  const [O] = await fresh()
  const t = await open(); await signIn(t, O); await t.do(() => t.sync.openSyncDone())
  own(3); await t.do(() => t.sync.syncHoldings())
  down = '/portfolio'
  own(5); t.do(() => t.sync.holdEdited()); await pass(4)
  down = ''
  assert.deepEqual(await held(O), [3])
  await pass(62)
  for (let i = 0; i < 300 && (await held(O))[0] !== 5; i++) await turn()
  assert.deepEqual(await held(O), [5])
})

test('다른 탭에서 로그인한 사람이 바뀐 바로 그때 앞사람 화면에서 저장하거나 로그아웃해도 뒷사람 자료 · 로그인은 그대로다', async () => {
  const [O, M] = await fresh()
  const t1 = await open(); await signIn(t1, O); own(3); await pass(3)
  const t2 = await open(); await t2.do(() => t2.account.signOut()); await signIn(t2, M)
  const before = [...kept]                                        // t1 은 아직 모른다(1초마다 보는 것도 저장소 알림도 오기 전)
  const saved = t1.do(({ store: s }) => [s.writePrefs({ ...s.readPrefs(), scenarios: [] }), s.writePortfolio(s.readPortfolio()), s.writeLedger([]), s.pushSearchHist({ label: 'a', to: '/i/a', kind: '지표' })])
  t1.do(() => t1.store.saveTodaySnap(3000, 3000))                 // 누르지 않아도 적는 것(내 자산 — 시세가 들어온 순간)
  assert.deepEqual([saved, await t1.do(() => t1.account.signOut(true))], [[false, false, false, false], false])
  void t1.do(() => t1.sync.forgetDevice())
  assert.deepEqual([...kept], before)
  assert.deepEqual([puts, login()], [[], [true, true, true]])
})

test('사람별 자료는 모두 scoped.write 로 적는다 — 앞사람 화면에서 적는 것을 그 한 곳에서 막는다', () => {
  const dir = new URL('../../', import.meta.url), files = readdirSync(dir, { recursive: true, encoding: 'utf8' }).filter(f => /\.tsx?$/.test(f) && !/\.test\.ts$/.test(f))
  assert.ok(files.length > 100)
  assert.deepEqual(files.filter(f => /localStorage\.setItem\((?:storeKey\(|g?cacheKey|g?key\(\)|prevKey\()/.test(readFileSync(new URL(f, dir), 'utf8'))), [])
})

test('멤버가 앱을 열자마자 로그아웃했다가 다시 로그인해도, 이 기기에 남은 마스터의 평가액이 멤버의 하루 기록에 적히지 않는다', async () => {
  const [O, M] = await fresh()
  const t = await open(); await signIn(t, O); await t.do(() => t.sync.openSyncDone()); await t.do(() => t.account.signOut())
  own(777); own(3, 'portfolioV1:u1')
  const [asked, go] = hold('GET /portfolio'), [, tell] = hold('GET /quotes')
  await signIn(t, M); await asked()
  const p = t.do(() => t.daily.ensureTodaySnap())
  await t.do(() => t.account.signOut()); go()                      // 느린 답이 로그아웃한 사이에 온다
  for (let i = 0; i < 300; i++) await turn()
  await signIn(t, M)
  tell(); await p
  assert.deepEqual([kept.get('pfSnapshotsV1:u1') ?? null, kept.get('pfSnapshotsV1') ?? null], [null, null])
})

test('같은 화면에서 이어 로그인한 사람도 오늘의 하루 기록이 남는다', async () => {
  const [O, M] = await fresh()
  const t = await open(); own(2); own(3, 'portfolioV1:u1')
  for (const [p, key, ev] of [[O, 'pfSnapshotsV1', 4000], [M, 'pfSnapshotsV1:u1', 6000]] as const) {
    p.hold = undefined; await signIn(t, p)
    assert.equal(await t.do(() => t.daily.ensureTodaySnap()), true)
    assert.equal(JSON.parse(kept.get(key)!)[0].ev, ev)
    await t.do(() => t.account.signOut())
  }
})

test('같은 화면에서 이어 로그인한 사람에게 앞사람이 고른 등락 색이 남지 않는다', async () => {
  const [O, M] = await fresh()
  const t = await open(), colour = () => t.document.documentElement.dataset.updown
  O.doc.settings = { updown: 'us' } as PrefsDoc['settings']
  M.doc = { ...M.doc, updatedAt: null, watch: [] }                 // 아직 아무것도 저장한 적 없는 멤버 — 서버에서 받을 설정이 없다
  await signIn(t, O); assert.equal(colour(), 'us')
  await t.do(() => t.account.signOut()); await signIn(t, M)
  assert.equal(colour(), undefined)
})

test('예전 판으로 로그인해 둔 기기에서 새 판을 처음 열 때도, 오늘의 하루 기록은 서버의 보유를 받은 뒤에 남긴다', async () => {
  const [O] = await fresh()
  const t1 = await open(); own(10); await signIn(t1, O); await t1.do(() => t1.sync.openSyncDone()); t1.close()
  const { k: _, ...old } = JSON.parse(kept.get('econMe_v1')!)
  kept.set('econMe_v1', JSON.stringify(old))                       // 예전 판의 사람 기록에는 앱키 꼬리표가 없다
  now += 60_000
  O.hold = await encrypt([{ m: 'KR', s: '005930', a: 1000, q: 100, fx: null }], await holdKeyOf(O.key), new Date(now).toISOString())   // 그사이 다른 기기가 100주로 고쳤다
  const t2 = await open(), p = t2.do(() => t2.daily.ensureTodaySnap())
  await pass(5)
  assert.equal(await p, true)
  assert.equal(JSON.parse(kept.get('pfSnapshotsV1')!)[0].ev, 200_000)
})

test('로그아웃한 사이 다른 기기에서 보유를 고쳤으면, 다시 로그인한 날의 하루 기록은 그 보유를 받은 뒤에 남긴다', async () => {
  const [O] = await fresh()
  const t = await open(); own(10); await signIn(t, O); await t.do(() => t.sync.openSyncDone()); await t.do(() => t.account.signOut())
  now += 60_000
  O.hold = await encrypt([{ m: 'KR', s: '005930', a: 1000, q: 100, fx: null }], await holdKeyOf(O.key), new Date(now).toISOString())
  const p = signIn(t, O)
  await until(() => t.do(() => t.sync.getKeyHash()))
  const q = t.do(() => t.daily.ensureTodaySnap())                  // 화면은 로그인되자마자 부른다(App.tsx)
  await p; await pass(5)
  assert.equal(await q, true)
  assert.equal(JSON.parse(kept.get('pfSnapshotsV1')!)[0].ev, 200_000)
})

test('앱키를 바꾸는 바로 그 사이 다른 기기가 저장한 보유도 새 앱키로 옮겨지고, 이 기기에도 온다', async () => {
  const [O] = await fresh()
  const t = await open(); own(2); await signIn(t, O); await t.do(() => t.sync.openSyncDone())
  const [asked, go] = hold('POST /sync-key')
  const p = t.do(() => t.sync.changeKey(FIRST, NEXT)); await asked()
  O.hold = await encrypt([{ m: 'KR', s: '005930', a: 1000, q: 5, fx: null }], await holdKeyOf(FIRST), new Date(now).toISOString())
  go(); assert.equal(await p, '')
  assert.deepEqual(await held(O), [5])
  await t.do(() => t.sync.syncHoldings())
  assert.equal(JSON.parse(kept.get('portfolioV1')!).items[0].qty, 5)
})

test('보유와 설정을 고치자마자 로그아웃해도(통신이 끊겨 못 올렸어도), 다시 로그인하면 고친 것이 올라간다', async () => {
  const [O] = await fresh()
  const t = await open(); own(2); await signIn(t, O); await t.do(() => t.sync.openSyncDone()); await pass(3)
  down = '/prefs'
  await t.do(() => { own(5); t.sync.holdEdited(); localStorage.setItem('econ_watch_v1', '["KOSPI","GOLD"]'); return t.account.signOut() })
  await settle(); down = ''
  assert.deepEqual([await held(O), onServer()[0]], [[2], ['KOSPI']])
  await signIn(t, O); await t.do(() => t.sync.openSyncDone())
  assert.deepEqual([await held(O), onServer()[0], onDevice()[0]], [[5], ['KOSPI', 'GOLD'], ['KOSPI', 'GOLD']])
})

test('적을 수 없는 브라우저(꽉 찬 저장 공간 · 시크릿 창)에서는 앱키를 바꾸지 않는다 · 로그인할 때는 이유를 돌려준다', async () => {
  const [O, M] = await fresh()
  const t = await open(); await signIn(t, O); full = true
  assert.match(await t.do(() => t.sync.changeKey(FIRST, NEXT)), /저장할 수 없어 앱키를 바꾸지 않았습니다/)
  assert.deepEqual([O.key, login()], [FIRST, [true, true, true]])
  await t.do(() => t.account.signOut())
  assert.equal(await t.do(() => t.account.signIn(M.key)), 'storage')
  full = 'econSyncHashKeep_v1'                                     // 적는 도중에 꽉 차도 반만 적힌 로그인을 남기지 않는다
  assert.notEqual(await t.do(() => t.account.signIn(M.key)), 'ok')
  assert.deepEqual([login(), t.own.has('econSyncHash_v1')], [[false, false, false], false])
})
