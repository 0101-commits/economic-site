#!/usr/bin/env bash
# 수집기를 관리자 권한(sudo)이 없는 전용 계정 tosscollect 로 옮긴다. ubuntu 로 접속해 한 번만 실행한다.
#   bash ~/economic-site/scripts/server/harden_toss_collector.sh          옮기기
#   bash ~/economic-site/scripts/server/harden_toss_collector.sh --undo   되돌리기
# 왜: 수집기는 main 의 코드를 그대로 실행한다. ubuntu 는 암호 없이 관리자 명령을 쓸 수 있어, main 에 나쁜 코드가 들어가면 서버 전체를 내준다.
# 옮기기 전에 지금 방식으로 한 번 돌려 정상인지 보고, 옮긴 뒤 한 번 더 돌린다. 실패하면 스스로 되돌린다.
set -euo pipefail

[ "$(id -u)" -ne 0 ] || { echo "root 가 아닌 일반 사용자(ubuntu)로 실행하세요."; exit 1; }
sudo -n true 2>/dev/null || { echo "sudo 를 쓸 수 없는 계정입니다."; exit 1; }
ME=$(id -un); MY_GROUP=$(id -gn)
U=tosscollect; H=/var/lib/$U
OLD=$HOME/economic-site; NEW=$H/economic-site
E=/etc/economic-site; LOG=/var/log/toss-snapshot.log
UNIT=toss-snapshot.service; SVC=/etc/systemd/system/$UNIT; BAK=/var/backups/$UNIT.before-tosscollect

run_once() { sudo systemctl reset-failed "$UNIT" 2>/dev/null || true; sudo systemctl start "$UNIT"; }
undo() {
  sudo test -f "$BAK" || { echo "되돌릴 옛 설정이 없습니다($BAK)."; return 1; }
  sudo systemctl stop toss-snapshot.timer "$UNIT" 2>/dev/null || true
  sudo cp "$BAK" "$SVC"
  sudo chown -R "$ME:$MY_GROUP" "$E"; sudo chmod 755 "$E"; sudo chmod 600 "$E/toss.env"; sudo chmod 700 "$E/git-cred.sh"
  sudo chown "$ME" "$LOG"
  sudo systemctl daemon-reload; sudo systemctl start toss-snapshot.timer
  echo "되돌림: 수집기가 다시 $ME 계정으로 돕니다."
}
if [ "${1:-}" = --undo ]; then undo; exit; fi

[ -f "$SVC" ] || { echo "$SVC 가 없습니다(cron 방식은 이 스크립트로 옮기지 못합니다)."; exit 1; }
if grep -q "^User=$U$" "$SVC"; then echo "이미 $U 계정으로 돌고 있습니다."; exit 0; fi

echo "[1/5] 지금 방식으로 한 번 실행"
run_once || { echo "옮기기 전부터 실패합니다. 먼저 고치세요: tail -n 30 $LOG"; exit 1; }

echo "[2/5] 계정과 폴더"
id "$U" >/dev/null 2>&1 || sudo useradd --system --user-group --home-dir "$H" --shell /usr/sbin/nologin "$U"
sudo install -d -o "$U" -g "$U" -m 750 "$H"
sudo systemctl stop toss-snapshot.timer
sudo cp -n "$SVC" "$BAK" 2>/dev/null || true
# EXIT 로 건다: ERR 은 함수(run_once) 안의 실패와 접속 끊김을 놓친다
trap 'echo "중간에 실패해 되돌립니다."; undo' EXIT
sudo rm -rf "$NEW"; sudo cp -a "$OLD" "$NEW"; sudo chown -R "$U:$U" "$NEW"

echo "[3/5] 비밀값과 로그 권한"
# 비밀값은 root 것으로 두고 수집기는 읽기만 한다
sudo chown -R "root:$U" "$E"; sudo chmod 750 "$E"; sudo chmod 640 "$E/toss.env"; sudo chmod 750 "$E/git-cred.sh"
sudo chown "$U" "$LOG"

echo "[4/5] 실행 설정"
sudo tee "$SVC" >/dev/null <<UNITEOF
[Unit]
Description=Toss snapshot collector
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=$U
Group=$U
Environment=HOME=$H
ExecStart=/bin/bash $NEW/scripts/server/run_toss_snapshot.sh
TimeoutStartSec=600
UMask=0077
NoNewPrivileges=yes
CapabilityBoundingSet=
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX AF_NETLINK
ReadWritePaths=$H $LOG
UNITEOF
sudo systemctl daemon-reload

echo "[5/5] 새 계정으로 한 번 실행"
run_once
if sudo -u "$U" sudo -n true 2>/dev/null; then echo "$U 계정이 sudo 를 쓸 수 있습니다."; exit 1; fi
sudo systemctl start toss-snapshot.timer
trap - EXIT
echo "끝: 수집기가 $U 계정으로 돕니다. 마지막 기록: $(sudo grep -E '\] exit [0-9]+' "$LOG" | tail -1)"
echo "며칠 정상이면 옛 폴더를 지워도 됩니다: rm -rf $OLD   (지우면 --undo 는 못 씁니다)"
echo "상태 점검: sudo -u $U bash $NEW/scripts/server/healthcheck.sh"
