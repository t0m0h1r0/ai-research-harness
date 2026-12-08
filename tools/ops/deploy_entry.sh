#!/bin/bash
# 新しい空の入れ物を立ち上げる「起こし役」（ai-research-harness #1 G 7528415004 の 3、F の決め直し 7528438068、B 7528598112 の S3）。
# 利用者の文は、この台本を、ある版 ENTRY_REV で取り、SHA-256 を照らしてから流す 1 行だけ（版のたびに文を直さない）：
#   curl …/<ENTRY_REV>/tools/ops/deploy_entry.sh → sha256sum -c → ENTRY_REV=<ENTRY_REV> bash deploy_entry.sh
# 流す研究の基盤の版は、この台本が、その時の「最新の承認済みのリリース」を照らして決める（利用者は値を入れない）：
#   1 ホストの検査（新しい空の入れ物でなければ、何も変えずに止まる）
#   2 包み（curl・git・python3）
#   3 照らしの道具 release_check.py を、この台本と同じ版 ENTRY_REV で取り、下の RC_SHA と照らす（照らしの道具も承認済みの版）
#   4 release_check.py：最新のリリース → タグの commit → #1 の F の承認（1 行目が固定の形）。合わなければ止まる
#   5 最初に「流す版：<タグ>（<7 字>）、承認：#1 のコメント <番号>」を出す
#   6 その commit を取り、取った木の HEAD ＝ 照らした commit を読む（S3：流すコードが照らした物と同じ）
#   7 その版の bootstrap.sh を REV=<commit> で流す（共有の道具・門・pin も同じ版に固定：R0）
# 止まった時は `=== DEPLOY STOP step=<段> ===` と、次に流す命令の 1 行。
set -u
ENTRY_REV=${ENTRY_REV:-}
RC_SHA=1b748ceb04f046458f0ddc4d66bc0337e617cf6e22da0757c39c07a6ae306587                       # この版の tools/ops/release_check.py の SHA-256（試験が照らす）
REPO=https://github.com/t0m0h1r0/ai-research-harness
stop() { echo "=== DEPLOY STOP step=$1 ==="; echo "== 次：$2"; exit 1; }
# 1：ホストの検査（利用者の文の版 4 と同じ 4 つの条件）
[ ! -e /opt/arh-tool-local ] && [ ! -e /etc/arh-test-host ] && [ ! -e "$HOME/work" ] && [ ! -e /etc/pve ] \
  || stop host "このホストは新しい空の入れ物でない（何も変えていない）。新しい LXC で貼り直す"
[[ "$ENTRY_REV" =~ ^[0-9a-f]{40}$ ]] || stop entry-rev "貼る文の ENTRY_REV が 40 桁でない（文を貼り直す）"
# 2：包み
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq >/dev/null && apt-get install -y -qq curl ca-certificates git python3 >/dev/null \
  || stop apt "網を確かめて、同じ文をもう一度貼る（まだ何も置いていない）"
T=$(mktemp -d /var/tmp/arh-entry-XXXXXX) || stop tmp "/var/tmp に書けるかを確かめる"
trap 'rm -rf "$T"' EXIT
# 3：照らしの道具（この台本と同じ版）
curl -fsSL -o "$T/release_check.py" "https://raw.githubusercontent.com/t0m0h1r0/ai-research-harness/$ENTRY_REV/tools/ops/release_check.py" \
  && echo "$RC_SHA  $T/release_check.py" | sha256sum -c - >/dev/null \
  || stop release-check-tool "照らしの道具を取れない・SHA-256 が違う（網を確かめて貼り直す。違い続けるなら B に）"
# 4・5：最新の承認済みのリリース
python3 -I "$T/release_check.py" > "$T/rel.out" 2>&1; rc=$?
head -1 "$T/rel.out"
COMMIT=$(tail -1 "$T/rel.out")
[ $rc = 0 ] && [[ "$COMMIT" =~ ^[0-9a-f]{40}$ ]] \
  || stop release "承認済みのリリースが照らせない（上の行を B に。承認の無い版は流さない）"
# 6：その commit を取り、HEAD ＝ 照らした commit
git clone -q "$REPO.git" "$T/h" && git -C "$T/h" checkout -q --detach "$COMMIT" \
  && [ "$(git -C "$T/h" rev-parse HEAD)" = "$COMMIT" ] || stop checkout "照らした版を取れない（網を確かめて貼り直す）"
echo "== 取った木の HEAD は、照らした commit と同じ（${COMMIT:0:7}）"
# 7：その版の bootstrap.sh を、同じ版で
cp "$T/h/tools/ops/bootstrap.sh" /var/tmp/arh-bootstrap.sh || stop copy "/var/tmp に書けるかを確かめる"
trap - EXIT
rm -rf "$T"
exec env REV="$COMMIT" bash /var/tmp/arh-bootstrap.sh
