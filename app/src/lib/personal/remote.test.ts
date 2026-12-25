// 자가검사: npm test --prefix app — 동기화 키 해시 · 관심 종류 · 서버 문서 ↔ 이 기기 변환 왕복 · GET/PUT 왕복(가짜 서버) · 키 바꾸기 요청 모양
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { WORKER, aiAsk, aiErrText, blankLocal, fromServer, ifMatchOf, keyChangeText, keyHash, portfolioGet, portfolioPost, prefsCall, prefsVersion, sameVersion, syncedOf, syncKeyChange, toServer, watchKind, type Local, type PrefsDoc } from './remote.ts'
import { defaultSettings } from './prefsV2.ts'

const local: Local = {
  watch: ['kospi', '005930', 'usdkrw', '0035S0', 'C2'],
  alerts: [{ id: 'a1', event: 'U1', target: '005930', value: 90000, dir: 'up', repeat: 'once', ring: true, enabled: true },
    { id: 'a2', event: 'A1', target: '*', strength: 'huge', level: 'alarm', repeat: 'each', enabled: true }],
  settings: syncedOf({ ...defaultSettings(), updown: 'us', unit: 'won', quiet: null, package: 'many', ringChannel: 'both', dailyCap: 12,
    kakaoFriends: true, kakaoRecipients: [{ uuid: '', name: '나', briefOnly: true }], autoQuiet: false }),
  scenarios: [{ name: '시나리오 1', start: 'us10y', dir: 1, depth: 2, at: '2026-10-01T00:00:00.000Z' }],
}

test('keyHash: 앞뒤 공백을 뺀 SHA-256 hex(현행 화면과 같은 규칙)', async () => {
  assert.equal(await keyHash('abc'), 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad')
  assert.equal(await keyHash('  abc \n'), await keyHash('abc'))
})

test('watchKind: 국내 6자리 코드 · 미국 티커만 종목', () => {
  assert.deepEqual(['005930', '0035S0', 'AAPL', 'BRK-B', 'kospi', 'usdkrw', 'cpi_kr', 'aapl', 'circuit-KOSPI-20260729', '12345'].map(watchKind),
    ['stock', 'stock', 'stock', 'stock', 'indicator', 'indicator', 'indicator', 'indicator', 'indicator', 'indicator'])
})

test('toServer: 서버 모양 · 보유 칸 없음 · 담은 때는 직전 서버 문서에서', () => {
  const prev = { watch: [{ id: 'kospi', kind: 'indicator', addedAt: '2026-09-01T00:00:00.000Z' }] } as unknown as PrefsDoc
  const b = toServer(local, prev, '2026-10-02T00:00:00.000Z')
  assert.deepEqual(Object.keys(b).sort(), ['alerts', 'scenarios', 'settings', 'watch'])
  assert.deepEqual(b.watch.slice(0, 2), [
    { id: 'kospi', kind: 'indicator', addedAt: '2026-09-01T00:00:00.000Z' },
    { id: '005930', kind: 'stock', addedAt: '2026-10-02T00:00:00.000Z' },
  ])
  assert.deepEqual(b.settings, local.settings)   // v2 설정(Worker _sanitizePrefs 가 받는 칸)
  // 화면 모드 · 금액 단위 · 90일 자동 강등은 이 기기만(명세 S9) — 문서에 없다
  for (const k of ['theme', 'unit', 'autoQuiet']) assert.ok(!(k in b.settings), k)
  assert.deepEqual(b.scenarios, [{ name: '시나리오 1', inputs: { start: 'us10y', dir: 1, depth: 2, at: '2026-10-01T00:00:00.000Z' } }])
  assert.doesNotMatch(JSON.stringify(b), /"(avg|qty|fxBuy|holdings|items|portfolio)"/)
})

test('fromServer(toServer(x)) = x · 빈 문서는 기본값 · v1 서버 문서의 조건은 v2 로', () => {
  assert.deepEqual(fromServer({ v: 2, updatedAt: 't', ...toServer(local, null, 'now') }), local)
  assert.deepEqual(fromServer({}), { watch: [], alerts: [], settings: syncedOf(defaultSettings()), scenarios: [] })
  // Worker 가 채워 둔 theme · unit 은 읽지 않는다(받을 때도 이 기기 값을 둔다)
  const withDevice = { v: 2, updatedAt: 't', ...toServer(local, null, 'now'), settings: { ...local.settings, theme: 'dark', unit: 'man' } } as unknown as PrefsDoc
  assert.deepEqual(fromServer(withDevice).settings, local.settings)
  const v1 = { v: 1, alerts: [{ id: 'a1', target: 'kospi', type: 'price', cond: { op: '<=', value: 2500 }, repeat: 'once', channels: ['push'], enabled: true }] }
  assert.deepEqual(fromServer(v1 as unknown as PrefsDoc).alerts, [{ id: 'a1', target: 'kospi', event: 'U1', dir: 'down', value: 2500, repeat: 'once', ring: true, enabled: true }])
})

/** Worker handlePrefs 의 If-Match 규칙만 흉내 낸 가짜 서버. 요청 머리·주소도 기록한다. */
function fakeWorker(hash: string) {
  let doc: PrefsDoc | null = null
  let n = 0
  const log: { url: string; method: string; headers: Record<string, string> }[] = []
  const fetch = async (url: string, init: RequestInit = {}) => {
    const headers = init.headers as Record<string, string>
    log.push({ url, method: init.method ?? 'GET', headers })
    const res = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })
    if (headers['X-Sync-Key-Hash'] !== hash) return res(401, { error: 'unauthorized' })
    if (init.method !== 'PUT') return res(200, doc ?? { v: 1, updatedAt: null, ...toServer(fromServer({}), null, '') })
    const have = doc?.updatedAt ?? ''
    const want = headers['If-Match'] === 'null' ? '' : headers['If-Match']
    if (want !== have) return res(409, { error: 'conflict', updatedAt: have || null })
    doc = { v: 1, updatedAt: `2026-10-02T00:00:0${++n}.000Z`, ...JSON.parse(String(init.body)) }
    return res(200, doc)
  }
  return { fetch, log }
}

