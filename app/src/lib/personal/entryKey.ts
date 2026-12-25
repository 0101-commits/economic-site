// 입장 키 정규화 — Worker(cloudflare-worker/users.js normalizeEntryKey)와 같은 규칙. 두 곳의 시험 행도 문자 그대로 같다.
// 공백 · 하이픈을 빼고 대문자로 바꿔 ECOM + 12자(헷갈리는 0 O 1 I L 제외)이면 ECOM-XXXX-XXXX-XXXX, 아니면 앞뒤 공백만 뺀 원문(옛 동기화 키).
// 이 파일은 타입 표기 외의 TypeScript 전용 문법을 쓰지 않는다(remote.ts · e2e.ts 가 가져다 쓴다).
const ALPHABET = '23456789ABCDEFGHJKMNPQRSTUVWXYZ'   // 31자 — Worker users.js ENTRY_ALPHABET 과 같다
const ENTRY_RE = new RegExp(`^ECOM[${ALPHABET}]{12}$`)

export function normalizeEntryKey(raw: string): string {
  const s = String(raw == null ? '' : raw)
  const squeezed = s.replace(/[\s-]+/g, '').toUpperCase()
  if (ENTRY_RE.test(squeezed)) return `ECOM-${squeezed.slice(4, 8)}-${squeezed.slice(8, 12)}-${squeezed.slice(12, 16)}`
  return s.trim()
}

/** 새로 정하는 앱키의 최소 길이(Worker NEW_KEY_MIN 과 같다). 이미 쓰는 앱키에는 대지 않는다. */
export const KEY_MIN = 16
/** 새 앱키로 써도 되는 길이인가 — 만들어 준 모양(ECOM-XXXX-XXXX-XXXX)은 19자라 늘 된다. */
export const strongEntryKey = (raw: string): boolean => normalizeEntryKey(raw).length >= KEY_MIN

/** 이 기기에서 만드는 새 앱키 — 발급 앱키와 같은 모양. 31로 나누어떨어지지 않는 끝 값(248~255)은 버려 글자마다 고르게 뽑는다. */
export function newEntryKey(): string {
  let c = ''
  while (c.length < 12) for (const b of crypto.getRandomValues(new Uint8Array(32))) if (b < 248 && c.length < 12) c += ALPHABET[b % 31]
  return `ECOM-${c.slice(0, 4)}-${c.slice(4, 8)}-${c.slice(8)}`
}
