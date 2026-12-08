set -u
# 利用者の文の版 5（起こし役）の稽古（ai-research-harness #1 R1・S7）。試験用のホストで、G が ssh_guarded.sh で流す（人の操作は 0 回）。
# 研究のホストでは最初の確かめで止まる。版 5 の文と起こし役（deploy_entry.sh）の段を、試験用のホストで流せる形で行い、その後は
# v0.6.1 の稽古（rehearsal_v061.sh）と同じ段（偽の写し → bootstrap.sh の稽古の形 → 門・pin・push・上書きしない）を、照らした版で流す。
#   s1 版 5 の文と同じに、起こし役を ENTRY_REV で取り SHA-256 を照らす。照らしの道具を同じ版で取り、起こし役の RC_SHA と照らす
#   s1b 注入：照らしの道具に、リリースの無いタグ（v0.3.2）を渡すと止まる／起こし役の SHA-256 違いは照らしで止まる
#   s1c 照らしの道具で、最新の承認済みのリリースを照らし、「流す版」の行を出す。その commit を取り、HEAD ＝ 照らした commit
#   s2〜s10 は v0.6.1 の稽古と同じ（REV ＝ 照らした commit。pin ＝ REV）
ENTRY_REV=9eb2cc7ca0a59a9e84c7564f1353ec3acf54d175
ENTRY_SHA=205fc11924480970cfe57d3b77521e41bb249919700da08099e5868aa35034da
RC_SHA=1b748ceb04f046458f0ddc4d66bc0337e617cf6e22da0757c39c07a6ae306587
RUN=r1
SRC=/var/tmp/arh-reh5-src-$RUN
BASE=/var/tmp/arh-rehearsal                  # bootstrap.sh の稽古の場所（固定）
WORK=$BASE/work; RHOME=$BASE/home; OPT=$BASE/opt
EXPECT='{"dest": "str", "files": [{"bytes": "int", "name": "str", "sha256": "str"}], "harness_main": "str", "skipped": [{"name": "str", "reason": "str"}], "snapshot": "str", "sources": [{"head": "str", "path": "str", "url": "str"}], "triggers_from": "str", "visibility": {"private": "bool", "visibility": "str"}}'
stop() { echo "=== V5-REHEARSAL ABORT step=$1 ==="; exit 1; }
# s0：試験用のホストか（印・研究のホストの置き場が無い・exp201 の印）。稽古の場所の残りが無いか
[ -e /etc/arh-test-host ] && [ ! -e /opt/arh-tool-local ] && [ ! -e /etc/pve ] && [ -d /var/lib/arh/resume-test ] \
  || stop "s0-host（試験用のホストでない。何も変えていない）"
[ ! -e "$SRC" ] && [ ! -e "$BASE" ] || stop "s0-leftover（稽古の場所が既に在る。何も変えていない）"
echo "== s0 ホスト：試験用のホスト。稽古の場所：空"
# s1：起こし役と照らしの道具（版 5 の文と同じ取り方。公開の読みだけ。認証は使わない）
RAW=https://raw.githubusercontent.com/t0m0h1r0/ai-research-harness/$ENTRY_REV/tools/ops
mkdir -p "$SRC" && env -u GH_TOKEN curl -fsSL -o "$SRC/deploy_entry.sh" "$RAW/deploy_entry.sh" \
  && echo "$ENTRY_SHA  $SRC/deploy_entry.sh" | sha256sum -c - >/dev/null || stop "s1-entry（起こし役の SHA-256 が版 5 の文の値と違う）"
grep -q "^RC_SHA=$RC_SHA" "$SRC/deploy_entry.sh" || stop "s1-entry-rc（起こし役の RC_SHA が、この本文の値と違う）"
env -u GH_TOKEN curl -fsSL -o "$SRC/release_check.py" "$RAW/release_check.py" \
  && echo "$RC_SHA  $SRC/release_check.py" | sha256sum -c - >/dev/null || stop "s1-rc（照らしの道具の SHA-256 が違う）"
