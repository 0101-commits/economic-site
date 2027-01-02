---
paths:
  - ".github/**"
  - "scripts/requirements/**"
  - "scripts/tests/test_*workflow*"
  - "cloudflare-pages/**"
---

## GitHub Actions Workflows

| Workflow | Schedule | Secret dependencies |
|----------|----------|---------------------|
| `fetch-data.yml` | Every 10 min (market hours), hourly (off-hours), daily KST 09/16/22 | `KRX_ID`, `KRX_PW`, `FRED_API_KEY`, `ECOS_API_KEY`, `REALESTATE_API_KEY`, `KOSIS_API_KEY`, `DATA_GO_KR_API_KEY`, `TWELVEDATA_API_KEY` (optional, 해외지수 2순위), `KIS_APP_KEY`/`KIS_APP_SECRET` (optional), `NAVER_CLIENT_ID`/`NAVER_CLIENT_SECRET` (optional), `GEMINI_API_KEY`/`OPENAI_API_KEY` (for AI briefing) |
| `kakao-daily.yml` | Weekdays 07–22 KST hourly, weekends **and KR public holidays** 11 & 17 KST (Sunday 17h = weekly report mode; holiday detection = gate step via Nager.Date API, fail-open to weekday, `KR_HOLIDAY` env → script) | `KAKAO_REST_API_KEY`, `KAKAO_REFRESH_TOKEN` |
| `stock-alerts.yml` | Every 5 min during KR/US market hours | same Kakao secrets |
| `link-check.yml` | Mon 06:00 KST | none |
| `notice-check.yml` (Notice Check) | Mon 09:20 KST | `DISCORD_WEBHOOK_SYSTEM`, `GEMINI_API_KEY`(없으면 키워드만) — 제공기관 공지판 새 글 중 주소·종료·한도 관련만 #시스템 |
| `health-report.yml` (Health Report) | 월요일 09:30 KST(주간, 2026-12-03 월 → 주) | `DISCORD_WEBHOOK_SYSTEM` — 지표 상태·발표 틈(gap)·원천별 실패·10번 넘게 이어진 실패·거시 묶음 수집·교차검증·지난주 대비 한 통. 맨 위는 「먼저 볼 것」 = 열 번 넘게 이어진 실패 + 7일 넘은 병합 요청(공개 저장소만 — 열쇠 없이 묻는다). 같은 날 두 번 보내지 않는다(손으로 켠 것은 늘 보낸다). 못 보내면 상태를 덮지 않고 실패로 끝난다 |
| `master-snapshot.yml` | 화~토 07:10 KST | `MASTER_HOLD_KEY`, `PUSH_READ_KEY`, `PUSH_WRITE_KEY` |
| `tests.yml` (Tests, 병합 전 시험) | PR → main | none — 운영 시험 관문 두 환경(light = stock-alerts·kakao-daily, full = fetch-data)으로 `scripts/tests` 전체 + 새 화면 시험 · 빌드(app = 화면 배포와 같은 명령) · 화면 옮기기 시험(`app/tests/move.mjs`, 앱 안에서 메뉴를 옮길 때만 깨지는 것) + 서버 시험(worker = `cloudflare-worker/test_*.mjs` · `cloudflare-pages/test_proxy.mjs`) + 저장소 전체 비밀값 검사(`check_secrets.py --all`). 패키지 목록은 `test_ci_tests_workflow.py` 가 운영 pip install 과 맞춘다 |

**파이썬 꾸러미는 잠금 파일로만 설치한다**(`scripts/requirements/*.txt` — 딸린 꾸러미까지 판 · 해시, 2026-12-25). 바꾸거나 새로 고칠 때(한 달에 한 번쯤 · 보안 공지가 있을 때):
`scripts/requirements/*.in` 의 판을 고치고 `python scripts/requirements/lock.py`(uv 필요, 닷새 전까지 올라온 판만 씀)를 돌린 뒤 `.in` · `.txt` 를 함께 PR 로 올린다. Tests 가 같은 파일로 전부 설치해 본다 — `.txt` 는 손으로 고치지 말 것.
설치 단계에는 비밀값을 두지 않는다(`scripts/tests/test_workflow_installs.py`).

**하루 · 주 한 번 도는 작업은 서버가 깨운다**(2026-12-29) — `master-snapshot` · `link-check` · `notice-check` · `health-report` 는 GitHub 예약만으로는 2~6시간 늦었다
(마스터 스냅샷 07:10 → 13:10). `worker.js` 의 `CHORE_DISPATCH`(UTC)가 그 시각에 깨우고, `schedule` 은 깨움이 빠진 날의 백업이다. 시각을 바꾸면
표와 cron 을 함께 고친다(`test_slot_schedule.py` 가 대조). 새로 더하는 작업은 하루 두 번 돌아도 괜찮아야 한다 — 서버는 그 분과 다음 분에 두 번 깨우므로, 상태를 저장소에 올리는 작업은 `ref: main` 으로 받아 앞 런이 올린 것에서 시작한다.

**실행 실패 알림은 watchdog 한 곳**(2026-12-29) — GitHub 의 실행 실패 알림은 꺼 두었다(안 읽은 461건에 묻혀 아무도 안 봤다). 예약 · 서버 깨움 · 푸시로 스스로 도는
작업을 새로 만들면 `watchdog.py` 의 `WATCH` 와 `watchdog.yml` 의 `workflow_run` 목록에 함께 넣는다(`test_every_unattended_workflow_is_watched`).

**토큰 만료 예정도 30분 감시가 본다**(2026-12-29): 서버 상태(`GET /health` 의 `ghTokenExpires`. 누구나 볼 수 있어 31일보다 많이 남았으면 날짜 대신 `later`)에서 자동 작업을 깨우는 GitHub 토큰의 만료일을 읽어 30일 · 7일 전에 한 번씩 알린다. 비밀값이 필요 없다(따로 있던 `token-expiry.yml` 은 없앴다)

**#시스템 회복 한 줄**(2026-11-10): watchdog silence 감시가 알림이 나간 실패 · 끊김이 풀리면 「✅ 회복」을 무음으로 남긴다
(`check_recovered`) — 채널의 마지막 글 = 지금 상태. 그 전엔 마지막 글이 늘 옛 오류라 「계속 실패 중」으로 읽혔다.

**서버가 깨운 것과 손으로 돌린 것을 이벤트 이름으로 가르지 말 것**(2026-12-29): 서버가 작업 파일을 바로 부르면 둘 다 `workflow_dispatch` 다.
자동일 때만 하는 일(중복 발송 막기)은 입력 `auto`(작업 파일)와 `AUTO_RUN`(스크립트)을 본다. fetch-data 는 입력 `mode` 로 가른다(비면 손으로 돌린 것).
조건을 고치면 `node cloudflare-worker/test_start.mjs` 가 두 방식의 값을 견준다.

Trigger `fetch-data` or `kakao-daily` manually via **Actions → workflow_dispatch** for testing (leave `auto`, `mode`, `macro` empty).
