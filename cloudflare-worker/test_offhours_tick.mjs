// isOffHoursFetchTick 자가 점검 — 장외 보강 dispatch 가 '매시 :35 한 번'인지.
//
// 이 창이 넓어지면 장외에 GitHub 을 매분 두들기게 되고, 좁아지거나 장중까지 번지면
// 2026-09-08 진단의 원인(장외 공백 최장 324분)이 그대로 돌아온다.
//
// 실행: node cloudflare-worker/test_offhours_tick.mjs
import worker, { isReleaseAlertsTick, isOffHoursFetchTick, fullFetchMode, inMarketHours, isKrHoliday, choreTicks, v2Ticks, isEveAlertsTick, releaseWakeTicks, RELEASE_WAKE_PAYLOAD, isMarketFetchTick, preOpenKey, isOffHoursAlertsTick, RELEASE_WAKE_MIN } from './worker.js';

const at = (dowUtcDate, hUtc, mUtc) => new Date(Date.UTC(2026, 8, dowUtcDate, hUtc, mUtc));
// 2026-09: 07일=월 … 11일=금, 12일=토, 13일=일
const MON = 7, FRI = 11, SAT = 12, SUN = 13;

let fails = 0;
const check = (label, got, want) => {
  if (got === want) { console.log(`  OK   ${label}`); return; }
  fails++;
  console.log(`  FAIL ${label}: ${got} (기대 ${want})`);
};

// 평일 장중(UTC 00–06 = KST 09–16, UTC 13–21 = KST 22–07) — :35 여도 발화하지 않는다.
check('평일 UTC 02:35 (한국장 중)', isOffHoursFetchTick(at(MON, 2, 35)), false);
check('평일 UTC 15:35 (미국장 중)', isOffHoursFetchTick(at(MON, 15, 35)), false);

// 평일 장외(UTC 07–12 = KST 16–21) — :35/:36 만 발화.
check('평일 UTC 09:34 (장외)', isOffHoursFetchTick(at(MON, 9, 34)), false);
check('평일 UTC 09:35 (장외)', isOffHoursFetchTick(at(MON, 9, 35)), true);
check('평일 UTC 09:36 (장외, 백업 틱)', isOffHoursFetchTick(at(MON, 9, 36)), true);
check('평일 UTC 09:37 (장외)', isOffHoursFetchTick(at(MON, 9, 37)), false);
check('평일 UTC 12:35 (장외 끝)', isOffHoursFetchTick(at(FRI, 12, 35)), true);

// 평일 07~09시 · 16~22시 KST 는 10분마다(2026-12-28 결정 4). :05 는 바로 뒤 :07 풀 런이, 08:55 · 21:55 는 개장 직전 런이 맡는다.
const minutesOf = (date, h) => Array.from({ length: 60 }, (_, m) => m).filter((m) => m % 5 === 0 && isOffHoursFetchTick(at(date, h, m))).join();
check('평일 17시 KST 틱', minutesOf(MON, 8), '15,25,35,45,55');
check('평일 21시 KST 틱', minutesOf(MON, 12), '15,25,35,45');
check('화요일 07시 KST(월 UTC 22시) 틱', minutesOf(MON, 22), '15,25,35,45,55');
check('화요일 08시 KST 틱', minutesOf(MON, 23), '15,25,35,45');
check('토요일 07시 KST(금 UTC 22시)는 한 번', minutesOf(FRI, 22), '35');
check('주말 낮은 한 번', minutesOf(SAT, 8), '35');

// 주말은 하루 전체가 장외 — 장중 시각대에도 발화해야 한다.
check('토요일 UTC 02:35', isOffHoursFetchTick(at(SAT, 2, 35)), true);
check('일요일 UTC 15:35', isOffHoursFetchTick(at(SUN, 15, 35)), true);
check('일요일 UTC 15:00', isOffHoursFetchTick(at(SUN, 15, 0)), false);

// 풀/일일 런 틱 — 매시 :07·:08 만, UTC 0·7·13시는 daily(KST 09·16·22시 일일 갱신).
check('UTC 03:07 → full', fullFetchMode(at(MON, 3, 7)), 'full');
check('UTC 03:08 → full(드롭 보강)', fullFetchMode(at(MON, 3, 8)), 'full');
check('UTC 03:09 → 없음', fullFetchMode(at(MON, 3, 9)), null);
check('UTC 00:07 → daily', fullFetchMode(at(MON, 0, 7)), 'daily');
check('UTC 13:07 → daily', fullFetchMode(at(SUN, 13, 7)), 'daily');
check('UTC 07:06 → 없음', fullFetchMode(at(MON, 7, 6)), null);

