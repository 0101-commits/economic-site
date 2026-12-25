// 자가검사: npm test --prefix app — 폰 알림 구독을 서버에 다시 올리는 규칙(ensurePush).
// 2026-12-11: 멤버 4명 모두 서버 구독 0대인데 화면 스위치는 켜져 있었다 — 들어올 때 요청이 몰려 429 로 못 올린 구독,
// 푸시 서비스가 410 으로 답해 발송기가 지운 구독을 앱이 다시 올리지 않았다. 여기서 가짜 브라우저 · 가짜 서버로 그 길을 막는다.
import { test, beforeEach } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { ensurePush, subscribePush, unsubscribePush, dropLocalPush, resyncPush, RESYNC_MS, RETRY_MS, _resetPushForTest, WAIT_MS, STEP_MSG } from './push.ts'

type Sub = { endpoint: string; options: { applicationServerKey: ArrayBuffer }; unsubscribe: () => Promise<boolean>; toJSON: () => unknown }
const KEY = new Uint8Array([1, 2, 3, 4])
const KEY_B64U = 'AQIDBA'
let local: Sub | null = null
let n = 0
let server: string[] = []
let calls: string[] = []
let failPut = 0
let puts = 0
let failPutAt = new Set<number>()   // 몇 번째 PUT 을 429 로(1부터)
const store = new Map<string, string>()

function mkSub(): Sub {
  const ep = `https://fcm.googleapis.com/fcm/send/dev${++n}`
  const s: Sub = {
    endpoint: ep, options: { applicationServerKey: KEY.buffer.slice(0) },
    unsubscribe: async () => { if (local === s) local = null; return true },
    toJSON: () => ({ endpoint: ep, keys: { p256dh: 'p', auth: 'a' } }),
  }
  return s
}

function setGlobal(name: string, value: unknown) { Object.defineProperty(globalThis, name, { value, configurable: true, writable: true }) }

beforeEach(() => {
  local = null; n = 0; server = []; calls = []; failPut = 0; puts = 0; failPutAt = new Set(); store.clear()
  _resetPushForTest()
  const reg = { pushManager: { getSubscription: async () => local, subscribe: async () => (local = mkSub()) } }
  setGlobal('window', { PushManager: function PushManager() {} })
  setGlobal('document', { baseURI: 'https://example.test/economic-site/' })
  setGlobal('Notification', { permission: 'granted', requestPermission: async () => 'granted' })
  setGlobal('navigator', { serviceWorker: { register: async () => reg, getRegistration: async () => reg, ready: Promise.resolve(reg) } })
  setGlobal('localStorage', {
    getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => { store.set(k, String(v)) }, removeItem: (k: string) => { store.delete(k) },
  })
  setGlobal('fetch', async (url: string, init: { method: string; body?: string }) => {
    const path = new URL(url).pathname
    calls.push(`${init.method} ${path}`)
    const ok = (j: unknown) => ({ ok: true, status: 200, json: async () => j })
    if (path === '/push/key') return ok({ vapidPublicKey: KEY_B64U })
    const body = init.body ? JSON.parse(init.body) : {}
    if (init.method === 'PUT') {
      puts++
      if (failPutAt.has(puts)) return { ok: false, status: 429, json: async () => ({ error: 'rate_limited' }) }
      if (failPut > 0) { failPut--; return { ok: false, status: 429, json: async () => ({ error: 'rate_limited' }) } }
      const known = server.includes(body.endpoint)
      if (!known) server.push(body.endpoint)
      return ok({ ok: true, count: server.length, known })
    }
    if (init.method === 'DELETE') { server = server.filter(e => e !== body.endpoint); return ok({ ok: true, count: server.length }) }
    return ok({ count: server.length })
  })
})

const hash = () => 'h'.repeat(64)
const T0 = 1_800_000_000_000

test('브라우저 구독이 있고 서버도 알면: 다시 올리기만 한다(같은 주소)', async () => {
  await subscribePush(hash)
  const ep = local!.endpoint
  assert.deepEqual(server, [ep])
  calls = []
  assert.equal(await ensurePush(hash, Date.now() + RESYNC_MS + 1), true)
  assert.equal(local!.endpoint, ep)
  assert.deepEqual(server, [ep])
  assert.deepEqual(calls.filter(c => !c.endsWith('/push/key')), ['PUT /push/subscribe'])
})

test('들어올 때 429 로 서버에 못 올린 구독: 다음 열기에 그 주소 그대로 PUT 한 번으로 올린다', async () => {
  failPut = 1
  await assert.rejects(subscribePush(hash))
  assert.equal(server.length, 0)
  assert.ok(local, '브라우저 구독은 생겼다(화면 스위치는 켜짐으로 보인다)')
  const old = local!.endpoint
  calls = []
  assert.equal(await ensurePush(hash, T0), true)
  assert.equal(local!.endpoint, old, '올린 적 없는 주소는 살아 있다 — 끊지 않는다')
  assert.deepEqual(server, [old])
  assert.deepEqual(calls.filter(c => !c.endsWith('/push/key')), ['PUT /push/subscribe'])
})

