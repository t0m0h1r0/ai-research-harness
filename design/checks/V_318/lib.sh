A=/opt/arh-tool; HK=/opt/arh-hooks/session_start.py; L=/opt/arh-tool-local; ST=@H@/team/.claude/settings.json
sh1(){ sha256sum "$1" 2>/dev/null | cut -c1-12; }
iso(){ # 偽物が使われている事を先に確かめる。1 つでも外れたら流さない
  local ok=1; c(){ if eval "$2"; then echo "  ok  $1"; else echo "  NG  $1"; ok=0; fi; }
  c "利用者は nobody・権能なし" '[ "$(id -u)" = 65534 ] && grep -q "^CapEff:.0000000000000000" /proc/self/status && grep -q "^NoNewPrivs:.1" /proc/self/status'
  c "/opt と @H@ は偽物の印がある" '[ -f /opt/FAKE ] && [ -f @H@/FAKE ]'
  c "本物の道具・一覧・認証の置き場が見えない" '[ ! -e @H@/.config ] && [ ! -e @H@/.claude ] && [ ! -e @H@/.gitconfig ] && [ ! -e @H@/.ssh ] && [ -z "$(find /run /home -mindepth 1 ! -path /run/mount)" ]'
  c "/etc・/usr・/var/lib に書けない" '[ ! -w /etc ] && [ ! -w /usr/bin ] && [ ! -w /var/lib ]'
  c "書ける所（/opt・@H@・/mnt・一時の物・/proc・/dev のほか）が無い" '[ -z "$(find / \( -path /proc -o -path /sys -o -path /dev -o -path /opt -o -path @H@ -o -path /mnt -o -path /tmp -o -path /var/tmp -o -path /run -o -path /home \) -prune -o -writable \! -type l -print 2>/dev/null | head -3)" ]'
  c "外の網に届かない" '[ -z "$(ip route)" ] && [ "$(ip -o link | grep -vc " lo:")" = 0 ]'
  c "本物の git の送り先に push が失敗する" '! git -c credential.helper= push -q --dry-run https://github.com/t0m0h1r0/ai-research-harness.git HEAD:refs/heads/x 2>/dev/null'
  c "gh は認証なし" '! timeout 10 gh auth status >/dev/null 2>&1'
  c "ほかの処理が見えない" '[ "$(ps -eo pid | wc -l)" -lt 12 ]'
  c "github.com は偽の送り先" 'curl -s --cacert /mnt/cert.pem https://api.github.com/x | grep -q "{}"'
  [ $ok = 1 ]; }
show(){ echo "  [状態] 道具 $(git -C $A rev-parse --short=8 HEAD) pin $(cut -c1-8 $L/pin) 変更 $(git -C $A status --porcelain | wc -l) | hook $(sh1 $HK) | 控え $(sh1 $HK.before-team) v063 $(sh1 $HK.before-team.v063) | 設定 $(sh1 $ST) | 置き場 $(ls /opt/arh-hooks | tr '\n' ' ')| .claude $(ls -A @H@/team/.claude | tr '\n' ' ')"; }
paste(){ echo "  >> 用意の文"; bash /mnt/p1.sh 2>&1 | sed 's/^/     /' | grep -vE '読む物|同じ	|在る	' ; show; }
back(){ echo "  >> 戻す文"; bash /mnt/p2.sh 2>&1 | sed 's/^/     /'; show; }
reset(){ [ -f /opt/FAKE ] && [ -f @H@/FAKE ] || exit 9
  chmod -R u+w /opt/arh-tool /opt/arh-hooks /opt/arh-tool-local @H@/work @H@/team 2>/dev/null
  rm -rf /opt/arh-tool /opt/arh-hooks /opt/arh-tool-local @H@/work @H@/team; rm -f /tmp/api-down /tmp/no-approval
  tar -C / -xf /mnt/work/base.tar; }
T(){ echo; echo "### $1"; reset; }