echo "== s1 起こし役と照らしの道具：版 ${ENTRY_REV:0:7} の物、SHA-256 は版 5 の文と起こし役の値と同じ"
# s1b：注入（止まる事）
env -u GH_TOKEN python3 -I "$SRC/release_check.py" --tag v0.3.2 > "$SRC/inj1.out" 2>&1 && stop "s1b-no-release（リリースの無いタグで止まらない）"
grep -q "リリースが無い" "$SRC/inj1.out" || stop "s1b-no-release（止まった理由が違う）"
printf 'x' >> "$SRC/deploy_entry.sh"
echo "$ENTRY_SHA  $SRC/deploy_entry.sh" | sha256sum -c - >/dev/null 2>&1 && stop "s1b-entry-sha（壊れた起こし役が照らしを通る）"
echo "== s1b 注入：リリースの無いタグは止まった。壊れた起こし役は SHA-256 の照らしで止まった"
# s1c：最新の承認済みのリリース → 照らした commit を取る
env -u GH_TOKEN python3 -I "$SRC/release_check.py" > "$SRC/rel.out" 2>&1 || { head -1 "$SRC/rel.out"; stop "s1c-release"; }
head -1 "$SRC/rel.out"
REV=$(tail -1 "$SRC/rel.out")
[[ "$REV" =~ ^[0-9a-f]{40}$ ]] || stop "s1c-release（commit を読めない）"
env -u GH_TOKEN git clone -q https://github.com/t0m0h1r0/ai-research-harness.git "$SRC/h" \
  && git -C "$SRC/h" checkout -q --detach "$REV" && [ "$(git -C "$SRC/h" rev-parse HEAD)" = "$REV" ] || stop "s1c-checkout"
echo "== s1c 取った木の HEAD は、照らした commit と同じ（${REV:0:7}）"
# s2：偽の元の木（本物の写しに在る種類を 1 つずつ。作業の紙を含む）と、置き先の代わりの bare
python3 -I - "$SRC" <<'PY' || stop "s2-fake-tree"
import json, os, subprocess, sys
src = sys.argv[1]
home, work = os.path.join(src, "fakehome"), os.path.join(src, "fakehome", "work")
mem = os.path.join(home, ".claude", "projects", os.path.abspath(work).replace("/", "-"), "memory")
def w(p, t):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8").write(t)
w(os.path.join(work, "CLAUDE.md"), "# 稽古の共通の指示（偽）\n")
w(os.path.join(home, ".claude", "settings.json"), json.dumps({"permissions": {"allow": [], "deny": []}, "hooks": {}}) + "\n")
w(os.path.join(mem, "MEMORY.md"), "- [a](a.md) — 偽\n- [b](b.md) — 偽\n")
w(os.path.join(mem, "a.md"), "---\nname: a\n---\n偽\n")
w(os.path.join(mem, "b.md"), "---\nname: b\n---\n偽\n")
w(os.path.join(work, "session-e", "keep", "r.py"), "print('稽古')\n")
w(os.path.join(work, "session-g", "handover", "now.md"), "# 次の具体の 1 手（偽の作業の紙）\n")
w(os.path.join(src, "triggers.json"), json.dumps({"note": "偽", "triggers": [{"name": "F", "cron_utc": "17 */2 * * *"}]}, ensure_ascii=False))
bare, seed = os.path.join(src, "dest.git"), os.path.join(src, "seed")
env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
for c in (["git", "init", "-q", "--bare", "-b", "main", bare], ["git", "init", "-q", "-b", "main", seed]):
    subprocess.run(c, check=True, env=env)
w(os.path.join(seed, "README.md"), "seed\n")
g = ["git", "-C", seed, "-c", "user.name=t", "-c", "user.email=t-at-example", "-c", "commit.gpgsign=false"]
subprocess.run(g + ["add", "-A"], check=True, env=env)
subprocess.run(g + ["commit", "-qm", "seed"], check=True, env=env)
subprocess.run(["git", "-C", seed, "push", "-q", bare, "main"], check=True, env=env)
PY
echo "== s2 偽の元の木（作業の紙を含む）と置き先の代わり：作った"
# s3：本物の preserve.py（REV の物）で偽の写しを 2 回作る。gh は偽（非公開と答える）、置き先の URL は手元の bare に。
# 1 回目は定期の起動の写しを渡し、2 回目は渡さずに前の写しから引き継ぐ（本物の写しと同じ形：MANIFEST に triggers_from。
# #233 E 7525673384）。2 回目の前に作業の紙に 1 行足す（中身が同じなら写しを作らないため）
python3 -I - "$SRC" "$REV" <<'PY' || stop "s3-preserve"
import json, os, subprocess, sys, time
src, rev = sys.argv[1:]
sys.path.insert(0, os.path.join(src, "h", "tools", "ops"))
import preserve as pv
bare = os.path.join(src, "dest.git")
def run(argv, **kw):
    if argv[0] == "gh":
        if "commits/main" in argv[2]:
            return subprocess.CompletedProcess(argv, 0, rev + "\n", "")
        return subprocess.CompletedProcess(argv, 0, json.dumps({"private": True, "visibility": "private"}), "")
    argv = [("file://" + bare) if a == f"https://github.com/{pv.DEST}.git" else a for a in argv]
    return subprocess.run(argv, **kw)
