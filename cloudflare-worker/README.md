# 경제 대시보드 CORS 프록시 (Cloudflare Worker)

정적 사이트(GitHub Pages)의 브라우저에서 **실시간 금융 데이터**(네이버 주식 Top10,
Yahoo VIX/MOVE, Stooq 시계열, CNN 공포·탐욕, 환율, 뉴스)를 안정적으로 가져오기 위한
전용 CORS 프록시입니다. 추가로 **AI 시황 요약**(Claude) 중계 엔드포인트를 제공합니다.

## 🤖 AI 시황 요약 — `POST /ai`

대시보드의 "🤖 AI 요약 생성" 버튼을 누르면, 프론트엔드가 그 순간의 실시간 시장
스냅샷(JSON)을 `POST /ai` 로 보내고, Worker 가 LLM 으로 한국어 마켓 브리핑을 생성해 돌려줍니다.

엔진 우선순위 (위에서부터 자동 선택):

1. **🆓 Google Gemini (무료 API · 권장)** — `GEMINI_API_KEY` 시크릿이 있으면 최우선 사용.
   - 무료 키 발급: **https://aistudio.google.com/apikey** (Google AI Studio, 무료 등급 넉넉).
   - 키 설정:
     ```sh
     npx wrangler secret put GEMINI_API_KEY
     # 또는 Cloudflare 대시보드: Workers & Pages > ecom-dashboard-proxy > Settings > Variables and Secrets
     ```
   - 모델(고성능 최신 우선, 무료 한도/가용성 폴백): `gemini-2.5-pro` → `gemini-2.5-flash`
     → `gemini-2.0-flash` → `gemini-1.5-flash`. 2.5 Pro 무료 한도 초과(429) 시 자동으로 Flash 로 폴백.
     프론트가 `geminiModel` 로 강제 지정 가능. 키는 Worker 시크릿에만 보관(브라우저 비노출).
2. **Cloudflare Workers AI (무료 · 키 불필요)** — `wrangler.jsonc` 의 `"ai": { "binding": "AI" }` 가
   배포에 적용된 경우 사용. 무료 플랜 일 10,000 Neurons. 모델: `@cf/meta/llama-3.1-8b-instruct` 등.
3. **Anthropic Claude (선택)** — `ANTHROPIC_API_KEY` 시크릿이 있으면 사용(고품질).
4. **룰기반 요약 (API 없음)** — 위 모두 불가하면 `/ai` 가 503 을 반환하고, 프론트엔드가
   **브라우저 내 룰기반 요약**으로 폴백합니다(네트워크/키/비용 0, 데이터가 외부로 나가지 않음).

### 요청 모드 (system 프롬프트는 전부 서버 고정 — 클라이언트가 주입 불가)

| 본문 | 모드 | 출력 |
|------|------|------|
| `{snapshot}` | 마켓 브리핑 | 250~500자 마크다운 브리핑 + "※ 투자 참고용" |
| `{snapshot, question}` | 단발 Q&A | 4문장 이내 답변 + "※ 투자 조언이 아닙니다" |
| `{snapshot, mode:"study"}` | **스터디 회의록** | `# 안건 / # 핵심 논의 / # 결론 / # 액션 아이템` 4섹션 불릿 |

`mode:"study"` 는 **스터디 기록** 페이지의 `✨ AI 요약 초안` 전용입니다. 입력이 시장 데이터가 아니라
사용자가 쓴 회의 메모라서 애널리스트 프롬프트(4문장 제한·투자 고지)로는 회의록이 나오지 않기 때문에
별도 프롬프트를 씁니다. `mode` 가 `question` 보다 우선하며(프론트는 구버전 Worker 폴백용으로 둘 다 전송),
출력 토큰 상한도 회의록 길이에 맞춰 늘립니다. 메모원문은 신뢰할 수 없는 텍스트로 취급합니다(지시 무시).

> ⚠ 스터디 모드는 회의록 텍스트만 전송합니다 — 업로드한 영상·음성·문서 파일은 브라우저(IndexedDB)에만
> 남고 Worker 로 절대 전송되지 않습니다. 세 모드 모두 `keyHash`(`ALERTS_SYNC_KEY` SHA-256) 인증 필요.

- **상태 확인**: 브라우저에서 `https://<worker-url>/ai` (GET) 을 열면
  `{geminiKey, aiBinding, anthropicKey, engine}` 로 어떤 엔진이 활성인지 즉시 확인됩니다.
- 비용/남용 보호: `max_tokens` 와 요청 본문 크기를 제한합니다.
- 테스트:
  ```sh
  curl -X POST 'https://<worker-url>/ai' -H 'content-type: application/json' \
       -d '{"snapshot":{"indices":{"KOSPI":{"price":8476,"change":3.5}}}}'
  ```

## 왜 필요한가

- 이 사이트는 백엔드가 없는 정적 사이트라, 실시간 데이터는 브라우저가 외부 API를
  직접 호출해야 합니다.
- 그런데 대부분의 금융 API는 **CORS를 허용하지 않고**, 특히 **네이버 모바일 API**는
  `Referer`/`Origin`/`User-Agent` 헤더가 없으면 거부합니다. 브라우저는 이 헤더들을
  직접 설정할 수 없습니다.
- 공개 CORS 프록시(allorigins/codetabs 등)는 **가용성이 들쭉날쭉**하고 헤더를 제대로
  전달하지 못해, "Top10이 오전 데이터에 고정되는" 문제의 근본 원인이 됩니다.
- 이 Worker는 타깃별로 **적절한 헤더를 주입**해서 가져온 뒤 `Access-Control-Allow-Origin: *`
  로 응답하므로, 프론트엔드가 안정적으로 실시간 데이터를 받습니다.

## 보안

- 오픈 프록시 남용을 막기 위해 `worker.js`의 `ALLOWED_HOSTS` **화이트리스트에 등록된
  호스트만** 통과시킵니다. (네이버/야후/Stooq/CNN/환율/뉴스 출처만)
- **Origin 화이트리스트** — POST(`/ai`·`/portfolio`·`/portfolio/test`)는 자기 사이트
  출처(`https://ecom-terminal.pages.dev`)·로컬 개발만 허용합니다.
- **IP 레이트리밋** — `wrangler.jsonc` 의 Rate Limiting 바인딩으로 POST 분당 10회,
  프록시 GET 분당 120회를 제한합니다(무료 일 10만 요청 한도·LLM 비용 보호).
  바인딩 미설정 시에는 통과(fail-open)하므로 배포가 깨지지 않습니다.
- **알림 동기화 키(필수)** — `POST /portfolio` 쓰기는 `ALERTS_SYNC_KEY` 시크릿이
  설정되어 있고 요청의 `keyHash`(SHA-256)가 일치할 때만 허용됩니다. 시크릿 미설정 시
  쓰기 자체가 비활성(fail-closed — 무인증 쓰기 개방 방지). 평문 키 호환은 제거됨.
  ```sh
  npx wrangler secret put ALERTS_SYNC_KEY   # 충분히 긴 랜덤 문자열 (예: openssl rand -hex 24)
  ```
  설정 후 사이트 ⚙ 설정 페이지의 🔑 동기화 키 버튼에 동일 키를 입력하세요.
