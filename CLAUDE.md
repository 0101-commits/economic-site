# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Korean economic dashboard: static single-page app (GitHub Pages) + GitHub Actions data pipeline + Cloudflare Worker CORS proxy.

Live site: `https://ecom-terminal.pages.dev/` (2026-10-27 새 주소 — Cloudflare Pages 가 아래 원본을 넘겨 준다). 원본(origin): `https://0101-commits.github.io/economic-site/`

## No Build Step

**No npm, no bundler, no compilation.** The site is a single `index.html` (~22 000 lines) with all CSS and JavaScript inline. Edit `index.html` directly. Changes to `index.html` are live on GitHub Pages immediately after push.

The one exception is the **design-token block**, which is generated — see *Design system* below.

**PR 은 Tests 가 초록일 때만 병합한다**(`gh pr checks <번호> --watch`). 시험 관문이 운영 워크플로 안에만 있던 동안
깨진 시험은 병합 뒤 매분 런을 멈추고서야 드러났다 — 2026-10-27 ~ 11-04 #시스템 「워크플로 실패 › Run tests」 8건이 전부 그것
(pykrx · cryptography 없는 환경, 날짜 지나면 깨지는 단언). main 에 직접 올리는 코드 커밋도 먼저 PR 로 돌려 볼 것.
Deploy (Worker): merging to main deploys it by itself (Workers Builds), but only when a commit in the merge touches `cloudflare-worker/` or `wrangler.jsonc` (Build watch paths, 2026-10-19 — data commits do not deploy; a branch that merged main in may deploy once more, 2026-12-28~29 실측). A manual `npx wrangler deploy` (config = repo-root `wrangler.jsonc`, `npm ci --ignore-scripts` first) of unmerged code stays live until the next such merge.
## 파일별 규칙 (`.claude/rules/`)

아래 규칙은 그 파일을 Read 나 Edit 로 열 때만 실린다. `sed`, 파이썬 같은 명령으로만 고치면 실리지 않으니, 고치기 전에 고칠 파일을 Read 로 한 번 연다. Claude Code 가 아닌 도구는 아래 표를 보고 맞는 규칙 파일을 직접 열어 읽는다.

| 규칙 | 내용 | 실리는 파일 |
|------|------|------|
| `design-seed.md` | 화면 디자인(SEED), 글자와 색, 화면 시험 | `/*.html`, `css/**`, `js/**`, `app/**` 등 |
| `charts-legacy.md` | 옛 화면 차트 색과 테마 | `/*.html`, `css/**`, `js/**`, `parts/**` 등 |
| `app-ui.md` | 새 화면(app/) 디자인 판 3 | `app/**`, `bundles/**`, `scripts/**/*stock_list*`, `scripts/**/*news_tags*` |
| `design-rules.md` | 디자인 세부 규칙(버튼 높이, 사이, 고르는 부품, 붙는 줄, 바텀시트, 문구) | `app/**` |
| `indicators.md` | 지표 레지스트리(한 지표 = 한 행) | `/*.html`, `js/**`, `app/**`, `.github/workflows/build-frontend.yml` |
| `key-files.md` | 스크립트와 자료 파일마다 하는 일, 카드 규격 | `scripts/**`, `/*.json`, `/*.jsonl`, `briefs/**` 등 |
| `workflows.md` | 자동 작업, 꾸러미 잠금 파일 | `.github/**`, `scripts/requirements/**`, `scripts/tests/test_*workflow*`, `cloudflare-pages/**` |
| `data-pipeline.md` | 값을 받는 순서와 대체, 국내 일별 확정치 | `scripts/**`, `cloudflare-worker/**`, `.github/workflows/**`, `/*.json` 등 |
| `worker.md` | Cloudflare Worker 주소, 멤버와 입장 키 | `cloudflare-worker/**`, `cloudflare-pages/**`, `wrangler.jsonc`, `scripts/app_url.py` 등 |
| `alerts.md` | 알림 v2 사건과 등급 | `scripts/alerts_v2/**`, `scripts/**/*alert*`, `scripts/**/*v2*`, `scripts/**/*notice*` 등 |
| `kakao.md` | 카카오 발송 | `scripts/**/*kakao*`, `scripts/**/*alert_redesign*`, `scripts/discord_card.py`, `scripts/notify_discord.py` 등 |
| `toss.md` | 이 PC 의 토스 수집기 | `scripts/**/*toss*`, `scripts/server/**`, `scripts/*.{cmd,ps1,vbs}`, `scripts/verify_pipeline_fix.py` 등 |

## Important Constraints

