# 알림 v2 운영서 — 사건 사전 · 원장 · 등급 · 카톡 · 편성표

기획서: https://claude.ai/artifact/93GornDyzLc6rfrZcu4QXV · 계약서: `docs/superpowers/plans/2026-10-05-alerts-v2.md`

## 한눈에

```
수집 런 ─▶ 사건 추출기(scripts/alerts_v2/run.py --mode …)
             사전 events.yml × 번들 값 → 원장 events/YYYY-MM-DD.json(멱등) + events/latest.json(7일)
             └ ALERTS_V2=1 이면: 구독(subscribe) → 편성(schedule) → 발송(deliver: 푸시 · 카톡)
화면: app 받은 알림 = events/latest.json · 사건 탭 = app/src/lib/alerts/dict.json(사전 내보내기)
```

| 런 | 어디서 | 언제(KST) | 사건 |
|---|---|---|---|
| light | `stock-alerts.yml` | 평일 09:00~15:59 · 22:00~06:59 매분(값은 5분) | A1~A3 급변 · A5 서킷 · B2 마디 · U1 · U2 |
| full | `fetch-data.yml` 풀 런 끝 | 매시 :11 | A4 BTC · C1~C8 임계 · 단계 · E2 결과 · E3 · E4 · G2~G5 |
| daily | `fetch-data.yml` 일일 런 끝 | 09:15 · 16:20 · 22:15 | D5 · E5 · F1 · F2 · G1 · H1~H4 + 이력 적재(history_sink) |
| settle | `alerts-v2.yml` | 평일 18:05 | D1~D4 수급 확정 · B1 52주 |
| eve | `alerts-v2.yml` | 매일 21:00 | E1 발표 전날 예고 |
| brief | `briefing.yml` | 07:30 · 12:00 · 16:30 · 토 09:00(+선택 18:30 · 22:40) | 브리핑 6슬롯 — 아침 · 점심 · 마감은 폰 알림도(설정 판 4, 2026-11-20) |

등급 `alarm`(경보 · 즉시 · @everyone) / `alert`(알림 · 하루 상한 6 · 조용한 시간 보류) / `notice`(안내 · 푸시 · 마감 카드 묶음) / `record`(화면만).
꾸러미 `quiet` · `normal`(기본) · `many`. 세기 `normal` 2σ · `big` 2.5σ · `huge` 3σ · `value`.

## 전환 순서(사용자가 하는 일)

### 1. 시크릿 6종(GitHub 4 · Worker 2) — 이것이 없으면 새 화면 조건 · 푸시는 한 건도 안 나간다
```
python scripts/gen_vapid.py mailto:<내 메일>        # VAPID 키 쌍 · subject 안내 출력
python -c "import secrets;print(secrets.token_hex(32))"   # ALERTS_STATE_SALT (동기화 키와 다른 값!)
gh secret set ALERTS_STATE_SALT    # 위에서 만든 값
gh secret set PUSH_READ_KEY        # Worker 와 같은 값 — 구독 목록 · /prefs 읽기(CI 는 동기화 키를 갖지 않는다 — GitHub 시크릿 ALERTS_SYNC_KEY 는 2026-10-09 삭제, 스크립트 폴백도 없음)
gh secret set VAPID_PRIVATE_KEY
gh secret set VAPID_SUBJECT        # mailto:…
```
Worker 쪽(저장소 루트에서, 승인 뒤): `VAPID_PUBLIC_KEY` · `PUSH_READ_KEY` 두 시크릿을 Worker 에 넣고 다시 배포한다. Workers Builds 가 main 푸시를 자동 배포하므로 시크릿만 넣으면 된다.
확인: 새 화면 알림 › 채널 › 「폰 알림」 켜기 → 503 이 아니면 성공. `stock-alerts` 런 로그에 「[prefs] ALERTS_STATE_SALT 없음」이 없어야 한다.

