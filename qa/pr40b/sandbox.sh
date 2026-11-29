#!/bin/bash
# E: run a command where the real admin commands cannot be reached: private mount namespace, recording fakes bound over
# useradd/loginctl/systemctl (and friends), /etc /usr /var /opt and the superuser home read-only, empty /run/systemd /run/dbus.
# usage: sandbox.sh <log-file-inside-the-namespace's /tmp is printed at the end> <repo> <cmd...>
exec unshare -m --propagation private bash -c '
set -e
repo=$1; shift
mount -t tmpfs none /mnt
printf "#!/bin/sh\necho \"REAL-COMMAND-REACHED \$0 \$*\" >> /mnt/reached.log\nexit 99\n" > /mnt/fake; chmod 755 /mnt/fake; : > /mnt/reached.log; chmod 666 /mnt/reached.log
for c in /usr/sbin/useradd /usr/sbin/usermod /usr/sbin/userdel /usr/sbin/groupadd /usr/bin/loginctl /usr/bin/systemctl; do
  mount --bind /mnt/fake "$(readlink -f $c)"; done
for d in /etc /usr /var /opt "/$(id -un 0)"; do mount --rbind $d $d; mount -o remount,bind,ro $d; done
for d in /run/systemd /run/dbus; do [ -d $d ] && mount -t tmpfs none $d; done
touch /etc/e-probe 2>/dev/null && { echo "sandbox not read-only"; exit 1; }
touch /var/lib/e-probe 2>/dev/null && { echo "sandbox not read-only"; exit 1; }
[ "$(command -v useradd)" = /usr/sbin/useradd ] && grep -q REAL-COMMAND /usr/sbin/useradd || { echo "fake not in place"; exit 1; }
cd "$repo"; set +e
PYTHONDONTWRITEBYTECODE=1 "$@"; rc=$?
echo "--- exit $rc; real commands reached: $(wc -l < /mnt/reached.log)"; cat /mnt/reached.log
' sandbox "$@"