// 하루 발화 횟수 = 장외 시간 수. 평일 장중은 UTC 00–06(7h) + 13–21(9h) = 16h 이므로
// 장외는 UTC 07–12(= KST 16–21시)와 22–23(= KST 07–08시) 여덟 시각이다. 주말은 24시각.
// → 장외 최대 공백은 60분(시간당 1회). 종전 실측 최장 324분을 이 값으로 대체하는 것이 목표.
const countDay = (date) => {
  let n = 0;
  for (let h = 0; h < 24; h++) if (isOffHoursFetchTick(at(date, h, 35))) n++;
  return n;
};
check('평일 하루 발화 시각 수', countDay(MON), 8);
check('주말 하루 발화 시각 수', countDay(SAT), 24);

// 🇰🇷 한국 휴장일 — KR 장중 창만 닫히고 US 창은 그대로
const HOL = new Date(Date.UTC(2026, 9, 5, 2, 0));      // 2026-10-05 대체공휴일 KST 11:00(월)
const HOL_US = new Date(Date.UTC(2026, 9, 5, 15, 0));  // 같은 날 KST 00:00 다음날 = US 장중(UTC 15시)
const WED = new Date(Date.UTC(2026, 9, 7, 2, 0));      // 2026-10-07 평일 KST 11:00
check('휴장일 KST 11:00 → 휴장일 판정', isKrHoliday(HOL), true);
check('휴장일 KR 창 → 장외', inMarketHours(HOL), false);
check('휴장일 US 창(UTC 15시) → 장중 유지', inMarketHours(HOL_US), true);
check('평일 KR 창 → 장중', inMarketHours(WED), true);
check('UTC 15:30 은 KST 다음날 00:30 — 날짜 경계가 KST 기준', isKrHoliday(new Date(Date.UTC(2026, 9, 4, 15, 30))), true);
check('휴장일 장외 보강 틱 :35 → 깨운다', isOffHoursFetchTick(new Date(Date.UTC(2026, 9, 5, 2, 35))), true);

// 🔔 알림 v2 정시 깨움 — 그 분(+1 보강)에만, 요일은 briefing.yml · alerts-v2.yml 의 cron 과 같다.
//   GHA schedule 은 5~7시간 늦게 발화했다(2026-10-06 실측) — 이 틱이 본선이다.
const tick = (d) => v2Ticks(d).map((t) => `${t.event}:${Object.values(t.payload)[0]}`).join(',');
const TUE = MON + 1;
check('화 UTC 22:30 → brief morning(수 아침)', tick(at(TUE, 22, 30)), 'brief:morning');
check('화 UTC 22:31 → brief morning(드롭 보강)', tick(at(TUE, 22, 31)), 'brief:morning');
check('화 UTC 22:32 → 없음', tick(at(TUE, 22, 32)), '');
check('금 UTC 22:30 → 없음(토 아침 없음)', tick(at(FRI, 22, 30)), '');
check('일 UTC 22:30 → brief morning(월 아침)', tick(at(SUN, 22, 30)), 'brief:morning');
check('토 UTC 00:00 → brief weekly', tick(at(SAT, 0, 0)), 'brief:weekly');
check('월 UTC 03:00 → brief noon', tick(at(MON, 3, 0)), 'brief:noon');
check('월 UTC 07:30 → brief close', tick(at(MON, 7, 30)), 'brief:close');
check('월 UTC 09:30 → brief evening', tick(at(MON, 9, 30)), 'brief:evening');
check('월 UTC 13:40 → brief us', tick(at(MON, 13, 40)), 'brief:us');
check('월 UTC 09:05 → alerts-v2 settle', tick(at(MON, 9, 5)), 'alerts-v2:settle');
check('토 UTC 09:05 → 없음(settle 평일만)', tick(at(SAT, 9, 5)), '');
check('일 UTC 12:00 → alerts-v2 eve(매일)', tick(at(SUN, 12, 0)), 'alerts-v2:eve');
check('브리핑 10분 뒤 재발송 깨움', v2Ticks(at(MON, 7, 40))[0].key, '2026-09-07-brief-close-again');
check('key = UTC 날짜 + 항목', v2Ticks(at(MON, 7, 30))[0].key, '2026-09-07-brief-close');
// 🧹 하루 · 주 한 번 도는 작업 깨움 — 그 분(+1 보강)에만
const chore = (d) => choreTicks(d).map((t) => t.event).join(',');
check('월 UTC 22:10 → 마스터 스냅샷(화 07:10 KST)', chore(at(MON, 22, 10)), 'master-snapshot');
check('월 UTC 22:11 → 드롭 보강', chore(at(MON, 22, 11)), 'master-snapshot');
check('월 UTC 22:12 → 없음', chore(at(MON, 22, 12)), '');
check('토 UTC 22:10 → 없음(평일 장만)', chore(at(SAT, 22, 10)), '');
check('일 UTC 21:00 → 링크 확인(월 06:00 KST)', chore(at(SUN, 21, 0)), 'link-check');
check('월 UTC 00:20 → 공지 확인', chore(at(MON, 0, 20)), 'notice-check');
check('월 UTC 00:30 → 주간 건강 보고', chore(at(MON, 0, 30)), 'health-report');
check('화 UTC 00:30 → 없음', chore(at(TUE, 0, 30)), '');
check('같은 날 같은 작업은 열쇠가 같다', choreTicks(at(MON, 0, 30))[0].key, choreTicks(at(MON, 0, 31))[0].key);
const countV2 = (date) => { let n = 0; for (let h = 0; h < 24; h++) for (let m = 0; m < 60; m++) n += v2Ticks(at(date, h, m)).length; return n; };
check('평일 하루 깨움 분 수(7항목 × 2분 + 브리핑 5번 재발송)', countV2(MON), 19);
check('토요일 하루 깨움 분 수(weekly · eve × 2분 + 주간 재발송)', countV2(SAT), 5);