### 2. 카톡 친구 모드(10분) — `docs/KAKAO_SETUP.md ⑤`
보조 계정 만들기 → 본 계정과 친구 → developers 앱 멤버 추가 → 동의항목 `friends` → 보조 계정으로 토큰 발급 → `gh secret set KAKAO_REFRESH_TOKEN` → 저장소 변수 `KAKAO_FRIENDS=1`.
친구 모드가 아니면(`KAKAO_FRIENDS=0` · 친구 목록 403) v2 는 **모든 알림을 메모(나에게 보내기)로 보낸다**(조용한 시간 보류분 포함) — 「나와의 채팅」에 쌓이지만 카카오 정책상 소리는 안 난다. 폰을 울리는 것은 웹앱 푸시다. **2026-10-13 폰 알림 경로 고정: 경제 알림은 웹앱 푸시 + 카톡, 디스코드로는 보내지 않는다**(운영 경고 #시스템만 무음으로 남는다).

### 3. 켜기
```
gh variable set ALERTS_V2 --body 1
```
- 현행 발송 단계가 건너뛰어진다: 종목 조건(check_alerts) · 서킷(check_halts) · 급변(check_swings) · 발표 결과(check_releases) · 메르 임계(check_mer_thresholds) · 정기 시황 6통(kakao-daily 게이트).
- 대신 돈다: 사건 추출 · 발송(run.py) · 브리핑(briefing.yml).
- 되돌리기: `gh variable set ALERTS_V2 --body 0`. 원장은 계속 쓰인다(화면 「받은 알림」은 그대로). 옛 알림 조건은 2026-12-23 부터 공개 파일이 아니라 KV `portfolio:alerts` 에 있다. 옛 발송까지 되살리려면 그 값을 `alerts_config.json` 의 `alerts` 에 다시 넣어야 한다(공개 저장소라 조건이 드러난다).

### 4. 첫날 확인
- `events/latest.json` 이 커밋되는지(`stock-alerts` 「Commit … events/」 단계, `alerts-v2.yml` settle 런).
- 폰 웹앱 알림이 경보 · 알림 · 안내 · 켜진 브리핑마다 울리는지. 카톡은 친구 모드가 아니면 「나와의 채팅」에 메모로 쌓이는지. 디스코드 경제 채널에는 새 글이 없어야 한다(#시스템만, 무음).
- 통수: 평일 울림 4~5 안팎(브리핑 3 + 사건 1~2). 넘으면 설정 꾸러미 `quiet` 로.
- 사이드카 · 서킷: 거래소 공시(KIND)로만 발동 — 발동 뒤 1~2분 안에 「코스피 매도 사이드카 발동 · 11:54 · 코스피200 선물 −5.04%」. 공시를 15분 넘게 못 읽으면 #시스템에 한 줄, 다시 읽히면 「회복」(2026-11-20).

## 설정은 어디에
- 사용자: 새 화면 알림 › 사건 탭(꾸러미 · 갈래 · 사건 낱개 · 내 조건) · 채널 탭(폰 · 카톡 · 울림 채널 · 조용한 시간 · 상한 · 브리핑). Worker KV `/prefs`(v2).
- 운영: 저장소 변수 `ALERTS_V2` · `KAKAO_FRIENDS`, 시크릿 위 6종 + 디스코드 #시스템 웹훅 + 카카오 2.
- 사전: `scripts/alerts_v2/events.yml` — 사건을 더하거나 임계를 바꾸는 유일한 자리. 바꾼 뒤 `python scripts/alerts_v2/export_dict.py` 로 화면 사전을 다시 내보내고 커밋(파리티 검사 `test_v2_parity.py` 가 어긋남을 잡는다).

## 원장 읽는 법
`events/2026-10-02.json` 한 행 = 한 사건. `key` 가 멱등 열쇠(`사건:대상:방향:기준일`), `sent` 가 채널별 결과(`push` 큐 건수 · `kakao` · `memo` · `bundled` 묶음 · `held` 조용한 시간 보류 — `discord` 는 2026-10-13 전 옛 행에만). 사용자 조건 행은 `cond`(조건 id)만 있고 임계값은 없다.
드라이런: `ALERTS_V2=1 python scripts/alerts_v2/run.py --mode light --dry-run --now 2026-10-02T22:16+09:00`.

## 멤버 알림
멤버는 자기 설정으로 판정하고 폰 알림(푸시)만 받는다. 카톡은 마스터만 받고, 멤버의 내 조건(U1 · U2 · 종목 B1)은 공개 원장(`events/`)에 남지 않고 그 사람 칸(Worker `fired:<uid>`)에만 남는다. **조용한 시간에 걸린 멤버 알림은 아침에 다시 오지 않는다.** 마스터는 밤사이 보류분이 아침 카드에 합류하지만, 멤버에겐 아침 합류가 없다. 그래서 멤버의 내 조건은 조용한 시간에 넘으면 푸시 없이 「받은 알림」(`/fired`)에만 남고, 그 넘음은 쓴 것으로 친다(같은 넘음으로 다시 울리지 않음). 멤버의 시장 사건이 조용한 시간에 걸리면 그 통은 보내지 않는다.

### 사람별 발송
- 판정·발송은 사람마다 한 바퀴씩 돈다. 설정은 Worker `/prefs/all`, 폰 기기는 `/push/subscriptions/all` 에서 한 번에 받아 사람(uid)별로 묶는다. 푸시는 uid 별 큐로 나가고, 카톡은 마스터만 받는다.
- 멤버의 내 조건 발생은 `deliver.post_fired`(`PUSH_WRITE_KEY`)로 Worker `/fired` 에 보낸다. 시장 사건은 공개 원장 그대로 쓰되 멤버 쿨다운은 같은 키의 공개 이력 행이 앞에 있으면 쉰다.
- 폴백: `/prefs/all` · `/push/subscriptions/all` 을 못 읽거나 `PUSH_WRITE_KEY` 가 없으면 마스터 기존 경로만 돌고 멤버 몫은 건너뛴다(마스터 알림은 영향 없음).

## 왜 안 울렸나(자주 묻는 것)
| 증상 | 원인 | 확인 |
|---|---|---|
| 아무것도 안 옴 | `ALERTS_V2` 가 0 | `gh variable list` |
| 폰 알림 · 카톡 없음 | 시크릿 6종 · 폰 구독 · 친구 모드 | 런 로그 「[push] …」 「[v2] 카톡 …」 「PUSH_READ_KEY」 |
| 조건을 만들었는데 안 옴 | 동기화 꺼짐(이 기기에만) · 사전이 그 대상에 그 사건을 허용하지 않음 | 조건 행 상태 「이 기기에만」 |
| 가격 조건(U1)이 안 옴 | 넘는 순간만 울림 — 저장할 때 이미 넘어 있었으면 되돌아갔다 다시 넘을 때부터. 사용자 조건은 stock-alerts(light) 런만 판정 | `alerts_state.json._prefs[조건 id].side`(u 위 · d 아래) · 조건의 `armSide`(Worker 재배포 전엔 버려짐) |
| 같은 사건이 두 번 | 원장 key 가 다름(기준일 다른 두 값) | `events/` 두 행의 `asOf` |
| 밤에 안 오고 아침에 묶여 옴 | 조용한 시간 23:00~07:00 보류(설계) | 아침 카드 「밤사이 알림 N건」 |
| 서킷이 울렸는데 추정 표시 | 지수 대리 추정(선물 없음) | 제목 「(추정)」 |

## 게이트
`python -m pytest scripts/tests -q`(CI 세 워크플로 + alerts-v2 + briefing 이 발송 앞에서 돌린다 · 통과 마커 캐시) — v2 검사는 `test_v2_*.py`.