- **Never hardcode API keys** — this is a public repository. All keys via GitHub Secrets only. The guard pattern is `if not API_KEY: skip/return`.
  커밋 전 비밀값 검사: 클론 후 한 번 `python scripts/install_hooks.py` 로 pre-commit 훅을 설치한다(`scripts/check_secrets.py`, 전체 점검은 `--all`, 오탐은 줄 끝 `# secret-ok`). 병합 전 시험(Tests)도 저장소 전체를 같은 검사로 본다.
  비밀 파일(키·토큰·동기화키·`.env`)은 저장소 밖 사용자 폴더의 `.secrets/econ/` 에만 둔다.
- **`alerts_config.json` is intentionally public** — it stores only the watchlist (symbol/name/market) and the global alert switch; alert conditions live in Worker KV. It is a copy: the hourly fetch job writes it from KV `portfolio:config` (`scripts/pull_alerts_config.py`), and the Worker itself never writes to this repo. It contains **no personal holdings** (no average cost, quantity, or purchase FX); the frontend never sends those and the Worker stores whitelisted fields only. Both `GET`/`POST /portfolio` require the `ALERTS_SYNC_KEY` (SHA-256) auth — `GET` takes it **only** from the `X-Sync-Key-Hash` header (the `?keyHash=` query form was removed 2026-09-29).
  **The E2E-encrypted holdings blob (`encHoldings`) lives in Worker KV (`ECON_PORTFOLIO`, key `portfolio:encHoldings`), never in this file** — ciphertext never goes into a public file. Do not re-add it to the file or to the Worker's merge-with-previous logic. The page lock (`js/app4.js`, 투자 현황·설정) is a **device-level UI curtain only**: each browser sets its own PIN on the site (`localStorage.econLockPin_v2` = PBKDF2-SHA256 600k + random salt; unlock flag `sessionStorage.econLockOk_v1`, which the UI gates pre-set). Nothing about it is in a public file. "PIN 잊음" clears it only after the sync key verifies (`POST /sync-key` without `newKey` = check only).
  **Sync key auth has one resolver** — `_verifySyncKey` → `_expectedSyncKeyHash` (worker.js): KV `auth:syncKeyHash` (set from the site by 「키 바꾸기」 → `POST /sync-key` body `{currentKey, newKey}` raw — 해시만으로는 못 바꾼다, old `newKeyHash` = 400 `use_new_key`) wins, else SHA-256 of the secret `ALERTS_SYNC_KEY`. Every authenticated route (`/portfolio` GET·POST, `/portfolio/test`, `/ai`, `/sync-key`) goes through it and `AI_LIMITER` (10/min, incl. GET `/portfolio` — the key can now be a human passphrase). The sender path is separate: header `X-Push-Read-Key` = secret `PUSH_READ_KEY` reads `GET /prefs`(읽기 전용, 다른 메서드 403 `read_only`) and `/push/subscriptions` of the currently valid key's space — CI 는 이것만 받고 동기화 키를 갖지 않는다(GitHub 시크릿 `ALERTS_SYNC_KEY` 는 2026-10-09 삭제, `prefs_client` 의 폴백도 지웠다 — 다시 넣지 말 것. Worker 시크릿 `ALERTS_SYNC_KEY` 는 KV 해시가 없을 때 인증에 쓰이므로 그대로다). `POST /portfolio` 는 `encHoldings` 를 덮기 전 판을 날짜별 `portfolio:encHoldings:prev:<KST 날짜>`(그날 첫 판만, 30일)에 남긴다 — 보유 덮어쓰기는 해시만으로 되기 때문(자동 올림은 키 원문이 없다). Forgotten passphrase → `cloudflare-worker/README.md` 「동기화 키」.
