#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""서버에 저장한 관심종목과 알림 설정을 alerts_config.json 에 옮긴다 — 매시 수집(fetch-data.yml)이 자료를 받기 전에 돈다.

저장은 서버가 한다(Worker KV portfolio:config). 이 파일은 읽는 스크립트들(check_alerts, fetch_data, fetch_fundamentals,
fetch_toss_snapshot, send_kakao_digest, stock_reasons)이 쓰는 사본이라, 손으로 고치면 다음 옮기기에서 되돌아간다.
종전에는 서버가 이 파일을 저장소에 직접 올려서, 공개 서버에 코드 쓰기 토큰이 있어야 했다(2026-12-29).

받지 못하거나 모양이 다르면 지금 파일을 그대로 둔다. 종료 코드는 늘 0(수집을 막지 않는다).
"""
import json
import os
import sys

import prefs_client
from alerts_v2.subscribe import PREFS_URL
from check_secrets import alert_config_violation

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "alerts_config.json")


def main():
    cfg = prefs_client.fetch_config(PREFS_URL)
    if cfg is None:
        print("[config] 서버에서 받은 것이 없음(저장한 적 없음 또는 위의 까닭) — 지금 파일 그대로")
        return 0
    tracking = cfg.get("tracking") if isinstance(cfg, dict) else None
    text = json.dumps(cfg, ensure_ascii=False, indent=2) + "\n"
    why = alert_config_violation(text)
    if not isinstance(tracking, dict) or not isinstance(tracking.get("items"), list) or cfg.get("alerts"):
        why = why or "모양이 다르거나 알림 조건이 섞임"
    if why:
        print(f"::warning title=관심종목 옮기지 않음::{why}")
        return 0
    try:
        with open(PATH, encoding="utf-8") as f:
            if json.load(f) == cfg:
                print("[config] 바뀐 것 없음")
                return 0
    except (OSError, ValueError):
        pass
    with open(PATH, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"[config] 관심종목 {len(tracking['items'])}개를 옮김(저장 {cfg.get('updatedAt')})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
