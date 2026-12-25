// 웹 푸시 — 서비스 워커 등록 · 이 기기 구독 · 해제. 서버는 Worker /push/key · /push/subscribe, 발송은 scripts/send_push.py.
// 서비스 워커(public/sw.js)는 푸시 전용이고 캐시를 하지 않는다. 범위 = 이 앱 폴더(사이트 첫 주소, 옛 next/ 사본은 그 폴더).
// 동기화 키 해시는 여기 저장하지 않는다 — 부를 때마다 인자로 받은 함수(sync.ts 의 getKeyHash)에서 얻는다.

import { WORKER } from './personal/remote.ts'

// 이 기기 표시 둘(사람이 아니라 브라우저 하나에 하나 — 구독도 브라우저에 하나다).
//   WANT = 이 기기로 폰 알림을 받기로 함(스위치 켬 · 들어올 때 허락). 끄기 · 나가기 · 앱키 401 에서 지운다.
//   SYNCED = 서버가 이 기기 구독을 갖고 있다고 마지막으로 확인한 때(ms) · SYNCED_EP = 그때 올린 주소.
const WANT_KEY = 'econPushWant_v1', SYNCED_KEY = 'econPushSyncedAt_v1', SYNCED_EP_KEY = 'econPushSyncedEp_v1'
/** 앱을 열 때 서버 구독을 다시 올리는 간격 — 서버에서 빠진 구독을 이 시간 안에 되살린다. */
export const RESYNC_MS = 12 * 3600_000
/** 다시 올리다 실패하면 이만큼은 두드리지 않는다(/push/subscribe 는 /prefs · /snaps 와 IP 분당 60회를 나눠 쓴다 — Worker USER_LIMITER). */
export const RETRY_MS = 60_000
let triedAt = 0
/**
 * 브라우저가 답하지 않는 단계의 기다림 상한(ms). 넘으면 그 단계 안내로 던진다 — 상한이 없던 때 허락 창 · 알림 준비(서비스 워커) ·
 * 푸시 등록 중 하나가 영영 끝나지 않으면 스위치가 흐린 채 멈추고 아무 말도 없었다(2026-12-11 멤버 폰 「ON 이 안 켜짐」).
 * 안내 문구가 단계마다 달라 화면 캡처 한 장으로 어느 단계에서 멈췄는지 안다. 허락 창은 사람이 고르는 시간이라 길게 둔다.
 */
export const WAIT_MS = { ask: 60_000, sw: 15_000, sub: 20_000, drop: 5_000 }
export const STEP_MSG = {
  ask: '알림 허용 창이 뜨지 않았습니다. 브라우저 사이트 설정에서 알림을 「허용」으로 바꾼 뒤 다시 켜 주세요.',
  sw: '폰 알림 준비가 끝나지 않았습니다. 앱을 완전히 닫았다가 다시 연 뒤 켜 주세요.',
  sub: '이 브라우저가 폰 알림 등록에 답하지 않았습니다. 브라우저를 최신판으로 올린 뒤 다시 켜 주세요.',
  drop: '이 브라우저가 폰 알림 끊기에 답하지 않았습니다. 앱을 완전히 닫았다가 다시 연 뒤 꺼 주세요.',
}
function within<T>(p: Promise<T>, ms: number, msg: string): Promise<T> {
  let t: ReturnType<typeof setTimeout> | undefined
  const late = new Promise<never>((_, rej) => { t = setTimeout(() => rej(new Error(msg)), ms) })
  return Promise.race([p, late]).finally(() => clearTimeout(t))
}
const ls = {
  get: (k: string) => { try { return localStorage.getItem(k) } catch { return null } },
  set: (k: string, v: string) => { try { localStorage.setItem(k, v) } catch { /* 막힌 저장소 — 다음 열기에 다시 */ } },
  del: (k: string) => { try { localStorage.removeItem(k) } catch { /* 같음 */ } },
}
function unsynced() { ls.del(SYNCED_KEY); ls.del(SYNCED_EP_KEY) }
function forget() { ls.del(WANT_KEY); unsynced() }
/** 서버가 이 기기 구독을 지운 줄 아는 때(이용 정지 해제 · 앱키 바꿈): 올린 기록을 지워 다음 ensurePush 가 RESYNC_MS 를 기다리지 않게 한다. */
export function resyncPush() { unsynced() }
/** 시험 전용 — 모듈 안 시각을 비운다. */
export function _resetPushForTest() { triedAt = 0 }

