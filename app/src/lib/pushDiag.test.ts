// 자가검사: npm test --prefix app — 폰 알림 점검 한 줄(push.ts pushDiagText · browserName).
// 2026-12-12 갤럭시: 브라우저는 「받을 수 없는 브라우저」, 홈 화면 앱은 스위치가 안 켜짐 — 캡처 한 장으로 어느 조건이 빠졌는지 가르려고 둔 줄.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { browserName, pushBlock, pushBlockKind, pushDiagText, type PushDiag } from './push.ts'

const UA = {
  samsung: 'Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) SamsungBrowser/28.0 Chrome/130.0.0.0 Mobile Safari/537.36',
  chromeAndroid: 'Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36',
  kakao: 'Mozilla/5.0 (Linux; Android 14; SM-S918N Build/UP1A.231005.007; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/131.0.6778.39 Mobile Safari/537.36;KAKAOTALK 2410870',
  naver: 'Mozilla/5.0 (Linux; Android 14; SM-S918N Build/UP1A.231005.007; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/131.0.6778.39 Mobile Safari/537.36 NAVER(inapp; search; 2000; 12.10.3)',
  webview: 'Mozilla/5.0 (Linux; Android 14; SM-S918N Build/UP1A.231005.007; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/131.0.6778.39 Mobile Safari/537.36',
  iphone: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1',
  edge: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0',
}

test('브라우저 이름: 앱 안 브라우저를 먼저 가르고, 삼성 인터넷은 크롬보다 먼저 본다', () => {
  assert.equal(browserName(UA.samsung), '삼성 인터넷 28.0')
  assert.equal(browserName(UA.chromeAndroid), '크롬 131')
  assert.equal(browserName(UA.kakao), '카카오톡 안 브라우저')
  assert.equal(browserName(UA.naver), '네이버 앱 안 브라우저')
  assert.equal(browserName(UA.webview), '앱 안 브라우저')
  assert.equal(browserName(UA.iphone), '사파리 18.1')
  assert.equal(browserName(UA.edge), '엣지 131')
  assert.equal(browserName(''), '알 수 없는 브라우저')
})

const base: PushDiag = { ua: UA.samsung, secure: true, sw: true, pm: false, notif: true, standalone: false, perm: 'default', host: 'ecom-terminal.pages.dev' }

test('점검 줄: 셋을 따로 적고 허락 상태 · 주소까지 한 줄', () => {
  assert.equal(pushDiagText(base), '삼성 인터넷 28.0 · 브라우저 창 · 알림 준비 ○ · 알림 등록 × · 알림 표시 ○ · 권한 묻기 전 · ecom-terminal.pages.dev')
  assert.equal(
    pushDiagText({ ...base, ua: UA.chromeAndroid, pm: true, standalone: true, perm: 'denied' }),
    '크롬 131 · 홈 화면 앱 · 알림 준비 ○ · 알림 등록 ○ · 알림 표시 ○ · 권한 차단됨 · ecom-terminal.pages.dev')
})

test('점검 줄: 보안 연결이 아니면 적고, 알림 표시가 없으면 허락은 「—」', () => {
  const t = pushDiagText({ ...base, secure: false, sw: false, notif: false, perm: null, host: '' })
  assert.equal(t, '삼성 인터넷 28.0 · 브라우저 창 · 보안 연결 아님 · 알림 준비 × · 알림 등록 × · 알림 표시 × · 권한 —')
})

// 2026-12-13 멤버 캡처 두 장 — ① 카카오톡 안 브라우저(알림 등록 × · 표시 ×), ② 삼성 인터넷 31 홈 화면 앱(셋 다 ○ · 권한 묻기 전,
// 스위치가 흐린 채 멈춤). ②는 삼성 인터넷이 설치한 앱에서 허락 요청이 끝나지 않고, 허락해도 알림이 표시되지 않는 삼성 쪽 결함이다
// (SamsungInternet/support #123, 2026-11-21 댓글 「requestPermission() inside the installed app never resolves」 · 삼성 인터넷 31).
// 둘 다 스위치 대신 옮겨 갈 곳을 버튼으로 준다.
const HREF = 'https://ecom-terminal.pages.dev/#/settings'
const ok: PushDiag = { ...base, ua: UA.samsung.replace('SamsungBrowser/28.0', 'SamsungBrowser/31.0'), pm: true, standalone: true }
const UA_KAKAO_IOS = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/22B83 KAKAOTALK 10.9.0'
const CHROME_INTENT = 'intent://ecom-terminal.pages.dev/#/settings#Intent;scheme=https;package=com.android.chrome;S.browser_fallback_url=' + encodeURIComponent(HREF) + ';end'