- **동기화 키 바꾸기 / 잊었을 때** — `POST /sync-key` 의 계약(2026-10-07, 해시만으로 키를 못 바꾸게):
  - 확인만(사이트의 「PIN 잊음」): 헤더 `X-Sync-Key-Hash` = 지금 키 해시, 본문에 `newKey` 없음 → 200 `{ok:true}` / 401.
  - 바꾸기(「키 바꾸기」): 본문 `{"currentKey": "<지금 키 원문>", "newKey": "<새 키 원문>"}`. 서버가
    `SHA-256(currentKey.trim())` 을 기대 해시와 비교하고(401), `newKey.trim()` 은 16자 이상(만들어 주는 `ECOM-XXXX-XXXX-XXXX` 는 19자) · 지금 키와 달라야 합니다
    (400 `weak_new_key`). 이미 쓰는 짧은 키는 계속 통합니다. 통과하면 `SHA-256(newKey.trim())` 을 KV `ECON_PORTFOLIO` 의 `auth:syncKeyHash` 에 저장합니다.
    오류(502 · 503)로 끝났으면 바뀌었을 수도 있습니다 — 새 키로 먼저 들어가 보고, 안 되면 지금 키 그대로입니다.
  - 옛 계약(본문 `newKeyHash`)은 400 `use_new_key` 입니다. 해시는 기기에 남고 그 자체로 인증을 통과하는 값이라,
    해시만 손에 넣은 사람이 키를 바꿔 주인을 내쫓을 수 있었습니다.
  - 바꿨다는 디스코드 #시스템 통지는 아직 없습니다 — Worker 에 디스코드 웹훅 시크릿이 없습니다.

  `auth:syncKeyHash` 가 있으면 시크릿보다 우선하고, 모든 인증 경로(`/portfolio` GET·POST, `/portfolio/test`, `/ai`,
  `/sync-key`)가 `_verifySyncKey` 한 곳에서 같은 규칙을 씁니다. KV 는 지역 간 전파에 최대 1분이 걸려, 바꾼 직후
  잠깐은 다른 지역에서 옛 키가 통할 수 있습니다.
  **바꾼 암호를 잊으면** KV 값을 지워 시크릿 `ALERTS_SYNC_KEY` 로 되돌립니다(저장소 루트에서):
  ```sh
  npx wrangler kv key delete --binding ECON_PORTFOLIO --remote auth:syncKeyHash
  ```
  시크릿 값도 모르면 새로 정합니다: `npx wrangler secret put ALERTS_SYNC_KEY`. 어느 쪽이든 각 기기의 🔑 에 그 키를 다시 넣습니다.
  마스터가 앱에서 앱키를 바꾸면 GitHub 시크릿 `MASTER_HOLD_KEY` 도 다시 정해야 합니다. 넣는 값은 **앱키 원문이 아니라** 앱키에서 만든 보유 열쇠(PBKDF2-SHA256(앱키, "ecom-holdings-v1", 600000) → 64자리 16진수)입니다. 앱키 원문은 계정 전체 열쇠라 CI 에 두지 않습니다. 원문을 넣으면 작업이 「보유 열쇠 모양이 아니다」로 멈춥니다. 그대로 두면 매일 도는 스냅샷 작업이 복호화 실패로 멈춥니다. PC 의 저장소 폴더에서 PowerShell 창을 직접 열어 `python scripts/set_hold_key.py` 를 실행하면 새 앱키를 물어(화면에 보이지 않음) 이 값을 만들어 넣습니다. Claude Code 안에서는 묻지 않고 멈춥니다 — 앱키가 대화 기록에 남지 않게 하려는 것입니다. 넣은 뒤에도 작업이 「서버 스냅샷을 풀지 못했다」로 멈추면 앱키를 바꿀 때 하루 기록이 새 앱키로 옮겨지지 않은 것입니다. 앱키를 바꾼 기기에서 앱을 한 번 열면 다시 올라가고, 예비 앱키로 들어가 바꿨으면 내 자산에서 바꾸기 전 앱키를 넣을 때 보유와 함께 옮겨집니다. 그 뒤 작업을 다시 돌립니다. 그래도 같거나 옛 앱키를 모르면 KV 의 `snaps:<마스터 uid>` 값을 따로 받아 둔 다음 지우고, 하루 기록이 가장 많이 남은 기기에서 앱을 엽니다. 이 기기의 기록이 새 앱키로 올라가고, 최근에 빠진 평일은 작업이 종가로 다시 채웁니다.
- **작업을 깨우는 토큰** — `GH_ACTIONS_TOKEN` 시크릿(fine-grained, 이 저장소 하나, Actions 읽기와 쓰기만)이 있으면
  작업 파일을 바로 부릅니다(`workflow_dispatch`). 없으면 `GH_DISPATCH_TOKEN`(Contents 쓰기)으로 앞 방식(`repository_dispatch`)을 씁니다.
  이벤트마다 부르는 작업 파일과 입력은 `worker.js` 의 `START` 표에 있고, 두 방식이 같은 일을 하는지는 `node cloudflare-worker/test_start.mjs` 가 봅니다.
- **저장소에는 쓰지 않습니다**(2026-12-29). 관심종목과 알림 설정은 KV `portfolio:config` 에 저장하고, 매시 수집 작업이
  `GET /portfolio`(머리 `X-Push-Read-Key`)로 받아 `alerts_config.json` 에 옮깁니다(`scripts/pull_alerts_config.py`).
  저장한 적이 없으면 공개 파일의 것을 읽습니다. 저장본을 못 읽으면 저장하지 않습니다(덮으면 나머지를 잃습니다).

## 1층 사용자 데이터 — `/prefs` · `/push/subscribe`

기획안 v4 보안 위험 3 조치입니다. 관심 지표·종목, 알림 조건, 화면 설정, 시나리오를 공개 저장소 파일
(`alerts_config.json`)이 아니라 KV `ECON_PORTFOLIO` 에 둡니다. 인증과 레이트리밋은 다른 경로와 같습니다.

- 인증: 헤더 `X-Sync-Key-Hash` = 동기화 키의 SHA-256(hex). `_verifySyncKey` 한 곳에서 검사합니다. 틀리면 401.
- 발송기 읽기: 헤더 `X-Push-Read-Key` = 시크릿 `PUSH_READ_KEY` 로 **`GET /prefs` 만** 됩니다(지금 유효한 동기화 키 공간을 읽음).
  CI(`scripts/prefs_client.py`)가 동기화 키를 갖지 않게 하려는 길입니다. 이 헤더가 오면 다른 메서드는 403 `read_only`,
  시크릿이 없으면 503, 틀리면 401 입니다. CORS 허용 헤더에 없어서 브라우저에서는 쓸 수 없습니다(서버 간 호출 전용).