- **`alerts_state.json` 의 `_prefs`(새 화면 조건 발동 기록)는 공개 파일이다** — 조건 id·종류·발동 시각·발생 키 해시만 싣고, 발생 키는 GitHub 시크릿 **`ALERTS_STATE_SALT`** 로 HMAC 한다(`check_alerts._kh`). 이 값은 동기화 키(Worker 시크릿 `ALERTS_SYNC_KEY`)와 **반드시 달라야 한다** — 원문(날짜·asOf·일정 이름)은 누구나 아니까 동기화 키로 HMAC 하면 공개 해시가 그 키의 오프라인 대입 창구가 된다. 미설정이면 `/prefs` 조건 평가를 통째로 건너뛴다(평문 해시로 되돌아가지 않는다). 조건 id·「다시 켜기」(`cond.armedAt`) 규칙은 `app/src/lib/personal/alertStatus.ts` 머리 주석 한 곳.
- **Pages = allowlist deploy (`.github/workflows/pages.yml`, since 2026-09-29)** — only the files listed in `scripts/collect_site.mjs` are public; everything else (this file, `docs/`, `scripts/`, `tests/`, `alerts_config.json`) 404s. **A new file the page fetches must be added to that list** or it 404s in production (local `http.server` still serves it). **Data files are not deployed (2026-11-07)** — the site front `cloudflare-pages/_worker.js` serves the allowlist's `.json` (`DATA_FILES`/`DATA_DIRS`, kept equal to `collect_site.mjs` by `cloudflare-pages/test_proxy.mjs`) straight from the repo: main head SHA from `github.com/<repo>.git/info/refs` (tokenless, reused 20 s) → `raw.githubusercontent.com/<repo>/<sha>/<path>` (immutable, cached long) → else raw `main` (GitHub CDN holds it up to 5 min and ignores query strings — measured) → else the GitHub Pages mirror. Header `x-ecom-src` says which path served it; the watchdog's `check_site_lag` opens the live site and alerts when its `data_meta.lastUpdated` trails the repo by >30 min. Before this, 404 of ~411 deploys/day were data commits and every GitHub blip left a string of failed runs. **So pages.yml deploys only code** — `push`, `workflow_run` of Build Frontend (bot js commits don't fire `on: push`; renaming it breaks deploys silently, `scripts/tests/test_watchdog.py` guards the name and that Market Data Fetch stays out), plus a 6-hourly schedule that keeps the mirror's numbers from going too stale. A new data file the page fetches must go in **both** lists or it is served from the stale mirror. **The deploy step retries twice (after 1 · 3 min, 5 min cap per try)** — every Pages failure since the switch was GitHub-side and transient (500/504 · 「Deployment failed, try again later」 · OIDC timeout · artifact lag), and at ~320 deploys/day one blip used to leave a string of failed runs. The last try has no `continue-on-error` on purpose so a long outage still fails the run for the watchdog (`test_pages_deploy_retries_then_fails_loud`). Rollback: `gh api -X PUT repos/0101-commits/economic-site/pages -f build_type=legacy -f "source[branch]=main" -f "source[path]=/"`.
- **`data.json` is bot-owned** — only `fetch_data.py` writes it. The commit step uses a 5-retry push loop with `reset --hard origin/main` + re-apply to survive concurrent bot pushes.
- **`concurrency: group:`** in all three data workflows prevents simultaneous pushes that would cause non-fast-forward rejections.
- **`validate_data.py` is a hard gate** — it runs before the commit step. If it exits non-zero, `data.json` is not committed and the previous good version is preserved.
- **pykrx pinned at `1.2.8`** — KRX requires login since 2026; `KRX_ID`/`KRX_PW` secrets enable it. Do not unpin without testing KRX login behavior.
- **KIS API disabled by default** (`KIS_ENABLED=0`) — frequent token requests trigger KakaoTalk alerts from Korea Investment Corp. Enable via repo variable `KIS_ENABLED=1` only if needed — the token is no longer kept in the Actions cache (pull-request jobs can read it), so every full run would issue a new one; set up a private place for it first.
- **Study-log data is browser-local only** — the 스터디 기록 page (`page-study`) keeps session metadata in
  `localStorage['econ_study_v1']` and uploaded media blobs in `IndexedDB(econStudyDB/files)`. Never route these
  through `data.json`, the Worker, or the repo; media files would blow up repo size and leak private recordings.
  Cross-device transfer is by explicit JSON export/import only. CSP carries `media-src 'self' data: blob:` solely
  so those local blobs can play — do not widen it further.
## Local Development

There is no dev server or build process. Open `index.html` directly in a browser, or serve it:

```bash
python -m http.server 8000
# then open http://localhost:127.0.0.1:8000
```

The browser will fetch `data.json` from the same origin. For local testing with a live data pipeline, manually trigger `fetch-data` via Actions → workflow_dispatch.

To run data scripts locally (requires secrets as env vars):

```bash
pip install requests yfinance "pykrx==1.2.8" beautifulsoup4 lxml matplotlib
KRX_ID=... KRX_PW=... FRED_API_KEY=... python scripts/fetch_data.py
python scripts/validate_data.py   # verify output
```

**맥에서는** 이 문서의 `python …` 을 `python3 …` 로 친다(`.venv` 를 켰으면 그대로). 비밀 파일 자리는 `~/.secrets/econ/`, 토스 수집기의
전용 커밋 폴더는 `~/Library/Application Support/economic-site-toss-push`. 맥을 수집기로 켜지 말 것 — 토스 토큰은 클라이언트당 1개라
서버와 PC 의 토큰을 끊는다(꼭 필요하면 `docs/TOSS_SERVER.md` 11장의 대기 역할로).
맥에서 시험은 병합 전 시험과 같은 글꼴로 돌린다 — 맥 기본 글꼴(AppleGothic)은 굵은 글자가 없고 폭이 달라 카드 겹침 시험 2건이 걸린다.
`~/kofonts` 에 `NotoSansKR-Regular.otf` · `NotoSansKR-Bold.otf` 를 받아 두고(주소는 `.github/workflows/tests.yml` 의 「Korean fonts」)
`KO_FONT_PATH=~/kofonts python3 -m pytest scripts/tests -q`.