// 🔔 stock-alerts 21:05 KST 런 — 매일(주말 · KR 휴장일 포함) UTC 12:05 · 12:06(드롭 보강)만.
//   GHA schedule(`5 12 * * *`)은 5시간 늦게 돌았다(2026-10-10 17:17Z · 10-11 17:39Z).
check('월 UTC 12:04 → 아님', isEveAlertsTick(at(MON, 12, 4)), false);
check('월 UTC 12:05 → 깨움', isEveAlertsTick(at(MON, 12, 5)), true);
check('월 UTC 12:06 → 깨움(드롭 보강)', isEveAlertsTick(at(MON, 12, 6)), true);
check('월 UTC 12:07 → 아님', isEveAlertsTick(at(MON, 12, 7)), false);
check('토 UTC 12:05 → 깨움(주말 포함)', isEveAlertsTick(at(SAT, 12, 5)), true);
check('일 UTC 12:05 → 깨움(주말 포함)', isEveAlertsTick(at(SUN, 12, 5)), true);
check('KR 휴장일(10/9 한글날) UTC 12:05 → 깨움(휴장 가드 없음)', isEveAlertsTick(new Date(Date.UTC(2026, 9, 9, 12, 5))), true);
check('월 UTC 00:05 → 아님(KST 09:05 아님)', isEveAlertsTick(at(MON, 0, 5)), false);
check('그 분은 장외라 장중 alerts-cron 깨움과 겹치지 않는다', inMarketHours(at(MON, 12, 5)), false);

// 배선 — 매분 cron 이 그 분에 실제로 alerts-cron 을 dispatch 하고, 같은 날 :06 은 다시 보내지 않는다(토 10/10 21:05 KST).
const sent = [];
globalThis.fetch = async (url, init) => { sent.push([String(url), JSON.parse(init.body).event_type]); return new Response(null, { status: 204 }); };
const fire = async (ms) => { const w = []; await worker.scheduled({ cron: '* * * * *', scheduledTime: ms }, { GH_DISPATCH_TOKEN: 't' }, { waitUntil: (p) => w.push(p) }); await Promise.all(w); };
await fire(Date.UTC(2026, 9, 10, 12, 5));
await fire(Date.UTC(2026, 9, 10, 12, 6));
check('토 12:05 · 12:06 → alerts-cron dispatch 1번', sent.map((x) => x[1]).join(','), 'alerts-cron');
check('dispatch 주소', sent.length && sent[0][0].endsWith('/dispatches'), true);

