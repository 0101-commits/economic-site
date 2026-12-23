// 자가검사: npm test --prefix app — 원장 묶기(오늘 · 어제 · 그 전) · 거르기 · 사건 탭 셈 · 세기별 1년 횟수
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { eventsFor, familyCount, fromLedger, groupDays, hhmm, kakaoToday, levelChoices, listEvents, memberView, passes, personalRow, publicLedger, railFeed, savedNote, sheetEvents, statsLine, storyCards, todayRows, yearCounts, type Dict, type StoryCard } from './v2.ts'
import { condStatus, rearm } from '../personal/alertStatus.ts'

const dict: Dict = JSON.parse(readFileSync(new URL('./dict.json', import.meta.url), 'utf8'))
const row = (key: string, ts: string, o: Record<string, unknown> = {}) =>
  ({ key, event: 'A1', target: 'kospi', dir: 'up', level: 'alert', title: `제목 ${key}`, why: '왜', next: '', url: '#/i/kospi', ts, sent: { push: 1, kakao: false }, ...o })

test('원장 묶기: 오늘 · 어제 · 그 전(한국 날짜), 새것이 위, 기록은 빼고, 내 조건은 이 기기 이름으로', () => {
  const rows = [
    row('a', '2026-10-05T09:10:00+09:00'),
    row('b', '2026-10-05T00:30:00+09:00', { level: 'notice' }),
    row('c', '2026-10-04T23:59:00+09:00', { cond: 'p1', event: 'U1', title: '서버 제목' }),
    row('d', '2026-10-04T14:59:59Z'),                                          // = 10/4 23:59:59 KST → 어제
    row('e', '2026-10-01T18:05:12+09:00', { level: 'alarm' }),
    row('f', '2026-10-05T10:00:00+09:00', { level: 'record' }),
    { key: 'bad', ts: '언제' }, null,
  ]
  const feed = fromLedger(rows, new Map([['p1', '달러원 1,400 위로']]))
  assert.deepEqual(feed.map(x => x.key), ['a', 'b', 'd', 'c', 'e'])
  const g = groupDays(feed, '2026-10-05', '2026-10-04')
  assert.deepEqual(g.today.map(x => x.key), ['a', 'b'])
  assert.deepEqual(g.yesterday.map(x => x.key), ['d', 'c'])
  assert.deepEqual(g.older.map(x => x.key), ['e'])
  const c = feed.find(x => x.key === 'c')!
  assert.equal(c.title, '달러원 1,400 위로')
  assert.equal(c.mine, true)
  assert.equal(feed[0].to, '/i/kospi')                                        // 원장 url(#/…) → 화면 주소
  assert.equal(feed[0].next, undefined)                                       // 빈 칸은 안 그린다
  assert.equal(fromLedger(rows, new Map()).find(x => x.key === 'c')!.title, '서버 제목')   // 다른 기기 조건
  assert.deepEqual(fromLedger({ error: 404 }, new Map()), [])
})

test('거르기: 경보 · 알림 · 안내 · 시황 · 내 조건', () => {
  const feed = fromLedger([
    row('a', '2026-10-05T09:00:00+09:00', { level: 'alarm' }), row('b', '2026-10-05T09:01:00+09:00'),
    row('c', '2026-10-05T09:02:00+09:00', { level: 'notice' }), row('d', '2026-10-05T07:30:00+09:00', { level: 'brief' }),
    row('e', '2026-10-05T09:03:00+09:00', { event: 'U2' }),
  ], new Map())
  const keys = (f: Parameters<typeof passes>[1]) => feed.filter(x => passes(x, f)).map(x => x.key).sort().join('')
  assert.equal(keys('all'), 'abcde')
  assert.equal(keys('alarm'), 'a')
  assert.equal(keys('alert'), 'be')
  assert.equal(keys('notice'), 'c')
  assert.equal(keys('brief'), 'd')
  assert.equal(keys('mine'), 'e')
  assert.equal(kakaoToday([row('k', '2026-10-05T09:00:00+09:00', { sent: { kakao: true } }), row('y', '2026-10-04T09:00:00+09:00', { sent: { kakao: true } })], '2026-10-05'), 1)
})