test('prefsCall 왕복: 빈 서버 → 올리기 → 다른 기기가 받기 · 낡은 If-Match 는 409 · 틀린 키는 401', async () => {
  const hash = await keyHash('my-key')
  const w = fakeWorker(hash)
  const real = globalThis.fetch
  globalThis.fetch = w.fetch as typeof fetch
  try {
    const empty = await prefsCall(hash)
    assert.equal(empty.status, 200)
    assert.equal(empty.doc!.updatedAt, null)

    const put = await prefsCall(hash, { body: toServer(local, empty.doc!, 'now'), ifMatch: empty.doc!.updatedAt })
    assert.equal(put.status, 200)
    assert.ok(put.doc!.updatedAt)
    assert.equal(w.log[1].url, `${WORKER}/prefs`)
    assert.equal(w.log[1].headers['If-Match'], 'null')

    const other = await prefsCall(hash)                  // 다른 기기
    assert.deepEqual(fromServer(other.doc!), local)

    const stale = await prefsCall(hash, { body: toServer(local, null, 'now'), ifMatch: null })
    assert.equal(stale.status, 409)
    assert.equal(stale.error, 'conflict')

    const next = await prefsCall(hash, { body: toServer({ ...local, watch: ['kospi'] }, put.doc!, 'now'), ifMatch: put.doc!.updatedAt })
    assert.equal(next.status, 200)
    assert.deepEqual(next.doc!.watch.map(x => x.id), ['kospi'])

    assert.equal((await prefsCall('0'.repeat(64))).status, 401)
  } finally { globalThis.fetch = real }
})

test('portfolioPost: 보유 덩어리만 보낸다 — alerts 를 실으면 안 된다(Worker 는 빠진 칸을 저장본 그대로 두고 공개 파일도 건드리지 않는다)', async () => {
  let sent: { url: string; body: Record<string, unknown> } | null = null
  const real = globalThis.fetch
  globalThis.fetch = (async (url: string, init: RequestInit) => {
    sent = { url, body: JSON.parse(String(init.body)) }
    return new Response(JSON.stringify({ ok: true, committed: false }), { status: 200 })
  }) as unknown as typeof fetch
  try {
    const enc = { v: 1, ciphertext: 'c' } as unknown as Parameters<typeof portfolioPost>[1]
    assert.deepEqual(await portfolioPost('h'.repeat(64), enc), { ok: true, status: 200 })
    assert.equal(sent!.url, `${WORKER}/portfolio`)
    assert.deepEqual(Object.keys(sent!.body).sort(), ['encHoldings', 'keyHash'])
  } finally { globalThis.fetch = real }
})