test('죽은 주소를 새로 바꾸다 둘째 PUT 이 막혀도 1분 뒤 재시도가 새 주소를 올린다(12시간 기다리지 않음)', async () => {
  await subscribePush(hash)
  server = []                      // 발송기가 410 으로 지움
  failPutAt = new Set([puts + 2])  // 다시 올리기 PUT 은 되고, 새 주소 PUT 이 429
  const t = Date.now() + RESYNC_MS + 1
  await assert.rejects(ensurePush(hash, t))
  assert.equal(await ensurePush(hash, t + RETRY_MS + 1), true)
  assert.ok(local)
  assert.ok(server.includes(local!.endpoint), '새 주소가 서버에 있다')
})

test('발송기가 410 으로 지운 구독(브라우저엔 남음): 새로 구독해 올린다', async () => {
  await subscribePush(hash)
  const dead = local!.endpoint
  server = []   // send_push.py 가 /push/prune 으로 지움
  assert.equal(await ensurePush(hash, Date.now() + RESYNC_MS + 1), true)
  assert.notEqual(local!.endpoint, dead)
  assert.deepEqual(server, [local!.endpoint])
})

test('브라우저 구독이 없어도 켜 두기로 한 기기면 새로 구독한다(브라우저가 끊음)', async () => {
  await subscribePush(hash)
  local = null; server = []
  assert.equal(await ensurePush(hash, Date.now() + RESYNC_MS + 1), true)
  const now = local as Sub | null   // ensurePush 가 바꿨다 — 위 null 대입으로 좁혀진 타입을 푼다
  assert.ok(now)
  assert.deepEqual(server, [now.endpoint])
})

test('스위치로 끈 기기 · 켠 적 없는 기기는 되켜지 않는다', async () => {
  assert.equal(await ensurePush(hash, T0), false)
  assert.equal(local, null)
  await subscribePush(hash)
  await unsubscribePush(hash)
  assert.equal(local, null)
  assert.equal(await ensurePush(hash, Date.now() + RESYNC_MS + 1), false)
  assert.equal(local, null)
  assert.deepEqual(server, [])
})

test('허락이 granted 가 아니면 묻지도 올리지도 않는다', async () => {
  await subscribePush(hash)
  setGlobal('Notification', { permission: 'default', requestPermission: async () => { throw new Error('묻지 않는다') } })
  calls = []
  assert.equal(await ensurePush(hash, Date.now() + RESYNC_MS + 1), false)
  assert.deepEqual(calls, [])
})

test('올린 지 12시간 안 · 실패 뒤 1분 안에는 다시 두드리지 않는다(분당 10회 제한)', async () => {
  await subscribePush(hash)
  calls = []
  assert.equal(await ensurePush(hash, Date.now() + 60_000), false)
  assert.deepEqual(calls, [])
  server = []; failPut = 5
  const t = Date.now() + RESYNC_MS + 1
  await assert.rejects(ensurePush(hash, t))
  calls = []
  assert.equal(await ensurePush(hash, t + RETRY_MS - 1), false)
  assert.deepEqual(calls, [])
  failPut = 0
  assert.equal(await ensurePush(hash, t + RETRY_MS + 1), true)
  assert.deepEqual(server, [local!.endpoint])
})

test('resyncPush: ecom에서 구독이 지워진 줄 아는 때(이용 정지 해제)는 12시간을 기다리지 않고 같은 주소를 다시 올린다', async () => {
  await subscribePush(hash)
  const ep = local!.endpoint
  server = []                                   // 정지할 때 ecom 이 이 사람 구독을 지웠다
  const soon = Date.now() + RETRY_MS + 1
  assert.equal(await ensurePush(hash, soon), false)
  resyncPush()
  assert.equal(await ensurePush(hash, soon), true)
  assert.deepEqual(server, [ep])
  assert.equal(local!.endpoint, ep)
})

test('앱키를 바꾼 기기: 올린 기록을 바로 지우고(창이 닫혀도 다음에 열 때 다시 올리게) 다시 구독하며, 못 올리면 조금 뒤 다시 한다(sync.ts changeKey)', () => {
  const src = readFileSync(new URL('./personal/sync.ts', import.meta.url), 'utf8')   // sync.ts 는 화면 모듈을 끌고 와 여기서 못 불러온다
  const body = src.slice(src.indexOf('export async function changeKey('), src.indexOf('const hold = makeHoldSync('))
  assert.match(body, /remember\(nh, mat, readMe\(\)\)\) \{[^}]*resyncPush\(\)[^}]*\}[\s\S]*await subscribePush\(getKeyHash\)\.catch\(\(\) => checkPushSoon\(/)
})