test('사건 탭: 갈래 셈 · 사건 전체 조정으로 끈 것 빼기 · 등급 한 단계 · 폼의 사건 고르기', () => {
  assert.ok(listEvents(dict).every(e => !e.userValue && e.enabled))
  const a = familyCount(dict, 'A', [])
  assert.deepEqual(a, { on: 3, watch: 2 })                                      // A1 · A2 · A5 켜짐, A3 · A4 관심
  assert.deepEqual(familyCount(dict, 'A', [{ id: 'x', event: 'A1', target: '*', repeat: 'each', enabled: false }]), { on: 2, watch: 2 })
  assert.deepEqual(levelChoices('alert'), ['notice', 'alert', 'alarm'])
  assert.deepEqual(levelChoices('alarm'), ['alert', 'alarm'])
  assert.deepEqual(levelChoices('record'), ['record', 'notice'])
  const ids = (t: string, s = false) => eventsFor(dict, t, s).map(e => e.id).join(' ')
  assert.equal(ids('kospi'), 'A1 A5 B1 B2 U1 U2')
  assert.equal(ids('usdkrw'), 'A2 B1 B2 C1 U1 U2')                            // 렌즈 선은 C1 기본 켜짐 목록으로
  assert.equal(ids('vix'), 'C3 U1 U2')
  assert.equal(ids('005930', true), 'D5 F1 F2 F4 U1 U2')
  assert.equal(ids('AAPL', true), 'U1 U2')                                    // 미국 종목엔 국내 전용 사건(D5 · F1 · F2)이 없다
})

test('yearCounts: 세기별 문턱(min(max(kσ,0.5%),5%)) 이상인 날 수, 점이 모자라면 null', () => {
  const sig = dict.strengths
  assert.equal(yearCounts([['2026-01-01', 100]], sig), null)
  // 평소 ±0.1% 로 오가다 +3% 하루, −6% 하루 → 세기마다 그 둘만 걸린다(σ 가 작아 문턱이 하한 0.5%)
  const s: [string, number][] = []
  let v = 100
  for (let i = 0; i < 260; i++) {
    v *= i === 100 ? 1.03 : i === 200 ? 0.94 : i % 2 ? 1.001 : 0.999
    s.push([`d${i}`, v])
  }
  const c = yearCounts(s, sig)!
  assert.deepEqual(Object.keys(c), ['normal', 'big', 'huge'])               // 「값 직접」(sigma null)은 셀 것이 없다
  assert.ok(c.normal >= c.big && c.big >= c.huge)
  assert.equal(c.huge, 2)
})

