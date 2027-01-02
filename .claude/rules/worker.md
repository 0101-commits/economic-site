---
paths:
  - "cloudflare-worker/**"
  - "cloudflare-pages/**"
  - "wrangler.jsonc"
  - "scripts/app_url.py"
  - "app/src/**/tabs*"
---

## Cloudflare Worker

Deployed from `cloudflare-worker/`. Acts as:
- **CORS proxy** for `ALLOWED_HOSTS` whitelist only (no open proxy)
- **POST /portfolio** — 관심종목과 알림 설정을 KV `portfolio:config` 에, 알림 조건을 `portfolio:alerts` 에 저장한다(requires SHA-256 sync key). 서버는 저장소에 쓰지 않는다: 매시 수집 작업이 `GET /portfolio`(머리 `X-Push-Read-Key`)로 받아 `alerts_config.json` 에 옮긴다(`scripts/pull_alerts_config.py`)
- **POST /ai** — proxies AI API calls with rate limiting
- **POST /kakao/token** — 카카오 발송 토큰(몇 시간짜리)을 발송 작업에 내준다. 머리 `X-Push-Write-Key`, 본문 `{rest, refresh}`(작업의 GitHub 비밀값). 갱신 토큰은 KV `kakao:token` 에만 있고 답과 기록에 싣지 않는다. 본문의 값이 지난번과 달라진 때(처음, 다시 로그인)만 그것부터 써 본다. 시험 `test_kakao.mjs`
- **POST /sync-key** — verifies or changes the sync key (KV `auth:syncKeyHash`). 검사만 = 헤더 `X-Sync-Key-Hash`, 본문에 `newKey` 없음 · 바꾸기 = 본문 `{currentKey, newKey}` 원문(`SHA-256(currentKey.trim())` 비교, 새 키 16자 이상 · 지금 키와 다름, 아니면 400 `weak_new_key`) · 옛 `newKeyHash` = 400 `use_new_key`(해시만으로 못 바꾸게). 키 바꾸기는 새 화면 설정 › 기기 연결에서만 — 옛 화면(`js/app2.js`)은 안내만 한다(보유를 새 열쇠로 다시 잠가야 해서)
- **GET /quotes?codes=** — 종목 시세 묶음(최대 30, 국내 `.KS`→`.KQ` 거래소 검사 · 미국 점→줄표, 코드별 60초 보관, `PROXY_LIMITER`). 새 화면 관심 칸 · 오른쪽 패널 · 검색 · 내 자산이 묶음에 없는 종목 값을 한 번에 받는다. 관심 목록은 저장하지 않는다
- **GET /flows?code=** — 종목별 투자자 매매동향(볼 때 조회, 종목 상세 「수급」 탭이 열릴 때만). 원천 = 네이버 증권 모바일 JSON `m.stock.naver.com/api/stock/{code}/trend`(무키 · 비공식 — 화면에 「비공식」 꼬리표, 단위 주, 60거래일, 장중 값 없음 — 12-04 19:15 실측 최신 = 전 거래일). 코드별 모듈 Map 보관(장중 10분 · 마지막 행이 마지막으로 닫힌 장이면 다음 개장까지 · 뒤처졌으면 30분, 원천 실패면 지난 보관본 `stale`). 앱 `lib/stockFlows.ts` 가 묶음 종목 칸(토스, 같은 날짜는 이것이 이김)과 합친다. 표시 전용 — 알림 D5 · 발견 「외국인, 기관 함께 산」은 묶음 종목만. 검사 `node cloudflare-worker/test_flows.mjs`
- **POST /screen-error · GET /screen-error** — 화면 오류 횟수(2026-12-29 사용자 결정: 화면 이름과 횟수만). 앱 칸막이(`ui.tsx Boundary`)가 오류를 받으면 `lib/screenError.ts` 가 화면 이름 하나를 보낸다(실제 주소에서만, 창마다 하루 한 번). 받는 이름은 `SCREEN_NAMES`(= `usage.ts SCREENS`, 시험이 대조)뿐, 세는 곳은 LiveHub(Durable Object) 저장 칸 `screrr` 하나이고 어제 · 오늘 것만 둔다. 화면마다 하루 5번까지만 적는다(알림은 「5번 이상」). KV 에 세지 말 것 — 지역마다 늦게 보여 상한이 맞지 않는다. `watchdog.py check_screen_errors` 가 30분마다 읽어 #시스템에 화면마다 하루 한 번 알린다. 못 읽으면 그 런을 한 번 실패로 남겨 다음 런이 그 사이를 이어 본다. 새 화면을 더하면 두 목록에 함께 적는다. 검사 `node cloudflare-worker/test_screen_error.mjs`
- **Cron triggers** → `ghDispatch(env, 이벤트, 내용)` 이 GitHub 작업을 깨운다. `GH_ACTIONS_TOKEN` 이 있으면 `START` 표의 작업 파일을 바로 부르고(`workflow_dispatch`, Actions 쓰기만), 없으면 앞 방식(`repository_dispatch`, 코드 쓰기 필요). 새 이벤트를 더하면 `START` 에도 적는다(`test_start.mjs` 가 빠진 것을 잡는다)
- **KR 휴장일은 `worker.js` `KR_HOLIDAYS`(KST 날짜)** — 이 날 KR 장중 창(UTC 00~06시)엔 alerts·fetch 를 매분 깨우지 않는다(2026-10-05 대체공휴일에 300런이 「휴장 추정」만 찍었다). 음력 명절·대체공휴일은 해마다 다음 해 목록을 미리 넣는다. 검사 `node cloudflare-worker/test_offhours_tick.mjs`.