- 레이트리밋: `AI_LIMITER`(IP당 분당 10회, `/ai`·`/portfolio` 와 같은 바구니). 바인딩이 없으면 503. 설정을 바꿀 때마다 PUT 하면 429 가 나기 쉬우니 화면에서 모아 보냅니다.
  판 확인 `GET /prefs?v=1` 만 따로 `PREFS_LIMITER`(IP당 분당 30회, 바인딩이 없으면 통과)를 씁니다 — 아래 「판 확인」.
- 응답: 인증이 필요한 경로라 모든 응답에 `Cache-Control: no-store` 가 붙습니다. 예상 못 한 오류도 CORS 가 붙은 500 `internal_error` 로 돌아옵니다.
- 출처: 운영 출처만 허용하고, 개발 출처는 아래 「출처(CORS)」의 플래그가 있을 때만 허용합니다.

### `GET /prefs`

저장본이 없으면 빈 기본값을 200 으로 줍니다. `version` 은 판 번호(저장마다 1씩, 저장본이 없으면 0),
`lastActiveDay` 는 이 공간이 어느 기기에서든 마지막으로 쓰인 한국 날짜(오늘 요청 전, 모르면 `null`)입니다 — 아래 「PrefsHub」.

```sh
curl -H "X-Sync-Key-Hash: <키 해시>" https://ecom-dashboard-proxy.e-hcg.workers.dev/prefs
```

```json
{ "v": 1, "updatedAt": null, "watch": [], "alerts": [],
  "settings": { "theme": "system", "updown": "kr", "unit": "man", "quiet": null }, "scenarios": [],
  "version": 0, "lastActiveDay": null }
```

### `GET /prefs?v=1` — 판 확인

문서 없이 `{ "version": 7, "updatedAt": "…", "lastActiveDay": "2026-12-02" }` 만 줍니다(100바이트 안팎). 새 화면은 앱이 보이는 동안
15초마다 · 창에 초점이 올 때 · 다시 온라인일 때 이것만 묻고, 판이 달라졌을 때만 문서를 받습니다(`app/src/lib/personal/sync.ts`).
인증은 `GET /prefs` 와 같습니다(마스터 · 멤버 각자 자기 공간, 멈춘 멤버 403). 발송기 머리(`X-Push-Read-Key`)는 이 경로를 쓰지 않습니다.

- 제한기는 `PREFS_LIMITER`(분당 30, 바인딩이 없거나 고장이면 통과) — 15초 확인이 저장 · AI 질문의 분당 10회를 먹지 않게.
- 키 대입 막기: 이 Worker 인스턴스에서 최근 10분 안에 인증을 통과한 적 없는 키 해시는 인증 전에 `AI_LIMITER`(바인딩 없으면 503)도
  하나 씁니다. 남의 키를 맞혀 보는 요청은 늘 모르는 해시라 다른 인증 경로와 같은 분당 10회에 묶이고, 인증 실패도 그 바구니에 남습니다.
- `PREFS` 바인딩이 없는 배포(KV 길)에서는 `{ "version": null, "updatedAt": … }` — 앱은 `updatedAt` 으로 견줍니다.

### `PUT /prefs` — 전체 교체

```sh
curl -X PUT -H "X-Sync-Key-Hash: <키 해시>" -H "content-type: application/json" \
     -H "If-Match: 7" \
     -d '{"watch":[{"id":"kospi","kind":"indicator"}],"alerts":[{"id":"a1","target":"005930","type":"price","cond":{"op":">=","value":90000},"repeat":"once","channels":["push"],"enabled":true}],"settings":{"theme":"dark"}}' \
     https://ecom-dashboard-proxy.e-hcg.workers.dev/prefs
```

응답은 실제로 저장된 문서입니다. 무엇이 버려졌는지 이 응답으로 확인합니다.
`updatedAt` 은 서버가 정하고, 저장본보다 항상 큽니다. 받은 문서를 그대로 다시 PUT 해도 통과합니다.

| 필드 | 형태 | 상한 |
|---|---|---|
| `watch[]` | `{ id, kind: "indicator"\|"stock", addedAt }` | 100개 |
| `alerts[]` | `{ id, target, type: "price"\|"pct"\|"high52"\|"event"\|"flow"\|"lens", cond: {…}, repeat: "once"\|"daily", channels: ["push","discord"], enabled }` | 100개, `cond` 512자 |
| `settings` | `{ theme: "system"\|"light"\|"dark", updown: "kr"\|"us", unit: "man"\|"won", quiet: { from: "HH:MM", to: "HH:MM" } }` | `theme`·`updown`·`unit` 은 모르는 값이면 첫 값, `quiet` 는 둘 다 HH:MM 문자열이 아니면 `null` |
| `scenarios[]` | `{ name, inputs: {…} }` | 20개, `name` 60자 |

거부와 버림의 규칙은 다음과 같습니다.

- **버림**: 표에 없는 필드, 모르는 `kind`·`type`, 형식 밖 `id`·`target`(영문·숫자·`._:^=-`, 64자까지), 상한을 넘는 항목. 같은 `kind`+`id` 의 관심 항목은 하나만 남습니다.
- **400 `tier2_field_rejected`**: 보유정보 이름의 키가 본문 어디에든 있으면 통째로 거부합니다. 버려질 필드 안과 `cond`·`inputs` 안도 봅니다. 키 이름은 NFKC 정규화·소문자화 뒤 공백·`_`·`-`·보이지 않는 글자를 빼고 비교합니다(전각 ｑｔｙ, `avg_price` 도 걸립니다). 목록은 `worker.js` 의 `TIER2_KEYS` 입니다(`avg`·`avgPx`·`qty`·`shares`·`units`·`position`·`fxBuy`·`costKrw`·`holdings`·`평단가`·`평균단가`·`수량`·`매입금액`·`투자금액` 등).
  단독 `amount`·`금액`·`balance` 는 막지 않습니다. 수급 알림 `cond` 의 금액 기준이나 시나리오 입력이 정당하게 쓰기 때문입니다. 이름 목록이라 작정하고 바꾼 이름은 못 막습니다. 목적은 화면이 실수로 보유정보를 섞는 것을 막는 것입니다.
