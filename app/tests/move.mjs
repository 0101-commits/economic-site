// 화면 옮기기 시험: 한 번 연 앱 안에서 메뉴를 옮겨 다니며 「그리지 못했습니다」가 뜨는지 본다.
// 주소를 새로 여는 시험(tests/ui/sweep.mjs)으로는 못 잡는다. 같은 부품을 쓰는 화면끼리 옮길 때 훅 개수가 달라지면
// 그때만 깨진다(2026-12-28 국내 ↔ 일정 · 뉴스). 그래서 같은 부품을 쓰는 화면은 모든 순서로, 나머지는 국내에서 오가며 본다.
// 실행: node app/tests/move.mjs   (저장소 루트에서 npm ci, app 에서 npm ci 를 먼저. 크롬이 깔려 있어야 한다)
import { chromium } from 'playwright'
import { createServer } from 'vite'
import { fileURLToPath } from 'node:url'
import { BOTTOM_TABS, KR_MENU, TOP_TABS } from '../src/lib/nav.ts'
import { newCtx } from '../../tests/ui/_lib.mjs'

const root = fileURLToPath(new URL('..', import.meta.url))
const EXTRA = ['/market?a=fxrate&v=fx', '/market?a=fxrate&v=rates', '/market?a=commod', '/market?a=macro', '/market?a=realestate',
  '/i/kospi', '/i/usdkrw', '/i/cpi_kr_yoy', '/settings']
const all = [...new Set([...TOP_TABS, ...KR_MENU, ...BOTTOM_TABS].map(o => o.to).concat(EXTRA))]
const part = p => '/' + p.split('?')[0].split('/')[1]   // 같은 경로 = 같은 부품

/** 모든 순서쌍(a → b)을 한 번씩 지나는 길. */
function everyPair(list) {
  const left = new Map(list.map(a => [a, list.filter(b => b !== a)]))
  const stack = [list[0]], out = []
  while (stack.length) {
    const next = left.get(stack.at(-1)).pop()
    if (next) stack.push(next)
    else out.push(stack.pop())
  }
  return out.reverse()
}
const groups = Object.values(Object.groupBy(all, part))
const route = groups.filter(g => g.length > 1).flatMap(everyPair)
for (const [one, more] of groups) if (!more) route.push('/market', one)
route.push('/market')

const server = await createServer({ root, configFile: `${root}/vite.config.ts`, logLevel: 'silent', server: { host: '127.0.0.1', port: 5199 } })
await server.listen()
const base = server.resolvedUrls.local[0]
const browser = await chromium.launch({ channel: 'chrome' })
const bad = []
let moves = 0
for (const width of [1440, 390]) {
  const ctx = await newCtx(browser, width, 'light')   // 입장 키가 있는 기기처럼. 없으면 모든 주소가 입장 화면으로 간다
  const page = await ctx.newPage()
  // 바깥 요청은 막는다: 결과가 날마다 달라지지 않게. 계정 확인(/me)만 newCtx 의 가짜 답으로 넘긴다
  await page.route(u => u.hostname !== '127.0.0.1', r => (new URL(r.request().url()).pathname === '/me' ? r.fallback() : r.abort()))
  const open = async p => { await page.goto(`${base}#${p}`); await page.waitForSelector('main *', { state: 'attached', timeout: 30000 }); await page.waitForTimeout(300) }
  await open(route[0])
  for (let i = 1; i < route.length; i++) {
    const [from, to] = [route[i - 1], route[i]]
    if (from === to) continue
    await page.evaluate(p => { location.hash = p }, to)
    await page.waitForTimeout(80)
    moves++
    const now = await page.evaluate(() => ({ path: location.hash.slice(1).split('?')[0], broken: /그리지 못했습니다/.test(document.body.innerText) }))
    if (now.path !== to.split('?')[0]) throw new Error(`${to} 로 옮겼는데 ${now.path} 가 열림. 시험이 화면을 못 보고 있다`)
    if (now.broken) {
      bad.push(`${width}px ${from} → ${to}`)
      await page.goto('about:blank')
      await open(to)
    }
  }
  await ctx.close()
}
await browser.close()
await server.close()
console.log(`화면 ${all.length}곳, 옮기기 ${moves}번, 깨진 것 ${bad.length}번`)
for (const b of bad) console.log(`!! ${b}`)
process.exit(bad.length ? 1 : 0)
