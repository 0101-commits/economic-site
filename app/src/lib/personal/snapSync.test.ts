// 자가검사: npm test --prefix app — 스냅샷 서버 맞춤(snapSync.ts). 가짜 서버 · 가짜 저장소, 암호는 진짜(e2e.ts).
// 받아 합침 · 기기에만 있는 날짜 올림 · 이미 같으면 올리지 않음 · 예비 앱키 · 보유 열쇠 없음은 받지도 올리지도 않음 · 못 푸는 서버 판은 덮지 않음.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { decryptJson, encryptJson, type EncBlob } from './e2e.ts'
import { makeSnapSync, relockSnapBlob, type SnapDeps, type SnapRec } from './snapSync.ts'
import { parseSnapPlain, snapPlain, type Snap } from './snapRules.ts'

const MAT = 'a'.repeat(64), OTHER = 'b'.repeat(64), HASH = 'c'.repeat(64)
const s = (d: string, ev: number, src?: 'close' | 'app'): Snap => ({ d, ev, ct: 1000, ...(src ? { src } : {}) })

function rig(local: Snap[], server: EncBlob | null, o: { mat?: string | null; backup?: boolean; hash?: string | null; onGet?: () => void; onPut?: () => void; noPut?: boolean; add?: Snap } = {}) {
  const st = { local, rec: {} as SnapRec, enc: server, gets: 0, puts: [] as EncBlob[], writes: 0 }
  const deps: SnapDeps = {
    hash: () => (o.hash === undefined ? HASH : o.hash), mat: () => (o.mat === undefined ? MAT : o.mat), backup: () => !!o.backup,
    get: async () => { st.gets++; o.onGet?.(); return { ok: true, status: 200, enc: st.enc } },
    put: async (_h, e) => { if (o.noPut) return { ok: false, status: 503 }; st.puts.push(e); st.enc = e; o.onPut?.(); return { ok: true, status: 200 } },
    read: () => { const a = st.local; if (o.add) { st.local = [...a, o.add]; o.add = undefined } return a }, write: a => { st.local = a; st.writes++; return true },
    readRec: () => st.rec, writeRec: r => { st.rec = r },
    now: () => Date.parse('2026-10-28T00:00:00Z'),
  }
  return { st, sync: makeSnapSync(deps) }
}
const lock = (snaps: Snap[], mat = MAT) => encryptJson(snapPlain(snaps, '2026-10-27T00:00:00.000Z'), mat)

test('서버에 없으면 이 기기 것을 올린다 — Part A 평문 모양으로 보유 열쇠로 잠가', async () => {
  const { st, sync } = rig([s('2026-10-01', 1, 'app')], null)
  const r = await sync.run()
  assert.equal(r.pushed, true)
  assert.equal(st.puts.length, 1)
  assert.deepEqual(Object.keys(st.puts[0]).sort(), ['alg', 'ciphertext', 'iter', 'iv', 'kdf', 'salt'])
  const plain = await decryptJson(st.puts[0], MAT) as { v: number; at: string; snaps: Snap[] }
  assert.equal(plain.v, 1)
  assert.deepEqual(plain.snaps, [s('2026-10-01', 1, 'app')])
})

test('서버에만 있는 날짜는 받아 합친다(작업 close 가 이 기기 app 을 이김) — 올릴 것이 없으면 올리지 않는다', async () => {
  const { st, sync } = rig([s('2026-10-01', 1, 'app')], await lock([s('2026-10-01', 9, 'close'), s('2026-10-02', 2, 'close')]))
  const r = await sync.run()
  assert.equal(r.pulled, true)
  assert.equal(r.pushed, false)
  assert.equal(st.puts.length, 0)
  assert.deepEqual(st.local, [s('2026-10-01', 9, 'close'), s('2026-10-02', 2, 'close')])
})

test('양쪽에 서로 없는 날짜가 있으면 합쳐 이 기기에 쓰고 합친 것을 올린다', async () => {
  const { st, sync } = rig([s('2026-10-03', 3, 'app')], await lock([s('2026-10-01', 1, 'close')]))
  const r = await sync.run()
  assert.equal(r.pulled, true)
  assert.equal(r.pushed, true)
  const plain = await decryptJson(st.puts[0], MAT) as { snaps: Snap[] }
  assert.deepEqual(plain.snaps.map(x => x.d), ['2026-10-01', '2026-10-03'])
  assert.deepEqual(st.local.map(x => x.d), ['2026-10-01', '2026-10-03'])
})

