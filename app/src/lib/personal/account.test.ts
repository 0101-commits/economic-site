// 자가검사: npm test --prefix app — 계정 모듈(signIn · refreshMe · signOut). sync.ts 는 화면 모듈을 끌고 와 node 에서 못 불러오므로 makeAccount 에 가짜를 꽂는다.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { clearMe, keyWasLost, makeAccount, markOwnKey, ME_KEY, parseMe, saveMe, type StoredMe } from './account.ts'
import { currentPerson, keyTag } from './who.ts'
import { eraser, scopedWipeNames } from './scoped.ts'
import { keyHash } from './remote.ts'

const store = new Map<string, string>()
const mem = { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => { store.set(k, v) }, removeItem: (k: string) => { store.delete(k) } }
Object.assign(globalThis, { localStorage: mem, sessionStorage: mem })

const KEEP = 'econSyncHashKeep_v1'
const HASH = 'a'.repeat(64)
const ME = { uid: 'u1abc', name: '민수', role: 'member', viaBackup: false } as const
const MINE = { ...ME, k: keyTag(HASH) }   // 저장된 모양 — k 는 이 기록이 어느 앱키의 것인지

type Calls = { connect: string[]; perm: unknown[]; disable: number; forget: number; drop: number; resync: number; order: string[] }
function setup(status: number | 'net', body: unknown = ME, connectOk = true) {
  const calls: Calls = { connect: [], perm: [], disable: 0, forget: 0, drop: 0, resync: 0, order: [] }
  const seen: { url?: string; hash?: string } = {}
  const g = globalThis as unknown as { fetch: unknown }
  const saved = g.fetch
  g.fetch = async (url: string, init: RequestInit) => {
    seen.url = url; seen.hash = (init.headers as Record<string, string>)['X-Sync-Key-Hash']
    if (status === 'net') throw new TypeError('Failed to fetch')
    return new Response(JSON.stringify(body), { status })
  }
  store.clear(); store.set(KEEP, HASH)
  const hs: { cur: string | null } = { cur: HASH }
  const acct = makeAccount({
    getKeyHash: () => hs.cur,
    // 연결이 해시와 사람을 함께 적는다(sync.remember) — 못 적으면 아무것도 남기지 않는다
    connectSync: async (k: string, perm: Promise<unknown> | undefined, me: StoredMe) => { calls.order.push('connect'); calls.connect.push(k); calls.perm.push(perm); if (connectOk && hs.cur) saveMe(me, HASH); return connectOk },
    disableSync: () => { calls.disable++; store.delete(KEEP) },
    forgetDevice: async () => { calls.order.push('forget'); calls.forget++; store.delete(KEEP) },
    wipeDevice: () => () => { calls.order.push(`wipe ${currentPerson()?.uid}`); return true },
    dropPush: async () => { calls.order.push('drop'); calls.drop++ },
    resyncPush: () => { calls.resync++ },
  })
  return { acct, calls, seen, hs, restore: () => { g.fetch = saved } }
}

test('signIn: 묻는 단계 없음 — 연결이 끝났는데 해시가 없으면 offline 이고 아무것도 안 남긴다', async () => {
  const t = setup(200)
  try {
    t.hs.cur = null
    assert.equal(await t.acct.signIn('ECOM-7KQ3-PX9M-2HTA'), 'offline')
    assert.equal(store.has(ME_KEY), false)
  } finally { t.restore() }
})

test('signIn: 연결에 들어오는 사람을 예비 앱키 여부(viaBackup)와 함께 넘기고, 그 앞까지 앞사람 기록을 건드리지 않는다', async () => {
  const t = setup(200, { ...ME, viaBackup: true })
  store.set(ME_KEY, JSON.stringify({ ...ME, uid: 'u2old' }))
  let seen: unknown = null
  const acct = makeAccount({
    getKeyHash: () => HASH,
    connectSync: async (_k, _p, me) => { seen = [currentPerson()?.uid, me]; saveMe(me, HASH); return true },
    disableSync: () => {}, forgetDevice: async () => {},
  })
  try {
    assert.equal(await acct.signIn('ECOM-7KQ3-PX9M-2HTA'), 'ok')
    assert.deepEqual(seen, ['u2old', { ...ME, viaBackup: true }])
    assert.deepEqual(currentPerson(), { uid: 'u1abc', role: 'member', viaBackup: true, k: keyTag(HASH) })
  } finally { t.restore() }
})

