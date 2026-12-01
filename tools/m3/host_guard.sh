#!/bin/bash
# 試験用のホストでだけ流す操作の、最初の検査（要求仕様 R-SAFE-2、#107）。研究のホストでないことを、種類の違う 3 つの条件で
# 確かめ、どれか 1 つでも研究のホストの側なら、何も作らずに止まる（終了 1）。通れば `=== M3 HOST OK ===`（終了 0）。
# 読み取りだけ（書き込み・作成・削除なし）。M3 の確かめの文は、道具を取得する前に、この本文と同じ行を貼る命令の最初に置く。
# --mark-optional：印の検査を外す（試験用のホストの用意の時に、印を 1 回だけ置く命令の最初で使う：docs/test-host.md の 3.5 節 G）
# 試験のための差し替え：M3_GUARD_ROOT（既定は空＝本物の / ）。PATH は呼び出し側のまま
R=${M3_GUARD_ROOT:-}
stop() { echo "=== M3 ABORT step=$1（$2。何も作っていない） ==="; exit 1; }
# (1) GPU：命令・装置・カーネルのモジュールのどれか
if command -v nvidia-smi >/dev/null 2>&1 || ls "$R"/dev/nvidia* >/dev/null 2>&1 || [ -e "$R/sys/module/nvidia" ]; then
  stop host-gpu "GPU がある。研究のホストの見込み"
fi
# (2) 研究のリポジトリのクローン（展開の場所 /srv/arh の外。深さ 5 まで、別のファイルの木はたどらない）
c=$(find "$R/" "$R/root" "$R/home" "$R/srv" "$R/opt" -xdev -maxdepth 5 -type d -name basilisk-cupy -not -path "$R/srv/arh/*" -print -quit 2>/dev/null || true)   # 無い場所があっても、set -e の下で黙って止まらない
[ -z "$c" ] || stop host-research-clone "研究のリポジトリのクローンがある。研究のホストの見込み"
# (3) 試験用のホストの印（用意の時に 1 回だけ置く。毎回の手順では置かない）
if [ "${1:-}" != --mark-optional ]; then
  [ -f "$R/etc/arh-test-host" ] && [ ! -L "$R/etc/arh-test-host" ] || stop host-no-mark "試験用のホストの印が無い"
fi
echo "=== M3 HOST OK ==="