test('이미 같으면 올리지 않는다 · 맞춘 뒤 같은 판이면 풀지 않고 받기만 한다', async () => {
  const { st, sync } = rig([s('2026-10-01', 1, 'close')], await lock([s('2026-10-01', 1, 'close')]))
  const a = await sync.run()
  assert.equal(a.pushed, false)
  assert.equal(a.pulled, false)
  assert.equal(st.puts.length, 0)
  const gets = st.gets
  const b = await sync.run()                                       // 같은 암호문 + 같은 기기 값 → 풀지 않고 끝
  assert.equal(st.gets, gets + 1)
  assert.equal(b.pushed, false)
  assert.equal(st.puts.length, 0)
})

test('예비 앱키 세션: 받지도 올리지도 않는다(요청 자체가 없다)', async () => {
  const { st, sync } = rig([s('2026-10-01', 1, 'app')], null, { backup: true })
  const r = await sync.run()
  assert.equal(st.gets, 0)
  assert.equal(st.puts.length, 0)
  assert.equal(r.pushed, false)
  assert.equal(r.pulled, false)
})

test('보유 열쇠가 없거나 앱키 해시가 없으면 요청 없음', async () => {
  const a = rig([s('2026-10-01', 1, 'app')], null, { mat: null })
  await a.sync.run()
  assert.equal(a.st.gets, 0)
  assert.equal(a.st.puts.length, 0)
  const b = rig([s('2026-10-01', 1, 'app')], null, { hash: null })
  await b.sync.run()
  assert.equal(b.st.gets, 0)
  assert.equal(b.st.puts.length, 0)
})

test('서버 판을 못 풀면(다른 열쇠) 덮지 않는다 — 올리지 않고 이 기기 것도 그대로', async () => {
  const other = await lock([s('2026-10-01', 7, 'close')], OTHER)
  const { st, sync } = rig([s('2026-10-02', 2, 'app')], other)
  const r = await sync.run()
  assert.equal(st.puts.length, 0)
  assert.equal(r.pushed, false)
  assert.equal(st.enc, other)
  assert.deepEqual(st.local, [s('2026-10-02', 2, 'app')])
})

test('앱키를 바꾸며 새 재료로 못 올렸으면(relockLater) 다음 맞춤이 새 재료로 올린다 — 표시가 없으면 덮지 않는다', async () => {
  const rows = [s('2026-10-01', 1, 'close'), s('2026-10-02', 2, 'app')], o = { mat: MAT as string | null }
  const { st, sync } = rig(rows, await lock(rows), o)
  await sync.run()                                                 // 옛 재료로 맞춰 둠
  o.mat = OTHER                                                    // 앱키가 바뀌었는데 서버 판은 옛 재료 그대로
  assert.deepEqual([(await sync.run()).pushed, st.puts.length], [false, 0])
  st.local = [...rows, s('2026-10-03', 3, 'app')]                  // 새 날짜가 생겨도 표시가 없으면 그대로 둔다
  assert.deepEqual([(await sync.run()).pushed, st.puts.length], [false, 0])
  sync.relockLater()
  assert.equal((await sync.run()).pushed, true)
  assert.deepEqual(parseSnapPlain(await decryptJson(st.enc!, OTHER)), st.local)
  assert.deepEqual([(await sync.run()).pushed, st.puts.length], [false, 1])   // 한 번만
})

test('옛 재료로 남은 판을 다시 올릴 때 그 판의 줄은 하나도 빠지지 않는다 — 예전 파일을 올려 이 기기 목록이 짧아졌거나 비었어도', async () => {
  const rows = [s('2026-10-01', 1, 'close'), s('2026-10-02', 2, 'app')], late = s('2026-10-04', 4, 'app')
  for (const local of [[], [late]]) {
    const o = { mat: MAT as string | null }, { st, sync } = rig(rows, await lock(rows), o)
    await sync.run(); o.mat = OTHER; sync.relockLater(); st.local = local
    assert.deepEqual(await sync.run(), { pulled: true, pushed: true })
    assert.deepEqual(parseSnapPlain(await decryptJson(st.enc!, OTHER)), [...rows, ...local])
    assert.deepEqual(st.local, [...rows, ...local])
  }
})

