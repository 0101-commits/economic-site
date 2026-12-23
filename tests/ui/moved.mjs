// 옛 주소 이동(app/public/moved.js) 시험 — 두 주소를 브라우저 안에서 가짜로 세우고 배포되는 머리(index.html, 빌드한 app/dist/index.html — CSP 포함)로 연다.
//   npm run build --prefix app && node tests/ui/moved.mjs        (playwright 가 다른 곳에 있으면 PLAYWRIGHT=<폴더>)
import assert from 'node:assert/strict'
import crypto from 'node:crypto'
import fs from 'node:fs'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', '..')
const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT || 'playwright')
const OLD = 'https://0101-commits.github.io', NEW = 'https://ecom-terminal.pages.dev'
const read = f => fs.readFileSync(path.join(ROOT, f), 'utf8')
const HEX = 'a'.repeat(64)
const FILES = { '/economic-site/': 'app/dist/index.html', '/economic-site/next/': 'app/dist/index.html', '/economic-site/legacy.html': 'app/dist/legacy.html', '/economic-site/moved.js': 'app/dist/moved.js', '/economic-site/next/moved.js': 'app/dist/moved.js' }

const browser = await chromium.launch({ channel: process.env.CHANNEL || undefined })
async function device(seed, files = 0) {
  const ctx = await browser.newContext({ acceptDownloads: true, viewport: { width: 390, height: 800 } })
  await ctx.route('**/*', r => {
    const u = new URL(r.request().url())
    if (u.origin === NEW) return r.fulfill({ contentType: 'text/html', body: '<title>새 주소</title>' })
    if (u.origin === OLD && FILES[u.pathname]) return r.fulfill({ contentType: u.pathname.endsWith('.js') ? 'text/javascript' : 'text/html; charset=utf-8', body: read(FILES[u.pathname]) })
    if (u.origin === OLD && u.pathname === '/menu/') return r.fulfill({ contentType: 'text/html', body: '<title>다른 앱</title>' })
    // 화면 코드 — 돌면 흔적이 남는다(브라우저가 미리 받기만 하는 것은 괜찮다)
    return r.fulfill({ contentType: 'text/javascript', headers: { 'access-control-allow-origin': '*' }, body: "localStorage.setItem('ran', '1')" })
  })
  const page = await ctx.newPage()
  await page.goto(OLD + '/menu/')
  await page.evaluate(async ([s, n]) => {
    for (const [k, v] of Object.entries(s)) localStorage.setItem(k, typeof v === 'string' ? v : JSON.stringify(v))
    if (n) await new Promise(ok => {
      const q = indexedDB.open('econStudyDB', 1)
      q.onupgradeneeded = () => q.result.createObjectStore('files', { keyPath: 'fid' })
      q.onsuccess = () => { const t = q.result.transaction('files', 'readwrite'); t.objectStore('files').put({ fid: 'f1', name: '회의 녹음.m4a', blob: new Blob(['소리']) }); t.oncomplete = () => { q.result.close(); ok() } }
    })
  }, [{ 'matpin-visits': '[1]', hrRadarReadJobs: '[2]', ...seed }, files])
  const left = async () => {
    await page.goto(OLD + '/menu/')
    return page.evaluate(async () => ({ keys: Object.keys(localStorage).sort(), dbs: (await indexedDB.databases()).map(d => d.name) }))
  }
  return { ctx, page, left }
}
const OTHERS = { keys: ['hrRadarReadJobs', 'matpin-visits'], dbs: [] }
const PF = { items: [{ code: '005930', qty: 1 }], alerts: [] }

// 1. 넣은 자료가 없는 기기 — 바로 옮기고 ecom 항목만 지운다. 화면 코드는 돌지 않는다(OTHERS 에 ran 이 없다)
for (const [from, to] of [['/economic-site/#/market?a=kr', '/#/market?a=kr'], ['/economic-site/next/#/my', '/next/#/my'], ['/economic-site/legacy.html?p=macro', '/legacy.html?p=macro']]) {
  const d = await device({ econSyncHashKeep_v1: HEX, econHoldKey_v1: HEX, econMe_v1: { uid: 'u1' }, econLockPin_v2: { salt: 'aa', iter: 1, hash: 'x' }, portfolioV1: { groups: [{ id: 'g_default' }], items: [], alerts: [] }, econPrefsV1: { v: 2, alerts: [], settings: { a: 1 } }, pfLedgerV1: [], econ_notes: '[]', realtimeBoost: '1' })
  await d.page.goto(OLD + from, { waitUntil: 'commit' }).catch(() => {})
  await d.page.waitForURL(NEW + to)
  assert.deepEqual(await d.left(), OTHERS)
  await d.ctx.close()
}

