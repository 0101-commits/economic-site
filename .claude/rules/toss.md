---
paths:
  - "scripts/**/*toss*"
  - "scripts/server/**"
  - "scripts/*.{cmd,ps1,vbs}"
  - "scripts/verify_pipeline_fix.py"
  - "toss_snapshot.json"
  - "docs/TOSS_SERVER.md"
---

## Local Toss collector (this PC, not CI)

Toss Open API binds every client to an **IP allowlist** (WTS → 설정 → Open API → 허용 IP 관리).
There is no CIDR or wildcard entry, so CI can never be allowlisted. The collector runs here
instead and hands its result to the cloud pipeline through the repo.

**2026-09-30 부터 수집기는 둘이다.** 주(primary) = Oracle Cloud 무료 등급 Ubuntu 서버(고정 IP, systemd 타이머
15분, `scripts/server/`, 설치·운영 안내 `docs/TOSS_SERVER.md`, 접속 정보는 비공개 운영서 참고). 대기(standby) = 이 PC(`TOSS_SNAPSHOT_ROLE=standby` 사용자 환경변수): origin 스냅샷의 `host` 가
자기와 다르고 40분 이내면 수집을 건너뛴다. 왜 둘을 동시에 돌리지 않는가 — 토스는 클라이언트당 토큰 1개라 재발급이
상대 토큰을 즉시 무효화한다(`token-revoked` 실측). 서버 쪽 함정: 저장소는 `--depth 1` 로만 복제(전체 14,500커밋은
1vCPU 에서 index-pack 10분+), 실행 스크립트는 매번 `origin/main` 으로 강제 복귀(rebase 충돌을 방치하면 detached
HEAD 로 매 실행 실패). 서버 비밀값은 `/etc/economic-site/toss.env`(600) 한 곳.