/** 동기화 키의 SHA-256 hex. 키가 없으면 null. */
export type GetKeyHash = () => Promise<string | null> | string | null

export const pushSupported = () =>
  typeof navigator !== 'undefined' && 'serviceWorker' in navigator && typeof window !== 'undefined' &&
  'PushManager' in window && typeof Notification !== 'undefined'

/** 폰 알림 점검 줄의 재료 — 브라우저가 가진 것을 따로따로 본다(pushSupported 는 셋을 한데 묶어 어느 것이 빠졌는지 안 보인다). */
export type PushDiag = {
  ua: string; secure: boolean; sw: boolean; pm: boolean; notif: boolean
  standalone: boolean; perm: string | null; host: string
}

/** 지금 브라우저에서 점검 재료를 읽는다. 상태를 바꾸지 않는다(허락을 묻지도 등록하지도 않는다). */
export function readPushDiag(): PushDiag {
  const w = typeof window !== 'undefined' ? window : undefined
  const nav = typeof navigator !== 'undefined' ? navigator : undefined
  let standalone = false
  try { standalone = !!w?.matchMedia?.('(display-mode: standalone)').matches || (nav as { standalone?: boolean } | undefined)?.standalone === true } catch { /* 못 읽으면 아님 */ }
  let perm: string | null = null
  try { perm = typeof Notification !== 'undefined' ? Notification.permission : null } catch { /* 같음 */ }
  return {
    ua: nav?.userAgent ?? '', secure: w?.isSecureContext !== false,
    sw: !!nav && 'serviceWorker' in nav, pm: !!w && 'PushManager' in w, notif: typeof Notification !== 'undefined',
    standalone, perm, host: w?.location?.host ?? '',
  }
}