test('refreshMe: 기다리는 사이 다른 키로 들어왔으면 401 · 403 을 무시한다', async () => {
  for (const s of [401, 403] as const) {
    const t = setup(s, { error: 'x' })
    try {
      store.set(ME_KEY, JSON.stringify(ME))
      const g = globalThis as unknown as { fetch: (u: string, i: RequestInit) => Promise<Response> }
      const inner = g.fetch
      g.fetch = async (u, i) => { t.hs.cur = 'b'.repeat(64); return inner(u, i) }   // 응답 오기 전에 다른 키로 로그인
      await t.acct.refreshMe()
      assert.equal(t.calls.disable, 0)
      assert.deepEqual(JSON.parse(store.get(ME_KEY)!), ME)
    } finally { t.restore() }
  }
})

test('refreshMe: 기다리는 사이 로그아웃했거나 다른 앱키로 들어왔으면, 늦게 온 200 도 이 기기에 적지 않는다', async () => {
  for (const [now, left] of [[null, null], ['b'.repeat(64), { ...ME, uid: 'u2def', name: '영희' }]] as const) {
    const t = setup(200)
    try {
      store.set(ME_KEY, JSON.stringify({ ...ME, status: 'paused' }))
      const g = globalThis as unknown as { fetch: (u: string, i: RequestInit) => Promise<Response> }
      const inner = g.fetch
      g.fetch = async (u, i) => { t.hs.cur = now; if (left) store.set(ME_KEY, JSON.stringify(left)); else store.delete(ME_KEY); return inner(u, i) }
      await t.acct.refreshMe()
      assert.deepEqual(JSON.parse(store.get(ME_KEY) ?? 'null'), left)
      assert.equal(t.calls.resync, 0)
    } finally { t.restore() }
  }
})

test('signIn: 200 → ok, econMe_v1 저장 · connectSync(원문) · 해시는 정규화한 키', async () => {
  const t = setup(200)
  try {
    assert.equal(await t.acct.signIn(' ecom-7kq3 px9m-2hta '), 'ok')
    assert.deepEqual(JSON.parse(store.get(ME_KEY)!), MINE)
    assert.deepEqual(t.calls.connect, [' ecom-7kq3 px9m-2hta '])
    assert.match(t.seen.url!, /\/me$/)
    assert.match(t.seen.hash!, /^[0-9a-f]{64}$/)
  } finally { t.restore() }
})

test('signIn: 대소문자 · 공백이 달라도 같은 해시', async () => {
  const t1 = setup(200); await t1.acct.signIn('ecom-7kq3-px9m-2hta'); const h1 = t1.seen.hash; t1.restore()
  const t2 = setup(200); await t2.acct.signIn('ECOM 7KQ3 PX9M 2HTA'); const h2 = t2.seen.hash; t2.restore()
  assert.equal(h1, h2)
})

test('signIn: 401 bad · 403 paused · 429 rate · 네트워크 offline — 저장도 연결도 없음', async () => {
  for (const [status, want] of [[401, 'bad'], [403, 'paused'], [429, 'rate'], ['net', 'offline']] as const) {
    const t = setup(status, { error: 'x' })
    try {
      assert.equal(await t.acct.signIn('ECOM-7KQ3-PX9M-2HTA'), want, String(status))
      assert.equal(store.has(ME_KEY), false)
      assert.equal(t.calls.connect.length, 0)
    } finally { t.restore() }
  }
})

test('signIn: me 는 맞는데 연결이 안 되면 offline 이고 econMe_v1 을 남기지 않는다', async () => {
  const t = setup(200, ME, false)
  try { assert.equal(await t.acct.signIn('ECOM-7KQ3-PX9M-2HTA'), 'offline'); assert.equal(store.has(ME_KEY), false) } finally { t.restore() }
})