- **400**: `cond` 가 512자를 넘을 때(`cond_too_large`), 중첩이 너무 깊을 때(`too_deep`, 본문 6단까지라 `cond`·`inputs` 안은 2단까지), JSON 이 아닐 때.
- **413**: 본문이 32KB(UTF-8 바이트 기준)를 넘을 때(`payload_too_large`). 정리한 저장 문서가 기본값이 채워져 32KB 를 넘을 때도 413 입니다(`prefs_too_large`).
- **409 `conflict`**: `If-Match` 가 저장본과 다를 때. 숫자면 판 번호(`version`), 그 밖이면 `updatedAt`(옛 화면)과 견줍니다. 다른 기기가 먼저 저장했다는 뜻이고, 응답 `doc` 에 지금 저장본(`version` 포함)이 실려 오므로 다시 받지 않고 합쳐서 저장합니다. 저장본이 없을 때는 `If-Match: ""` · `null` · `0` 이 통과합니다. `If-Match` 를 빼면 확인 없이 덮어씁니다. 값 비교만 하므로 `*` 와 `W/"…"` 는 409 가 됩니다.
  판 확인과 저장은 공간마다 하나뿐인 PrefsHub(Durable Object)가 차례로 처리합니다. 다른 지역 기기 둘이 같은 판에서 동시에 저장하면 하나만 통과하고 다른 하나는 409 를 받습니다. `PREFS` 바인딩이 없는 배포는 예전 KV 길이라 다른 지역 반영까지 최대 약 60초 동안 서로 덮어쓸 수 있습니다.
- **503 `prefs_unavailable`**: PrefsHub 를 부르지 못했을 때. 이때 KV 에 따로 쓰지 않습니다(둘이 갈라지지 않게). 앱은 잠시 뒤 다시 보냅니다.

### PrefsHub(Durable Object) · KV 거울 · 이전 판

`cloudflare-worker/prefs.js`. 공간(`prefs:<키 해시 앞 16자>` 또는 `prefs:<uid>`)마다 객체 하나, 이름은 `idFromName(공간 키)` 입니다.
공간 키는 인증(`_userKvKey` — 마스터 · 멤버 · legacy)이 정한 값만 쓰고, 요청 본문 · 주소 · 머리에서 이름을 받지 않습니다.

- **원본은 DO, KV `prefs:*` 는 거울**입니다. DO 는 처음 불릴 때 같은 키의 KV 문서를 한 번 읽어 판 1(없으면 0)로 삼고, 그 뒤로 KV 를 다시 읽지 않습니다.
  저장 때 내용이 바뀌었을 때만 KV 를 다시 씁니다(같은 내용 다시 저장 = 판만 오르고 KV 쓰기 0). KV 쓰기가 실패하면 5분 뒤 알람이 다시 씁니다.
  멤버가 하루(UTC) 60번을 넘게 바꾸면 저장은 그대로 받고 KV 거울만 한 시간에 한 번 마지막 판으로 씁니다.
  발송기(`X-Push-Read-Key`) · `GET /prefs/all` · `/push/subscriptions` 의 `quiet` 는 그대로 KV 거울을 읽습니다(최대 약 60초 늦음).
- **KV 를 손으로 고쳐도 DO 가 생긴 공간에는 반영되지 않습니다**(다음 저장이 거울을 다시 덮습니다). 고칠 때는 아래 HTTP 길로 저장합니다.
  같은 이유로, `PREFS` 가 없는 판으로 Worker 를 되돌렸다가 다시 올리면 그 사이 KV 에만 들어간 저장은 DO 가 모릅니다 — 되돌린 동안 쓴 공간은 앱에서 한 번 다시 저장합니다.
- **이전 판**: 내용이 바뀐 저장마다 그날(한국 날짜) 첫 덮기 직전 판을 DO 저장소 `prev:<YYYY-MM-DD>` 에 하나 남기고, 30일 지난 것은 지웁니다(보유 prev 와 같은 규칙).
- **마지막 사용일**: 판 확인 · 읽기 · 저장이 하루 한 번 DO 에 그날을 적습니다. `lastActiveDay` 는 오늘 요청 전 마지막 날이고, 앱의 「90일 동안 어느 기기에서도 앱을 열지 않으면 알림 양 내리기」가 이것을 봅니다.
- **자격의 기준**(저장소 `auth`): 사람 표 사용자의 상태(이용 중 · 이용 정지) · 앱키 해시 · 지움 표시도 그 사람 DO 가 기준이고, KV `user:<uid>` 는 판 번호(`rev`)가 붙은 사본입니다.
  이용 정지 · 정지 해제 · 재발급 · 지우기 · 앱키 바꾸기는 DO 에서 비교와 함께 먼저 바꾸고 KV 를 고칩니다(KV 는 다른 지역에서 1분 넘게 옛 값이 보일 수 있습니다). 저장 요청도 DO 에 묻습니다.
  한 번도 바뀌지 않은 사람은 DO 에 자격이 없고 KV 기록이 기준입니다. KV 기록의 판이 더 높거나, 판은 같은데 내용이 다르면(손으로 고친 것) KV 를 따릅니다.
  바꾸다 끊겨 KV 사본이 5분 넘게 뒤처져 있으면, 그 사람이 다음에 저장하거나 새 앱키로 들어올 때 DO 의 자격으로 사본을 고쳐 씁니다(5분에 한 번까지).
  DO 를 못 부르면 멤버의 저장과 운영자의 이용 정지 · 정지 해제 · 이름 바꾸기 · 재발급은 503 이고, 마스터의 저장은 KV 기록으로 확인하고 받습니다.
- **하루 저장 횟수**(저장소 `quota`): KV 쓰기는 무료 등급에서 계정 전체가 하루 1,000번입니다. 멤버 한 사람은 하루(UTC, 한국 시각 오전 9시에 새로 셈) 60번까지 저장하고, 넘으면 429 `write_quota` 입니다.
  `PUT /snaps` · `PUT`·`DELETE /push/subscribe` · 보유 저장(`POST /portfolio`)을 셉니다. 바뀌는 것이 없는 폰 알림 등록 · 읽기 · 마스터는 세지 않고, 설정 저장(`/prefs`)은 막지 않습니다.
  앱키 바꾸기는 저장과 따로 하루 5번까지입니다(넘으면 같은 429, `limit` 은 5). 저장 60번을 다 쓴 날에도 바꿀 수 있고, 앱키가 바뀌면(운영자 재발급 포함) 적어도 5번은 더 저장할 수 있게 남깁니다. 보유 · 스냅샷 · 폰 알림 등록을 새 앱키로 다시 올려야 하기 때문입니다.
  셀 때 그 사람의 앱키와 상태도 다시 봅니다. 요청을 확인한 뒤 앱키가 바뀌었으면 401, 이용 정지됐으면 403 이고 저장하지 않습니다.
- 멤버를 지우면(`DELETE /admin/users/<uid>`) 그 공간의 DO 도 비웁니다. 자격 칸에는 지움 표시만 남깁니다 — 늦게 보이는 KV 사본으로 다시 들어오거나 문서가 되살아나지 않게(그 공간은 410). 동기화 키를 바꾸거나 사람 표로 옮길 때는 옛 공간 DO 의 문서를 새 공간에 심습니다(새 공간이 비어 있을 때만).
- 마이그레이션 꼬리표 `v2-prefs`(`new_sqlite_classes`, 무료 등급). Workers Builds 미리보기는 DO 마이그레이션을 못 하므로 실패가 정상입니다.

**설정 이전 판으로 되돌리기**(그 공간의 키 해시가 있는 사람만, 저장소 루트가 아니어도 됨):

