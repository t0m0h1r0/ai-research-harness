#!/bin/bash
# 試験用のホストでだけ流す操作の、最初の検査（要求仕様 R-SAFE-2、#107）。研究のホストでないことを、種類の違う 4 つの条件で
# 確かめ、どれか 1 つでも研究のホストの側なら、何も作らずに止まる（終了 1）。通れば `=== M3 HOST OK ===`（終了 0）。
# 条件：(1) 研究のホストの運用の道具の置き場、(2) 研究のリポジトリのクローン（(1)(2) は研究のホストの側の独立の 2 つ）、
# (3) 試験用のホストの印、(4) 入れ物の中で、Proxmox のホストでない（その場で作れない性質）。
# **GPU・NVIDIA のドライバの有無は使わない**（ユーザーの指示その 35、2026-12-02：試験用の LXC にもドライバが入り、
# 本番と試験は同じ物理の GPU を共有する。GPU が見えることは、どちらのホストかを示さない）
# 読み取りだけ（書き込み・作成・削除なし）。M3 の確かめの文は、道具を取得する前に、この本文と同じ行を貼る命令の最初に置く。
# --mark-optional：印の検査を外す（試験用のホストの用意の時に、印を 1 回だけ置く命令の最初で使う：docs/test-host.md の 3.5 節 G）
# 試験のための差し替え：M3_GUARD_ROOT（既定は空＝本物の / ）。PATH は呼び出し側のまま。
# **この本文を単独で流す手順にしない**（端末に M3_GUARD_ROOT が残ると、偽の根を見て OK になる。E の PR #119 の軽微 2）。
# 確かめの文には、変数を使わない host_guard_paste.txt（R=）を貼る
R=${M3_GUARD_ROOT:-}
stop() { echo "=== M3 ABORT step=$1（$2。何も作っていない） ==="; exit 1; }
# (1) 研究のホストの運用の道具：公開の前の漏えいの検査の、ローカルの禁止の値の置き場 /opt/arh-tool-local
#     （docs/adoption-current-host.md。研究のホストにだけ置き、試験用のホストには置かない）。リンクでも数える。
#     bash の組み込みの検査だけで見る（外の命令が無くても読める）
if [ -e "$R/opt/arh-tool-local" ] || [ -L "$R/opt/arh-tool-local" ]; then
  stop host-research-tooling "研究のホストの漏えいの検査の置き場がある。研究のホストの見込み"
fi
# (4) 正の条件：試験用の LXC（入れ物の中）であること、ハイパーバイザ（Proxmox のホスト）でないこと。その場で作れない性質
#     （E の PR #123 の重大 1：印を外した検査は、GPU もクローンも無い別のホストを通した）。外の命令に頼らず見る：
#     systemd が入れ物の中で書く /run/systemd/container か、PID 1 の環境の container=。研究のホストも同じ物理のサーバの
#     LXC なので、この条件は研究のホストと区別しない（研究のホストは (1)(2) で止まる）
if [ -e "$R/etc/pve" ] || command -v pveversion >/dev/null 2>&1; then
  stop host-hypervisor "Proxmox のホストの印がある"
fi
ct=no
[ -s "$R/run/systemd/container" ] && ct=yes
if [ "$ct" = no ] && [ -r "$R/proc/1/environ" ]; then
  while IFS= read -r -d '' e; do case "$e" in container=?*) ct=yes ;; esac; done < "$R/proc/1/environ"
fi
[ "$ct" = yes ] || stop host-not-container "入れ物（LXC）の中でない"
# (2) 研究のリポジトリの git のクローン：名が basilisk-cupy で、その中に .git（ディレクトリか、worktree のファイル）がある物。
#     展開の場所 /srv/arh の外。クローンの根は深さ 5 まで（.git は 6）、別のファイルの木はたどらない。
#     名だけでは数えない：基盤の道具のクローンの profiles/basilisk-cupy や、展開の設定・状態の /etc/arh/basilisk-cupy・
#     /var/lib/arh/basilisk-cupy は、試験用のホストにもある（0.7 の用意が試験用のホストで止まった。#107、2026-12-02）。
#     -exec などの外の命令に頼らず、find の 1 回の呼び出しで見る
#     (2) は名が basilisk-cupy か、新しい名 ccd-two-phase（その 131 の段 0）のクローンだけを見る（ほかの名・包みのディレクトリの下は見ない）。(1) と独立の、研究のデータの側の条件
# find が無ければ確かめられないので止める（黙って通さない：|| true は、探す場所が無い時のため）
command -v find >/dev/null 2>&1 || stop host-no-find "find が無く、研究のクローンを確かめられない"
c=$(find "$R/" "$R/root" "$R/home" "$R/srv" "$R/opt" -xdev -maxdepth 6 -name .git \( -path "*/basilisk-cupy/.git" -o -path "*/ccd-two-phase/.git" \) -not -path "$R/srv/arh/*" -print -quit 2>/dev/null || true)   # 無い場所があっても、set -e の下で黙って止まらない
[ -z "$c" ] || stop host-research-clone "研究のリポジトリのクローンがある。研究のホストの見込み"
# (3) 試験用のホストの印（用意の時に 1 回だけ置く。毎回の手順では置かない）
if [ "${1:-}" != --mark-optional ]; then
  [ -f "$R/etc/arh-test-host" ] && [ ! -L "$R/etc/arh-test-host" ] || stop host-no-mark "試験用のホストの印が無い"
fi
echo "=== M3 HOST OK ==="