test('refreshMe: 401 → disableSync · econSyncHashKeep_v1 · econMe_v1 제거 · 이 브라우저 폰 알림 구독 끊기 · 끊긴 표시', async () => {
  const t = setup(401, { error: 'unauthorized' })
  try {
    store.set(ME_KEY, JSON.stringify(ME))
    await t.acct.refreshMe()
    assert.equal(t.calls.disable, 1)
    assert.equal(t.calls.drop, 1)
    assert.equal(store.has(KEEP), false)
    assert.equal(store.has(ME_KEY), false)
    assert.equal(keyWasLost(), true)
  } finally { t.restore() }
})

test('끊긴 표시: 다시 들어오면(me 저장) 지운다 · 403 은 폰 알림 구독을 건드리지 않는다', async () => {
  const t = setup(200)
  try {
    clearMe()
    assert.equal(keyWasLost(), true)
    assert.equal(await t.acct.signIn('ECOM-7KQ3-PX9M-2HTA'), 'ok')
    assert.equal(keyWasLost(), false)
  } finally { t.restore() }
  const u = setup(403, { error: 'paused' })
  try {
    store.set(ME_KEY, JSON.stringify(ME))
    await u.acct.refreshMe()
    assert.equal(u.calls.drop, 0)
  } finally { u.restore() }
})

test('signIn: 단추를 누른 순간 물은 알림 허락(perm)을 연결에 그대로 넘긴다', async () => {
  const t = setup(200)
  try {
    const perm = Promise.resolve('granted')
    assert.equal(await t.acct.signIn('ECOM-7KQ3-PX9M-2HTA', perm), 'ok')
    assert.equal(t.calls.perm[0], perm)
  } finally { t.restore() }
})

test('signIn: 다른 사람이 쓰던 기기면 연결하기 전에 이 브라우저 폰 알림 구독을 끊는다 — 한 브라우저는 한 사람 알림만 받는다', async () => {
  const t = setup(200)
  try {
    store.set(ME_KEY, JSON.stringify({ ...ME, uid: 'u2old', name: '영희', status: 'paused' }))
    assert.equal(await t.acct.signIn('ECOM-7KQ3-PX9M-2HTA'), 'ok')
    assert.deepEqual(t.calls.order, ['drop', 'connect'])
    assert.equal(JSON.parse(store.get(ME_KEY)!).uid, ME.uid)
  } finally { t.restore() }
})

test('signIn: 같은 사람이 같은 앱키로 다시 들어오면 구독을 두고, 앱키가 다르면 끊는다', async () => {
  const mine = await keyHash('ECOM-7KQ3-PX9M-2HTA')
  for (const [hash, drops] of [[mine, 0], ['b'.repeat(64), 1]] as const) {
    const t = setup(200)
    try {
      store.set(ME_KEY, JSON.stringify(ME)); t.hs.cur = hash
      assert.equal(await t.acct.signIn('ECOM-7KQ3-PX9M-2HTA'), 'ok')
      assert.equal(t.calls.drop, drops)
    } finally { t.restore() }
  }
})

test('signIn: 구독을 끊지 못해도 들어온다', async () => {
  const t = setup(200)
  let tried = 0
  const acct = makeAccount({
    getKeyHash: () => HASH, connectSync: async () => true, disableSync: () => {}, forgetDevice: async () => {},
    dropPush: async () => { tried++; throw new Error('x') },
  })
  try { assert.equal(await acct.signIn('ECOM-7KQ3-PX9M-2HTA'), 'ok'); assert.equal(tried, 1) } finally { t.restore() }
})

test('refreshMe: 이용 정지가 풀리면 폰 알림 구독을 다시 올리게 한다 — 정지된 적이 없으면 그대로', async () => {
  for (const [was, status, want] of [['paused', 200, 1], [undefined, 200, 0], ['paused', 429, 0], ['paused', 403, 0]] as const) {
    const t = setup(status)
    try {
      store.set(ME_KEY, JSON.stringify(was ? { ...ME, status: was } : ME))
      await t.acct.refreshMe()
      assert.equal(t.calls.resync, want, `${was} ${status}`)
      assert.equal(t.calls.drop, 0)
    } finally { t.restore() }
  }
})