// 카톡 시황(kakao-daily) 깨움 — 알림 v2 에서는 전부 건너뛰어지는 런이라 기본은 보내지 않고, KAKAO_DAILY_DISPATCH=1 일 때만 보낸다.
const slotAt = Date.UTC(2026, 9, 12, 3, 0);   // 월 12:00 KST — 카톡 슬롯(평일 07~22시) · 5분 틱
const fireWith = async (ms, env) => { sent.length = 0; const w = []; await worker.scheduled({ cron: '* * * * *', scheduledTime: ms }, env, { waitUntil: (p) => w.push(p) }); await Promise.all(w); return sent.map((x) => x[1]); };
check('카톡 슬롯 · 변수 없음 → kakao-send 안 보냄', (await fireWith(slotAt, { GH_DISPATCH_TOKEN: 't' })).includes('kakao-send'), false);
check('카톡 슬롯 · KAKAO_DAILY_DISPATCH=1 → kakao-send 보냄', (await fireWith(slotAt + 5 * 60000, { GH_DISPATCH_TOKEN: 't', KAKAO_DAILY_DISPATCH: '1' })).includes('kakao-send'), true);

// 발표 직후 풀 런(P4 → 4a) — 미국 CPI 11/12 22:30 KST(13:30Z) + 같은 분 다른 발표 · 틀린 꼴은 무시. 간격 +1 · +3 · +6 · +12 · +29분.
check('발표 깨움 간격', RELEASE_WAKE_MIN.join(','), '1,3,6,12,29,40,180');
const rel = ['2026-11-12T13:30Z', '2026-11-12T13:30Z', 'bad', 42];
const ru = (h, m) => releaseWakeTicks(new Date(Date.UTC(2026, 10, 12, h, m)), rel).join(',');
check('발표 13:30Z → 13:30 은 아직', ru(13, 30), '');
check('발표 +1분 13:31 → 깨움 1번(같은 분 두 발표)', ru(13, 31), '2026-11-12T13:31');
check('발표 +2분 13:32 → 보강 틱(같은 키)', ru(13, 32), '2026-11-12T13:31');
check('발표 +3분 13:33 → 깨움', ru(13, 33), '2026-11-12T13:33');
check('발표 +6분 13:36 → 깨움', ru(13, 36), '2026-11-12T13:36');
check('발표 +12분 13:42 → 깨움', ru(13, 42), '2026-11-12T13:42');
check('발표 +29분 13:59 → 깨움', ru(13, 59), '2026-11-12T13:59');
check('발표 +31분 14:01 → 없음', ru(14, 1), '');
check('발표 +40분 14:10 → 깨움(풀 런 차례)', ru(14, 10), '2026-11-12T14:10');
check('목록 없음 → 없음', releaseWakeTicks(new Date(), undefined).join(','), '');
const ra = (min) => isReleaseAlertsTick(new Date(Date.UTC(2026, 10, 12, 12, 30 + min)), ['2026-11-12T12:30Z', '깨진 값']);
check('발표 뒤 1~30분만 매분 알림 판정', [0, 1, 30, 31].map(ra).join(','), 'false,true,true,false');
check('발표 목록 없음 → 매분 판정 없음', isReleaseAlertsTick(new Date(), undefined), false);

