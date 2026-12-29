// 화면 오류 알림 — 화면 이름 하나만 · 실제 주소에서만 · 같은 화면은 하루 한 번 (node --test).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { hashScreen, reportScreenError } from './screenError.ts'
import { WORKER } from './personal/remote.ts'

const SITE = 'ecom-terminal.pages.dev'
const fake = () => {
  const calls: [string, RequestInit][] = []
  return { calls, send: (async (u: string, o: RequestInit) => { calls.push([u, o]); return new Response(null, { status: 204 }) }) as unknown as typeof fetch }
}

test('hashScreen: 주소에서 화면만 남긴다 — 보기 · 지표 이름은 떼어 낸다', () => {
  assert.equal(hashScreen('#/market?a=kr&v=flow&m=all'), '/market?a=kr')
  assert.equal(hashScreen('#/market'), '/market?a=kr')
  assert.equal(hashScreen('#/i/005930?t=info'), '/i')
  assert.equal(hashScreen('#/my'), '/my')
  assert.equal(hashScreen(''), '/')
  assert.equal(hashScreen('#/members'), '그 밖')
})

test('reportScreenError: 화면 이름 말고는 아무것도 싣지 않는다', () => {
  const { calls, send } = fake()
  reportScreenError({ hostname: SITE, hash: '#/i/005930?t=info' }, send, '2026-12-29')
  assert.equal(calls.length, 1)
  const [url, o] = calls[0]
  assert.equal(url, `${WORKER}/screen-error`)
  assert.equal(o.method, 'POST')
  assert.equal(o.body, '{"s":"/i"}')
  assert.equal(o.credentials, 'omit')
  assert.equal(o.referrerPolicy, 'no-referrer')
})

test('reportScreenError: 같은 화면은 하루 한 번, 다른 화면과 다음 날은 다시', () => {
  const { calls, send } = fake()
  const at = (hash: string, day: string) => reportScreenError({ hostname: SITE, hash }, send, day)
  at('#/lens', '2026-12-30'); at('#/lens?v=x', '2026-12-30'); at('#/watch', '2026-12-30'); at('#/lens', '2026-12-31')
  assert.deepEqual(calls.map(c => c[1].body), ['{"s":"/lens"}', '{"s":"/watch"}', '{"s":"/lens"}'])
})

test('reportScreenError: 개발 · 시험 화면에서는 보내지 않고, 못 보내도 조용하다', async () => {
  const { calls, send } = fake()
  reportScreenError({ hostname: '127.0.0.1', hash: '#/' }, send, '2026-12-29')
  assert.equal(calls.length, 0)
  reportScreenError({ hostname: SITE, hash: '#/alerts' }, (() => Promise.reject(new Error('offline'))) as unknown as typeof fetch, '2026-12-29')
  reportScreenError({ hostname: SITE, hash: '#/discover' }, (() => { throw new Error('막힘') }) as unknown as typeof fetch, '2026-12-29')
  await new Promise(r => setTimeout(r, 0))   // 받지 않은 거절이 남으면 여기서 시험이 떨어진다
})

test('칸막이가 오류를 받으면 알리고, 앱 전체도 칸막이 안에 있다(머리나 탭이 깨져도 흰 화면으로 끝나지 않게)', () => {
  const read = (p: string) => readFileSync(new URL(p, import.meta.url), 'utf8')
  assert.match(read('../components/ui.tsx'), /componentDidCatch\(\) \{ countUse\('errors', this\.props\.where\); reportScreenError\(\) \}/)
  assert.match(read('../main.tsx'), /<Boundary screen where="[^"]+"><App \/><\/Boundary>/)
})