```sh
H=<키 해시>; W=https://ecom-dashboard-proxy.e-hcg.workers.dev
curl -H "X-Sync-Key-Hash: $H" "$W/prefs?prev=1"                   # { items: [{ day, version, updatedAt }…] } 새 날짜 먼저
curl -H "X-Sync-Key-Hash: $H" "$W/prefs?prev=2026-12-01" > prev.json   # { day, version, doc } · 없으면 404
curl -H "X-Sync-Key-Hash: $H" "$W/prefs?v=1"                      # 지금 판 번호 N
node -e "process.stdout.write(JSON.stringify(require('./prev.json').doc))" > doc.json
curl -X PUT -H "X-Sync-Key-Hash: $H" -H "content-type: application/json" -H "If-Match: <N>" \
     --data-binary @doc.json "$W/prefs" && rm prev.json doc.json
```

되살리기도 보통 저장이라 판이 오르고, 그날 첫 덮기라면 되살리기 직전 판이 다시 `prev:` 에 남습니다. 다른 기기는 15초 안에 받습니다.

### `/push/subscribe` — 웹 푸시 구독 보관

브라우저(새 화면 `app/src/lib/push.ts`)가 이 경로로 구독을 맡기고, 발송은 `scripts/send_push.py` 가 아래 「발송기 경로」로 읽어 합니다.
`VAPID_PUBLIC_KEY`(공개 값이라 wrangler.jsonc 의 `vars` 에 둠)가 없으면 인증(401)을 통과한 요청은 세 메서드 모두 503 입니다. 그 밖의 메서드는 405 입니다.

| 메서드 | 본문 | 응답 |
|---|---|---|
| `GET` | 없음 | `{ vapidPublicKey, count }`. 브라우저 `pushManager.subscribe` 의 `applicationServerKey` 로 씁니다. |
| `PUT` | `PushSubscription.toJSON()` 그대로 | `{ ok, count, known }`. 같은 `endpoint` 는 교체합니다(기기당 1개). 5개를 넘으면 가장 오래된 것을 버립니다. 이미 있는 것과 똑같으면 쓰지 않고 `known: true` 로 답합니다. |
| `DELETE` | `{ "endpoint": "…" }` | `{ ok, count }`. 없는 주소면 쓰지 않습니다. |

`endpoint` 는 https 이면서 알려진 브라우저 푸시 서비스여야 하고, 사용자 정보·포트가 붙으면 안 됩니다(`fcm.googleapis.com`, `*.push.services.mozilla.com`,
`*.notify.windows.com`, `*.push.apple.com`). 보관 필드는 `endpoint`·`expirationTime`·`keys.p256dh`·`keys.auth` 뿐입니다.

### `GET /push/key` — 공개키(인증 없음)

`{ vapidPublicKey }` 를 돌려줍니다. 브라우저가 구독 전에 읽는 공개값이라 동기화 키를 받지 않고 CORS 는 `*` 입니다.
`VAPID_PUBLIC_KEY` 가 없으면 503, GET 이 아니면 405 입니다.

### `GET /quotes?codes=466920,000660,AAPL` — 종목 시세(인증 없음)

최대 30개(쉼표). 국내 6자리는 Yahoo `.KS`(KSC) → 안 되면 `.KQ`(KOE), 미국 티커는 점을 줄표로 바꿔 부릅니다. 응답 `{asOf, items:{코드:{price, prev, pct, exchange, at}}}`, 못 받은 코드는 빠집니다. 코드별 60초 보관 · 동시 6개 · 제한기 `PROXY_LIMITER`(fail-open) · CORS `*` · 관심 목록은 저장하지 않습니다.

### 발송기 경로 — `GET /push/subscriptions` · `PUT /push/prune`

`scripts/send_push.py`(stock-alerts.yml 의 「Send web push」 스텝)만 씁니다. 헤더 `X-Push-Read-Key` = Worker 시크릿 `PUSH_READ_KEY`.
시크릿이 없으면 503(fail-closed), 틀리면 401 입니다. 동기화 키 해시로는 열리지 않습니다. 응답에 CORS 헤더가 없고 `Cache-Control: no-store` 입니다.

| 경로 | 본문 | 응답 |
|---|---|---|
| `GET /push/subscriptions` | 없음 | `{ subs: [구독…], quiet }`. `quiet` 는 같은 공간 `/prefs` 의 `settings.quiet`(없으면 `null`) — 발송기는 이 시간엔 보내지 않습니다. |
| `PUT /push/prune` | `{ "endpoints": ["…"] }` | `{ ok, removed, count }`. 푸시 서비스가 410·404 로 답한 주소를 지웁니다. |

사람 표 이전 전(legacy)에는 대상이 **지금 유효한 동기화 키의 공간 하나**(`push:<기대 해시 앞 16자>`)뿐이라, 키를 바꾸면 옛 키 공간의 구독에는 보내지 않습니다.
사람 표 이후에는 구독 칸이 사람마다 `push:<uid>` 하나이고, 단수 경로는 마스터 칸을 읽습니다. 키가 바뀔 때 구독은 이렇게 됩니다.

- **운영자 재발급**(`POST /admin/users/<uid>/rekey` — 키를 잃었거나 도난당함): 그 사람의 `push:<uid>` 를 지웁니다. 옛 키를 알던 사람이 넣어 둔 구독이 알림 내용을 계속 받지 않게 하려는 것입니다. 재발급 뒤에는 기기마다 「폰 알림」을 다시 켭니다.
- **본인 「입장 키 바꾸기」**(`POST /sync-key`): 같은 이유로 `push:<uid>` 를 지우고 답합니다. 바꾼 기기는 답을 받은 뒤 스스로 다시 등록하고, 다른 기기는 새 키로 들어올 때 다시 등록됩니다.
- **이용 정지**(`PATCH /admin/users/<uid>` `paused`): `push:<uid>` 를 지웁니다. 정지를 푼 뒤 그 사람이 앱을 열면 다시 등록됩니다.
- 사람 기록의 `pushRev` 는 마지막으로 비운 판이고, 그 뒤 등록에는 같은 번호 `r` 이 붙습니다. `r` 이 더 낮은 등록은 KV 에 남아 있거나 늦게 보여도 보내지 않고 기기 수에도 넣지 않습니다(`users.js` `liveSubs`). `r` 은 응답에 나가지 않습니다.
- 앱은 서버가 401(키가 안 맞음)로 답하면 그 기기의 폰 알림 구독도 브라우저에서 끊습니다(가능한 경우).

### 사람 표 이후의 새 경로 — `/me` · `/admin/*` · 복수 읽기 · `/fired`

사람 표(`users:index`)가 생기면 공간 이름은 키 해시 앞 16자가 아니라 사람마다 정해진 `uid` 입니다. 아래 경로는 모두 JSON 입니다.
「브라우저」 경로는 헤더 `X-Sync-Key-Hash`(입장 키의 해시)로 인증하고 출처·분당 한도(AI_LIMITER)를 겁니다. 「CI」 경로는 시크릿 헤더로 인증하며 Origin 도 CORS 도 쓰지 않습니다.

