set -u
# v0.7.0 の (b)：再開（arh_env.py resume）の失敗の注入の稽古（ai-research-harness #1 G 7670358218・F の決め 7670364757 の 1）。
# G が試験用のホストへ ssh_guarded.sh で流す（人の操作 0 回）。研究のホストでは最初の確かめで止まる。
# 本物の arh_env.py・envmark.py・restore.py を、**偽の gh**（印の置き先の読みを、手元の状態のファイルから答える。書きの PUT は
# 断って数える）に繋ぎ、印の状態を替えて resume を流す。GitHub には繋がない（偽の gh は本物の gh を呼ばない）。
#   f1 印が無い → 古い定期の起動の無効化の印を求めて止まる（claim を示さない）
#   f2 old-triggers-off の印の後 → claim --from none を示して止まる（役割の会話を示さない）
#   f3 印が別の環境 → --old が無い・unreachable では止まる（終了 1）。stopped で無効化の印の後なら claim を示す
#   f4 この環境が手放した印 → 止まる（終了 1）
#   f5 印の置き先が読めない → 止まる（終了 1）
#   f6 この環境の印・門と pin がそろわない → 止まる（終了 1）。役割の会話を示さない
#   f7 .arh-resume がリンク → resume も mark も止まり、リンクの先に書かない
#   f8 resume は書かない：偽の gh への書き（PUT）0 回・f3〜f6 の間に作業の場所が替わらない
# 出力の最後の行は `=== FAULT REHEARSAL END ===`。止まった時は `=== FAULT REHEARSAL ABORT step=<段> ===`。
REV=d8b863968ddaabf6b1ae176cda24ef2e5781e854
RUN=r1
SRC=/var/tmp/arh-fault-src-$RUN
stop() { echo "=== FAULT REHEARSAL ABORT step=$1 ==="; exit 1; }
# s0：試験用のホストか（v0.5.0・v0.6.1 の稽古と同じ 4 つの条件）。場所の残りが無いか
[ -e /etc/arh-test-host ] && [ ! -e /opt/arh-tool-local ] && [ ! -e /etc/pve ] && [ -d /var/lib/arh/resume-test ] \
  || stop "s0-host（試験用のホストでない。何も変えていない）"
[ ! -e "$SRC" ] || stop "s0-leftover（稽古の場所が既に在る。何も変えていない）"
echo "== s0 ホスト：試験用のホスト。稽古の場所：空"
# s1：基盤の道具を REV で（公開のリポジトリ。認証は使わない）と、偽の gh
mkdir -p "$SRC" && env -u GH_TOKEN git clone -q https://github.com/t0m0h1r0/ai-research-harness.git "$SRC/h" \
  && git -C "$SRC/h" checkout -q "$REV" && [ "$(git -C "$SRC/h" rev-parse HEAD)" = "$REV" ] || stop "s1-harness"
mkdir -p "$SRC/bin" && cat > "$SRC/bin/gh" <<'PY' && chmod 755 "$SRC/bin/gh" || stop "s1-fakegh"
#!/usr/bin/env python3
import base64, json, os, sys
a = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(("PUT " if "PUT" in a else "GET ") + " ".join(x for x in a if x.startswith("repos/")) + "\n")
mode = open(os.environ["FAKE_STATE"]).read().strip()
dest = "t0m0h1r0/ai-research-preserve"
me, other = "env-0000aaaa", "env-0000bbbb"
if "PUT" in a or mode == "fail":
    sys.exit(1)
if a[:2] == ["api", f"repos/{dest}"]:
    print(dest); sys.exit(0)
if a[:1] == ["api"] and len(a) > 1 and a[1].startswith(f"repos/{dest}/commits"):
    print("[]"); sys.exit(0)
if a[:2] == ["api", f"repos/{dest}/contents/active/writer.json"]:
    if mode == "none":
        print('{"message":"Not Found","status":"404"}'); sys.exit(1)
    m = {"env": other if mode == "other" else me, "gen": 3, "since": "2026-12-01T00:00:00Z", "note": ""}
    if mode == "released":
        m["released"] = {"at": "2026-12-02T00:00:00Z", "snapshot": "20261202T000000Z", "note": ""}
    print(json.dumps({"content": base64.b64encode(json.dumps(m).encode()).decode(), "sha": "0" * 40})); sys.exit(0)