test('portfolioGet: 보유 덩어리와 함께 현행 알림 조건(alerts)을 돌려준다 — 현행 조건 가져오기가 읽는다 · 키가 틀리면 못 읽음', async () => {
  const hash = 'h'.repeat(64)
  let seen: { url: string; headers: Record<string, string> } | null = null
  const real = globalThis.fetch
  globalThis.fetch = (async (url: string, init: RequestInit) => {
    seen = { url, headers: init.headers as Record<string, string> }
    return (init.headers as Record<string, string>)['X-Sync-Key-Hash'] === hash
      ? new Response(JSON.stringify({ ok: true, alerts: [{ id: 'a', type: 'price_below', symbol: '005930', value: 7 }], encHoldings: null }), { status: 200 })
      : new Response(JSON.stringify({ error: 'unauthorized' }), { status: 401 })
  }) as unknown as typeof fetch
  try {
    assert.deepEqual(await portfolioGet(hash), { ok: true, status: 200, enc: null, alerts: [{ id: 'a', type: 'price_below', symbol: '005930', value: 7 }] })
    assert.equal(seen!.url, `${WORKER}/portfolio`)
    assert.deepEqual(await portfolioGet('0'.repeat(64)), { ok: false, status: 401, error: 'unauthorized' })
  } finally { globalThis.fetch = real }
})

test('prefsCall: 네트워크 실패는 status 0', async () => {
  const real = globalThis.fetch
  globalThis.fetch = (async () => { throw new TypeError('Failed to fetch') }) as typeof fetch
  try { assert.deepEqual(await prefsCall('x'), { status: 0, error: 'network' }) } finally { globalThis.fetch = real }
})

test('syncKeyChange: 본문 { currentKey, newKey } 원문 그대로 · 해시 머리 · newKeyHash 없음 · 응답 200 / 400 weak_new_key / 401 / -1 / 0', async () => {
  const sent: { url: string; init: RequestInit }[] = []
  const real = globalThis.fetch
  const reply = (status: number, body: unknown) => (async (url: string, init: RequestInit) => {
    sent.push({ url, init })
    return new Response(typeof body === 'string' ? body : JSON.stringify(body), { status })
  }) as unknown as typeof fetch
  try {
    globalThis.fetch = reply(200, { ok: true })
    assert.deepEqual(await syncKeyChange(' old-key ', 'new-key-123456 '), { status: 200 })
    assert.equal(sent[0].url, `${WORKER}/sync-key`)
    assert.equal(sent[0].init.method, 'POST')
    assert.deepEqual(JSON.parse(String(sent[0].init.body)), { currentKey: ' old-key ', newKey: 'new-key-123456 ' })   // 다듬기는 서버가 한다
    assert.deepEqual(Object.keys(sent[0].init.headers as Record<string, string>), ['content-type'])                     // X-Sync-Key-Hash 없음
    globalThis.fetch = reply(400, { error: 'weak_new_key' })
    assert.deepEqual(await syncKeyChange('a', 'b'), { status: 400, error: 'weak_new_key' })
    globalThis.fetch = reply(401, { error: 'unauthorized' })
    assert.equal((await syncKeyChange('a', 'b')).status, 401)
    globalThis.fetch = reply(200, '<html></html>')   // 2xx 인데 ok:true 없음 — 바뀐 것으로 보지 않는다
    assert.equal((await syncKeyChange('a', 'b')).status, -1)
    globalThis.fetch = (async () => { throw new TypeError('Failed to fetch') }) as unknown as typeof fetch
    assert.deepEqual(await syncKeyChange('a', 'b'), { status: 0, error: 'network' })
  } finally { globalThis.fetch = real }
})

test('keyChangeText: 바뀜은 빈 글 · 답을 잃은 0 · -1 은 새 앱키로 다시 들어와 보라고', () => {
  assert.equal(keyChangeText({ status: 200 }), '')
  assert.match(keyChangeText({ status: 0, error: 'network' }), /새 앱키로 다시 로그인해/)
  assert.equal(keyChangeText({ status: 0 }), keyChangeText({ status: -1 }))
  assert.match(keyChangeText({ status: 400, error: 'weak_new_key' }), /16자 이상/)
  assert.equal(keyChangeText({ status: 401 }), '지금 앱키가 맞지 않습니다.')
  // 서버가 바꾸다 멈춘 것일 수 있는 답(5xx)도 같은 글 · 하루 저장 횟수와 앱키 없음은 따로
  for (const error of ['kv_write_failed', 'prefs_unavailable', 'kv_read_failed']) assert.equal(keyChangeText({ status: 503, error }), keyChangeText({ status: 0 }), error)
  assert.match(keyChangeText({ status: 503, error: 'sync_key_not_configured' }), /아직 설정되지 않았습니다/)
  assert.match(keyChangeText({ status: 429, error: 'write_quota' }), /앱키를 더 바꿀 수 없습니다.*오전 9시/)
  assert.match(keyChangeText({ status: 429 }), /1분 뒤/)
  assert.equal(keyChangeText({ status: 413, error: 'payload_too_large' }), '요청을 처리하지 못했습니다(payload_too_large).')
})