| 경로 | 종류 · 인증 | 본문 | 응답 |
|---|---|---|---|
| `GET /me` | 브라우저 · 키 해시 | 없음 | `{ uid, name, role, viaBackup, keySelf }` — `keySelf` 는 본인이 앱키를 바꾼 적이 있으면 `true`, 운영자가 만들어 준 키 그대로면 `false` |
| `GET /admin/users` | 브라우저 · 마스터만 | 없음 | `{ users: [{ uid, name, role, status, lastSeenDay, pushCount }] }` (키 해시 없음) |
| `POST /admin/users` | 브라우저 · 마스터만 | `{ name }` (1~20자) | `{ user, key }` — 키는 이 응답에서만 보입니다 |
| `PATCH /admin/users/<uid>` | 브라우저 · 마스터만 | `{ name?, status? }` (`active`·`paused`) | `{ user }`. 접속은 막았는데 기록을 못 썼으면 502 `pause_not_saved` 와 `message` — 한 번 더 누르면 됩니다 |
| `POST /admin/users/<uid>/rekey` | 브라우저 · 마스터만 | 없음 | `{ key }` — 옛 키는 바로 막히고 그 사람의 폰 알림 구독(`push:<uid>`)도 지웁니다. KV 에 못 쓰면 503 `kv_read_failed` 인데 이때도 옛 키는 막혔으니 한 번 더 눌러 새 키를 받습니다 |
| `DELETE /admin/users/<uid>` | 브라우저 · 마스터만 | 없음 | `{ ok: true }` (마스터는 지울 수 없음 403). 보유 이전 판(30일)까지 지웁니다. 설정 DO 를 두 번 다 못 비웠으면 `prefsLeft: true` 가 붙고, 명단을 못 고쳤으면 502 `delete_not_saved` 와 `message` — 접속은 이미 막혔고 목록에 남아 있으니 한 번 더 지웁니다 |
| `POST /admin/backup-key` | 브라우저 · 마스터만 | `{ currentKey }` (지금 앱키 원문) | `{ key }` (이전 예비 키는 폐기). 지금 앱키가 아니면(예비 키 포함) 403 `current_key_wrong` |
| `GET /fired` | 브라우저 · 키 해시 | 없음 | `{ items }` — 내 칸 `fired:<uid>` |
| `POST /admin/migrate` | CI · 헤더 `X-Push-Read-Key` **그리고** 본문 `keyHash` | `{ keyHash }` (옛 동기화 키 해시) | `{ uid, created }`. 하나라도 틀리면 401 |
| `GET /prefs/all` | CI · `X-Push-Read-Key` | 없음 | `{ users: [{ uid, role, prefs }] }` — 멈춘 사람 제외 |
| `GET /push/subscriptions/all` | CI · `X-Push-Read-Key` | 없음 | `{ users: [{ uid, role, quiet, subs }] }` — 멈춘 사람 제외 |
| `PUT /push/prune` | CI · `X-Push-Read-Key` | `{ uid?, endpoints }` (`uid` 가 없으면 마스터 칸) | `{ ok, removed, count }` |
| `POST /kakao/token` | CI · 헤더 `X-Push-Write-Key` | `{ rest, refresh }` (GitHub 비밀값 `KAKAO_REST_API_KEY`, `KAKAO_REFRESH_TOKEN`. 없어도 됨) | `{ ok, access_token, expires_in, saved }` — 갱신 토큰은 답에 없습니다. 카카오가 거절하면 502 `kakao_refused` 와 `error_code`, 맡긴 것이 없으면 503 `kakao_not_configured`. `saved: false` 는 세 번 해도 KV 에 못 적었다는 뜻입니다. 그때 카카오가 새 갱신 토큰을 준 것이면 `lost: true` 도 실리고, 발송기가 이슈와 시스템 채널로 알립니다 |
| `POST /fired` | CI · 헤더 `X-Push-Write-Key` = 시크릿 `PUSH_WRITE_KEY` | `{ uid, item }` (`item` 은 객체, JSON 2KB 이하) | `{ ok, count }` — 앞에 넣고 50건만 둠. 모르는 `uid` 404, 키 틀림 403, 시크릿 없음 503 `push_write_not_configured` |

- 마스터가 아닌 사람이 `/admin/*` 를 부르면 403 `owner_only`. 사람 표 이전 전에는 목록만 되고 나머지 변경은 409 `not_migrated` 입니다.
- 단수 `GET /prefs` · `GET /push/subscriptions`(발송기 읽기)는 마스터 칸 고정입니다.
- 새 시크릿: `npx wrangler secret put PUSH_WRITE_KEY` (발송기의 CI 시크릿에도 같은 값).

#### 마스터 예비 키도 잃었을 때

마스터 입장 키와 예비 키를 둘 다 잃으면 사이트에서는 들어갈 길이 없습니다. 새 키를 하나 정해 마스터 `uid` 에 직접 연결합니다.
이 키는 **임시**입니다. 아래 「필수 마무리」로 반드시 폐기합니다. 안 지우면 이 키가 영구 마스터 키로 남습니다.

```sh
# 1) 새 키의 해시 계산 — ECOM-XXXX-XXXX-XXXX 형식(대문자·하이픈)으로 정합니다
node -e "console.log(require('crypto').createHash('sha256').update(process.argv[1].trim()).digest('hex'))" "ECOM-ABCD-2345-WXYZ"
# 2) 마스터 uid 찾기 — users:index 의 uid 중 user:<uid> 의 role 이 owner 인 칸
npx wrangler kv key get  --binding ECON_PORTFOLIO --remote users:index
npx wrangler kv key get  --binding ECON_PORTFOLIO --remote "user:<uid>"
# 3) 새 키 해시가 마스터 uid 를 가리키게 쓰기 (1 에서 나온 해시 그대로)
npx wrangler kv key put  --binding ECON_PORTFOLIO --remote "ukey:<1 에서 나온 해시>" "<마스터 uid>"
# 4) 2 에서 읽은 user:<uid> JSON 의 backupKeyHash 를 1 의 해시로 바꾸고, rev 는 지금 값에 100 을 더한 수(없으면 100)로 적어 다시 저장
#    (쓰기는 기록의 keyHash·backupKeyHash 와 같은 키로만 통과합니다. rev 를 올려야 이 기록이 마스터 DO 의 자격보다 앞섭니다 — 위 「자격의 기준」)
npx wrangler kv key put  --binding ECON_PORTFOLIO --remote "user:<uid>" '<고친 JSON 한 줄>'
```

(위 `<…>` 자리는 실제 값으로 바꿔 입력합니다. 그대로 실행하면 이름이 `<…>` 인 쓸모없는 칸이 만들어집니다.)

**필수 마무리 — 임시 키 폐기 (모두 반드시)**