| Piece | What it does |
|-------|--------------|
| `scripts/fetch_toss_snapshot.py` | Fetches indices, the KTB curve, gainer/loser rankings (stocks **and** ETFs, KOSPI+KOSDAQ), trading-amount + Toss-retail rankings, KOSPI investor flows, **per-stock flows for the tracked watchlist** (investor/short-selling/credit/lending/program/warnings — `stockData`), the KR market calendar and the USD/KRW quote; writes `toss_snapshot.json`; `--push` commits and pushes it |
| `scripts/run_toss_snapshot.cmd` | The actual runner. **ASCII only** — cmd.exe parses batch files in the OEM code page, so UTF-8 Korean comments get executed as commands (seen as exit 9009) |
| `scripts/run_hidden.vbs` | Task Scheduler entry point for every local task (`wscript.exe //B //Nologo run_hidden.vbs <name>.cmd`). Runs the named `.cmd` in the same folder with no window and returns its exit code, so `RestartOnFailure` still works. **`<Hidden>` in the task XML does not hide the console** — it only hides the task in the scheduler UI, so a `.cmd` action under `InteractiveToken` flashed a window 45×/weekday (2026-09-08). Run the `.cmd` directly when you want to watch it |
| `scripts/verify_pipeline_fix.py` + `run_verify_fix.cmd` + `register_verify_task.ps1` | **관측 종료 — 예약 작업 `EconSite-FixVerify` 는 2026-09-22 삭제했다**(1주 실측에서 최대 간격 101분, 스테일 경고 0건·자동 디스패치 0건). 스크립트는 남겨 둔다: 같은 종류의 관측이 다시 필요하면 `register_verify_task.ps1` 로 되살린다. Post-fix observation for the 2026-09-08 change. Measures `data.json` commit gaps against the *slot-time* threshold, counts `fetch-data` `workflow_dispatch` runs (the only proxy for ⚙️ warnings — Discord is not readable and actor cannot separate bot from human), counts off-hours `:35` top-ups, and reads the Toss task's exit codes; reports to Discord `#시스템`. |
| `scripts/register_toss_task.ps1` | Registers the `EconSite-TossSnapshot` task from XML (PowerShell 5.1's `New-ScheduledTaskTrigger` cannot set a logon `Delay` or a repetition) |

The machine is not on 24/7, so four things cover the gaps: a logon trigger with a 3-minute
delay, **15-minute** runs on weekdays 09:00–20:00 (2026-08-20, was hourly), a 15:45 run right
after the close, and `StartWhenAvailable` to catch up on anything missed while the PC was off.

Downstream of the snapshot (2026-08-20 full-adoption plan, artifact bf927a4a):
- `fetch_data.py` consumes `indices` (same-day only), `etfMovers`, `rankings` →
  `data.json.rankingsKr` (same-day only), `stockData` → `data.json.stockFlows`
  (records carry dates, any age), `marketCalendarKr`, and cross-checks `usdkrw`
  (`diagnostics.fxTossCross`, never overrides). Per-stock flow units are **shares**,
  not KRW — the Toss endpoints have no amount fields.
- The frontend renders `stockFlows` in the 종목분석 tab (`_pfFlowsRender` in app6.js:
  investor bars + short/credit/lending/program chips + warning badges + market cap
  from `shares × price`) and `rankingsKr` on the equity page (`buildEquityRankings`,
  rows deep-link to 종목분석). Widgets hide when data is absent — no fallback source.
- `check_alerts._check_toss_warnings` diffs per-stock `warnings` against
  `alerts_state.json`'s `_tossWarnings` key and posts designation changes
  (투자경고/단기과열/…) to the alerts Discord channel. First observation is
  baseline-only (no spam on reintroduction).
- The `kakao-daily.yml` holiday gate trusts `marketCalendarKr` first (KRX-accurate)
  when its `today.date` matches, falling back to Nager.Date otherwise.
- `_is_valid_mover_list(allow_extreme=True)` is used for Toss rankings: the
  "limit-up majority = garbage" rule false-positives on real KOSDAQ-inclusive
  top-10 lists (measured 6/10 on 2026-08-20); official `changeRate` can't have
  the column-misalignment garbage that rule was built for.
- Toss issues **one valid token per client** — a re-issue kills the previous token.
  `toss_api.py` shares tokens across processes via `%TEMP%\toss_token_cache.json`
  and re-issues once on 401.

**On this PC the collector never touches the repo folder's working tree (2026-11-04).** It used to
`pull --rebase --autostash` and, on conflict, `reset --hard origin/main` in this folder — that wiped a
person's uncommitted edits (6 files lost at 13:53). Now `git_push()` commits from a dedicated
`--no-checkout` worktree (`%LOCALAPPDATA%\economic-site-toss-push`, override `TOSS_PUSH_DIR`) that holds only
`toss_snapshot.json`, pushes `HEAD:main`, and then fast-forwards this folder **only if it is on `main` with no
tracked changes** (so the collector script itself still updates). The server (Linux) keeps the old path — its
clone is collector-only. Guard: `scripts/tests/test_toss_push_dir.py`.

Because it runs often, the script hashes only the fields `fetch_data.py` consumes and skips
rewriting the file when nothing moved — otherwise every run would be a commit. `usdkrw` is
deliberately outside that hash: it drifts around the clock and nothing reads it. A no-change
run never bumps `generatedAt`; a fresh timestamp on stale data would defeat the consumer's
freshness guard. Whether to push is decided by `git status`, not the hash, so a file left
dirty by a failed push is retried on the next run.

Credentials are the user env vars `TOSS_CLIENT_ID` / `TOSS_CLIENT_SECRET`. If they are
missing the script exits 1 with a log line and the pipeline just falls back.

### Connection status surfaced to the UI

`fetch_data.toss_connection_status()` turns the snapshot's `generatedAt` into
`data.json.diagnostics.toss` = `{state, generatedAt, ageMinutes, supplied, reason}`.
`state` is `LIVE` (≤2 h, one scheduler tick of slack), `IDLE` (older, but it is a KR holiday /
weekend / outside 09:10–16:00 — the collector does not rewrite an unchanged file, so an aging snapshot
is normal; 2026-09-24), `STALE` (≤96 h during business-day market hours — the collector PC is likely
off), or `OFFLINE` (missing / unparsable / older). `IDLE` is silent in the UI like `LIVE`. `supplied` is read back out of
`data["sources"]`, so a block only counts as Toss-provided when the label says it actually was.

`_tossChipHtml()` (`js/app1.js`) renders it next to the header timestamp and **stays silent on
`LIVE`** — a chip that is always present stops being a warning. Without this the fallback was
invisible: when the collector PC is off, indices/KTB/rankings/investor flows quietly switch to
pykrx/yfinance while the numbers on screen look unchanged.

Regression test: `python scripts/tests/test_toss_status.py` (12 cases — boundaries, missing
snapshot, unparsable timestamp, clock skew, weekend/holiday IDLE via today or yesterday's calendar).

**Toss daily candles are an integrated session** (pre-market + regular + after-hours), so
their close is not the base price percentage moves are quoted against. Use `rankings()`'s
`changeRate` for per-stock moves. Indices have no after-hours print and are safe.