test('relockLater 표시가 있어도 그사이 서버 판이 달라졌거나 맞춘 적이 없거나 기록이 깨졌으면 덮지 않는다', async () => {
  const rows = [s('2026-10-01', 1, 'close')], more = await lock([...rows, s('2026-10-02', 2, 'close')])
  const a = { mat: MAT as string | null }, A = rig(rows, await lock(rows), a)
  await A.sync.run(); a.mat = OTHER; A.sync.relockLater(); A.st.enc = more      // 매일 작업이 옛 재료로 새 판을 올렸다
  assert.deepEqual([(await A.sync.run()).pushed, A.st.enc], [false, more])
  const B = rig(rows, more, { mat: OTHER })
  B.sync.relockLater()
  assert.deepEqual([(await B.sync.run()).pushed, B.st.enc, B.st.rec], [false, more, {}])
  for (const fp of [undefined, '', '{}', '[1]', '[["2026-10-01",1]]']) {
    const c = { mat: MAT as string | null }, C = rig(rows, await lock(rows), c), was = C.st.enc
    await C.sync.run(); c.mat = OTHER; C.st.rec = { srv: C.st.rec.srv, fp, relock: true }
    assert.deepEqual([(await C.sync.run()).pushed, C.st.enc], [false, was])
  }
})

test('바꾸기 전 앱키를 넣으면(adopt) 서버 판을 새 재료로 옮긴다 — 올리기가 실패하면 다음 맞춤에서, 틀린 암호면 아무것도 하지 않는다', async () => {
  const rows = [s('2026-10-01', 1, 'close'), s('2026-10-02', 2, 'app')], old = await lock(rows)
  const o = { mat: OTHER as string | null, noPut: true }, { st, sync } = rig([], old, o)
  await sync.adopt('d'.repeat(64))
  assert.deepEqual([st.rec, (await sync.run()).pushed, st.enc], [{}, false, old])
  await sync.adopt(MAT)
  assert.deepEqual([(await sync.run()).pushed, st.enc], [false, old])
  o.noPut = false
  assert.equal((await sync.run()).pushed, true)
  assert.deepEqual([parseSnapPlain(await decryptJson(st.enc!, OTHER)), st.local, st.rec.relock], [rows, rows, undefined])
  const b = rig([], old, { mat: OTHER, backup: true })            // 예비 앱키 세션 — 마스터 판을 예비 앱키 재료로 바꿔 놓지 않는다
  await b.sync.adopt(MAT)
  assert.deepEqual([b.st.gets, b.st.rec], [0, {}])
})

test('이 기기도 서버도 비었으면 아무것도 하지 않는다', async () => {
  const { st, sync } = rig([], null)
  await sync.run()
  assert.equal(st.puts.length, 0)
  assert.equal(st.writes, 0)
})

test('앱키 바꾸기: 서버 스냅샷 판을 새 재료로 다시 잠가 올리면 새 재료로만 풀리고 같은 줄이 담긴다', async () => {
  const rows = [s('2026-10-01', 1, 'close'), s('2026-10-02', 2, 'app')]
  const server = { enc: await lock(rows) as EncBlob | null }   // 옛 재료로 잠긴 서버 판
  const relocked = await relockSnapBlob({ ok: true, enc: server.enc }, MAT, OTHER)
  assert.ok(relocked)
  server.enc = relocked                                          // 앱키가 바뀐 뒤 새 해시로 올림
  assert.deepEqual(parseSnapPlain(await decryptJson(server.enc!, OTHER)), rows)
  await assert.rejects(decryptJson(server.enc!, MAT))
})

test('앱키 바꾸기: 서버에 판이 없거나 · 못 가져오거나 · 못 풀면 null(건너뜀) — 바꾸기를 막지 않는다', async () => {
  assert.equal(await relockSnapBlob({ ok: true, enc: null }, MAT, OTHER), null)
  assert.equal(await relockSnapBlob({ ok: false }, MAT, OTHER), null)
  assert.equal(await relockSnapBlob({ ok: true, enc: await lock([s('2026-10-01', 1)], 'd'.repeat(64)) }, MAT, OTHER), null)
})