test('blankLocal: 관심 · 조건 · 시나리오가 없고 설정도 기본값일 때만 빈 기기(칸 순서 무관)', () => {
  const empty = fromServer({})
  assert.equal(blankLocal(empty), true)
  const reordered = Object.fromEntries(Object.entries(empty.settings).reverse()) as Local['settings']
  assert.equal(blankLocal({ ...empty, settings: reordered }), true)
  assert.equal(blankLocal({ ...empty, settings: { ...empty.settings, quiet: null } }), false)     // 조용한 시간만 끈 기기도 묻는다
  assert.equal(blankLocal({ ...empty, settings: { ...empty.settings, package: 'many' } }), false)
  assert.equal(blankLocal({ ...empty, watch: ['kospi'] }), false)
  assert.equal(blankLocal(local), false)
})

test('aiAsk: 키 해시는 본문 keyHash(Worker 가 보는 곳), 질문은 300자까지 · 실패 글은 오류 코드 → 상태 순', async () => {
  let sent: { url: string; body: Record<string, unknown> } | null = null
  const replies = [
    new Response(JSON.stringify({ ok: true, summary: ' 답입니다.\n※ 투자 조언이 아닙니다 ', engine: 'gemini' }), { status: 200 }),
    new Response(JSON.stringify({ error: 'rate_limited' }), { status: 429 }),
    new Response('', { status: 429 }),
    new Response(JSON.stringify({ ok: true, summary: '' }), { status: 200 }),
  ]
  const real = globalThis.fetch
  globalThis.fetch = (async (url: string, init: RequestInit) => {
    sent = { url, body: JSON.parse(String(init.body)) }
    return replies.shift()!
  }) as unknown as typeof fetch
  try {
    const hash = 'a'.repeat(64)
    assert.deepEqual(await aiAsk(hash, 'q'.repeat(500), { 기준: 'x' }), { text: '답입니다.\n※ 투자 조언이 아닙니다', status: 200 })
    assert.equal(sent!.url, `${WORKER}/ai`)
    assert.deepEqual(Object.keys(sent!.body).sort(), ['keyHash', 'question', 'snapshot'])
    assert.equal(sent!.body.keyHash, hash)
    assert.equal((sent!.body.question as string).length, 300)
    assert.equal(aiErrText(await aiAsk(hash, 'q', {})), '요청이 많습니다. 1분 뒤 다시 물어보세요.')
    assert.equal(aiErrText(await aiAsk(hash, 'q', {})), '요청이 많습니다. 1분 뒤 다시 물어보세요.')   // 본문 없는 429
    assert.match(aiErrText(await aiAsk(hash, 'q', {})), /답을 받지 못했습니다/)                       // 빈 답은 실패
  } finally { globalThis.fetch = real }
  assert.match(aiErrText({ status: 0, error: 'network' }), /연결하지 못했습니다/)
})

test('aiErrText: 멤버 하루 상한(429 ai_quota) · 멈춘 키(403 paused)', () => {
  assert.equal(aiErrText({ status: 429, error: 'ai_quota' }), '오늘 AI 질문을 모두 썼습니다(하루 30회).')
  assert.equal(aiErrText({ status: 403, error: 'paused' }), '이용이 정지된 앱키입니다. 모임 운영자에게 문의해 주세요.')
})

test('ifMatchOf: 판 번호가 있으면 그 숫자, 없으면(옛 길) updatedAt, 본 적 없으면 null', () => {
  const d = (x: Partial<PrefsDoc>) => ({ ...fromServer({}), v: 1, updatedAt: null, ...x }) as unknown as PrefsDoc
  assert.equal(ifMatchOf(d({ version: 7, updatedAt: '2026-12-03T00:00:00.000Z' })), '7')
  assert.equal(ifMatchOf(d({ version: 0 })), '0')
  assert.equal(ifMatchOf(d({ version: null, updatedAt: '2026-12-03T00:00:00.000Z' })), '2026-12-03T00:00:00.000Z')
  assert.equal(ifMatchOf(d({ updatedAt: null })), null)
  assert.equal(ifMatchOf(null), null)
})