// 🌙 장외 알림 판정(D2, 2026-12-03) — 장외 · 주말 · KR 휴장일에 5분마다(:00 · :05 …). 장중은 매분이라 겹치지 않는다.
check('평일 장외 UTC 09:00 → 틱', isOffHoursAlertsTick(at(MON, 9, 0)), true);
check('평일 장외 UTC 09:05 → 틱', isOffHoursAlertsTick(at(MON, 9, 5)), true);
check('평일 장외 UTC 09:03 → 아님', isOffHoursAlertsTick(at(MON, 9, 3)), false);
check('평일 장외 UTC 09:01 → 아님(보강 틱 없음)', isOffHoursAlertsTick(at(MON, 9, 1)), false);
check('평일 장중 UTC 02:00 → 아님(장중 매분 경로)', isOffHoursAlertsTick(at(MON, 2, 0)), false);
check('토 UTC 02:10 → 틱(주말은 하루 종일)', isOffHoursAlertsTick(at(SAT, 2, 10)), true);
check('일 UTC 15:55 → 틱', isOffHoursAlertsTick(at(SUN, 15, 55)), true);
check('KR 휴장일(10/5) KST 11:05 → 틱', isOffHoursAlertsTick(new Date(Date.UTC(2026, 9, 5, 2, 5))), true);
check('휴장일에도 US 창(UTC 15시)은 장중 → 아님', isOffHoursAlertsTick(new Date(Date.UTC(2026, 9, 5, 15, 0))), false);
check('UTC 12:05 는 eve 틱이 맡는다 → 겹치지 않음', isOffHoursAlertsTick(at(MON, 12, 5)), false);
{
  let n = 0; for (let h = 0; h < 24; h++) for (let m = 0; m < 60; m++) if (isOffHoursAlertsTick(at(MON, h, m))) n++;
  check('평일 하루 장외 틱 수(장외 8시각 × 12 − eve 1)', n, 8 * 12 - 1);
  let w = 0; for (let h = 0; h < 24; h++) for (let m = 0; m < 60; m++) if (isOffHoursAlertsTick(at(SAT, h, m))) w++;
  check('주말 하루 장외 틱 수(24 × 12 − eve 1)', w, 24 * 12 - 1);
}

// 장중 경량 fetch-data — :0 · :3 분 결정적 2회(이전: :0 · :1 이중 발화), 공유 상태 없음
check('장중 :00 → 틱', isMarketFetchTick(at(MON, 2, 0)), true);
check('장중 :01 → 아님(이중 발화 제거)', isMarketFetchTick(at(MON, 2, 1)), false);
check('장중 :03 → 틱', isMarketFetchTick(at(MON, 2, 3)), true);
check('장중 :08 → 틱', isMarketFetchTick(at(MON, 2, 8)), true);
check('장중 :04 → 아님', isMarketFetchTick(at(MON, 2, 4)), false);
{
  let n = 0; for (let m = 0; m < 60; m++) if (isMarketFetchTick(at(MON, 2, m))) n++;
  check('시간당 24회(5분당 2회)', n, 24);
}

// 개장 직전 런 — 08:55 · 21:55 KST(영업일만), :56 은 보강
const kst = (y, mo, d, h, m) => new Date(Date.UTC(y, mo, d, h - 9, m));
check('월 08:55 KST → 깨움', preOpenKey(kst(2026, 8, 7, 8, 55)), '2026-09-07-8');
check('월 08:56 KST → 같은 키(보강)', preOpenKey(kst(2026, 8, 7, 8, 56)), '2026-09-07-8');
check('월 08:57 KST → 없음', preOpenKey(kst(2026, 8, 7, 8, 57)), null);
check('월 21:55 KST → 깨움', preOpenKey(kst(2026, 8, 7, 21, 55)), '2026-09-07-21');
check('월 12:55 KST → 없음', preOpenKey(kst(2026, 8, 7, 12, 55)), null);
check('토 08:55 KST → 없음(주말)', preOpenKey(kst(2026, 8, 12, 8, 55)), null);
check('일 21:55 KST → 없음(주말)', preOpenKey(kst(2026, 8, 13, 21, 55)), null);
check('휴장일(10/5) 08:55 KST → 없음', preOpenKey(kst(2026, 9, 5, 8, 55)), null);
check('휴장일(12/25) 21:55 KST → 없음', preOpenKey(kst(2026, 11, 25, 21, 55)), null);

// 2027 제헌절 대체공휴일 — 제헌절(07-17)이 2026 년부터 다시 공휴일이고(2026-07-17 금 KRX 휴장 실측) 2027-07-17 은 토요일이라
//   07-19(월)가 대체공휴일이다. 빠지면 그날 KR 장중 창에 알림 · 수집 런이 매분 깨어 「휴장 추정」만 찍는다(2026-10-05 300런).
check('2027-07-19(월) 제헌절 대체공휴일 → 휴장', isKrHoliday(kst(2027, 6, 19, 10, 0)), true);
check('2027-07-19 KST 10:00 → KR 장중 창 아님', inMarketHours(kst(2027, 6, 19, 10, 0)), false);
check('2027-07-19 08:55 KST → 개장 직전 런 없음', preOpenKey(kst(2027, 6, 19, 8, 55)), null);
check('2027-07-20(화) → 영업일', isKrHoliday(kst(2027, 6, 20, 10, 0)), false);