test('상세 벨 시트의 사건: 지표 = 그 대상이 가진 A1~A3 · B1 · B2 · C7, 렌즈 지표면 C1 · C2, 둘 다 U1 · U2 / 종목 = D5 · F1 · F2 · F4 · U1 · U2', () => {
  const ids = (t: string, stock = false, lens: string[] = []) => sheetEvents(dict, t, stock, new Set(lens)).map(e => e.id).join(' ')
  assert.equal(ids('kospi'), 'A1 B1 B2 U1 U2')                                // 서킷브레이커(A5)는 시트에 없다
  assert.equal(ids('usdkrw'), 'A2 B1 B2 U1 U2')                               // 렌즈 묶음을 모르면 렌즈 사건은 없다
  assert.equal(ids('usdkrw', false, ['usdkrw', 'us10y']), 'A2 B1 B2 C1 C2 U1 U2')
  assert.equal(ids('us10y', false, ['us10y']), 'C1 C2 C7 U1 U2')               // 금리면 C7
  assert.equal(ids('gold'), 'A3 B1 B2 U1 U2')
  assert.equal(ids('vix', false, ['vix']), 'C1 C2 U1 U2')                     // 단계 사건(C3)은 시트 밖 — 렌즈에 든 지표면 렌즈 사건
  assert.equal(ids('vix'), 'U1 U2')
  assert.equal(ids('005930', true), 'D5 F1 F2 F4 U1 U2')
  assert.equal(ids('AAPL', true), 'U1 U2')                                    // 미국 종목엔 국내 전용 사건(D5 · F1 · F2)이 없다
  assert.equal(ids('005930', true, ['005930']), 'D5 F1 F2 F4 U1 U2')              // 종목에는 렌즈 사건이 없다
  // 시트가 내는 사건은 모두 사전에 있고 켜져 있다 · 세기 단계는 급변 사건만
  for (const e of sheetEvents(dict, 'kospi', false, new Set())) assert.ok(dict.events.some(d => d.id === e.id && d.enabled))
  assert.deepEqual(sheetEvents(dict, 'usdkrw', false, new Set()).filter(e => e.strength).map(e => e.id), ['A2'])
})

test('홈 오늘 바뀐 것: 오늘 행만 새것 순 5건 · 전체 건수 · 기록 제외 · 안내 포함 · 원장이 없으면 빈 것', () => {
  const rows = [
    ...[0, 1, 2, 3, 4, 5, 6].map(i => row(`t${i}`, `2026-10-05T09:0${i}:00+09:00`, { level: i === 0 ? 'notice' : 'alert' })),
    row('rec', '2026-10-05T10:00:00+09:00', { level: 'record' }),
    row('yday', '2026-10-04T23:59:00+09:00'),
    { key: 'bad', ts: '언제' },
  ]
  const t = todayRows(rows, '2026-10-05')
  assert.deepEqual(t.rows.map(x => x.key), ['t6', 't5', 't4', 't3', 't2'])
  assert.equal(t.total, 7)
  assert.equal(todayRows(rows, '2026-10-05', 2).rows.length, 2)
  assert.deepEqual(todayRows(rows.slice(0, 1), '2026-10-05').rows.map(x => x.level), ['notice'])    // 안내도 센다
  assert.deepEqual(todayRows(rows, '2026-10-06'), { rows: [], total: 0 })
  assert.deepEqual(todayRows(null, '2026-10-05'), { rows: [], total: 0 })
  assert.deepEqual(todayRows({ error: 404 }, '2026-10-05'), { rows: [], total: 0 })
  assert.equal(hhmm(Date.parse('2026-10-05T09:05:00+09:00')), '09:05')
})

test('저장 직후 한 줄: 동기화가 꺼져 있으면 이 기기에만, 켜져 있으면 올라가는 중 → 올라감', () => {
  const at = Date.parse('2026-10-05T09:05:00+09:00')
  assert.equal(savedNote({ on: true, at: null }, 0), '')
  assert.match(savedNote({ on: false, at: null }, at), /^저장했습니다 · 이 기기만 — 폰 알림 없음/)
  assert.equal(savedNote({ on: true, at: null }, at), '저장했습니다 · 저장하는 중')
  assert.equal(savedNote({ on: true, at: at - 1000 }, at), '저장했습니다 · 저장하는 중')
  assert.equal(savedNote({ on: true, at: at + 3000 }, at), '저장했습니다 · 자동 저장됨 09:05')
  assert.equal(savedNote({ on: true, at: at + 3000 }, at, '3건 가져왔습니다'), '3건 가져왔습니다 · 자동 저장됨 09:05')
})