test('준비하는 사이 나갔거나 다른 사람이 들어왔으면 구독을 서버에 올리지 않는다 — 앞사람 알림이 이 브라우저로 계속 온다', async () => {
  let h: string | null = 'h'.repeat(64)
  const get = fetch
  setGlobal('fetch', async (u: string, i: RequestInit) => { h = null; return get(u, i) })   // 공개키를 받는 사이 나갔다
  await assert.rejects(subscribePush(() => h), { message: '앱키로 먼저 로그인해 주세요.' })
  assert.deepEqual([server, puts], [[], 0])
})

test('unsubscribePush: 이 브라우저 구독은 서버 답을 기다리지 않고 끊는다 — 곧 들어온 다른 사람의 새 구독을 끊지 않게', async () => {
  await subscribePush(hash)
  setGlobal('fetch', () => never<Response>())                    // 서버가 답하지 않는다
  void unsubscribePush(hash)
  await new Promise(r => setTimeout(r, 5))
  assert.equal(local, null)
})

test('dropLocalPush: 브라우저가 답하지 않아도 끝난다(들어오기가 이것을 기다린다)', () => quick(async () => {
  await subscribePush(hash)
  local!.unsubscribe = () => never<boolean>()
  await dropLocalPush()
  assert.equal(store.size, 0)
}))

test('앱키가 없으면 아무것도 안 한다', async () => {
  await subscribePush(hash)
  calls = []
  assert.equal(await ensurePush(() => null, Date.now() + RESYNC_MS + 1), false)
  assert.deepEqual(calls, [])
})

// 2026-12-11 멤버 폰: 스위치를 눌러도 흐린 채 멈추고 아무 말이 없었다 — 브라우저가 답하지 않는 단계에 기다림 상한이 없었다.
// 단계마다 상한이 지나면 그 단계 안내로 끝나야 한다(스위치가 다시 눌리고, 캡처 한 장으로 어느 단계인지 안다).
const never = <T,>() => new Promise<T>(() => {})
const quick = async (fn: () => Promise<void>) => {
  const keep = { ...WAIT_MS }
  Object.assign(WAIT_MS, { ask: 20, sw: 20, sub: 20, drop: 20 })
  try { await fn() } finally { Object.assign(WAIT_MS, keep) }
}

test('허락 창이 답하지 않으면: 허락 단계 안내로 끝난다', () => quick(async () => {
  setGlobal('Notification', { permission: 'default', requestPermission: () => never<string>() })
  await assert.rejects(subscribePush(hash), { message: STEP_MSG.ask })
}))

test('알림 준비(ready)가 끝나지 않으면: 준비 단계 안내로 끝난다', () => quick(async () => {
  const reg = { pushManager: { getSubscription: async () => local, subscribe: async () => (local = mkSub()) } }
  setGlobal('navigator', { serviceWorker: { register: async () => reg, getRegistration: async () => reg, ready: never() } })
  await assert.rejects(subscribePush(hash), { message: STEP_MSG.sw })
}))

test('이미 일하는 등록이면 ready 를 기다리지 않는다', () => quick(async () => {
  const reg = { active: {}, pushManager: { getSubscription: async () => local, subscribe: async () => (local = mkSub()) } }
  setGlobal('navigator', { serviceWorker: { register: async () => reg, getRegistration: async () => reg, ready: never() } })
  const r = await subscribePush(hash)
  assert.deepEqual(server, [r.endpoint])
}))

test('푸시 등록이 답하지 않으면: 등록 단계 안내로 끝나고 서버엔 아무것도 안 보낸다', () => quick(async () => {
  const reg = { pushManager: { getSubscription: async () => null, subscribe: () => never<Sub>() } }
  setGlobal('navigator', { serviceWorker: { register: async () => reg, getRegistration: async () => reg, ready: Promise.resolve(reg) } })
  await assert.rejects(subscribePush(hash), { message: STEP_MSG.sub })
  assert.equal(calls.filter(c => c.startsWith('PUT')).length, 0)
}))

test('이미 허락된 기기는 허락 창을 다시 띄우지 않는다', async () => {
  let asked = 0
  setGlobal('Notification', { permission: 'granted', requestPermission: async () => { asked++; return 'granted' } })
  await subscribePush(hash)
  assert.equal(asked, 0)
})

test('삼성 인터넷으로 홈 화면에 추가한 앱: 허락을 묻지 않고 바로 크롬 안내로 끝낸다(묻는 순간 끝나지 않는 결함)', async () => {
  let asked = 0
  setGlobal('Notification', { permission: 'default', requestPermission: () => { asked++; return new Promise(() => {}) } })
  const nav = (globalThis as unknown as { navigator: Record<string, unknown> }).navigator
  setGlobal('navigator', { ...nav, userAgent: 'Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) SamsungBrowser/31.0 Chrome/136.0.0.0 Mobile Safari/537.36' })
  setGlobal('window', { PushManager: function PushManager() {}, matchMedia: (q: string) => ({ matches: q.includes('standalone') }), location: { host: 'ecom-terminal.pages.dev' } })
  await assert.rejects(subscribePush(() => 'h'.repeat(64)), /크롬/)
  assert.equal(asked, 0)
  assert.deepEqual(calls, [])
})