// 배선 — GET(진행 중 조회)은 빈 목록, POST dispatch 만 센다
const posts = [];
globalThis.fetch = async (url, init = {}) => {
  if (init.method === 'POST') { posts.push(JSON.parse(init.body).event_type); return new Response(null, { status: 204 }); }
  return new Response(JSON.stringify({ workflow_runs: [], total_count: 0 }), { status: 200 });
};
const fireAt = async (ms) => { posts.length = 0; const w = []; await worker.scheduled({ cron: '* * * * *', scheduledTime: ms }, { GH_DISPATCH_TOKEN: 't' }, { waitUntil: (p) => w.push(p) }); await Promise.all(w); return posts.filter((e) => e === 'fetch-data').length; };
// 월 2026-09-07 KST 10:00~10:04 (장중) — :00 · :03 만 fetch-data
const base = Date.UTC(2026, 8, 7, 1, 0);
const cnt = [];
for (let i = 0; i < 5; i++) cnt.push(await fireAt(base + i * 60000));
check('장중 5분 창 dispatch 분포 :0~:4 = 1,0,0,1,0', cnt.join(','), '1,0,0,1,0');
// 같은 isolate 에서 다시 같은 분 ≠ 공유 상태 의존(결정적)
check('재호출해도 같은 결과', await fireAt(base + 60000), 0);
check('08:55 KST(UTC 전날 23:55) → fetch-data 1번', await fireAt(Date.UTC(2026, 8, 7, 23, 55)), 1);   // = 화 09-08 08:55 KST
check('08:56 KST 보강 → 이미 보냈으니 0번', await fireAt(Date.UTC(2026, 8, 7, 23, 56)), 0);
check('21:55 KST(UTC 12:55) → fetch-data 1번', await fireAt(Date.UTC(2026, 8, 8, 12, 55)), 1);
check('토 08:55 KST(금 UTC 23:55) → 0번', await fireAt(Date.UTC(2026, 8, 11, 23, 55)), 0);

const alertsAt = async (ms) => { posts.length = 0; const w = []; await worker.scheduled({ cron: '* * * * *', scheduledTime: ms }, { GH_DISPATCH_TOKEN: 't' }, { waitUntil: (p) => w.push(p) }); await Promise.all(w); return posts.filter((e) => e === 'alerts-cron').length; };
check('평일 장외 KST 17:00(UTC 08:00) → alerts-cron 1번', await alertsAt(Date.UTC(2026, 8, 8, 8, 0)), 1);
check('평일 장외 KST 17:03 → alerts-cron 0번', await alertsAt(Date.UTC(2026, 8, 8, 8, 3)), 0);
check('토 KST 11:10 → alerts-cron 1번', await alertsAt(Date.UTC(2026, 8, 12, 2, 10)), 1);
check('KR 휴장일 10/5 KST 11:05 → alerts-cron 1번', await alertsAt(Date.UTC(2026, 9, 5, 2, 5)), 1);
check('장중 KST 11:03 → alerts-cron 1번(매분 그대로)', await alertsAt(Date.UTC(2026, 8, 8, 2, 3)), 1);

check('발표 깨움 payload = 풀 런 + macro release', JSON.stringify(RELEASE_WAKE_PAYLOAD), '{"mode":"full","macro":"release"}');