test('막힘: 삼성 인터넷으로 홈 화면에 추가한 앱은 스위치 대신 크롬으로 연다', () => {
  assert.equal(pushBlockKind(ok), 'samsungApp')
  const b = pushBlock(ok, HREF)
  assert.ok(b && /삼성 인터넷/.test(b.text) && /크롬/.test(b.text) && /앱키/.test(b.text), String(b?.text))
  assert.deepEqual(b?.open, { label: '크롬으로 열기', href: CHROME_INTENT })
})

test('막힘: 삼성 인터넷 일반 창 · 크롬 · 아이폰 홈 화면 앱은 막지 않는다(스위치를 보인다)', () => {
  assert.equal(pushBlock({ ...ok, standalone: false }, HREF), null)
  assert.equal(pushBlock({ ...ok, ua: UA.chromeAndroid }, HREF), null)
  assert.equal(pushBlock({ ...ok, ua: UA.iphone }, HREF), null)
})

test('막힘: 카카오톡 안 브라우저는 기본 브라우저로 여는 버튼(안드로이드 · 아이폰 같은 주소)', () => {
  const kakao = { ...base, ua: UA.kakao, pm: false, notif: false, perm: null }
  assert.equal(pushBlockKind(kakao), 'kakao')
  const open = { label: '기본 브라우저로 열기', href: 'kakaotalk://web/openExternal?url=' + encodeURIComponent(HREF) }
  const a = pushBlock(kakao, HREF), i = pushBlock({ ...kakao, ua: UA_KAKAO_IOS }, HREF)
  assert.deepEqual(a?.open, open)
  assert.deepEqual(i?.open, open)
  assert.ok(a && /카카오톡/.test(a.text) && /다른 브라우저로 열기/.test(a.text), String(a?.text))
  assert.ok(i && /Safari/.test(i.text) && /홈 화면에 추가/.test(i.text), String(i?.text))
  // 알림 셋이 다 있다고 나와도(앞으로 카카오톡이 바뀌어도) 카카오톡 안에서는 켜지 않는다
  assert.equal(pushBlockKind({ ...kakao, pm: true, notif: true }), 'kakao')
})

test('막힘: 네이버 · 그 밖의 안드로이드 앱 안 브라우저는 크롬으로 연다', () => {
  for (const ua of [UA.naver, UA.webview]) {
    const b = pushBlock({ ...base, ua, pm: false, notif: false, perm: null }, HREF)
    assert.equal(pushBlockKind({ ...base, ua }), 'inapp')
    assert.ok(b && /앱 안 브라우저/.test(b.text), String(b?.text))
    assert.deepEqual(b?.open, { label: '크롬으로 열기', href: CHROME_INTENT })
  }
})

test('막힘: 알림을 못 받는 브라우저 — 아이폰 사파리 창은 홈 화면에 추가 안내(버튼 없음), 안드로이드는 크롬 버튼', () => {
  const ios = pushBlock({ ...base, ua: UA.iphone, sw: true, pm: false, notif: false, perm: null }, HREF)
  assert.equal(ios?.open, undefined)
  assert.ok(ios && /홈 화면에 추가/.test(ios.text), String(ios?.text))
  const android = pushBlock({ ...base, ua: UA.chromeAndroid, pm: false }, HREF)
  assert.equal(pushBlockKind({ ...base, ua: UA.chromeAndroid, pm: false }), 'unsupported')
  assert.deepEqual(android?.open, { label: '크롬으로 열기', href: CHROME_INTENT })
})