test('refreshMe: 403 → 아무 키도 안 지우고 status 만 표시', async () => {
  const t = setup(403, { error: 'paused' })
  try {
    store.set(ME_KEY, JSON.stringify(ME))
    await t.acct.refreshMe()
    assert.equal(t.calls.disable, 0)
    assert.equal(store.get(KEEP), HASH)
    assert.deepEqual(JSON.parse(store.get(ME_KEY)!), { ...ME, status: 'paused' })
  } finally { t.restore() }
})

test('refreshMe: 200 → 최신 값으로 갱신(멈춤 표시 해제) · 429/네트워크 → 그대로', async () => {
  const t = setup(200, { ...ME, name: '민수2' })
  try {
    store.set(ME_KEY, JSON.stringify({ ...ME, status: 'paused' }))
    await t.acct.refreshMe()
    assert.deepEqual(JSON.parse(store.get(ME_KEY)!), { ...MINE, name: '민수2' })   // 어느 앱키의 사람인지도 적는다 — 예전 판이 남긴 기록에는 없다
  } finally { t.restore() }
  for (const s of [429, 'net'] as const) {
    const u = setup(s, {})
    try {
      store.set(ME_KEY, JSON.stringify(ME)); await u.acct.refreshMe()
      assert.deepEqual(JSON.parse(store.get(ME_KEY)!), ME); assert.equal(u.calls.disable, 0)
    } finally { u.restore() }
  }
})

test('signOut(true): 연결을 끊은 뒤, 누구 것인지 아는 동안 이 기기 자료를 지우고 econMe_v1 을 지운다', async () => {
  const t = setup(200)
  try {
    store.set(ME_KEY, JSON.stringify(ME))
    assert.equal(await t.acct.signOut(true), true)
    assert.deepEqual(t.calls.order, ['forget', 'wipe u1abc'])
    assert.equal(store.has(ME_KEY), false)
  } finally { t.restore() }
})

test('signOut(true): 지우기 전에 못 올린 것을 먼저 올려 본다 · 못 올리거나 답이 없어도 지운다 · 고르지 않으면 올리지 않는다', async () => {
  const t = setup(200)
  try {
    const order: string[] = []
    const go = async (flush: () => Promise<unknown>, wipe = true) => {
      order.length = 0; store.set(ME_KEY, JSON.stringify(ME))
      const acct = makeAccount({ getKeyHash: () => HASH, connectSync: async () => true, disableSync: () => {}, flushMs: 20,
        flush: () => { order.push('flush'); return flush() }, forgetDevice: async () => { order.push('forget') }, wipeDevice: () => () => { order.push('wipe'); return true } })
      assert.equal(await acct.signOut(wipe), true)
      return [...order]
    }
    assert.deepEqual(await go(async () => { await new Promise(r => setTimeout(r, 5)); order.push('sent') }), ['flush', 'sent', 'forget', 'wipe'])
    assert.deepEqual(await go(async () => { throw new Error('인터넷 없음') }), ['flush', 'forget', 'wipe'])
    assert.deepEqual(await go(() => new Promise(() => {})), ['flush', 'forget', 'wipe'])
    assert.deepEqual(await go(async () => {}, false), ['forget'])
  } finally { t.restore() }
})

/** 이 기기에 마스터 · 민수(ME) · 영희(HER)의 관심이 있다. wipeDevice 는 진짜(scoped.eraser). */
const HER: StoredMe = { uid: 'u2her', name: '영희', role: 'member', viaBackup: false }
const W = 'econ_watch_v1'
function shared(p: { flush?: () => Promise<unknown>; forgetDevice?: () => Promise<unknown>; flushMs?: number }) {
  store.clear(); store.set(ME_KEY, JSON.stringify(MINE))
  for (const k of [W, `${W}:u1abc`, `${W}:u2her`]) store.set(k, '["x"]')
  return makeAccount({ getKeyHash: () => HASH, connectSync: async () => true, disableSync: () => {}, forgetDevice: async () => {}, wipeDevice: () => eraser(scopedWipeNames()), ...p })
}
const watches = () => [W, `${W}:u1abc`, `${W}:u2her`].map(k => store.has(k))

