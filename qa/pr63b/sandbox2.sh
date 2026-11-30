#!/bin/bash
# E: stronger isolation for code that can write to the real "/": private mount namespace, recording fakes bound over the
# admin commands, the whole root file system and the other disk mounts READ-ONLY, /tmp a throwaway tmpfs holding a copy
# of the tree under test. usage: sandbox2.sh <repo> <cmd...>   (cwd of the command = the copy)
exec unshare -m --propagation private bash -c '
set -e
repo=$1; shift
mount -t tmpfs -o mode=755 none /mnt
cp -a "$repo" /mnt/repo; cp -a "$EXTRA" /mnt/extra 2>/dev/null || mkdir /mnt/extra
printf "#!/bin/sh\necho \"REAL-COMMAND-REACHED \$0 \$*\" >> /mnt/reached.log\nexit 99\n" > /mnt/fake; chmod 755 /mnt/fake; : > /mnt/reached.log; chmod 666 /mnt/reached.log
for c in /usr/sbin/useradd /usr/sbin/usermod /usr/sbin/userdel /usr/sbin/groupadd /usr/bin/loginctl /usr/bin/systemctl; do
  mount --bind /mnt/fake "$(readlink -f $c)"; done
for d in /run/systemd /run/dbus; do [ -d $d ] && mount -t tmpfs none $d; done
mount --rbind / / 2>/dev/null || true
for m in $(findmnt -rno TARGET | grep -v -E "^/(proc|sys|dev|mnt|run)(/|$)" | sort -u); do mount -o remount,bind,ro "$m" 2>/dev/null || true; done
mount -o remount,bind,ro /
mount -t tmpfs none /tmp
for p in /e-probe /etc/e-probe /var/lib/e-probe /srv/e-probe /$(echo home)/e-probe /usr/e-probe; do
  if touch $p 2>/dev/null; then echo "sandbox not read-only: $p"; rm -f $p; exit 1; fi; done
grep -q REAL-COMMAND /usr/sbin/useradd || { echo "fake not in place"; exit 1; }
cd /mnt/repo; set +e
PYTHONDONTWRITEBYTECODE=1 "$@"; rc=$?
echo "--- exit $rc; real commands reached: $(wc -l < /mnt/reached.log)"; cat /mnt/reached.log
' sandbox "$@"
