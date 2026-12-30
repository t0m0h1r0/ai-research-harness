# 共有の道具を v0.8.3 から v0.8.4 に替える（研究のホスト）

**状態：渡す前の文。下の「渡す前にそろえる物」がそろう前は、貼らないでください。** 渡すのは P 統括です。

**人の操作は 1 回です**：下の「用意の文」を、研究のホストの root の端末に 1 回貼る。動いている 5 役の会話は止めません。秘密（トークン・パスワード）は使わず、聞きません。（戻す時だけ、「戻す文」を別に 1 回貼ります。）

この版で替わるのは、写しの中の字（役の札・決まり・副の枠・T の write・文書・試験）と版の字だけです。始めの hook・`no_wait.py`・5 役の場所の写し・git の門は替わらないので、どれにも書きません。

## 渡す前にそろえる物
- 対象の commit が 1 つに決まり、main に在る。タグ v0.8.4 と、ユーザーのリリースの承認の記録（harness の #1）が在る。
- 研究のホストの共有の写しの入れ替えを、ユーザーがこの文を見て承認している。
- この文が偽の環境で試され、V 検証と P 統括が同じ SHA-256 に OK を出している。

## 用意の文がする事
まず読むだけの確かめ。1 つでも外れるか読めなければ、**何も替えずに止まる**。
- ここが研究のホスト（v0.8.3 の文と同じ確かめ）。
- 共有の写しに手の変更が無く、写しと pin の版が v0.8.3 か v0.8.4（後者は途中で止まった後）。
- 5 役の場所の写しが版と同じ（`team.py check`）。

次に、上から順。どれかが止まれば、後ろは流れない。

| 段 | 替える物 | 流れている研究の計算と台帳 |
| --- | --- | --- |
| 1 | 写しと pin が食い違えば、両方を v0.8.3 に戻す（途中で切れた時だけ） | 触れない |
| 2 | 共有の道具の写しと pin を v0.8.4 に（`arh_env.py update`。通らなければ自分で前に戻す） | 台帳と計算の処理に触れない。写しの道具を読んでいる処理が在れば、次に読む時は新しい版 |
| 3 | 版の行を流して読む（`team.py line`。読むだけ） | 触れない |

## 用意の文
```
bash <<'ARH084'
main(){
set -u
A=/opt/arh-tool; N="$HOME/team"; W="$HOME/work"; T="$A/tools/ops/team.py"; P=/opt/arh-tool-local/pin
V=375d1fab3bc82cbd201e77c09e68fed9d0e7f0c2
stop(){ echo "=== 止めた：$1。上の行を P 統括に"; exit 1; }
g(){ git --no-optional-locks -C "$A" "$@"; }
isnew(){ g show "$1:arh/__init__.py" 2>/dev/null | grep -qxF '__version__ = "0.8.4"'; }
[ -f /opt/arh-tool-local/leak-local.toml ] && [ -f "$W/.arh-env" ] && [ -f "$N/.arh-team" ] && [ ! -e /etc/arh-test-host ] && [ ! -e /etc/pve ] && ps -eo args | grep -qE '^([^ ]*/)?(claude|[0-9][0-9.]*) (rc|remote-control)( |$)' && [ "$(g remote get-url origin 2>/dev/null)" = https://github.com/t0m0h1r0/ai-research-harness.git ] || stop "研究のホストと確かめられない（何も替えていない）"
HEAD=$(g rev-parse HEAD 2>/dev/null) && PIN=$(cat "$P") && ST=$(g status --porcelain) || stop "共有の写しか pin が読めない（何も替えていない）"
[ -z "$ST" ] || stop "共有の写しに手の変更が在る（何も替えていない）"
[ "$HEAD" = "$V" ] || isnew "$HEAD" || stop "写しが v0.8.3 でも v0.8.4 でもない（何も替えていない）"
[ "$PIN" = "$V" ] || isnew "$PIN" || stop "pin が v0.8.3 でも v0.8.4 でもない（何も替えていない）"
R=$(python3 -I -B "$T" check "$N" 2>&1) || { echo "$R"; stop "5 役の場所の写しが版と同じでない（何も替えていない）"; }
if [ "$HEAD" != "$PIN" ]; then git -C "$A" checkout -q "$V" && printf '%s\n' "$V" > "$P" || stop "写しと pin を v0.8.3 にそろえられない"; echo "== 写しと pin を v0.8.3 にそろえた"; fi
python3 -I "$A/tools/ops/arh_env.py" --work "$W" update --tag v0.8.4 || stop "版の更新が通らない"
HEAD=$(g rev-parse HEAD) && [ "$HEAD" = "$(cat "$P")" ] && isnew "$HEAD" || stop "更新の後の版が v0.8.4 と読めない"
L=$(python3 -I "$T" line "$N") || stop "版の行を読めない"
echo "$L"
case "$L" in "【版】規則と道具 v0.8.4（"*"ずれ：無い。") echo "== 用意できた：上の行を P 統括に" ;; *) stop "版の行にずれが在る" ;; esac
}
main </dev/null
ARH084
```
止まった時は、直す前に P 統括に伝える。直した後に同じ文をもう 1 度貼ってよい（済んだ段は何もせずに通る）。