/** 브라우저 이름과 큰 판 번호. 앱 안 브라우저(카카오톡 · 네이버 · 그 밖의 앱 화면)를 먼저 가른다 — 거기서는 폰 알림이 안 된다. */
export function browserName(ua: string): string {
  const v = (re: RegExp) => ua.match(re)?.[1]
  if (/KAKAOTALK/i.test(ua)) return '카카오톡 안 브라우저'
  if (/NAVER\(inapp/i.test(ua)) return '네이버 앱 안 브라우저'
  const sam = v(/SamsungBrowser\/(\d+(?:\.\d+)?)/)
  if (sam) return `삼성 인터넷 ${sam}`
  if (/; wv\)/.test(ua)) return '앱 안 브라우저'
  const edge = v(/Edg(?:A|iOS)?\/(\d+)/)
  if (edge) return `엣지 ${edge}`
  const chrome = v(/(?:CriOS|Chrome)\/(\d+)/)
  if (chrome) return `크롬 ${chrome}`
  const fx = v(/(?:FxiOS|Firefox)\/(\d+)/)
  if (fx) return `파이어폭스 ${fx}`
  if (/Safari\//.test(ua)) { const s = v(/Version\/(\d+(?:\.\d+)?)/); return s ? `사파리 ${s}` : '사파리' }
  return '알 수 없는 브라우저'
}

const PERM_WORD: Record<string, string> = { granted: '허용됨', denied: '차단됨', default: '묻기 전' }

/**
 * 폰 알림 점검 한 줄 — 화면 캡처 한 장으로 어느 조건에서 막혔는지 가른다(2026-12-12 갤럭시: 브라우저는 「받을 수 없는 브라우저」,
 * 홈 화면 앱은 스위치가 안 켜짐). 알림 준비 = serviceWorker · 알림 등록 = PushManager · 알림 표시 = Notification(STEP_MSG 와 같은 이름).
 */
export function pushDiagText(d: PushDiag): string {
  const yn = (b: boolean) => (b ? '○' : '×')
  return [
    browserName(d.ua),
    d.standalone ? '홈 화면 앱' : '브라우저 창',
    ...(d.secure ? [] : ['보안 연결 아님']),
    `알림 준비 ${yn(d.sw)}`, `알림 등록 ${yn(d.pm)}`, `알림 표시 ${yn(d.notif)}`,
    `권한 ${d.perm === null ? '—' : PERM_WORD[d.perm] ?? d.perm}`,
    d.host,
  ].filter(Boolean).join(' · ')
}

/**
 * 이 브라우저에서 폰 알림을 켤 수 없는 이유. null = 켤 수 있다(스위치를 보인다).
 *   kakao · inapp = 앱 안 브라우저(카카오톡 · 네이버 · 그 밖의 안드로이드 앱 화면) — 알림 등록 · 표시가 없다(2026-12-13 멤버 캡처 ①).
 *   samsungApp = 삼성 인터넷으로 「홈 화면에 추가」한 앱 — 알림 셋이 다 있다고 나오지만 허락 요청이 끝나지 않아 스위치가 흐린 채 멈추고,
 *     허락해도 알림이 표시되지 않는다(삼성 쪽 결함: SamsungInternet/support #123, 2026-11-21 댓글 · 삼성 인터넷 31, 같은 사이트를 크롬으로
 *     설치한 앱 · 삼성 인터넷 일반 창은 된다). 2026-12-13 멤버 캡처 ②가 그대로였다 — 삼성 인터넷 31 · 홈 화면 앱 · ○○○ · 허락 묻기 전.
 *   unsupported = 셋 중 하나가 없다(아이폰 사파리 창 등).
 */
export type PushBlockKind = 'kakao' | 'inapp' | 'samsungApp' | 'unsupported'
export function pushBlockKind(d: PushDiag): PushBlockKind | null {
  if (/KAKAOTALK/i.test(d.ua)) return 'kakao'
  if (/NAVER\(inapp|; wv\)/i.test(d.ua)) return 'inapp'
  if (d.standalone && /Android/i.test(d.ua) && /SamsungBrowser\//.test(d.ua)) return 'samsungApp'
  return d.sw && d.pm && d.notif ? null : 'unsupported'
}

/** 안드로이드에서 지금 주소를 크롬으로 연다(크롬이 없으면 같은 주소를 기본 브라우저로). 주소의 # 뒤(화면 위치)는 그대로 간다. */
export const chromeIntent = (href: string) =>
  `intent://${href.replace(/^https?:\/\//, '')}#Intent;scheme=https;package=com.android.chrome;S.browser_fallback_url=${encodeURIComponent(href)};end`

export type PushBlock = { text: string; open?: { label: string; href: string } }
const IOS_HOME = '아이폰은 Safari 공유 메뉴의 「홈 화면에 추가」로 연 앱에서만 켤 수 있습니다.'
const AGAIN = '크롬에서는 앱키로 한 번 더 로그인해야 합니다.'

/** 스위치 대신 적을 안내와 옮겨 갈 버튼. null = 켤 수 있다. href = 지금 주소(옮겨 가서도 같은 화면이 열린다). */
export function pushBlock(d: PushDiag, href: string): PushBlock | null {
  const kind = pushBlockKind(d)
  if (!kind) return null
  const android = /Android/i.test(d.ua), ios = /iPhone|iPad|iPod/i.test(d.ua)
  const chrome = { label: '크롬으로 열기', href: chromeIntent(href) }
  if (kind === 'kakao') return {
    text: ios
      ? '카카오톡 안 브라우저에서는 폰 알림을 받을 수 없습니다. 아래 버튼으로 Safari에서 연 뒤 공유 메뉴의 「홈 화면에 추가」로 연 앱에서 켜 주세요.'
      : '카카오톡 안 브라우저에서는 폰 알림을 받을 수 없습니다. 아래 버튼으로 기본 브라우저에서 연 뒤 켜 주세요. 버튼이 안 되면 카카오톡 화면 메뉴(⋮)의 「다른 브라우저로 열기」를 누르세요.',
    open: { label: '기본 브라우저로 열기', href: 'kakaotalk://web/openExternal?url=' + encodeURIComponent(href) },
  }
  if (kind === 'samsungApp') return {
    text: `삼성 인터넷으로 홈 화면에 추가한 앱에서는 폰 알림이 오지 않습니다(삼성 인터넷 결함 — 허용 창이 뜨지 않음). 아래 버튼으로 크롬에서 연 뒤 크롬 메뉴의 「홈 화면에 추가」로 설치한 앱에서 켜 주세요. ${AGAIN}`,
    open: chrome,
  }
  if (kind === 'inapp') return android
    ? { text: `앱 안 브라우저에서는 폰 알림을 받을 수 없습니다. 아래 버튼으로 크롬에서 연 뒤 켜 주세요. ${AGAIN}`, open: chrome }
    : { text: `앱 안 브라우저에서는 폰 알림을 받을 수 없습니다. ${IOS_HOME}` }
  return android
    ? { text: `이 브라우저는 폰 알림을 받을 수 없습니다. 아래 버튼으로 크롬에서 연 뒤 켜 주세요. ${AGAIN}`, open: chrome }
    : { text: `이 브라우저는 폰 알림을 받을 수 없습니다. ${IOS_HOME}` }
}

/** 이 브라우저에서 폰 알림을 켜도 되는지 — 허락을 묻는 곳(들어오기 · 스위치 · 다시 올리기)은 모두 이것을 먼저 본다. */
export const pushUsable = () => pushSupported() && !pushBlockKind(readPushDiag())

/** 서비스 워커를 등록한다. 지원하지 않거나 실패하면 null. */
export async function registerSW(): Promise<ServiceWorkerRegistration | null> {
  if (!pushSupported()) return null
  try { return await navigator.serviceWorker.register(new URL('sw.js', document.baseURI)) } catch { return null }
}

/** 이 기기가 지금 구독 중인지(허락 + 구독 객체가 둘 다 있어야 참). */
export async function pushSubscribed(): Promise<boolean> {
  if (!pushSupported() || Notification.permission !== 'granted') return false
  const reg = await navigator.serviceWorker.getRegistration()
  return !!(await reg?.pushManager.getSubscription())
}

const MSG: Record<number, string> = {
  401: '앱키가 맞지 않습니다. 앱키로 다시 로그인해 주세요.',
  429: '요청이 많습니다. 잠시 뒤 다시 시도하세요.',
  503: '폰 알림이 아직 준비되지 않았습니다.',
}
async function call(method: string, path: string, hash: string | null, body?: unknown) {
  const headers: Record<string, string> = {}
  if (hash) headers['X-Sync-Key-Hash'] = hash
  if (body !== undefined) headers['content-type'] = 'application/json'
  // 15초 상한. 끊기는 화면을 새로 열거나 닫아도 끝까지 보낸다(keepalive) — 로그아웃하며 지우면 화면을 바로 새로 연다
  const r = await fetch(WORKER + path, { method, headers, cache: 'no-store', keepalive: method === 'DELETE', body: body === undefined ? undefined : JSON.stringify(body), signal: AbortSignal.timeout(15_000) })
  const j = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(MSG[r.status] ?? `폰 알림 설정을 처리하지 못했습니다(${r.status}).`)
  return j
}

const b64uToBytes = (s: string) => {
  const b = atob(s.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (s.length % 4)) % 4))
  return Uint8Array.from(b, c => c.charCodeAt(0))
}
const sameKey = (a: ArrayBuffer | null | undefined, b: Uint8Array) =>
  !!a && a.byteLength === b.length && new Uint8Array(a).every((x, i) => x === b[i])