1. 임시 키로 사이트에 들어가 마스터 키를 바꿉니다: 설정 › 기기 연결 「앱키 바꾸기」(`POST /sync-key`, 지금 앱키 = 임시 키). 마스터 자신은 `rekey` 로 재발급하지 않습니다(403). 새 키는 따로 보관합니다.
2. 예비 키를 새로 발급합니다: `POST /admin/backup-key`(본문 `currentKey` = 1 에서 새로 정한 앱키). 이때 옛 예비 키(= 임시 키)의 `ukey:` 칸도 함께 지워집니다.
3. 남아 있지 않은지 확인하며 직접 지웁니다(이미 없어도 무방):
   `npx wrangler kv key delete --binding ECON_PORTFOLIO --remote "ukey:<1 에서 나온 해시>"`

변경은 서버 캐시와 KV 전파 때문에 약 1~2분 안에 반영됩니다(쓰기는 곧바로 막히지만 읽기는 그 사이 통과할 수 있습니다).

### KV 키 형식(`ECON_PORTFOLIO`, id `49d7bd1ee2874995a7bf0439c4e297b3`)

| 키 | 값 |
|---|---|
| `user:<uid>` | 사람 기록 `{ uid, name, role, status, keyHash, backupKeyHash?, createdAt, rev, pushRev?, keySelf? }` — 자격 칸은 PrefsHub 의 사본(위 「자격의 기준」) |
| `prefs:<키 해시 앞 16자>` | `/prefs` 문서(JSON) — PrefsHub 의 거울(원본은 DO, 위 「PrefsHub」) |
| `push:<키 해시 앞 16자>` | 구독 배열(JSON, 최대 5개) `[{ endpoint, expirationTime, keys: { p256dh, auth }, r? }]` |
| `auth:syncKeyHash` | 사이트에서 바꾼 동기화 키의 해시(기존) |
| `portfolio:encHoldings` | 암호화 보유정보(기존) |
| `portfolio:encHoldings:prev:<YYYY-MM-DD>` | `POST /portfolio` 가 그날(한국 날짜) 처음 덮기 직전의 보유정보 — 날짜마다 한 판(30일 뒤 사라짐) |

키 해시 앞 16자는 `sha256(동기화 키)` 의 hex 앞 16자입니다. 발송 스크립트는 해시를 몰라도 접두어로 찾을 수 있습니다.

**KV 읽기 권한은 로그인 권한과 같습니다.** Cloudflare API 의 「Workers KV Storage: Read」 토큰은 계정 단위라 이름공간 하나로
좁힐 수 없습니다. 그 토큰으로 `auth:syncKeyHash` 도 읽히는데, 이 값은 서버가 비교하는 해시 그 자체라 그대로 보내면 인증을 통과합니다.
그래서 발송 스크립트에 이 토큰을 주면 동기화 키를 준 것과 같습니다. 그 토큰은 동기화 키와 같은 등급으로 보관합니다.
그래서 발송기에는 이 토큰을 주지 않고, 구독만 내주는 위 「발송기 경로」와 별도 시크릿 `PUSH_READ_KEY` 를 씁니다.

```sh
# 저장소 루트에서 — 목록과 값
npx wrangler kv key list --binding ECON_PORTFOLIO --remote --prefix push:
npx wrangler kv key get  --binding ECON_PORTFOLIO --remote "push:<키 해시 앞 16자>"
# 스크립트(HTTP)
GET https://api.cloudflare.com/client/v4/accounts/<account_id>/storage/kv/namespaces/49d7bd1ee2874995a7bf0439c4e297b3/keys?prefix=push:
GET https://api.cloudflare.com/client/v4/accounts/<account_id>/storage/kv/namespaces/49d7bd1ee2874995a7bf0439c4e297b3/values/push:<키 해시 앞 16자>
```

**보유 이전 판으로 되돌리기** — 보유 덮어쓰기는 키 해시만으로 됩니다(자동 올림은 키 원문을 들고 있지 않다). 그래서 덮기 전 판을
날짜별로 `portfolio:encHoldings:prev:<YYYY-MM-DD>`(한국 날짜) 에 남깁니다. 그날 두 번째 덮기부터는 남기지 않으므로, 해시를 가진
사람이 여러 번 써도 그날 아침 판은 밀려나지 않습니다. 되돌리기 전에 모든 기기에서 로그아웃하고, 되돌린 뒤 다시 로그인합니다
(로그인한 기기가 남아 있으면 더 새 판을 본 그 기기가 자기 보유를 다시 올립니다). 되돌릴 때(저장소 루트에서) 덮어쓰기 전 날짜를 고릅니다:

```sh
npx wrangler kv key list --binding ECON_PORTFOLIO --remote --prefix portfolio:encHoldings:prev:
npx wrangler kv key get --binding ECON_PORTFOLIO --remote portfolio:encHoldings:prev:<YYYY-MM-DD> > prev.json
npx wrangler kv key put --binding ECON_PORTFOLIO --remote portfolio:encHoldings --path prev.json && rm prev.json
```

**동기화 키를 바꾸면** `/prefs` 문서는 Worker 가 새 키 공간으로 옮깁니다(새 쪽이 비어 있을 때만). 폰 알림 구독은 옮기지 않습니다 —
옛 키를 알던 사람이 넣어 둔 구독이 따라오지 않게. 바꾼 기기는 스스로 새 공간에 다시 구독하고, 다른 기기는 새 키로 다시 연결하면 됩니다.
옛 값은 옛 키 아래 그대로 남습니다.

### 출처(CORS)

- **운영**: `https://ecom-terminal.pages.dev` 만 허용합니다. 옛 주소(github.io)는 다른 앱도 쓰는 주소라 2026-12-23 에 뺐습니다. 응답의 `Access-Control-Allow-Origin` 은 별표가 아니라 요청 출처를 그대로 돌려줍니다.
- **개발**: `http://localhost:5173`·`http://127.0.0.1:5173`(Vite) 은 변수 `DEV_CORS=1` 일 때만 허용합니다. 기본은 불허입니다. 이 플래그는 `/ai`·`/portfolio` 같은 기존 POST 경로의 응답 CORS 에도 똑같이 적용됩니다.
  ```sh
  npx wrangler dev --var DEV_CORS:1          # 로컬 Worker 로 개발할 때
  npx wrangler secret put DEV_CORS           # 운영 Worker 에 잠깐 켤 때(값 1). 끝나면 반드시 끈다:
  npx wrangler secret delete DEV_CORS
  ```
  운영 Worker 에서 `vars` 로 켜면 다음 자동 배포가 지웁니다. 시크릿으로 켠 것은 직접 지울 때까지 남습니다.

### 배포에 필요한 것

```sh
# 저장소 루트에서(설정 파일 wrangler.jsonc 가 루트에 있다). 실행은 담당자.
npx wrangler secret put PUSH_READ_KEY      # 발송기 경로 용. 없으면 그 경로만 503
npx wrangler deploy
```

