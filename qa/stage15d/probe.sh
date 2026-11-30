# E: #23 stage 15d helpers with stubs (no role user, nothing real). usage: bash probe.sh   (cwd = this dir)
set -uo pipefail
source ./funcs.sh
sleep() { command sleep 0.2; }
for st in "running stopped None False" "running interrupted None False" "ended completed 0 False" "running None None True" "submitted None None True" "missing"; do
  jst() { printf '%s' "$st"; }; rc=0; r=$(wait_end x 1) || rc=$?; echo "wait_end [$st] -> rc=$rc $r"; done
jst() { return 1; }; rc=0; r=$(wait_end x 1) || rc=$?; echo "wait_end (status unreadable) -> rc=$rc"
for p in 0 1 2 3 127; do pgrep() { [ "$p" = 0 ] && printf '11\n12\n'; return "$p"; }; rc=0; n=$(nsleep) || rc=$?; echo "nsleep (pgrep rc $p) -> rc=$rc n=$n"; done
pgrep() { return 2; }; rc=0; r=$(wait_sleeps 0 1) || rc=$?; echo "wait_sleeps 0 with broken pgrep -> rc=$rc [$r]"
R() { "$@"; }
printf 'v1\n7\n' > f; echo "rread line1=[$(rread f 1)] line2=[$(rread f 2)] absent=[$(rread nofile 1)]"