test('prefsCall: 409 는 Worker 가 함께 보낸 지금 문서를 cur 로 · 옛 Worker(문서 없음)는 cur 없음', async () => {
  const real = globalThis.fetch
  const reply = (status: number, body: unknown) => (async () => new Response(JSON.stringify(body), { status })) as unknown as typeof fetch
  try {
    globalThis.fetch = reply(409, { error: 'conflict', updatedAt: 'u2', version: 3, doc: { v: 1, updatedAt: 'u2', version: 3, watch: [] } })
    const r = await prefsCall('h', { body: toServer(local, null, 'now'), ifMatch: '2' })
    assert.equal(r.status, 409)
    assert.equal(r.cur!.version, 3)
    assert.equal(r.cur!.updatedAt, 'u2')
    globalThis.fetch = reply(409, { error: 'conflict', updatedAt: 'u2' })
    assert.equal('cur' in (await prefsCall('h', { body: toServer(local, null, 'now'), ifMatch: '2' })), false)
    globalThis.fetch = reply(403, { error: 'paused', doc: { v: 1 } })   // 409 가 아니면 문서를 믿지 않는다
    assert.equal('cur' in (await prefsCall('h')), false)
  } finally { globalThis.fetch = real }
})

test('prefsVersion: 주소 ?v=1 · 키 머리 · 판 번호와 바뀐 시각만 · 옛 Worker 의 문서 전체도 updatedAt 으로 읽는다 · 실패는 상태만', async () => {
  const real = globalThis.fetch
  let seen: { url: string; headers: Record<string, string> } | null = null
  const reply = (status: number, body: unknown) => (async (url: string, init: RequestInit) => {
    seen = { url, headers: init.headers as Record<string, string> }
    return new Response(typeof body === 'string' ? body : JSON.stringify(body), { status })
  }) as unknown as typeof fetch
  try {
    globalThis.fetch = reply(200, { version: 4, updatedAt: 'u4', lastActiveDay: '2026-12-02' })
    assert.deepEqual(await prefsVersion('h'), { status: 200, version: 4, updatedAt: 'u4', lastActiveDay: '2026-12-02' })
    assert.equal(seen!.url, `${WORKER}/prefs?v=1`)
    assert.equal(seen!.headers['X-Sync-Key-Hash'], 'h')
    globalThis.fetch = reply(200, { v: 1, updatedAt: 'u1', watch: [{ id: 'kospi' }] })   // 옛 Worker = 문서 전체
    assert.deepEqual(await prefsVersion('h'), { status: 200, version: null, updatedAt: 'u1', lastActiveDay: null })
    globalThis.fetch = reply(200, { version: null, updatedAt: null })                     // 빈 공간(KV 길)
    assert.deepEqual(await prefsVersion('h'), { status: 200, version: null, updatedAt: null, lastActiveDay: null })
    for (const s of [401, 403, 429, 503]) {
      globalThis.fetch = reply(s, { error: 'x' })
      assert.deepEqual(await prefsVersion('h'), { status: s })
    }
    globalThis.fetch = reply(200, 'not json')
    assert.deepEqual(await prefsVersion('h'), { status: -1 })
    globalThis.fetch = (async () => { throw new TypeError('Failed to fetch') }) as unknown as typeof fetch
    assert.deepEqual(await prefsVersion('h'), { status: 0 })
  } finally { globalThis.fetch = real }
})

test('sameVersion: 판 번호와 바뀐 시각이 둘 다 같아야 같은 판(하나라도 다르면 받는다)', () => {
  const d = (x: Partial<PrefsDoc>) => ({ ...fromServer({}), v: 1, updatedAt: null, ...x }) as unknown as PrefsDoc
  assert.equal(sameVersion(d({ version: 3, updatedAt: 'a' }), { status: 200, version: 3, updatedAt: 'a' }), true)
  assert.equal(sameVersion(d({ version: 3, updatedAt: 'a' }), { status: 200, version: 4, updatedAt: 'a' }), false)
  assert.equal(sameVersion(d({ version: 3, updatedAt: 'a' }), { status: 200, version: 3, updatedAt: 'b' }), false)
  // 옛 길: 문서엔 version 칸이 없고 판 확인도 null — updatedAt 만으로 견준다
  assert.equal(sameVersion(d({ updatedAt: 'a' }), { status: 200, version: null, updatedAt: 'a' }), true)
  assert.equal(sameVersion(d({ updatedAt: 'a' }), { status: 200, version: null, updatedAt: 'b' }), false)
  // 빈 공간 → 다른 기기가 처음 올림
  assert.equal(sameVersion(d({ version: 0, updatedAt: null }), { status: 200, version: 1, updatedAt: 'a' }), false)
})