test('받는 사이 로그아웃했으면 이 기기에 쓰지도 올리지도 않는다 — 지운 기록이 되살아나지 않게', async () => {
  const o = { hash: HASH as string | null, onGet: () => { o.hash = null } }
  const { st, sync } = rig([s('2026-10-03', 3, 'app')], await lock([s('2026-10-01', 1, 'close')]), o)
  assert.deepEqual(await sync.run(), { pulled: false, pushed: false })
  assert.deepEqual([st.writes, st.puts.length, st.rec], [0, 0, {}])
})

test('서버 판을 푸는 동안(폰에서 1~3초) 이 기기에 새로 적힌 날은 지우지 않고 함께 올린다', async () => {
  const { st, sync } = rig([s('2026-10-01', 1, 'close')], await lock([s('2026-10-02', 2, 'close')]), { add: s('2026-10-03', 3, 'app') })
  await sync.run()
  const all = ['2026-10-01', '2026-10-02', '2026-10-03'], up = await decryptJson(st.puts[0], MAT) as { snaps: Snap[] }
  assert.deepEqual([st.local.map(x => x.d), up.snaps.map(x => x.d)], [all, all])
})

test('올리는 사이 나가면(이 기기 자료 지우기 포함) 맞춘 기록을 이 기기에 남기지 않는다 — 기록에는 날짜와 금액이 들어 있다', async () => {
  const o = { hash: HASH as string | null, onPut: () => { o.hash = null } }, { st, sync } = rig([s('2026-10-01', 1, 'app')], null, o)
  assert.equal((await sync.run()).pushed, true)
  assert.deepEqual([st.puts.length, st.rec], [1, {}])
})

// sync.ts · snapDaily.ts 는 화면 모듈을 끌고 와 node 에서 못 불러온다 — 글로 확인한다.
test('기다린 답 · 시세로 이 기기에 쓰기 전에 로그인이 그대로인지 다시 본다(설정 받기 · 오늘 기록)', () => {
  const src = (f: string) => readFileSync(new URL(f, import.meta.url), 'utf8')
  assert.match(src('./sync.ts'), /const r = await prefsCall\(h, put\)\n(?:.*\n){1,2}? *if \(syncHash\(\) !== h\) return null/)
  assert.match(src('./snapDaily.ts'), /if \(left\(\) \|\| [^\n]*return false[^\n]*\n *saveTodaySnap\(/)
})

test('앱키 바꾸기: 보유 · 하루 기록을 먼저 맞추고, 새 재료로 못 올리면 다음 맞춤에 맡긴다(창이 닫히는 경우는 tabs.test.ts)', () => {
  const src = readFileSync(new URL('./sync.ts', import.meta.url), 'utf8')
  const f = src.slice(src.indexOf('export async function changeKey'), src.indexOf('  } finally {\n    changing = false; free()\n'))
  const at = ['const first = Promise.all([syncHoldings(), syncSnaps()])', 'holdTail = snapTail = first.then(() => new Promise<void>(ok => { free = ok }))', 'await first\n', 'await relockSnaps(h)', 'await syncKeyChange(',
    'hold.relockLater(); snaps.relockLater(); resyncPush()', 'await portfolioGet(nh)', 'await portfolioPost(nh, blob)', 'await relockSnaps(nh)', 'snaps.adopt(old)', 'await putSnaps(snapRelock)', 'free()   //'].map(x => f.indexOf(x))
  assert.ok(at.every((x, i) => x > (i ? at[i - 1] : 0)), at.join())
  // 바꾸기 전 앱키를 넣으면 하루 기록을 먼저 다 읽어 두고 보유를 연다 · 새로 들어오면 표시한다(다른 기기가 남긴 옛 재료 판) · 지우기 전에 하루 기록도 올려 본다
  assert.match(src, /await holdKeyOf\(old\)\.then\(snaps\.adopt\)[^\n]*\n *const r = await runHold\(\{ old \}\)\n *void syncSnaps\(\)/)
  assert.match(src, /if \(!readHoldRec\(\)\.editAt\) resetHoldRec\(\)\n *snaps\.relockLater\(\)\n/)
  assert.match(src, /export async function flushEdits[\s\S]*?await Promise\.all\(\[prefs\(\), syncHoldings\(\)\.then\(syncSnaps\)\]\)\n\}/)
})