## 멤버 · 입장 키 (2026-10-27 · 설계 `docs/superpowers/specs/2026-10-27-members-address-logo-design.md`)

- **사람 표(Worker KV)**: `user:<uid>`(사람 기록) · `ukey:<keyHash>`(키 해시 → uid) · `users:index`(명단) · `auth:migrated`(이전 끝 표시) · 사람별 `prefs:<uid>` · `push:<uid>` · `hold:<uid>`(+ `:prev:<KST 날짜>`) · `fired:<uid>`(받은 알림) · `aiq:<uid>`(멤버 AI 하루 30회) · `seen:<uid>`(마지막 접속).
- **해석기는 하나**: `_authUser`/`resolveUser` 만 키 → 사람을 푼다. 이전 전(`auth:migrated` 없음)은 legacy 모드 = 옛 단일 동기화 키가 곧 마스터. 이전 뒤 명단(`users:index`)이 없으면 닫힌 채 실패(503). 쓰기 경로는 `user:<uid>` 를 캐시 없이 다시 읽는다.
- **마스터(owner)** 는 기기 키 접미사 없이 옛 키 그대로, 멤버는 `base:<uid>`. 로그인 기록(사람 → 보유 재료 → 해시)은 `sync.remember` 한 곳에서 한 번에 적는다. 모든 탭은 브라우저가 기억한 로그인 하나를 따르고(`follow` — 사람이 바뀌면 화면을 새로 연다), 사람 기록의 표시 `k` 가 앱키 해시와 맞을 때만 서버와 맞춘다(`syncHash`). 사람별 자료는 `scoped.write` 로만 적는다(앞사람 화면은 저장하지 않는다). 지우고 나가던 중에 앱이 꺼졌으면 다음에 열 때 마저 지운다(표시 `econLeaving_v1`, `finishLeave`). 여러 탭 시험 = `app/src/lib/personal/tabs.test.ts`. PIN 초기화는 `wipeAllPeople`.
- **공개 파일 금지**: 멤버는 공개 파일에 절대 쓰지 않는다. `alerts_config.json` 은 마스터 전용 · 멤버의 내 조건 사건은 `events/` 에 남기지 않고 Worker `/fired`(헤더 `PUSH_WRITE_KEY`)로 보낸다. 멤버 상태 키는 HMAC(`uid:cond`, `ALERTS_STATE_SALT`) · 멤버 하루 상한 카운터는 `hmac(uid:@day)`. 멤버 종목 코드는 Actions 로그에 찍지 않는다(가림).
- **마스터 예비 키 · 마지막 복구**: `cloudflare-worker/README.md`.
- **새 주소**: `https://ecom-terminal.pages.dev` = Cloudflare Pages `cloudflare-pages/_worker.js` 가 GitHub Pages 를 대신 받아 보여 준다(올리는 법 `cloudflare-pages/README.md`). 링크는 전부 `scripts/app_url.py` 한 곳(기본값 새 주소)에서 만들고 워크플로에 주소를 박지 않는다. 옛 주소 화면은 앱 `MovedBanner` 가 안내한다.
