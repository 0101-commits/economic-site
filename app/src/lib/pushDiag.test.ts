// 자가검사: npm test --prefix app — 폰 알림 점검 한 줄(push.ts pushDiagText · browserName).
// 2026-12-12 갤럭시: 브라우저는 「받을 수 없는 브라우저」, 홈 화면 앱은 스위치가 안 켜짐 — 캡처 한 장으로 어느 조건이 빠졌는지 가르려고 둔 줄.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { browserName, pushDiagText, type PushDiag } from './push.ts'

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
  assert.equal(pushDiagText(base), '삼성 인터넷 28.0 · 브라우저 창 · 알림 준비 ○ · 알림 등록 × · 알림 표시 ○ · 허락 묻기 전 · ecom-terminal.pages.dev')
  assert.equal(
    pushDiagText({ ...base, ua: UA.chromeAndroid, pm: true, standalone: true, perm: 'denied' }),
    '크롬 131 · 홈 화면 앱 · 알림 준비 ○ · 알림 등록 ○ · 알림 표시 ○ · 허락 막힘 · ecom-terminal.pages.dev')
})

test('점검 줄: 보안 연결이 아니면 적고, 알림 표시가 없으면 허락은 「—」', () => {
  const t = pushDiagText({ ...base, secure: false, sw: false, notif: false, perm: null, host: '' })
  assert.equal(t, '삼성 인터넷 28.0 · 브라우저 창 · 보안 연결 아님 · 알림 준비 × · 알림 등록 × · 알림 표시 × · 허락 —')
})
