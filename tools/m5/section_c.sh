#!/bin/bash
# M5 の区間 C（再起動の後の読み取りと、証拠の束の作成）。自動の段（auto.sh）が起動の後に root で流し、出力は <WORK>/auto/c.out。
# 途中の段で失敗したときも、束だけは作るために流す（そのときの T-40〜T-42 の値は、再起動の前の物で、照らさない）。
# 中身は手順 0.21 の区間 C と同じ（変えたのは：<WORK> を引数で受ける・自動の段の観測と段の記録を足す・窓の行を外す・
# c.boot_utc を PID 1 の開始の時刻から求める〔LXC で btime がホストの値だった〕）。
# 使い方：section_c.sh <WORK>
set -euo pipefail
abort() { printf '=== M5-C ABORT step=%s ===\n' "$1"; exit 1; }
WORK=${1:?WORK}; [ -d "$WORK" ] || abort work-dir
exec 3>&1 4>&2; exec > >(tee -a "$WORK/raw-c.log") 2>&1                  # 区間 C の生の出力（C の軽微 3）
set -- /opt/arh-m5.*; [ $# -eq 1 ] || abort tool-dir-not-one; TOOL=$1
set -- /var/tmp/arh-pub-m5.*; [ $# -eq 1 ] || abort pub-dir-not-one; PUB=$1
OBS="$WORK/obs-c.tsv"; : > "$OBS"; obs() { printf '%s\t%s\n' "$1" "$2" >> "$OBS"; }
# 役割・判定の利用者の書ける物は、決まった語・数に直してから記録する（E の Minor 3）
pj() { python3 -I -c "
import json, re, sys
W = {'True', 'False', 'None', 'a', 'b', 'c', 'd', 'e', 'f', 'g', 'running', 'ended', 'idle', 'initial', 'completed', 'failed',
     'interrupted', 'timeout', 'rate_limited', 'killed', 'stopped', 'handoff', 'unknown', 'other'}
def canon(v):
    v = str(v)
    return v if v in W or re.fullmatch(r'[0-9]{1,4}', v) else 'other'
d = json.load(sys.stdin); print($1)"; }
ST=/var/lib/arh/basilisk-cupy
echo "== 区間 B の 6 回（T-21〜T-23b・T-25）"
for i in 1 2 3 4 5 6; do
  f="$WORK/kick-$i.json"; if [ -s "$f" ]; then
    obs "b$i.refused" "$(pj "bool(d.get('refused'))" < "$f")"
    obs "b$i.wake" "$(pj "','.join(sorted(canon(x.get('role')) for x in d.get('judge', []) if x.get('wake') is True))" < "$f")"
    obs "b$i.launched" "$(pj "','.join(sorted('%s:%s:%s' % (canon(x.get('role')), canon(x.get('requested')), canon(x.get('attempt'))) for x in d.get('launched') or []))" < "$f")"
    obs "b$i.handoff" "$(pj "','.join(sorted('%s:%s:%s' % (canon(x.get('role')), canon(x.get('attempts')), canon(x.get('started'))) for x in d.get('handoff') or []))" < "$f")"   # T-22（C の重要）
    obs "b$i.notify" "$(pj "','.join(sorted('%s:%s' % (canon(x.get('role')), 'handoff' if x.get('problem', '').startswith('起動を') else 'unknown' if x.get('problem', '').startswith('不明が') else 'other') for x in d.get('notifications') or []))" < "$f")"
  else obs "b$i.report" missing; fi
done
for r in a c e g; do
  obs "rec.$r" "$(pj "'%s %s %s' % (canon(d.get('status')), canon((d.get('last_run') or {}).get('end_reason')), canon((d.get('last_run') or {}).get('consecutive_failures')))" < "$ST/$r/record.json")"
  [ -e "$ST/dispatch/launch-$r.json" ] && obs "launch.$r" "$(pj "'attempts=%s reported=%s' % (canon(d.get('attempts')), d.get('reported') is not None)" < "$ST/dispatch/launch-$r.json")" || obs "launch.$r" none
  [ -e "$ST/$r/hold" ] && obs "hold.$r" yes || obs "hold.$r" no
done
[ -e "$ST/dispatch/notifications.jsonl" ] && obs notify "$(python3 -I -c "
import json, sys, collections
k = lambda p: 'handoff' if p.startswith('起動を') else 'unknown' if p.startswith('不明が') else 'lock' if p.startswith('役割の鍵') else 'other'
c = collections.Counter('%s:%s' % (d.get('role'), k(d.get('problem') or '')) for d in map(json.loads, filter(str.strip, open(sys.argv[1]))))
print(';'.join('%s=%d' % kv for kv in sorted(c.items())))" "$ST/dispatch/notifications.jsonl")" || obs notify none
echo "== 再起動の後（T-40〜T-42）"
UA=$(id -u arh-a) || abort uid-a
obs t40.linger "$(loginctl show-user arh-a -p Linger --value)"
obs t40.user_manager "$(systemctl is-active "user@$UA.service" || true)"
WA=$(python3 -I -c "import sys; sys.path.insert(0, '$TOOL'); from arh import config; c=config.load('$TOOL/profiles/basilisk-cupy/project.toml', '$PUB/local.toml'); print(c['roles']['a']['workdir'])") || abort workdir-a
HA=$(getent passwd arh-a | cut -d: -f6) || abort home-a
RA() { runuser -u arh-a -- env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$HA" USER=arh-a LOGNAME=arh-a LANG=C.UTF-8 XDG_RUNTIME_DIR="/run/user/$UA" "$@"; }
# ジョブの記録を役割の利用者で読み、決まった語だけを出す（status の出力に label・manager_state が無い：C の重要 3）
obs t41.m5keep "$(RA python3 -I -c "
import glob, json, os, sys
ok = {'running', 'stopping', 'starting', 'degraded', 'maintenance', 'initializing', 'offline', 'None'}
for p in sorted(glob.glob(os.path.join(sys.argv[1], '*.json'))):
    try:
        d = json.load(open(p))
    except Exception:
        continue
    if isinstance(d, dict) and d.get('label') == 'm5keep':
        ms = d.get('manager_state') if isinstance(d.get('manager_state'), dict) else {}
        w = lambda v: str(v) if str(v) in ok else 'other'
        er = d.get('end_reason') if d.get('end_reason') in ('interrupted', 'killed', 'stopped', 'completed', 'failed', None) else 'other'
        print('%s %s system=%s user=%s' % (d.get('status') if d.get('status') in ('running', 'ended', 'submitted') else 'other', er, w(ms.get('system')), w(ms.get('user'))))
        break
else:
    print('missing')" "$ST/a/jobs")"
obs t42.timer "$(systemctl is-enabled arh-dispatch.timer 2>&1 || true)"
# 再起動の時刻（UTC）。窓は無い（1.0）：再起動は自動の段が、区間 B の完了と T-14 のジョブの生存を確かめてから行う
# btime は LXC ではホストの kernel の起動の時刻（4 回目は 11-23 の値）。この系の起動は PID 1 の開始の時刻（btime + 22 番目 / tick）
obs c.boot_utc "$(date -u -d "@$(( $(awk '/^btime /{print $2}' /proc/stat) + $(awk '{print $22}' /proc/1/stat) / $(getconf CLK_TCK) ))" +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || echo unknown)"
obs c.now_utc "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
obs b.refused_count "$(cat "$WORK"/kick-*.json 2>/dev/null | grep -c '"refused": "' || true)"
# 自動の段の観測（auto.sh が決まった語・数だけを書く）と、段の並び（時刻を除く）
[ -f "$WORK/auto/obs.tsv" ] && cat "$WORK/auto/obs.tsv" >> "$OBS"
obs auto.stages "$(awk '{print $1 ":" $2}' "$WORK/auto/state" 2>/dev/null | paste -sd, - || echo none)"
echo "== 本体の引数（T-23・T-23b。偽の claude が記録した引数を、役割の利用者で読む）"
for r in a c g; do
  want=$(python3 -I -c "import sys; sys.path.insert(0, '$TOOL'); from arh import config; c=config.load('$TOOL/profiles/basilisk-cupy/project.toml', '$PUB/local.toml'); print(c['roles']['$r']['model'])") || abort "model-$r"
  obs "t23.args:$r" "$(runuser -u "arh-$r" -- env -i PATH=/usr/bin:/bin cat "/var/log/arh-role-$r/fake-argv.jsonl" 2>/dev/null | python3 -I -c "
import json, sys
rows = []
for l in sys.stdin:
    try:
        rows.append(json.loads(l)['argv'])
    except Exception:
        rows.append(None)
if not rows:
    print('none'); sys.exit()
def one(a):
    if not isinstance(a, list):
        return 'bad'
    m = a[a.index('--model') + 1] if '--model' in a and a.index('--model') + 1 < len(a) else None
    return 'model=%s fallback=%s' % ('full' if m == sys.argv[1] else 'other' if m else 'none', 'yes' if '--fallback-model' in a else 'no')
print('runs=%d %s' % (len(rows), ','.join(sorted(set(one(a) for a in rows)))))" "$want")"
done
echo "== 漏えい（T-60・T-61。公開の場所への書き込みは、この試験では行っていない）"
# 未定 4 節の 8：役割のクローンのフックの確かめと、認証情報のファイルの権限（U-2・U-R の後）
echo "== 結果と、識別の値を除いた写し（1.5 節）"
RES="$WORK/result-c.json"
python3 -I - "$OBS" > "$RES" <<'PY' || abort result-json
import json, sys
o = dict(l.rstrip("\n").split("\t", 1) for l in open(sys.argv[1], encoding="utf-8") if "\t" in l)
print(json.dumps({"stage": "m5-c", "format": 1, "observed": dict(sorted(o.items()))}, ensure_ascii=False, indent=1, sort_keys=True))
PY
echo "=== M5-C RESULT BEGIN ==="; cat "$RES"; echo "=== M5-C RESULT END ==="
exec 1>&3 2>&4; sleep 2                                                  # 区間 C の生の出力の記録を閉じる
echo "result_sha256=$(sha256sum "$RES" | cut -d' ' -f1)"
echo "raw_a_sha256=$(sha256sum "$WORK/raw.log" | cut -d' ' -f1)"
echo "raw_c_sha256=$(sha256sum "$WORK/raw-c.log" | cut -d' ' -f1)"
# 証拠の束（E の判定 0.2 の Major 1、0.5 の Major 1）：判定に要る物だけを小さくまとめ、gzip + base64 の 1 塊で出す。
# 束に入れる物：判定の元の JSON（詰めた形）、区間 A・C の生の出力、snap は sha256 と前後の差だけ（一覧の全部は入れない）。
# 全ての元のファイルは <WORK> に残し、ファイルごとの sha256 を出す（ホストを捨てる前なら、同じ命令の形で取り直せる）。
echo "== 証拠の束（ファイルごとの sha256）"
for f in "$WORK"/doctor.json "$WORK"/p3-dry.json "$WORK"/p3-1.json "$WORK"/p3-2.json "$WORK"/p4.json "$WORK"/p6.json \
         "$WORK"/p8-dry.json "$WORK"/p8-live.json "$WORK"/p8-queue.json "$WORK"/kick-*.json "$WORK"/result-a.json "$RES" \
         "$WORK"/snap-*.txt "$WORK/raw.log" "$WORK/raw-c.log" "$WORK/auto/state" "$WORK/auto/log"; do
  if [ -e "$f" ]; then echo "sha256 $(basename "$f") $(sha256sum "$f" | cut -d' ' -f1)"; else echo "sha256 $(basename "$f") absent"; fi
done
RED="$WORK/evidence-redacted.txt"
OTHERS=$(getent passwd | awk -F: '$3 >= 1000 && $1 !~ /^arh-/ && $1 != "nobody" {print $1}' | paste -sd, -)
# 置き換えから外す語：設定のリポジトリの鍵・役割の名前・動作の確認の項目の名前（3 回目で research が <USER> に、
# e-research-tests が e-<USER>-<HOST>s に置き換わった：E の 3 回目の軽微 2。観測の鍵を機械で照らせるように）
EXEMPT=$(python3 -I -c "import sys; sys.path.insert(0, '$TOOL'); from arh import config; c=config.load('$TOOL/profiles/basilisk-cupy/project.toml', '$PUB/local.toml'); from arh import deploy; print(','.join(sorted(set(c['repositories']) | set(c['roles']) | set(k for k, _ in deploy.VERIFY_ITEMS))))") || abort exempt
python3 -I - "$RED" "$WORK" "$TOOL" "$PUB" "$(hostname)" "$(hostname -f 2>/dev/null || hostname)" "$OTHERS" "$EXEMPT" <<'PY' || abort redact
import difflib, glob, json, os, re, sys
dst, work, tool, pub, host, fqdn, others, exempt = sys.argv[1:9]
J = ["doctor.json", "p3-dry.json", "p3-1.json", "p3-2.json", "p4.json", "p6.json", "p8-dry.json", "p8-live.json",
     "p8-queue.json"] + sorted(os.path.basename(x) for x in glob.glob(os.path.join(work, "kick-*.json"))) + \
    ["result-a.json", "result-c.json"]
t = ""
for n in J:
    f = os.path.join(work, n)
    try:
        body = json.dumps(json.load(open(f, encoding="utf-8")), ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    except FileNotFoundError:
        body = "absent"
    except ValueError:
        body = "unreadable-json"
    t += f"\n=== FILE {n} ===\n{body}\n"
def lines(n):
    f = os.path.join(work, n)
    return open(f, encoding="utf-8", errors="replace").read().splitlines() if os.path.exists(f) else None
for a, b in (("snap-p2-before.txt", "snap-p2-after.txt"), ("snap-t10-before.txt", "snap-t10-after.txt"),
             ("snap-t10-before.txt", "snap-t11-after.txt")):
    x, y = lines(a), lines(b)
    d = "absent" if x is None or y is None else "\n".join(list(difflib.unified_diff(x, y, a, b, lineterm="", n=0))[:400])
    t += f"\n=== SNAP-DIFF {a} {b} （空なら一致。400 行まで） ===\n{d}\n"
for n in ("raw.log", "raw-c.log", "auto/state", "auto/log"):
    x = lines(n)
    t += f"\n=== FILE {n} ===\n" + ("absent" if x is None else "\n".join(x)) + "\n"
# 置き換え（1.5 節の 2、E の 0.5 の Minor 1 で足した物を含む）
subs = [(work, "<WORK>"), (tool, "<TOOL>"), (pub, "<PUB>")]
for v, k in sorted(subs, key=lambda x: -len(x[0])):            # 場所は文字列のまま置き換える
    if v:
        t = t.replace(v, k)
# 名前は部分一致で置き換える（語の単位では _・-・. につながった名前が残った：E の 0.19 への判定の重大 2）。
# 外す語（3 字以上：設定のリポジトリの鍵、動作の確認の項目の名前）は置き換えない（3 回目で research が <USER> に
# 置き換わった）。名前と外す語を、長い順の 1 つの正規表現の選択肢で 1 回だけ走査する。長さが同じなら名前を先に置く
# （名前が勝つ）。先に外す語を印に替えると、外す語を含む名前（research-box など）が丸ごと残った（C・E の 0.20 への判定）。
# 役割の 1 字の名前は外さない（全ての文字を守ってしまうため）
keep = {x for x in exempt.split(",") if len(x) >= 3}
names = {}
for v, k in [(fqdn, "<HOST>"), (host, "<HOST>")] + [(u, "<USER>") for u in others.split(",")]:
    if v:
        names.setdefault(v, k)
alts = sorted(set(names) | keep, key=lambda w: (-len(w), w not in names, w))
if alts:
    t = re.compile("|".join(map(re.escape, alts))).sub(lambda m: names.get(m.group(0), m.group(0)), t)
t = re.sub(r"/home/[^/\s\"']+", "/home/<USER>", t)
t = re.sub("/" + "ro" + "ot" + r"(?=[/\s\"']|$)", "<ROOT-HOME>", t)      # root のホーム（型を実行時に組み立てる）
t = re.sub(r"\b\d{1,3}(\.\d{1,3}){3}\b", "<IP>", t)
t = re.sub(r"\b[0-9a-fA-F]{1,4}(:[0-9a-fA-F]{0,4}){3,7}\b", "<IP6>", t)        # 時刻（12:00:00）は当たらない
t = re.sub(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b", "<UUID>", t)
t = re.sub(r"\b(session|trig|env|cse)_[A-Za-z0-9]{8,}\b", r"<\1-ID>", t)
t = re.sub(r"[A-Za-z0-9._%+-]+@(?![A-Za-z0-9.-]*\.(?:service|timer|slice|socket|target|mount|scope|path)\b)[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
           "<EMAIL>", t)                                   # unit の名前（arh-role@a.service など）は置き換えない（C の軽微 1）
t = re.sub(r"(?<![0-9a-fA-F])[0-9a-f]{32}(?![0-9a-fA-F])", "<HEX32>", t)          # 機械の ID など
# 残りの検査：出力する本文で、名前の出現（重なりも数える）のうち、外す語の出現に完全に収まらない物を数える。
# 残れば件数だけを出し、束を出さない（C・E の 0.20 への判定）
def spans(w):
    i = t.find(w)
    while i >= 0:
        yield i, i + len(w)
        i = t.find(w, i + 1)
inside = [s for w in keep if w not in names for s in spans(w)]     # 名前と同じ語は収める側に数えない
left = sum(1 for v in names for a, b in spans(v) if not any(x <= a and b <= y for x, y in inside))
if left:
    print(f"置き換えの後に名前が {left} 箇所残った（束を出さない）")
    sys.exit(3)
open(dst, "w", encoding="utf-8").write(t)
PY
chmod 600 "$RED" || abort redact-mode
echo "evidence_bytes=$(wc -c < "$RED")"
echo "evidence_redacted_sha256=$(sha256sum "$RED" | cut -d' ' -f1)"
rc=0; python3 -I "$TOOL/arh/leakcheck.py" files "$RED" > "$WORK/leak.json" || rc=$?
if [ "$rc" -ne 0 ]; then
  # 止まったときは、規則の名前と件数だけ（値・場所は出さない。E の 0.5 の Minor 1）。写しは出さない
  echo "漏えいの検査で止めた（終了 $rc。写しは出さない）：$(python3 -I -c "import collections,json,sys; c=collections.Counter(f['rule'] for f in json.load(open(sys.argv[1])).get('findings', [])); print(', '.join('%s=%d' % kv for kv in sorted(c.items())) or '規則の一覧なし')" "$WORK/leak.json" 2>/dev/null || echo '結果を読めない')"
else
  # gzip + base64 の 1 行の塊にして <WORK> に置く。ここでは出さず、sha256 と区切り（2 万字）の数だけを出す。
  # 区切りは区間 D の命令で 1 つずつ出す（1 回の出力が途中で切れないように。E の 0.6 の Minor 1）
  B64="$WORK/evidence.gz.b64"
  gzip -9 -n -c "$RED" | base64 -w 0 > "$B64" || abort encode
  chmod 600 "$B64" || abort encode-mode
  echo "evidence_b64_sha256=$(sha256sum "$B64" | cut -d' ' -f1) parts=$(( ($(wc -c < "$B64") + 19499) / 19500 ))"
fi