test('signOut(true): 기다리는 사이 앱키가 안 맞아(401) me 가 먼저 지워져도 누른 사람의 자료만 지운다 — 같은 기기 마스터 것은 그대로', async () => {
  for (const at of ['flush', 'forgetDevice'] as const) {
    assert.equal(await shared({ [at]: async () => { clearMe() } }).signOut(true), true)
    assert.deepEqual(watches(), [true, false, true], at)
    assert.deepEqual([currentPerson(), store.has(ME_KEY), keyWasLost()], [null, false, false])
  }
})

test('signOut: 기다리는 사이 다른 사람이 들어왔으면 그 사람의 로그인과 자료는 그대로 둔다', async () => {
  const her = async () => { saveMe(HER, 'b'.repeat(64)) }
  let forgot = 0
  assert.equal(await shared({ flush: her, forgetDevice: async () => { forgot++ } }).signOut(true), true)
  assert.deepEqual([watches(), currentPerson()?.uid, forgot], [[true, false, true], 'u2her', 0])
  const acct = shared({ forgetDevice: async () => { await null; await her() } })   // 폰 알림을 끊는 답을 기다리는 사이
  await acct.signOut()
  assert.deepEqual([watches(), currentPerson()?.uid], [[true, true, true], 'u2her'])
})

test('signOut: 부르는 그 순간 끝난다 — 폰 알림을 끊는 답을 기다리지 않는다 · 지우기 전에 올려 보는 사이 창을 닫아도 지우고 나간다', async () => {
  let forgot = 0
  const never = () => new Promise(() => {}), forgetDevice = () => { forgot++; return never() }
  void shared({ forgetDevice }).signOut()
  assert.deepEqual([forgot, store.has(ME_KEY)], [1, false])
  assert.equal(await shared({ forgetDevice }).signOut(true), true)   // 지우면 돌려주는 것도 기다리지 않는다 — 부른 쪽이 화면을 바로 새로 연다
  forgot = 1

  const g = globalThis as unknown as { window?: EventTarget; document?: EventTarget }, page = (g.window = new EventTarget())
  try {
    const acct = shared({ flush: never, forgetDevice })
    void acct.signOut(true)
    assert.deepEqual([forgot, store.has(ME_KEY), watches()], [1, true, [true, true, true]])   // 아직 올려 보는 중
    page.dispatchEvent(new Event('pagehide'))
    assert.deepEqual([forgot, store.has(ME_KEY), watches()], [2, false, [true, false, true]])
    page.dispatchEvent(new Event('pagehide'))
    assert.equal(forgot, 2)                                                                  // 한 번만

    const doc = (g.document = Object.assign(new EventTarget(), { visibilityState: 'visible' }))
    const last = shared({ flush: never, forgetDevice })
    void last.signOut(true)
    doc.dispatchEvent(new Event('visibilitychange'))
    assert.equal(forgot, 2)
    doc.visibilityState = 'hidden'; doc.dispatchEvent(new Event('visibilitychange'))         // 폰에서 다른 앱으로 넘어감
    assert.deepEqual([forgot, store.has(ME_KEY), watches()], [3, false, [true, false, true]])
  } finally { delete g.window; delete g.document }
})

test('누구인지 모르면 이 기기 자료를 지우지 않는다 — 마스터 자료를 지우게 된다', async () => {
  const acct = shared({})
  store.delete(ME_KEY)
  assert.equal(await acct.signOut(true), false)
  assert.deepEqual(watches(), [true, true, true])
})