work, home = os.path.join(src, "fakehome", "work"), os.path.join(src, "fakehome")
if pv.main(["--work", work, "--triggers", os.path.join(src, "triggers.json")], run=run, home=home, tmp_parent=src) != 0:
    sys.exit(1)
with open(os.path.join(work, "session-g", "handover", "now.md"), "a", encoding="utf-8") as f:
    f.write("2 回目の写しの前に足した行（偽）\n")
time.sleep(1.1)                                                         # 写しの名は秒の時刻：1 回目と同じ名にしない
sys.exit(pv.main(["--work", work], run=run, home=home, tmp_parent=src))
PY
[ "$(ls "$SRC"/fakehome/arh-preserve-archive/*.tar.gz 2>/dev/null | wc -l)" = 2 ] || stop "s3-archive（書庫のファイルが 2 つでない）"
ARC=$(ls "$SRC"/fakehome/arh-preserve-archive/*.tar.gz | tail -1)
echo "== s3 偽の写し：2 つ。使うのは後の物（定期の起動の写しを引き継いだ）：$(basename "$ARC")"
# s4：偽の写しの MANIFEST の鍵と階層を、本物の写しの形と比べる
python3 -I - "$ARC" "$EXPECT" <<'PY' || stop "s4-shape（本物の写しと MANIFEST の形が違う）"
import json, sys, tarfile
arc, expect = sys.argv[1], json.loads(sys.argv[2])
def shape(x):
    if isinstance(x, dict):
        return {k: shape(v) for k, v in sorted(x.items())}
    if isinstance(x, list):
        s = []
        for e in x:
            se = shape(e)
            if se not in s:
                s.append(se)
        return sorted(s, key=lambda v: json.dumps(v, sort_keys=True))
    return type(x).__name__
with tarfile.open(arc) as t:
    m = next(x for x in t.getmembers() if x.name.endswith("/MANIFEST.json"))
    got = shape(json.load(t.extractfile(m)))
print("== s4 MANIFEST の鍵と階層：" + ("本物と一致" if got == expect else "違う：" + json.dumps(got, ensure_ascii=False)))
sys.exit(0 if got == expect else 1)
PY
# s5：道具の導入と復元（bootstrap.sh の稽古の形：場所は /var/tmp/arh-rehearsal の下、ログイン・会話・venv なし）
ARH_REHEARSAL=1 ARCHIVE="$ARC" REV="$REV" ROLE=g bash "$SRC/h/tools/ops/bootstrap.sh" || stop "s5-bootstrap"
# s6：戻った物（偽の元の木とバイトで同じ）・pin ＝ 道具の版・全てのクローンに門・--check-gates が 0
REV="$REV" python3 -I - "$SRC" "$BASE" <<'PY' || stop "s6-check"
import filecmp, os, subprocess, sys
src, base = sys.argv[1:]
mem = lambda root, work: os.path.join(root, ".claude", "projects", os.path.abspath(work).replace("/", "-"), "memory")
fw = os.path.join(src, "fakehome", "work")
pairs = [(os.path.join(fw, "CLAUDE.md"), os.path.join(base, "work", "CLAUDE.md")),
         (os.path.join(src, "fakehome", ".claude", "settings.json"), os.path.join(base, "home", ".claude", "settings.json")),
         (os.path.join(fw, "session-e", "keep", "r.py"), os.path.join(base, "work", "session-e", "keep", "r.py")),
         (os.path.join(fw, "session-g", "handover", "now.md"), os.path.join(base, "work", "session-g", "handover", "now.md")),
         (os.path.join(src, "triggers.json"), os.path.join(base, "work", "restore", "triggers.json"))]
pairs += [(os.path.join(mem(os.path.join(src, "fakehome"), fw), n),
           os.path.join(mem(os.path.join(base, "home"), os.path.join(base, "work")), n)) for n in ("MEMORY.md", "a.md", "b.md")]
bad = [d for s, d in pairs if not (os.path.isfile(d) and filecmp.cmp(s, d, shallow=False))]
opt = os.path.join(base, "opt")
head = subprocess.run(["git", "-C", os.path.join(opt, "arh-tool"), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
pin = open(os.path.join(opt, "arh-tool-local", "pin")).read().strip()
tmpl = open(os.path.join(opt, "arh-tool-local", "git-template", "hooks", "pre-push"), encoding="utf-8").read()
clones = ["work/basilisk-cupy", "work/session-g/basilisk-cupy", "work/session-g/ai-research-harness"]
nogate = []
for c in clones:
    h = os.path.join(base, c, ".git", "hooks", "pre-push")
    if not (os.path.isfile(h) and not os.path.islink(h) and os.stat(h).st_mode & 0o111 and open(h, encoding="utf-8").read() == tmpl):
        nogate.append(c)
need = ["opt/arh-hooks/session_start.py", "opt/arh-hooks/no_wait.py", "opt/arh-tool-local/leak-local.toml"]
miss = [n for n in need if not os.path.exists(os.path.join(base, n))]
print("== s6 戻った物：%d 個がバイトで一致・違う %d・無い物 %d" % (len(pairs) - len(bad), len(bad), len(miss)))
rev = os.environ.get("REV", "")
print("== s6 pin と道具の版：%s（%s）。承認の版 REV と：%s" % ("一致" if head and pin == head else "違う", head[:7],
      "同じ" if pin == rev else "違う"))
print("== s6 門：クローン %d のうち、ひな形と同じ門が無い物 %d" % (len(clones), len(nogate)))
for x in bad + miss + nogate:
    print("   ", x.replace(base, "<稽古>"))
sys.exit(0 if not bad and not miss and not nogate and head and pin == head and pin == rev else 1)
PY
CG() { python3 -I "$SRC/h/tools/ops/restore.py" --work "$WORK" --opt "$OPT" --check-gates; }
CG > "$SRC/cg1.out" 2>&1; rc=$?
sed 's#/var/tmp/arh-rehearsal#<稽古>#g' "$SRC/cg1.out" | grep '^== '
[ $rc = 0 ] || stop "s6-check-gates（終了 $rc）"
echo "== s6 移しの最初の段（restore.py --check-gates）：0"
# s7：実際の push の経路（クローンの門が push の中で走る）。置き先は手元の bare。禁止の値は、復元が作った一覧の 1 つ（作業の場所の絶対パス）
C=$WORK/session-g/ai-research-harness
WHO="reh05"@"users.noreply.github.com"
GC() { HOME="$RHOME" git -C "$C" -c user.name=reh05 -c user.email="$WHO" -c commit.gpgsign=false "$@"; }
git init -q --bare "$BASE/push.git" && GC remote add reh "$BASE/push.git" || stop "s7-remote"
printf 'ふつうの文\n' > "$C/reh05-ok.txt" && GC add reh05-ok.txt && GC commit -qm "reh05 ok" || stop "s7-commit-ok"
OK=$(GC rev-parse HEAD)
GC push -q reh HEAD:refs/heads/reh-ok > "$SRC/push-ok.out" 2>&1 || stop "s7-push-ok（ふつうのコミットが通らない）"
git --git-dir "$BASE/push.git" cat-file -e "$OK^{commit}" || stop "s7-push-ok（置き先に無い）"
printf '%s\n' "$WORK" > "$C/reh05-bad.txt" && GC add reh05-bad.txt && GC commit -qm "reh05 bad" || stop "s7-commit-bad"
BAD=$(GC rev-parse HEAD)
GC push -q reh HEAD:refs/heads/reh-bad > "$SRC/push-bad.out" 2>&1 && stop "s7-push-bad（禁止の値を含むコミットが通った）"
git --git-dir "$BASE/push.git" cat-file -e "$BAD^{commit}" 2>/dev/null && stop "s7-push-bad（置き先に届いた）"
echo "== s7 実際の push：ふつうのコミットは通った・禁止の値を含むコミットは門が拒み、置き先に届かない"
GC reset -q --hard "$OK" || stop "s7-reset"
# s8：版の食い違い（pin を別の値に）で、push が止まり、--check-gates が 1。pin を戻すと通る
P="$OPT/arh-tool-local/pin"; cp -p "$P" "$SRC/pin.keep" || stop "s8-keep"
printf '%s\n' 0000000000000000000000000000000000000000 > "$P"
printf 'ふつうの文 2\n' > "$C/reh05-ok2.txt" && GC add reh05-ok2.txt && GC commit -qm "reh05 ok2" || stop "s8-commit"
GC push -q reh HEAD:refs/heads/reh-ok2 > "$SRC/push-pin.out" 2>&1 && stop "s8-push（pin が違うのに通った）"
grep -q "道具の版が固定のコミットと違う" "$SRC/push-pin.out" || stop "s8-push（止まった理由が違う）"
CG > /dev/null 2>&1 && stop "s8-check-gates（pin が違うのに 0）"
cp -p "$SRC/pin.keep" "$P" && cmp -s "$SRC/pin.keep" "$P" || stop "s8-restore-pin"
GC push -q reh HEAD:refs/heads/reh-ok2 > /dev/null 2>&1 || stop "s8-push-after（pin を戻しても通らない）"
echo "== s8 版の食い違い：push は止まり（道具の版が固定のコミットと違う）、--check-gates は 1。pin を戻すと通った"
# s9：門の欠けの見つけと、init.templateDir の新しいクローン
NG=$WORK/session-c/reh05-nogate; TP=$WORK/session-d/reh05-tmpl
mkdir -p "$WORK/session-c" "$WORK/session-d" || stop "s9-mkdir"
HOME="$RHOME" git clone -q --template= "$C" "$NG" || stop "s9-clone-nogate"
[ ! -e "$NG/.git/hooks/pre-push" ] || stop "s9-clone-nogate（門が在る）"
CG > "$SRC/cg2.out" 2>&1 && stop "s9-check-gates（門の無いクローンが在るのに 0）"
grep -q "| C | session-c/reh05-nogate | 無い |" "$SRC/cg2.out" || stop "s9-check-gates（門の無いクローンを名指さない）"
HOME="$RHOME" git clone -q "$C" "$TP" || stop "s9-clone-template"
cmp -s "$TP/.git/hooks/pre-push" "$OPT/arh-tool-local/git-template/hooks/pre-push" || stop "s9-template（新しいクローンに門が無い）"
rm -rf "$WORK/session-c/reh05-nogate"                                   # この段が作った物だけ（名を名指す）
CG > /dev/null 2>&1 || stop "s9-check-gates-after（門の無いクローンを消しても 1）"
echo "== s9 門の欠け：--check-gates が名指して 1。init.templateDir の新しいクローンには、ひな形と同じ門が入った"
# s10：復元をもう一度流しても、既に在る物を上書きしない
SUM() { (cd "$BASE" && sha256sum work/CLAUDE.md home/.claude/settings.json opt/arh-tool-local/pin \
  work/session-g/handover/now.md work/session-g/ai-research-harness/.git/hooks/pre-push) ; }
SUM > "$SRC/sum1" || stop "s10-sum"
python3 -I "$SRC/h/tools/ops/restore.py" --from-archive "$ARC" --work "$WORK" --home "$RHOME" --opt "$OPT" --tool-rev "$REV" --roles g --no-venv \
  > "$SRC/again.out" 2>&1 && stop "s10-again（2 回目の復元が止まらない）"
grep -q "既に在る" "$SRC/again.out" || stop "s10-again（止まった理由が違う）"
SUM > "$SRC/sum2" && cmp -s "$SRC/sum1" "$SRC/sum2" || stop "s10-again（中身が変わった）"
echo "== s10 2 回目の復元：止まった（既に在る）。中身の SHA-256 は 5 つとも前と同じ"
# 後片付け（この稽古の場所だけ。名を固定）
rm -rf /var/tmp/arh-rehearsal "$SRC"
echo "== 後片付け：稽古の場所を消した"
echo "=== V5-REHEARSAL END ==="
