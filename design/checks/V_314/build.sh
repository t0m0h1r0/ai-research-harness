. /mnt/lib.sh
echo "== 隔離の確かめ"; iso || { echo "隔離できていない：流さない"; exit 3; }
U=https://github.com/t0m0h1r0/ai-research-harness.git
rm -rf /opt/arh-tool /opt/arh-hooks /opt/arh-tool-local @H@/work @H@/team
git clone -q --no-tags --single-branch -b v0.8.0 $U $A 2>&1 | grep -v -i detached; 
git -C $A remote set-head origin -d 2>/dev/null; git -C $A repack -adq; git -C $A prune --expire=now
git -C $A rev-parse HEAD; git -C $A cat-file -t c3299e931daabc0347a2d791b17e7c1fcd8de998 2>&1 | head -1
mkdir -p /opt/arh-hooks $L @H@/work/basilisk-cupy
git -C $A show a20a042b:tools/ops/hooks/session_start.py > $HK
tar -C /mnt -xf /mnt/old.tar -C /opt/arh-hooks 
printf 'forbidden = ["fake-forbidden-value-xyz"]\n' > $L/leak-local.toml; git -C $A rev-parse HEAD > $L/pin
touch @H@/work/.arh-env
for c in @H@/work/basilisk-cupy @H@/work/session-a/basilisk-cupy; do mkdir -p $c; git -C $c init -q; install -m755 $A/arh/hooks/pre-push $c/.git/hooks/pre-push; done
echo host-note > /tmp/host; python3 -I $A/tools/ops/team.py build @H@/team --host-file /tmp/host | tail -2
show
echo "  設定（v0.8.0 の道具が @H@/team に作る物）の SHA-256：$(sha256sum $ST | cut -c1-64)"
git -C $A status --porcelain | head
mkdir -p /mnt/work; tar -C / -cf /mnt/work/base.tar opt/arh-tool opt/arh-hooks opt/arh-tool-local root/work root/team
