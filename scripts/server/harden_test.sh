#!/usr/bin/env bash
# harden_toss_collector.sh 시험(CI 전용 — 실제 서버에서 돌리지 말 것). 가짜 수집기로 권한만 확인한다.
set -euo pipefail
[ "${CI:-}" = true ] || { echo "CI 에서만 돌립니다."; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd); R=$HOME/economic-site; S=$R/scripts/server; E=/etc/economic-site; LOG=/var/log/toss-snapshot.log
ok() { echo "OK  $1"; }; bad() { echo "틀림  $1"; sudo tail -n 20 "$LOG"; exit 1; }
mkdir -p "$S"; cp "$HERE"/*.sh "$S"; git -C "$R" init -q
# 가짜 수집기: 비밀값을 읽고, 저장소와 로그에 쓰고, 하면 안 되는 일이 되는지 적는다
cat >"$S/run_toss_snapshot.sh" <<'RUN'
#!/usr/bin/env bash
exec >>/var/log/toss-snapshot.log 2>&1
exec 9>/tmp/toss-snapshot.lock; flock -n 9 || exit 9
. /etc/economic-site/toss.env || exit 1
cd "$(dirname "$0")/../.." || exit 1
echo x >written || exit 3
[ "$(/etc/economic-site/git-cred.sh get | tail -1)" = "password=fake" ] || exit 4
git status --short >/dev/null || exit 5
curl -fsS -m 20 -o /dev/null https://github.com/robots.txt || exit 6
W=no; (: >>/etc/economic-site/toss.env) 2>/dev/null && W=yes   # 열어 보기만 한다
A=no; sudo -n true 2>/dev/null && A=yes
O=no; ls /home/runner >/dev/null 2>&1 && O=yes
echo "who=$(id -un) sudo=$A secret_write=$W home=$O"
[ ! -f fail-me ] || [ "$(id -un)" != tosscollect ] || { echo "일부러 실패"; exit 7; }
echo "[t] exit 0"
RUN
sudo mkdir -p "$E"; sudo chown "$USER" "$E"; printf 'GH_TOKEN=fake\n' >"$E/toss.env"; chmod 600 "$E/toss.env"
printf '#!/bin/sh\n. /etc/economic-site/toss.env\necho username=x\necho "password=$GH_TOKEN"\n' >"$E/git-cred.sh"; chmod 700 "$E/git-cred.sh"
sudo touch "$LOG"; sudo chown "$USER" "$LOG"
printf '[Service]\nType=oneshot\nUser=%s\nExecStart=/bin/bash %s/run_toss_snapshot.sh\n' "$USER" "$S" | sudo tee /etc/systemd/system/toss-snapshot.service >/dev/null
printf '[Timer]\nOnCalendar=yearly\n[Install]\nWantedBy=timers.target\n' | sudo tee /etc/systemd/system/toss-snapshot.timer >/dev/null
sudo systemctl daemon-reload; sudo systemctl enable --now toss-snapshot.timer
last() { sudo grep '^who=' "$LOG" | tail -1; }
user() { systemctl show -p User --value toss-snapshot.service; }

sudo systemctl start toss-snapshot.service && sudo systemctl start toss-snapshot.service && ok "옮기기 전 방식으로 두 번 돈다" || bad "시험 준비"
touch "$R/fail-me"; if bash "$S/harden_toss_collector.sh" >/tmp/first.txt 2>&1; then bad "실패해야 하는데 통과"; fi
cat /tmp/first.txt; grep -q '\[5/5\]' /tmp/first.txt && sudo grep -q "일부러 실패" "$LOG" && ok "새 계정으로 돌리는 단계까지 가서 실패했다" || bad "옮기기 전에 멈춤"
[ "$(user)" = "$USER" ] && systemctl is-active -q toss-snapshot.timer && ok "새 계정에서 실패하면 스스로 되돌린다" || bad "되돌리기(계정 $(user), 타이머 $(systemctl is-active toss-snapshot.timer || true))"
sudo systemctl start toss-snapshot.service && [[ "$(last)" = "who=$USER "* ]] && ok "되돌린 뒤 옛 계정으로 돈다" || bad "되돌린 뒤 실행"
rm "$R/fail-me"
bash "$S/harden_toss_collector.sh"
[ "$(last)" = "who=tosscollect sudo=no secret_write=no home=no" ] && ok "전용 계정: 관리자 권한, 비밀값 고치기, 남의 폴더 모두 막힘" || bad "권한: $(last)"
systemctl is-active -q toss-snapshot.timer && ok "타이머가 다시 돈다" || bad "타이머"
[ "$(stat -c '%U %a' "$E/toss.env" 2>/dev/null || sudo stat -c '%U %a' "$E/toss.env")" = "root 640" ] && ok "비밀값 권한" || bad "비밀값 권한"
bash "$S/harden_toss_collector.sh" | grep -q 이미 && ok "두 번 돌려도 그대로" || bad "두 번째 실행"
if bash "$S/setup_toss_collector.sh" >/dev/null 2>&1; then bad "설치 스크립트가 덮어씀"; else ok "옮긴 뒤에는 설치 스크립트가 멈춘다"; fi
bash "$S/harden_toss_collector.sh" --undo; sudo systemctl start toss-snapshot.service && [[ "$(last)" = "who=$USER "* ]] && ok "되돌리기" || bad "--undo"
echo "모두 통과"