test('signOut: 고르지 않으면 이 기기 자료를 지우지 않는다 · 지우지 못하면 false 를 돌려주고 로그아웃은 된다', async () => {
  const t = setup(200)
  try {
    store.set(ME_KEY, JSON.stringify(ME))
    assert.equal(await t.acct.signOut(), true)
    assert.deepEqual(t.calls.order, ['forget'])
    for (const wipeDevice of [() => () => false, () => eraser(scopedWipeNames())]) {
      store.set(ME_KEY, JSON.stringify(ME))
      const acct = makeAccount({ getKeyHash: () => HASH, connectSync: async () => true, disableSync: () => {}, forgetDevice: async () => {}, wipeDevice })
      const rm = mem.removeItem
      mem.removeItem = k => { if (k !== ME_KEY && k.includes(':u1abc')) throw new Error('막힌 저장소'); rm(k) }
      try { assert.equal(await acct.signOut(true), false) } finally { mem.removeItem = rm }
      assert.equal(store.has(ME_KEY), false)
    }
  } finally { t.restore() }
})

test('로그아웃 확인은 한 벌(LeaveConfirm) — 내 계정 · 계정 메뉴 모두 「이 기기 자료도 지우기」를 고를 수 있다', () => {
  const src = (f: string) => readFileSync(new URL(`../../components/personal/${f}`, import.meta.url), 'utf8')
  for (const f of ['MyAccount.tsx', 'AccountMenu.tsx']) { assert.match(src(f), /<LeaveConfirm /, f); assert.doesNotMatch(src(f), /signOut\(/, f) }
  assert.match(src('LeaveConfirm.tsx'), /이 기기 자료도 지우기/)
  assert.match(src('LeaveConfirm.tsx'), /signOut\(wipe\)/)
  // 설정의 「이 기기 자료 지우기」도 같은 길 — 지우기만 하고 로그인을 남기거나, 답을 기다리다 지우지 못하는 일이 없게
  const set = src('../../screens/Settings.tsx')
  assert.match(set, /const leave = useLeave\(\)/); assert.match(set, /leave\(true\)/); assert.doesNotMatch(set, /wipeDevice|disableSync/)
})

test('signOut: forgetDevice + econMe_v1 삭제', async () => {
  const t = setup(200)
  try {
    store.set(ME_KEY, JSON.stringify(ME))
    await t.acct.signOut()
    assert.equal(t.calls.forget, 1)
    assert.equal(store.has(ME_KEY), false)
  } finally { t.restore() }
})

test('keySelf(앱키를 직접 바꿨나): ecom 이 참 · 거짓으로 답할 때만 남긴다 — 안 주거나 다른 모양이면 모름', async () => {
  for (const [given, want] of [[true, true], [false, false], [undefined, undefined], ['no', undefined], [0, undefined]] as const) {
    const t = setup(200, { ...ME, keySelf: given })
    try {
      store.set(ME_KEY, JSON.stringify(ME))
      await t.acct.refreshMe()
      assert.deepEqual(JSON.parse(store.get(ME_KEY)!), want === undefined ? MINE : { ...MINE, keySelf: want })
      assert.deepEqual(parseMe(store.get(ME_KEY)!), want === undefined ? MINE : { ...MINE, keySelf: want })
    } finally { t.restore() }
  }
  assert.deepEqual(parseMe(JSON.stringify({ ...ME, keySelf: 'no' })), ME)
})

test('markOwnKey: 앱키를 바꾼 뒤 안내를 바로 내린다 — 모르던 것 · 멈춤 표시는 그대로', () => {
  store.clear()
  markOwnKey()
  assert.equal(store.has(ME_KEY), false)
  store.set(ME_KEY, JSON.stringify(ME)); markOwnKey()
  assert.deepEqual(JSON.parse(store.get(ME_KEY)!), ME)
  store.set(ME_KEY, JSON.stringify({ ...ME, keySelf: false, status: 'paused' })); markOwnKey()
  assert.deepEqual(parseMe(store.get(ME_KEY)!), { ...ME, keySelf: true, status: 'paused' })
})

test('parseMe: 모양이 틀리면 null', () => {
  assert.equal(parseMe('not json'), null)
  assert.equal(parseMe(JSON.stringify({ uid: 1 })), null)
  assert.equal(parseMe(JSON.stringify({ uid: 'a', name: 'b', role: 'x', viaBackup: false })), null)
  assert.deepEqual(parseMe(JSON.stringify(ME)), ME)
})