// 풀 런 중복 방지(_fullRecent) — 동시성 대기 중인 '[full]' 런은 상태가 pending 이다. 그것을 못 보면 :08 틱(다른 isolate)이
//   또 깨워 대기 런이 교체 취소된다(「Canceled by higher priority waiting request」, 12-06~12-12 취소 6건 중 5건).
{
  const fullPosts = [];
  const asked = [];
  const runsBy = (status) => (status === 'pending'
    ? [{ event: 'repository_dispatch', display_title: 'fetch-data [full] full', created_at: new Date().toISOString() }] : []);
  globalThis.fetch = async (url, init = {}) => {
    if (init.method === 'POST') {
      const b = JSON.parse(init.body);
      if (b.event_type === 'fetch-data' && b.client_payload && b.client_payload.mode) fullPosts.push(b.client_payload.mode);
      return new Response(null, { status: 204 });
    }
    const st = new URL(String(url)).searchParams.get('status');
    const ua = (init.headers && init.headers['User-Agent']) || '';
    if (st && String(url).includes('/fetch-data.yml/') && ua === 'ecom-fetch-cron') asked.push(st);
    const runs = runsBy(st);
    return new Response(JSON.stringify({ workflow_runs: runs, total_count: runs.length }), { status: 200 });
  };
  const fullAt = async (ms) => { fullPosts.length = 0; const w = []; await worker.scheduled({ cron: '* * * * *', scheduledTime: ms }, { GH_DISPATCH_TOKEN: 't' }, { waitUntil: (p) => w.push(p) }); await Promise.all(w); return fullPosts.length; };
  check('대기(pending) 풀 런 있음 · 수 03:07 UTC → 풀 런 안 깨움', await fullAt(Date.UTC(2026, 8, 9, 3, 7)), 0);
  check('fetch-data 중복 검사(ecom-fetch-cron)가 pending 상태를 묻는다', asked.includes('pending'), true);
  globalThis.fetch = async (url, init = {}) => {
    if (init.method === 'POST') {
      const b = JSON.parse(init.body);
      if (b.event_type === 'fetch-data' && b.client_payload && b.client_payload.mode) fullPosts.push(b.client_payload.mode);
      return new Response(null, { status: 204 });
    }
    return new Response(JSON.stringify({ workflow_runs: [], total_count: 0 }), { status: 200 });
  };
  check('대조: 아무 런도 없음 · 수 04:07 UTC → 풀 런 1번', await fullAt(Date.UTC(2026, 8, 9, 4, 7)), 1);

  // 이 저장소가 스스로 돌린 런만 센다 — 바깥 PR(포크) 런은 이름이 무엇이든 세지 않는다.
  const own = '0101-commits/economic-site';
  let run = null, status = 'completed';
  globalThis.fetch = async (url, init = {}) => {
    if (init.method === 'POST') {
      const b = JSON.parse(init.body);
      posts.push(b.event_type);
      if (b.event_type === 'fetch-data' && b.client_payload && b.client_payload.mode) fullPosts.push(b.client_payload.mode);
      return new Response(null, { status: 204 });
    }
    const runs = new URL(String(url)).searchParams.get('status') === status ? [{ created_at: new Date().toISOString(), display_title: 'fetch-data [full] full', ...run }] : [];
    return new Response(JSON.stringify({ workflow_runs: runs, total_count: runs.length }), { status: 200 });
  };
  let h = 5;   // 같은 시각 칸은 한 isolate 에서 한 번만 깨우므로 시각을 옮겨 가며 본다
  const nextFull = () => fullAt(Date.UTC(2026, 8, 9, h++, 7));
  run = { event: 'pull_request', head_repository: { full_name: 'someone/economic-site' } };
  check('바깥 PR 런은 이름이 무엇이든 안 센다 → 풀 런은 깨운다', await nextFull(), 1);
  run = { event: 'pull_request', head_repository: { full_name: own } };
  check('이 저장소의 PR 시험 런도 풀 런이 아니다', await nextFull(), 1);
  run = { event: 'workflow_dispatch', head_repository: null };
  check('지워진 포크(head_repository null) → 안 센다', await nextFull(), 1);
  for (const event of ['schedule', 'repository_dispatch', 'workflow_dispatch', 'push', 'workflow_run']) {
    run = { event, head_repository: { full_name: own } };
    check(`이 저장소 런(${event})은 그대로 센다 → 안 깨움`, await nextFull(), 0);
  }
  status = 'queued';
  run = { event: 'pull_request', head_repository: { full_name: 'someone/economic-site' } };
  check('바깥 PR 의 대기 런 → 알림은 그대로 깨운다', await (async () => { posts.length = 0; await fullAt(Date.UTC(2026, 8, 8, 2, 4)); return posts.filter(e => e === 'alerts-cron').length; })(), 1);
  run = { event: 'repository_dispatch', head_repository: { full_name: own } };
  check('이 저장소의 대기 런 → 알림을 겹쳐 깨우지 않는다', await (async () => { posts.length = 0; await fullAt(Date.UTC(2026, 8, 8, 2, 5)); return posts.filter(e => e === 'alerts-cron').length; })(), 0);
}

console.log(fails ? `실패 ${fails}건` : '실패 0건');
process.exit(fails ? 1 : 0);