## 前後の確かめ方（人の操作は無い。K 整備が読むだけで）
`shared-tool-swap.md` の 1 と 4 のとおり。この版での値：
- 前：写しの HEAD と pin が v0.8.3（`375d1fab`）。`team.py line` が「v0.8.3 … ずれ：無い」。
- 後：`team.py line` が「v0.8.4 … ずれ：無い」。

## 戻す文（v0.8.3 に戻す。用意の文が途中で止まった後でも貼れる。貼るのは 1 回）
```
bash <<'ARH084'
main(){
set -u
A=/opt/arh-tool; N="$HOME/team"; W="$HOME/work"; T="$A/tools/ops/team.py"; P=/opt/arh-tool-local/pin
V=375d1fab3bc82cbd201e77c09e68fed9d0e7f0c2
stop(){ echo "=== 戻せていない：$1。上の行を P 統括に"; exit 1; }
g(){ git --no-optional-locks -C "$A" "$@"; }
isnew(){ g show "$1:arh/__init__.py" 2>/dev/null | grep -qxF '__version__ = "0.8.4"'; }
[ -f /opt/arh-tool-local/leak-local.toml ] && [ -f "$W/.arh-env" ] && [ -f "$N/.arh-team" ] && [ ! -e /etc/arh-test-host ] && [ ! -e /etc/pve ] && ps -eo args | grep -qE '^([^ ]*/)?(claude|[0-9][0-9.]*) (rc|remote-control)( |$)' && [ "$(g remote get-url origin 2>/dev/null)" = https://github.com/t0m0h1r0/ai-research-harness.git ] || stop "研究のホストと確かめられない（何も替えていない）"
HEAD=$(g rev-parse HEAD 2>/dev/null) && PIN=$(cat "$P") && ST=$(g status --porcelain) || stop "共有の写しか pin が読めない（何も替えていない）"
[ -z "$ST" ] || stop "共有の写しに手の変更が在る（何も替えていない）"
for c in "$HEAD" "$PIN"; do [ -n "$c" ] || continue; [ "$c" = "$V" ] || isnew "$c" || stop "写しか pin が v0.8.3 でも v0.8.4 でもない（何も替えていない）"; done
git -C "$A" checkout -q "$V" && printf '%s\n' "$V" > "$P" || stop "写しと pin を戻せない"
L=$(python3 -I "$T" line "$N") || stop "版の行を読めない"
echo "$L"
case "$L" in "【版】規則と道具 v0.8.3（"*"ずれ：無い。") ;; *) stop "版の行にずれが在る" ;; esac
(cd "$A" && sh arh/hooks/pre-push origin none) || stop "戻した後の門の確かめが通らない"
echo "== v0.8.3 に戻した：上の行を P 統括に"
}
main </dev/null
ARH084
```

## 版に残る限り
- どちらの文も、古い作業の場所（`$HOME/work`）の `.arh-env` と、動いている remote-control の処理が無いと止まる。
- 5 役の場所の写しが版と違う形では、用意の文は直さずに止まる（人が見る）。戻す文は、写しと pin を戻した後に「戻せていない」と出る。
- 共有の写しの checkout が途中で切られ、写しに手の変更が残った形では、どちらの文も止まる。
- 動いている会話が読み込んだ役の札と決まりの字は、写しを戻しても、次に読み直すまで戻らない。
- 本物のホストでは流していない。試したのは、偽の置き場と偽の道具の隔離した環境だけ。