/**
 * 이 기기를 구독해 서버에 저장한다. 실패하면 화면에 그대로 적을 우리말 메시지로 던진다.
 * 반환 = 올린 주소와, 서버가 그 주소를 이미 갖고 있었는지(known — 옛 Worker 는 안 줘서 undefined).
 */
export async function subscribePush(getKeyHash: GetKeyHash): Promise<{ endpoint: string; known?: boolean }> {
  if (!pushSupported()) throw new Error('이 브라우저는 폰 알림을 받을 수 없습니다.')
  // 허락을 묻기 전에 막힌 곳을 가른다 — 삼성 인터넷 홈 화면 앱은 묻는 순간 끝나지 않는다(pushBlockKind).
  const block = pushBlock(readPushDiag(), typeof location !== 'undefined' ? location.href : '')
  if (block) throw new Error(block.text)
  const hash = await getKeyHash()
  if (!hash) throw new Error('앱키로 먼저 로그인해 주세요.')
  const perm = Notification.permission === 'granted' ? 'granted' : await within(Notification.requestPermission(), WAIT_MS.ask, STEP_MSG.ask)
  if (perm !== 'granted') throw new Error('알림이 차단돼 있습니다. 브라우저 사이트 설정에서 허용으로 바꿔 주세요.')
  ls.set(WANT_KEY, '1')   // 켜려 한 때 남긴다 — 서버에 못 올려도(429 등) 다음 열기에 ensurePush 가 다시 올린다
  const reg0 = await within(registerSW(), WAIT_MS.sw, STEP_MSG.sw)
  if (!reg0) throw new Error('폰 알림을 켜지 못했습니다. 새로고침한 뒤 다시 켜 주세요.')
  // 이미 일하는 등록이면 그것으로 — ready 는 이 화면 주소를 덮는 등록이 일을 시작할 때까지 끝나지 않는다.
  const reg = reg0.active ? reg0 : await within(navigator.serviceWorker.ready, WAIT_MS.sw, STEP_MSG.sw)
  const { vapidPublicKey } = await call('GET', '/push/key', null)
  const key = b64uToBytes(String(vapidPublicKey || ''))
  let sub = await reg.pushManager.getSubscription()
  // 서버 공개키가 바뀌었으면 옛 구독으로는 발송이 403 이 된다 — 다시 구독한다.
  if (sub && !sameKey(sub.options.applicationServerKey, key)) { await sub.unsubscribe(); sub = null }
  sub ??= await within(reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key }).catch((e: unknown) => {
    console.warn('[push] 구독 실패', e)   // 브라우저 원문(영문)은 콘솔에만
    throw new Error('이 브라우저에서 폰 알림을 켜지 못했습니다. 시크릿 창이면 일반 창에서 여세요.')
  }), WAIT_MS.sub, STEP_MSG.sub)
  // 준비하는 사이 나갔거나 다른 사람이 들어왔으면 올리지 않는다 — 앞사람 알림이 이 브라우저로 계속 온다
  if ((await getKeyHash()) !== hash) throw new Error('앱키로 먼저 로그인해 주세요.')
  const j = await call('PUT', '/push/subscribe', hash, sub.toJSON())
  ls.set(SYNCED_KEY, String(Date.now())); ls.set(SYNCED_EP_KEY, sub.endpoint)
  return { endpoint: sub.endpoint, known: typeof j?.known === 'boolean' ? j.known : undefined }
}