// 2. 로그인한 기기에 자료 + PIN — 로그인 재료는 바로 지우고, PIN 이 맞아야 내려받고, 눌러야 옮긴다
{
  const salt = crypto.randomBytes(16)
  const pin = { salt: salt.toString('hex'), iter: 1000, hash: crypto.pbkdf2Sync('123456', salt, 1000, 32, 'sha256').toString('hex') }
  const d = await device({ econSyncHashKeep_v1: HEX, econHoldKey_v1: HEX, pfSyncKey: 'k', econLockPin_v2: pin, portfolioV1: PF, 'pfLedgerV1:u1': [{ id: 'a', amt: 1 }], econ_watch_v1: ['005930'], econ_notes: [{ id: 'note_1', title: '제목' }] }, 1)
  await d.page.goto(OLD + '/economic-site/#/my', { waitUntil: 'commit' }).catch(() => {})
  await d.page.waitForSelector('#get:visible')
  assert.deepEqual(await d.page.evaluate(() => Object.keys(localStorage).filter(k => /Sync|HoldKey/.test(k))), [])
  if (process.env.SHOT) await d.page.screenshot({ path: path.join(process.env.SHOT, 'moved.png') })
  await d.page.fill('#pin', '000000')
  await d.page.click('#get')
  await d.page.waitForFunction(() => document.getElementById('s').textContent.includes('맞지 않습니다'))
  await d.page.fill('#pin', '123456')
  const [file] = await Promise.all([d.page.waitForEvent('download'), d.page.click('#get')])
  const got = JSON.parse(fs.readFileSync(await file.path(), 'utf8'))
  assert.equal(got.schema, 'econ-terminal-backup')
  assert.deepEqual(Object.keys(got.data).sort(), ['econ_notes', 'econ_watch_v1', 'pfLedgerV1:u1', 'portfolioV1'])
  await d.page.waitForSelector('#files a')
  const [rec] = await Promise.all([d.page.waitForEvent('download'), d.page.click('#files a')])
  assert.equal(fs.readFileSync(await rec.path(), 'utf8'), '소리')
  assert.ok(d.page.url().startsWith(OLD), '고르기 전에는 옮기지 않는다')
  if (process.env.SHOT) await d.page.screenshot({ path: path.join(process.env.SHOT, 'moved2.png') })
  await d.page.click('#go')
  await d.page.waitForURL(NEW + '/#/my')
  assert.deepEqual(await d.left(), OTHERS)
  await d.ctx.close()
}

// 3. 로그인하지 않은 기기의 보유 — 내려받지 않으면 두 번 눌러야 지운다. PIN 다섯 번 틀리면 기다린다
{
  const d = await device({ portfolioV1: PF, econLockPin_v2: { salt: 'aabb', iter: 1, hash: 'x' } })
  await d.page.goto(OLD + '/economic-site/', { waitUntil: 'commit' }).catch(() => {})
  await d.page.waitForSelector('#get:visible')
  for (let i = 0; i < 5; i++) { await d.page.fill('#pin', String(i)); await d.page.click('#get'); await d.page.waitForFunction(n => JSON.parse(localStorage.getItem('econLockFail_v1') || '{}').n === n, i + 1) }
  await d.page.click('#get')
  await d.page.waitForFunction(() => document.getElementById('s').textContent.includes('여러 번'))
  await d.page.click('#go')
  assert.equal((await d.page.evaluate(() => localStorage.getItem('portfolioV1'))) !== null, true)
  await d.page.click('#go')
  await d.page.waitForURL(NEW + '/')
  assert.deepEqual(await d.left(), OTHERS)
  await d.ctx.close()
}

// 4. 새 주소의 legacy.html — 옛 노트 · 스터디를 내려받게만 하고 아무것도 지우지 않는다. 로그인 재료는 파일에 넣지 않는다
{
  const d = await device({})
  await d.ctx.route(NEW + '/{legacy.html,moved.js}*', r => { const f = new URL(r.request().url()).pathname; return r.fulfill({ contentType: f.endsWith('.js') ? 'text/javascript' : 'text/html; charset=utf-8', body: read('app/dist' + f) }) })
  await d.page.goto(NEW + '/legacy.html?p=portfolio', { waitUntil: 'commit' }).catch(() => {})
  await d.page.waitForURL(NEW + '/?p=portfolio')                       // 남은 기록이 없으면 옛 링크는 새 화면으로
  await d.page.goto(NEW + '/legacy.html', { waitUntil: 'commit' }).catch(() => {})
  await d.page.waitForFunction(() => document.getElementById('m')?.textContent.includes('없습니다'))
  const seed = { econ_notes: '[{"id":1}]', portfolioV1: JSON.stringify(PF), econSyncHashKeep_v1: HEX, pfSyncKeyHash: HEX }
  await d.page.evaluate(s => Object.entries(s).forEach(([k, v]) => localStorage.setItem(k, v)), seed)
  await d.page.goto(NEW + '/legacy.html?p=study', { waitUntil: 'commit' }).catch(() => {})
  await d.page.waitForSelector('#get:visible')
  if (process.env.SHOT) await d.page.screenshot({ path: path.join(process.env.SHOT, 'closed.png') })
  const [file] = await Promise.all([d.page.waitForEvent('download'), d.page.click('#get')])
  assert.deepEqual(Object.keys(JSON.parse(fs.readFileSync(await file.path(), 'utf8')).data).sort(), ['econ_notes', 'portfolioV1'])
  await d.page.click('#go')
  await d.page.waitForURL(NEW + '/?p=study')
  assert.deepEqual(await d.page.evaluate(() => Object.keys(localStorage).sort()), Object.keys(seed).sort())
  await d.ctx.close()
}
await browser.close()
console.log('moved ok')