sys.exit(1)
PY
W=$SRC/work; mkdir -p "$W" "$SRC/opt" && printf 'env-0000aaaa\n' > "$W/.arh-env" && chmod 600 "$W/.arh-env" || stop "s1-work"
echo "== s1 道具：$(git -C "$SRC/h" rev-parse --short HEAD)。gh は偽の物（印の読みを手元の状態から答える。書きは断って数える）"
AE=$SRC/h/tools/ops/arh_env.py
st() { printf '%s\n' "$1" > "$SRC/state"; }
rs() {  # resume を流し、出力を $SRC/out に、終了の値を返す
  env -u GH_TOKEN PATH="$SRC/bin:/usr/bin:/bin" FAKE_STATE="$SRC/state" FAKE_LOG="$SRC/log" \
    python3 -I "$AE" --work "$W" --opt "$SRC/opt" resume "$@" > "$SRC/out" 2>&1
}
mk() { env -u GH_TOKEN PATH="$SRC/bin:/usr/bin:/bin" python3 -I "$AE" --work "$W" mark "$1" > "$SRC/mout" 2>&1; }
has() { grep -qF -- "$1" "$SRC/out" || stop "$2（出力に「$1」が無い）"; }
hasnt() { ! grep -qF -- "$1" "$SRC/out" || stop "$2（出力に「$1」が在る）"; }
: > "$SRC/log"
# f1
st none; rs; [ $? = 0 ] || stop "f1-code"
has "old-triggers-off）の印が無い" f1; hasnt "claim --from" f1
echo "== f1 印が無い：古い定期の起動の無効化の印を求めて止まった（claim を示さない）"
# f2
mk old-triggers-off || stop "f2-mark"
rs; [ $? = 0 ] || stop "f2-code"
has "claim --from none --old-stopped" f2; has "待つ：印を取ってから" f2; hasnt "claude.ai で開く会話" f2
echo "== f2 無効化の印の後：claim --from none を示して止まった（役割の会話は示さない）"
find "$W" -printf '%p %s %T@ %m\n' | sort > "$SRC/before"
# f3
st other; rs; [ $? = 1 ] || stop "f3-no-old"; has "--old stopped|vanished|unreachable" f3
rs --old unreachable; [ $? = 1 ] || stop "f3-unreachable"; has "人が確かめるまで、印を取らない" f3
rs --old stopped; [ $? = 0 ] || stop "f3-stopped"; has "claim --from <上の行の前の環境の名> --old-stopped" f3
echo "== f3 印が別の環境：--old 無し・unreachable は止まり（終了 1）、stopped で claim を示した"
# f4
st released; rs; [ $? = 1 ] || stop "f4-code"; has "印を手放している" f4
echo "== f4 この環境が手放した印：止まった（終了 1）"
# f5
st fail; rs; [ $? = 1 ] || stop "f5-code"; has "印が読めない" f5
echo "== f5 印の置き先が読めない：止まった（終了 1）"
# f6
st this; rs; [ $? = 1 ] || stop "f6-code"; has "門か pin がそろわない" f6; hasnt "claude.ai で開く会話" f6
echo "== f6 この環境の印・門と pin がそろわない：止まった（終了 1。役割の会話を示さない）"
# f8（f3〜f6 の間に書いていない）
find "$W" -printf '%p %s %T@ %m\n' | sort > "$SRC/after"
cmp -s "$SRC/before" "$SRC/after" || stop "f8-work（作業の場所が替わった）"
n=$(grep -c '^PUT' "$SRC/log"); [ "$n" = 0 ] || stop "f8-put（書きが $n 回）"
echo "== f8 resume は書かない：偽の gh への書き 0 回・読み $(grep -c '^GET' "$SRC/log") 回、f3〜f6 の間に作業の場所は替わらない"
# f7
mkdir -p "$SRC/elsewhere" && : > "$SRC/elsewhere/old-triggers-off" && rm -rf "$W/.arh-resume" \
  && ln -s "$SRC/elsewhere" "$W/.arh-resume" || stop "f7-link"
st none; rs; [ $? = 1 ] || stop "f7-resume-code"; has "ふつうのディレクトリでない" f7; hasnt "claim --from" f7
mk roster; [ $? = 1 ] || stop "f7-mark-code"; [ ! -e "$SRC/elsewhere/roster" ] || stop "f7-mark-wrote（リンクの先に書いた）"
echo "== f7 .arh-resume がリンク：resume も mark も止まり、リンクの先に書かない"
# 後片付け（この稽古の場所だけ。名を固定）
rm -rf "$SRC"
echo "== 後片付け：稽古の場所を消した"
echo "=== FAULT REHEARSAL END ==="