test('memberView: 공개 원장의 사람 행(cond · U* · BUNDLE)은 빼고, 내 울림(/fired)을 「내 조건」으로 더하고, 조건별 울림 기록을 만든다', () => {
  const ledger = [
    row('A1:kospi:up:x', '2026-10-02T10:00:00+09:00'),
    row('U1:005930:up:h1', '2026-10-02T10:05:00+09:00', { event: 'U1', cond: 'c-owner', title: '삼성전자 70,000 · 내 조건 위로' }),
    row('B1:005930:new:h2', '2026-10-02T10:06:00+09:00', { event: 'B1', cond: 'c-owner2' }),
    row('BUNDLE:2026-10-02:1010', '2026-10-02T10:10:00+09:00', { event: 'BUNDLE' }),
  ]
  const items = [
    { id: 'U1:usdkrw:up:k1', event: 'U1', cond: 'm1', dir: 'up', level: 'alert', title: '달러원 1,400 · 내 조건 위로', why: '내 조건', url: '#/i/usdkrw', ts: '2026-10-02T11:00:00+09:00', held: false, bundled: false },
    { id: 'U1:usdkrw:up:k0', event: 'U1', cond: 'm1', dir: 'up', level: 'alert', title: '앞선 울림', ts: '2026-10-01T09:00:00+09:00', held: false },
    { id: 'U2:kospi:down:k2', event: 'U2', cond: 'm2', dir: 'down', level: 'alert', title: '아주 옛 울림', ts: '2026-09-01T09:00:00+09:00', held: true },
    { title: '조건 id 없음', ts: '2026-10-02T11:00:00+09:00' }, null, 'x',
  ]
  const v = memberView(ledger, items, '2026-09-26')
  const keys = v.rows.map(r => r.key)
  assert.deepEqual(keys.slice(0, 1), ['A1:kospi:up:x'], '공개 원장은 시장 사건만')
  assert.ok(!keys.some(k => k.startsWith('U1:005930') || k.startsWith('B1:') || k.startsWith('BUNDLE')))
  assert.deepEqual(keys.slice(1), ['U1:usdkrw:up:k1', 'U1:usdkrw:up:k0'], '내 울림은 창(from) 안의 것만 받은 알림에')
  assert.equal(v.mine.length, 3, '조건 상태 재료는 내 울림 전부')
  assert.deepEqual(v.fired, { m1: { ts: Date.parse('2026-10-02T11:00:00+09:00') / 1000, fired: true }, m2: { ts: Date.parse('2026-09-01T09:00:00+09:00') / 1000, fired: true } })
  const feed = fromLedger(v.rows, new Map([['m1', '달러원 1,400 위로']]))
  assert.deepEqual(feed.map(x => [x.title, x.mine]), [['달러원 1,400 위로', true], ['제목 A1:kospi:up:x', false], ['달러원 1,400 위로', true]])
  assert.equal(v.mine.find(r => r.cond === 'm2')!.sent!.held, true)
  // 「한 번」 조건 — 울린 뒤 「멈춤」, 다시 켜면(armedAt 이 마지막 울림 뒤) 멈춤이 풀리고 마지막 울림 시각을 보인다
  const once = { id: 'm1', event: 'U1', target: 'usdkrw', value: 1400, dir: 'up' as const, repeat: 'once' as const, enabled: true, armedAt: '2026-09-30T00:00:00Z' }
  assert.equal(condStatus(once, v.mine, v.fired.m1).kind, 'stopped')
  const again = rearm(once, v.mine, v.fired.m1, Date.parse('2026-10-02T12:00:00+09:00'))
  assert.equal(condStatus(again, v.mine, v.fired.m1).text, '폰 알림 10/2 11:00')
  assert.equal(condStatus({ ...once, id: 'm9' }, v.mine, undefined).kind, 'wait', '울린 적 없는 내 조건 = 대기')
  // /fired 를 못 읽었으면 공개 원장의 시장 사건만, 원장이 없으면 빈 목록
  assert.deepEqual(memberView(ledger, null).rows.map(r => r.key), ['A1:kospi:up:x'])
  assert.deepEqual(memberView(null, null), { rows: [], mine: [], fired: {} })
})

