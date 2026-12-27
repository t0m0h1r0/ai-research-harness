# 引数：置き場 B（tree・base・m・台本を写した物）、流す台本。root で始め、専用の名前空間を作り、nobody に落として流す
# 始めの処理の名は systemd にする（arh/doctor の試験が、番号 1 の名を見るため）。中身は bash の写し
set -eu
B=$1; shift
[ "${IN:-}" = 1 ] || { [ -x "$B/systemd" ] || cp /bin/bash "$B/systemd"; exec env IN=1 unshare -m -n -p -i -u --fork --kill-child --mount-proc "$B/systemd" "$0" "$B" "$@"; }
mount --make-rprivate /
mount --bind "$B" /mnt; mount -o remount,bind,ro /mnt
for d in /tmp /var/tmp /run /home /dev/shm "$HOME" /opt; do mount -t tmpfs -o mode=1777,size=4g tmpfs $d; done
ip link set lo up; cd /
setpriv --reuid 65534 --regid 65534 --clear-groups --no-new-privs --bounding-set=-all env -i ADMIN="$HOME" HOME=/tmp/home LANG=C.UTF-8 PATH=/mnt/bin:/usr/bin:/bin "$@"