- 키는 `python scripts/gen_vapid.py mailto:<주소>` 가 만들어 화면에만 보여 줍니다(파일로 저장하지 않음). 출력된 `gh secret set`·`wrangler secret put` 명령을 그대로 실행합니다. 공개키와 `PUSH_READ_KEY` 는 Worker 시크릿, 개인키(`VAPID_PRIVATE_KEY`)·연락처(`VAPID_SUBJECT`)·`PUSH_READ_KEY` 는 GitHub 시크릿입니다. Worker 는 개인키를 쓰지 않습니다.
- VAPID 키를 바꾸면 기존 구독이 전부 무효가 됩니다. 기기에서 「폰 알림」을 다시 켜면 화면이 새 공개키로 다시 구독합니다.
- 둘 다 코드·설정 파일에 값을 쓰지 않습니다. KV 바인딩과 `AI_LIMITER` 는 이미 `wrangler.jsonc` 에 있습니다.

### 현행 `/portfolio` 와의 관계(과도기)

- 현행 화면(`index.html`)은 지금처럼 `/portfolio` 를 씁니다. 새 화면은 `/prefs` 만 읽고 씁니다.
- 그래서 관심 종목이 두 곳에 있을 수 있습니다. 하나는 `/portfolio` 의 `tracking`(KV `portfolio:config`, 사본은 공개 `alerts_config.json`)이고, 하나는 `/prefs` 의 `watch` 입니다. 둘을 자동으로 맞추지 않습니다.
- 알림 파이프라인(`check_alerts.py`)은 `alerts_config.json` 을 먼저 보내고, 그 뒤 `/prefs` 의 `alerts` 를 받아 평가합니다(`_check_prefs`). 알림 종류 이름은 두 벌입니다. 현행은 `price_above`·`price_below`·`pct_change` 등이고, 새것은 `price`·`pct` 등입니다.
- `/prefs` 조건 평가에는 GitHub 시크릿이 둘 필요합니다. `PUSH_READ_KEY` 는 `GET /prefs` 읽기용(발송기와 같은 값)이고, `ALERTS_STATE_SALT` 는 공개 `alerts_state.json` 의 `_prefs` 발생 키를 HMAC 하는 비밀입니다(`python -c "import secrets;print(secrets.token_hex(32))"` 로 만든 값). 둘은 반드시 달라야 합니다. 같으면 공개 해시가 동기화 키를 오프라인으로 대입해 볼 창구가 됩니다. 워크플로는 더 이상 `ALERTS_SYNC_KEY` 를 넘기지 않습니다(`prefs_client` 는 `PUSH_READ_KEY` 가 없을 때만 그것을 씁니다 — 전환기 호환). GitHub 시크릿 `ALERTS_SYNC_KEY` 는 지워도 됩니다. `ALERTS_STATE_SALT` 가 없으면 `/prefs` 조건 평가를 통째로 건너뜁니다. Worker 시크릿이 아닙니다.
- 2층 보유정보는 두 경로 어디에도 평문으로 두지 않습니다. 암호문은 `/portfolio` 의 `encHoldings` 하나뿐입니다.

## 배포 — Git 연동 (대시보드, 현재 설정됨)

이 저장소는 Cloudflare Workers Builds 로 `main` 브랜치에 연결돼 있어,
**`cloudflare-worker/` 나 `wrangler.jsonc` 를 바꾼 변경이 `main` 에 병합되면 자동 배포**됩니다.
자료만 바뀐 커밋은 배포하지 않습니다(가지에 `main` 을 합쳐 둔 병합은 서버 파일을 바꾸지 않아도 한 번 더 배포될 수 있습니다).
손으로 올린 판은 다음 서버 변경이 병합될 때까지 그대로 남습니다.

- 설정 파일: 저장소 **루트 `wrangler.jsonc`**
  - `name`: `ecom-dashboard-proxy` (대시보드 Worker 이름과 일치)
  - `main`: `cloudflare-worker/worker.js` (프록시 코드)
  - ⚠️ `assets` 를 두면 프록시가 아니라 저장소를 정적 서빙하게 되므로 넣지 않음
- 대시보드 Build settings (Compute > Workers & Pages > ecom-dashboard-proxy > Settings > Build)
  - **Root directory**: `/`
  - **Deploy command**: `npx wrangler deploy` (기본값)
  - **Build command**: 비움
  - **Build watch paths**: `cloudflare-worker/**`, `wrangler.jsonc` (2026-10-19). 서버가 다른 폴더의 파일을 불러오게 되면 여기에도 더합니다.
- 배포 URL: `https://ecom-dashboard-proxy.e-hcg.workers.dev`

배포 도구 `wrangler` 는 루트 `package.json` 에 정해 둔 버전을 씁니다. 딸린 부품까지 `package-lock.json` 에 적힌 것만 받습니다. 올릴 때는
`npm install -D --save-exact --ignore-scripts wrangler@<새 버전>` 으로 두 파일을 함께 바꿉니다(`test_workflow_installs.py` 가 확인).

CLI 로 직접 배포하려면 저장소 루트에서 `npm ci --ignore-scripts` 를 한 뒤 `npx wrangler deploy` (루트 `wrangler.jsonc` 사용).

## 프론트엔드 연결 — 이미 설정됨

`index.html` 상단 상수에 배포 URL 이 연결되어 있습니다:

```js
const CF_PROXY_DEFAULT = 'https://ecom-dashboard-proxy.e-hcg.workers.dev';
```

> 우선순위: `localStorage('cfProxyBase')` → `CF_PROXY_DEFAULT`. 공개 프록시 폴백은
> 제거되었습니다(제3자가 시세 응답을 변조할 수 있는 경로 — 2차 보안 개선 S-3).
> URL 을 바꾸려면 위 상수를 수정하거나 콘솔에서 `localStorage.setItem('cfProxyBase', '...')`.

## 동작 확인

1. 브라우저에서 `https://<worker-url>/` 직접 열기 → `{"ok":true, ...}` JSON이 보이면 정상.
2. 대시보드에서 **Top10 카드 기준 표시가 `실시간 HH:MM · 네이버`** 로 바뀌고
   장중 1분마다 값이 갱신되면 연결 성공입니다.
3. 콘솔에서 테스트:
   ```js
   fetch('https://<worker-url>/?url=' + encodeURIComponent('https://m.stock.naver.com/api/stocks/exchange/KOSPI/up?page=1&pageSize=5')).then(r=>r.json()).then(console.log)
   ```

## 비용/한도

- Cloudflare Workers Free: **100,000 요청/일**. 30초 edge 캐시가 있어 동시 사용자가
  많아도 origin 호출이 합쳐집니다. 개인/소규모에는 무료로 충분합니다.

## 미설정 시 동작

Worker URL 미설정/장애 시에도 사이트는 동작합니다 — 클라이언트 실시간 보강만 조용히
스킵되고, GitHub Actions 가 커밋하는 `data.json` 서버 값이 표시됩니다. (과거의 공개
CORS 프록시 자동 폴백은 데이터 변조 가능 경로라 제거되었습니다.)