test('railFeed(오른쪽 패널 받은 알림): 멤버 = 시장 사건 + 내 울림(마스터 행 없음), 마스터 = 공개 원장 그대로, 20건 상한', () => {
  const ledger = [
    row('A1:kospi:up:x', '2026-10-02T10:00:00+09:00'),
    row('U1:005930:up:h1', '2026-10-02T10:05:00+09:00', { event: 'U1', cond: 'c-owner' }),
    row('B1:005930:new:h2', '2026-10-02T10:06:00+09:00', { event: 'B1', cond: 'c-owner2' }),
    row('BUNDLE:2026-10-02:1010', '2026-10-02T10:10:00+09:00', { event: 'BUNDLE' }),
  ]
  const items = [{ id: 'U1:usdkrw:up:k1', event: 'U1', cond: 'm1', dir: 'up', level: 'alert', title: '내 울림', ts: '2026-10-02T11:00:00+09:00' }]
  const m = railFeed(ledger, items, true, '2026-09-26')
  assert.deepEqual(m.map(x => x.key), ['U1:usdkrw:up:k1', 'A1:kospi:up:x'])
  assert.ok(!m.some(x => /c-owner|BUNDLE|005930/.test(x.key)))
  assert.deepEqual(railFeed(ledger, null, true, '2026-09-26').map(x => x.key), ['A1:kospi:up:x'], '/fired 를 못 읽으면 시장 사건만')
  assert.equal(railFeed(ledger, items, false, '2026-09-26').length, 4, '마스터는 그대로')
  const many = Array.from({ length: 30 }, (_, i) => row(`A1:k:${i}`, `2026-10-02T10:${String(i).padStart(2, '0')}:00+09:00`))
  assert.equal(railFeed(many, null, false, '').length, 20)
})

test('publicLedger · personalRow: 사람 행만 뺀다 · 배열이 아니면 그대로', () => {
  assert.equal(personalRow({ event: 'A1' }), false)
  assert.equal(personalRow({ event: 'A1', cond: 'c' }), true)
  assert.equal(personalRow({ event: 'U2' }), true)
  assert.equal(personalRow({ event: 'BUNDLE' }), true)
  assert.equal(publicLedger(null), null)
  assert.deepEqual(publicLedger([{ event: 'A1' }, { event: 'U1' }]), [{ event: 'A1' }])
  assert.equal(todayRows(publicLedger([row('U1:x', '2026-10-02T10:00:00+09:00', { event: 'U1', cond: 'c' })]), '2026-10-02').total, 0)
})

test('이어진 알림: 같은 이야기(2건 이상)는 카드 한 장, 채운 점 = 폰 알림으로 보낸 줄', () => {
  const rows = [
    { key: 'a', event: 'A5', target: 'kosdaq', level: 'alarm', title: '코스닥 −2.9% 사이드카', ts: '2026-11-06T09:21:00+09:00', sent: { push: 1, story: '2026-11-06:kr' } },
    { key: 'b', event: 'A5', target: 'kospi', level: 'alarm', title: '코스피 −7.8% 서킷브레이커 1단계', ts: '2026-11-06T09:26:00+09:00', sent: { push: 1, story: '2026-11-06:kr' } },
    { key: 'c', event: 'A5', target: 'kospi', level: 'alarm', title: '코스피 −7.8% 사이드카', ts: '2026-11-06T09:37:00+09:00', sent: { push: 0, story: '2026-11-06:kr', folded: true } },
    { key: 'd', event: 'A3', target: 'wti', level: 'alert', title: 'WTI 원유 +5.4% · $91.32', ts: '2026-11-06T09:01:00+09:00', sent: { push: 1, story: '2026-11-06:wti' } },
  ]
  const out = storyCards(fromLedger(rows, new Map()))
  assert.equal(out.length, 2)
  const card = out[0] as StoryCard
  assert.equal(card.kind, 'story'); assert.equal(card.label, '국내 증시'); assert.deepEqual(card.rows.map(r => r.key), ['a', 'b', 'c'])
  assert.deepEqual(card.rows.map(r => r.rung), [true, true, false])
  assert.equal((out[1] as { key: string }).key, 'd')                   // 혼자인 이야기는 줄 그대로
})