/**
 * 앱을 열 때 · 돌아올 때: 이 기기 구독을 서버에 다시 올린다(올린 지 RESYNC_MS 안이면 건너뜀, 실패 뒤 RETRY_MS 는 쉰다).
 * 서버 구독은 화면 모르게 빠진다 — 들어올 때 요청이 몰려 429 로 못 올림(autoPush 는 조용히 넘어간다), 푸시 서비스가
 * 410 · 404 로 답해 발송기가 지움(/push/prune). 화면 스위치는 이 브라우저 구독만 보므로 켜짐으로 남고 알림은 영영 안 온다
 * (2026-12-11 실측: 멤버 4명 모두 서버 구독 0대).
 *   · 브라우저 구독이 있으면 다시 올린다(같은 주소는 서버가 바꿔 끼운다). 지난번에 올린 그 주소를 서버가 몰랐다고 답하면
 *     (known false · SYNCED_EP 와 같음) 발송기가 410 으로 지운 죽은 주소라 새로 구독해 올리고 옛 주소는 서버에서 지운다.
 *     올린 기록이 없는 주소(들어올 때 429 로 못 올림)는 살아 있으니 이번 PUT 으로 끝낸다 — 공연히 끊었다가 다음 PUT 이
 *     막히면 그 기기는 한동안 죽은 주소만 남는다.
 *   · 브라우저 구독이 없으면 켜 두기로 한 기기(WANT)만 새로 구독한다 — 스위치로 끈 기기 · 켠 적 없는 기기는 되켜지 않는다.
 * 허락이 granted 가 아니면 묻지도 올리지도 않는다. 반환 = 서버에 올렸는지. 서버 요청이 실패하면 던진다.
 */
