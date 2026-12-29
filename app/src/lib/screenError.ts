// 화면 오류 알림 — 칸막이(components/ui.tsx Boundary)가 오류를 받으면 화면 이름 하나만 Worker /screen-error 로 보낸다(사용자 결정 2026-12-29).
// 왜: 2026-12-28 PC 시장 화면이 비었는데 오류를 그 기기 안에서만 세어 아무도 몰랐다. 감시(scripts/watchdog.py)가 30분마다 읽어 알린다.
// 오류 내용 · 사람 · 기기 · 종목은 보내지 않는다. 같은 화면은 창마다 하루 한 번(고장 난 화면을 계속 다시 그려도 한 번).
// 실제 주소에서만 보낸다 — 시험과 개발 화면이 낸 오류가 알림으로 가지 않게(Worker 도 그 출처는 받지 않는다).
import { WORKER } from './personal/remote.ts'
import { localDay, screenKey } from './usage.ts'

const SITE = 'ecom-terminal.pages.dev'
const sent = new Set<string>()

/** 해시 주소(#/market?a=kr&v=flow) → 화면 열쇠(usage.ts screenKey). */
export function hashScreen(hash: string): string {
  const [path, query = ''] = hash.replace(/^#/, '').split('?')
  return screenKey(path || '/', query)
}

export function reportScreenError(at: { hostname: string; hash: string } = location, send: typeof fetch = fetch, day = localDay()): void {
  const s = hashScreen(at.hash), once = `${day} ${s}`
  if (at.hostname !== SITE || sent.has(once)) return
  sent.add(once)
  try {
    // 본문 형식을 적지 않는다(= text/plain) — 미리 묻는 요청(preflight) 없이 한 번에 간다
    send(`${WORKER}/screen-error`, { method: 'POST', body: JSON.stringify({ s }), keepalive: true, credentials: 'omit', referrerPolicy: 'no-referrer' }).catch(() => {})
  } catch { /* 못 보내면 이 기기의 사용 기록에만 남는다 */ }
}