test('이어진 알림 카드 이름: 국내 · 미국 증시는 시장 이름, 그 밖은 제목의 숫자 앞 이름', () => {
  const mk = (key: string, title: string, ts: string) => ({ key, event: 'A4', target: 'btc', level: 'alert', title, ts, sent: { push: 1, story: '2026-11-06:btc' } })
  const out = storyCards(fromLedger([mk('x', '비트코인 −4.3% · $76,981', '2026-11-06T00:12:00+09:00'), mk('y', '비트코인 −5.3% · $76,157', '2026-11-06T00:49:00+09:00')], new Map()))
  assert.equal((out[0] as StoryCard).label, '비트코인')
})

test('이어진 알림: 이름표가 글자가 아니면(옛 합치기의 true) 카드로 묶지 않고 화면이 죽지 않는다', () => {
  const rows = [
    { key: 'a', event: 'A5', target: 'kospi', level: 'alarm', title: '코스피 사이드카', ts: '2026-11-06T09:21:00+09:00', sent: { push: 1, story: true } },
    { key: 'b', event: 'A5', target: 'kospi', level: 'alarm', title: '코스피 서킷 1단계', ts: '2026-11-06T09:26:00+09:00', sent: { push: 1, story: true } },
  ]
  const out = storyCards(fromLedger(rows, new Map()))
  assert.deepEqual(out.map(x => (x as { key: string }).key), ['b', 'a'])          // 줄 그대로(새것부터)
})

test('설정 화면 숫자: 꾸러미 · 하루 최대 · 조용한 시간 칸을 읽고, 없으면 빈 글', () => {
  const st = { days: 28, sim: { 'normal:10:q': [2.6, 7], 'many:50:n': [7, 15] } }
  assert.equal(statsLine(st, 'normal', 10, true), '최근 28일 기록으로는 하루 평균 2.6통, 많은 날 7통입니다.')
  assert.equal(statsLine(st, 'many', 80, false), '최근 28일 기록으로는 하루 평균 7.0통, 많은 날 15통입니다.')   // 50 넘는 상한은 50 칸
  assert.equal(statsLine(st, 'quiet', 5, true), '')
  assert.equal(statsLine(null, 'normal', 10, true), '')
  assert.equal(statsLine({ days: 0, sim: st.sim }, 'normal', 10, true), '')
})

test('보낸 뒤 값이 고쳐진 발표 알림에는 지금 값을 붙인다', () => {
  const row = (o: object) => ({ target: 'calendar', event: 'E2', level: 'alert', title: '금리 결정', ts: '2026-12-17T22:27:00+09:00', sent: { push: 1 }, ...o })
  const cal = [{ date: '2026-12-17', name: 'ECB 통화정책 결정', act: '2.75%' }, { date: '2026-12-17', name: '미국 주택착공', act: '1,191.0' }]
  const got = fromLedger([
    row({ key: 'a', asOf: '2026-12-17:ECB 통화정책 결정', value: '2.50%' }),
    row({ key: 'b', asOf: '2026-12-17:ECB 통화정책 결정:정정:1:2.75%', value: '2.75%' }),
    row({ key: 'c', asOf: '2026-12-17:미국 주택착공', value: '1191.0' }),
    row({ key: 'd', asOf: '2026-12-16:없는 일정', value: '1.0' }),
    row({ key: 'e', event: 'A1', target: 'kospi', asOf: '2026-12-17:ECB 통화정책 결정', value: 3 }),
  ], new Map(), cal)
  assert.deepEqual(Object.fromEntries(got.map(x => [x.key, x.fixed])), { a: '2.75%', b: undefined, c: undefined, d: undefined, e: undefined })
})