export async function ensurePush(getKeyHash: GetKeyHash, now = Date.now()): Promise<boolean> {
  if (!pushUsable() || Notification.permission !== 'granted') return false
  if (now - triedAt < RETRY_MS || now - Number(ls.get(SYNCED_KEY) || 0) < RESYNC_MS) return false
  const hash = await getKeyHash()
  if (!hash) return false
  const reg = await navigator.serviceWorker.getRegistration()
  const old = (await reg?.pushManager.getSubscription()) ?? null
  if (!old && ls.get(WANT_KEY) !== '1') return false
  triedAt = now
  const lastEp = ls.get(SYNCED_EP_KEY)
  const r = await subscribePush(getKeyHash)
  if (!old || r.known !== false || (r.endpoint === old.endpoint && lastEp !== old.endpoint)) return true
  if (r.endpoint === old.endpoint) {
    // 올렸던 주소가 서버에서 지워졌다 — 새 주소를 받아 올린다(같은 주소면 다음 발송에서 또 410 으로 지워진다).
    // 끊기 전에 올린 기록을 지운다: 다음 PUT 이 막혀도 재시도(RETRY_MS 뒤)가 12시간을 기다리지 않고 새로 구독해 올린다.
    unsynced()
    const cur = await (await navigator.serviceWorker.getRegistration())?.pushManager.getSubscription()
    if (cur) await cur.unsubscribe()
    await subscribePush(getKeyHash)
  }
  await call('DELETE', '/push/subscribe', hash, { endpoint: old.endpoint }).catch(() => {})   // 못 지워도 발송기가 410 을 받고 정리한다
  return true
}

/** 받는 기기 수(이 동기화 키 공간의 구독 수, 서버 상한 5). 키가 없거나 못 읽으면 null. */
export async function pushCount(getKeyHash: GetKeyHash): Promise<number | null> {
  const hash = await getKeyHash()
  if (!hash) return null
  try { const j = await call('GET', '/push/subscribe', hash); return Number.isInteger(j?.count) ? j.count : null } catch { return null }
}

/**
 * 키가 더는 안 맞을 때(401 — 운영자 재발급 · 삭제) · 다른 사람이 이 브라우저로 들어올 때: 서버에 묻지 않고 이 브라우저의 구독만 끊는다(가능한 경우).
 * 서버 쪽 칸은 해시가 없어 지울 수 없지만, 재발급 · 삭제가 이미 지웠다(cloudflare-worker/users.js).
 */
export async function dropLocalPush(): Promise<void> {
  forget()
  if (!pushSupported()) return
  const off = async () => { await (await (await navigator.serviceWorker.getRegistration())?.pushManager.getSubscription())?.unsubscribe() }
  try { await within(off(), WAIT_MS.drop, '') } catch { /* 못 끊어도 그만 — 들어오기(account.signIn)가 이것을 기다리므로 상한을 둔다 */ }
}

/**
 * 이 기기 구독을 끊는다. 이 브라우저 것은 서버 답을 기다리지 않고 바로 끊는다 — 기다렸다 끊으면 로그아웃한 뒤 곧 들어온 다른 사람의 새 구독을 끊는다.
 * 서버에서 못 지워도 끊긴 주소는 발송기가 410 을 받고 정리한다.
 */
export async function unsubscribePush(getKeyHash: GetKeyHash): Promise<void> {
  forget()
  if (!pushSupported()) return
  const hash = await getKeyHash()
  const sub = await (await navigator.serviceWorker.getRegistration())?.pushManager.getSubscription()
  if (!sub) return
  const off = within(sub.unsubscribe(), WAIT_MS.drop, STEP_MSG.drop)
  if (hash) await Promise.allSettled([off, call('DELETE', '/push/subscribe', hash, { endpoint: sub.endpoint })])
  await off
}
