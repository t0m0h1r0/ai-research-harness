# 共有の道具を v0.8.2 から v0.8.3 に替える（研究のホスト）

**状態：渡す前の文。下の「渡す前にそろえる物」がそろう前は、貼らないでください。** 渡すのは P 統括です。

**人の操作は 1 回です**：下の「用意の文」を、研究のホストの root の端末に 1 回貼る。動いている 5 役の会話は止めません。秘密（トークン・パスワード）は使わず、聞きません。（戻す時だけ、「戻す文」を別に 1 回貼ります。）

## 渡す前にそろえる物
- #328 の対象の commit が 1 つに決まり、main に在る。タグ v0.8.3 と、ユーザーのリリースの承認の記録（harness の #1）が在る。
- 研究のホストの共有の写しの入れ替えを、ユーザーがこの文を見て承認している。
- この文が偽の環境で試され、V 検証と P 統括が同じ SHA-256 に OK を出している。

## 用意の文がする事
まず読むだけの確かめ。1 つでも外れるか読めなければ、**何も作らず、何も替えずに止まる**。
- ここが研究のホスト（禁止の値の一覧・作業の場所と 5 役の場所の印・試験用や物理のホストの印が無い・**動いている remote-control の処理**・写しの送り先）。
- 共有の写しに手の変更が無く、写しと pin の版が v0.8.2 か v0.8.3（後者は途中で止まった後）。
- 始めの hook の写しが v0.8.2 か v0.8.3 の物、`no_wait.py` の写しが #321 の後の物（v0.8.3 と同じ）、控え `.before-team` が無いか中身の分かる物。
- 5 役の場所の `.claude` に、版に無い物が無い（`.claude/agents` の控え `.before-番号` と書きかけ `.arh-new` は除く。下の段で外へ移す）。

次に、上から順。どれかが止まれば、後ろは流れない。

| 段 | 替える物 | 流れている研究の計算と台帳 |
| --- | --- | --- |
| 0 | 前の回の書きかけ（この道具が作る名 `*.arh-new` だけ）の名を替える（消さない。`.claude/agents` の物は `.claude` へ移す）。写しと pin が食い違えば、両方を v0.8.2 に戻す | 触れない |
| 1 | 共有の道具の写しと pin を v0.8.3 に（`arh_env.py update`。通らなければ自分で前に戻す） | 台帳（`ledger.sh`・作業の場所の記録・`ledger.conf`）と計算の処理に触れない。写しの道具を読んでいる処理が在れば、次に読む時は新しい版 |
| 2 | 始めの hook の控え `.before-team` を `.before-team.v080` に名を替える（消さない） | 触れない |
| 3 | 始めの hook の写しを v0.8.3 に（`team.py hook`） | 触れない |
| 4 | 5 役の場所の写しを版に合わせる（`team.py fix`。替わる前の物は `.before-番号` に残る。`.claude/agents` の控えは `.claude` へ移す） | 触れない |
| 5 | 始めの表示の 1 行を流して読む（`team.py line`。読むだけ） | 触れない |

どの段も、処理を止めず、再起動せず、サービス・GPU・台帳に触れません。`no_wait.py` の写しは替えません（先に v0.8.3 と同じ物になっている）。

## 用意の文
```
bash <<'ARH328'
main(){
set -u
A=/opt/arh-tool; N="$HOME/team"; W="$HOME/work"; T="$A/tools/ops/team.py"; H=/opt/arh-hooks/session_start.py; NWF=/opt/arh-hooks/no_wait.py; P=/opt/arh-tool-local/pin
V=3f36ab869ad4b6b31aeebbd6cf6f2cca93792889
HS80=16c85c919f57991d955f4e6721b05585de36a144215e660157c86e3b08711237
HS82=4de839ed1eb865acc5a702f41fb25cd145a099daa7e432a41b2d7cac4cb19246
NW=a1e9aafddfe9c46c50276db6396ce33e58a3a778392594f6be1299e44c355fe3
stop(){ echo "=== 止めた：$1。上の行を P 統括に"; exit 1; }
sum(){ sha256sum "$1" 2>/dev/null | cut -c1-64; }
g(){ git --no-optional-locks -C "$A" "$@"; }
isnew(){ g show "$1:arh/__init__.py" 2>/dev/null | grep -qxF '__version__ = "0.8.3"'; }
[ -f /opt/arh-tool-local/leak-local.toml ] && [ -f "$W/.arh-env" ] && [ -f "$N/.arh-team" ] && [ ! -e /etc/arh-test-host ] && [ ! -e /etc/pve ] && ps -eo args | grep -qE '^([^ ]*/)?(claude|[0-9][0-9.]*) (rc|remote-control)( |$)' && [ "$(g remote get-url origin 2>/dev/null)" = https://github.com/t0m0h1r0/ai-research-harness.git ] || stop "研究のホストと確かめられない（何も替えていない）"
HEAD=$(g rev-parse HEAD 2>/dev/null) && PIN=$(cat "$P") && ST=$(g status --porcelain) || stop "共有の写しか pin が読めない（何も替えていない）"
[ -z "$ST" ] || stop "共有の写しに手の変更が在る（何も替えていない）"
[ "$HEAD" = "$V" ] || isnew "$HEAD" || stop "写しが v0.8.2 でも v0.8.3 でもない（何も替えていない）"
[ "$PIN" = "$V" ] || isnew "$PIN" || stop "pin が v0.8.2 でも v0.8.3 でもない（何も替えていない）"
CUR=$(sum "$H")
[ "$CUR" = $HS82 ] || { isnew "$HEAD" && [ -n "$CUR" ] && [ "$CUR" = "$(sum "$A/tools/ops/hooks/session_start.py")" ]; } || stop "始めの hook の写しが思っていない中身（何も替えていない）"
if [ -e "$H.before-team" ] || [ -L "$H.before-team" ]; then B=$(sum "$H.before-team"); [ "$B" = $HS80 ] || [ "$B" = $HS82 ] || stop "控え .before-team が思っていない中身（何も替えていない）"; fi
[ "$(sum "$NWF")" = $NW ] || stop "no_wait.py の写しが思っていない中身（何も替えていない）"
R=$(python3 -I -B "$T" check "$N" 2>&1); case "$R" in *"== 版と同じ"*|*"== 違う："*) ;; *) echo "$R"; stop "5 役の場所を読めない（何も替えていない）" ;; esac
if printf '%s\n' "$R" | grep '^余り' | grep -vE '[.]claude/agents/[^/]*[.](arh-new|before-[0-9]+)$'; then stop "5 役の場所に版に無い物が在る（消していない。何も替えていない）"; fi
for f in "$H.arh-new" "$H.before-team.arh-new" "$N/CLAUDE.md.arh-new" "$N/.claude/settings.json.arh-new" "$N"/.claude/agents/*.arh-new; do
  if [ -f "$f" ]; then d="$f"; case "$f" in "$N"/.claude/agents/*) d="$N/.claude/${f##*/}" ;; esac; mv "$f" "$d.nokori-$(date +%s)" || stop "書きかけの名を替えられない"; echo "== 前の回の書きかけの名を替えた：$f"; fi
done
if [ "$HEAD" != "$PIN" ]; then git -C "$A" checkout -q "$V" && printf '%s\n' "$V" > "$P" || stop "写しと pin を v0.8.2 にそろえられない"; echo "== 写しと pin を v0.8.2 にそろえた"; fi
python3 -I "$A/tools/ops/arh_env.py" --work "$W" update --tag v0.8.3 || stop "版の更新が通らない"
HEAD=$(g rev-parse HEAD) && [ "$HEAD" = "$(cat "$P")" ] && isnew "$HEAD" || stop "更新の後の版が v0.8.3 と読めない"
if [ "$(sum "$H")" != "$(sum "$A/tools/ops/hooks/session_start.py")" ] && [ -e "$H.before-team" ]; then
  if [ "$(sum "$H.before-team")" = $HS80 ]; then D="$H.before-team.v080"; else D="$H.before-team.v082"; fi
  if [ -e "$D" ] || [ -L "$D" ]; then D="$D-$(date +%s)"; fi
  [ ! -e "$D" ] && mv "$H.before-team" "$D" || stop "控えの名を替えられない"
fi
python3 -I "$T" hook || stop "始めの hook を替えられない"
python3 -I "$T" fix "$N" || { for f in "$N"/.claude/agents/*.before-[0-9]*; do if [ -f "$f" ]; then mv "$f" "$N/.claude/${f##*/}.$(date +%s)" || stop "副の定義の控えを移せない"; fi; done; python3 -I "$T" check "$N"; } || stop "5 役の場所の写しが版と同じにならない"
L=$(python3 -I "$T" line "$N") || stop "版の行を読めない"
echo "$L"
case "$L" in "【版】規則と道具 v0.8.3（"*"ずれ：無い。") echo "== 用意できた：上の行を P 統括に" ;; *) stop "版の行にずれが在る" ;; esac
}
main </dev/null
ARH328
```
止まった時は、直す前に P 統括に伝える。直した後に同じ文をもう 1 度貼ってよい（済んだ段は何もせずに通る）。

## 前後の確かめ方（人の操作は無い。K 整備が読むだけで）
- 前：`git -C /opt/arh-tool status --porcelain` が空、HEAD と pin が v0.8.2（`3f36ab86`）、`/opt/arh-hooks` の 3 つの物（`session_start.py`・`no_wait.py`・`.before-team`）の SHA-256 が上の `HS82`・`NW`・`HS80`、`.before-team.v080` が無い。`python3 -I /opt/arh-tool/tools/ops/team.py check "$HOME/team"` が「版と同じ」。`/opt/arh-tool` の下の物を流している処理が無い。台帳の表示（`ledger.sh show`）を控える。
- 後：`python3 -I /opt/arh-tool/tools/ops/team.py line "$HOME/team"` が「v0.8.3 … ずれ：無い」。台帳の表示が、流れた計算の分を除いて前と同じ。
- 役が読んだ版：5 役の会話が次に始め・圧縮・再開になった後で、`team.py models "$HOME/team"` の「最後に読んだ版」が写しと同じ。それまでは「読み直しが要る」と出る。

## 戻す文（v0.8.2 に戻す。用意の文が途中で止まった後でも貼れる。貼るのは 1 回）
始めの hook → 控えの名 → 道具と pin → 5 役の場所、の順。流れている研究の計算と台帳には、どの段も触れない。`no_wait.py` は替えない（v0.8.2 へ替える前から、今の物）。
```
bash <<'ARH328'
main(){
set -u
A=/opt/arh-tool; N="$HOME/team"; W="$HOME/work"; T="$A/tools/ops/team.py"; H=/opt/arh-hooks/session_start.py; P=/opt/arh-tool-local/pin
V=3f36ab869ad4b6b31aeebbd6cf6f2cca93792889
HS80=16c85c919f57991d955f4e6721b05585de36a144215e660157c86e3b08711237
HS82=4de839ed1eb865acc5a702f41fb25cd145a099daa7e432a41b2d7cac4cb19246
stop(){ echo "=== 戻せていない：$1。上の行を P 統括に"; exit 1; }
sum(){ sha256sum "$1" 2>/dev/null | cut -c1-64; }
g(){ git --no-optional-locks -C "$A" "$@"; }
isnew(){ g show "$1:arh/__init__.py" 2>/dev/null | grep -qxF '__version__ = "0.8.3"'; }
[ -f /opt/arh-tool-local/leak-local.toml ] && [ -f "$W/.arh-env" ] && [ -f "$N/.arh-team" ] && [ ! -e /etc/arh-test-host ] && [ ! -e /etc/pve ] && ps -eo args | grep -qE '^([^ ]*/)?(claude|[0-9][0-9.]*) (rc|remote-control)( |$)' && [ "$(g remote get-url origin 2>/dev/null)" = https://github.com/t0m0h1r0/ai-research-harness.git ] || stop "研究のホストと確かめられない（何も替えていない）"
HEAD=$(g rev-parse HEAD 2>/dev/null) && PIN=$(cat "$P") && ST=$(g status --porcelain) || stop "共有の写しか pin が読めない（何も替えていない）"
[ -z "$ST" ] || stop "共有の写しに手の変更が在る（何も替えていない）"
NEW=
for c in "$HEAD" "$PIN"; do [ -n "$c" ] || continue; [ "$c" = "$V" ] && continue; isnew "$c" || stop "写しか pin が v0.8.2 でも v0.8.3 でもない（何も替えていない）"; NEW=$c; done
CUR=$(sum "$H")
if [ "$CUR" != $HS82 ]; then
  [ -n "$NEW" ] && [ -n "$CUR" ] && [ "$CUR" = "$(g show "$NEW:tools/ops/hooks/session_start.py" | sha256sum | cut -c1-64)" ] && [ "$(sum "$H.before-team")" = $HS82 ] || stop "始めの hook の写しか控えが思っていない中身（何も替えていない）"
fi
R=$(python3 -I -B "$T" check "$N" 2>&1); case "$R" in *"== 版と同じ"*|*"== 違う："*) ;; *) echo "$R"; stop "5 役の場所を読めない（何も替えていない）" ;; esac
if printf '%s\n' "$R" | grep '^余り' | grep -vE '[.]claude/agents/[^/]*[.](arh-new|before-[0-9]+)$'; then stop "5 役の場所に版に無い物が在る（消していない。何も替えていない）"; fi
for f in "$H.arh-new" "$H.before-team.arh-new" "$N/CLAUDE.md.arh-new" "$N/.claude/settings.json.arh-new" "$N"/.claude/agents/*.arh-new; do
  if [ -f "$f" ]; then d="$f"; case "$f" in "$N"/.claude/agents/*) d="$N/.claude/${f##*/}" ;; esac; mv "$f" "$d.nokori-$(date +%s)" || stop "書きかけの名を替えられない"; fi
done
if [ "$CUR" != $HS82 ]; then
  cp -p "$H" "$H.v083-$(date +%s)" && mv "$H.before-team" "$H" || stop "始めの hook を戻せない"
elif [ "$(sum "$H.before-team")" = $HS82 ]; then
  mv "$H.before-team" "$H.before-team.v082-$(date +%s)" || stop "控えの名を替えられない"
fi
if [ ! -e "$H.before-team" ] && [ "$(sum "$H.before-team.v080")" = $HS80 ]; then mv "$H.before-team.v080" "$H.before-team" || stop "前の控えの名を戻せない"; fi
git -C "$A" checkout -q "$V" && printf '%s\n' "$V" > "$P" || stop "写しと pin を戻せない"
python3 -I "$T" fix "$N" || { for f in "$N"/.claude/agents/*.before-[0-9]*; do if [ -f "$f" ]; then mv "$f" "$N/.claude/${f##*/}.$(date +%s)" || stop "副の定義の控えを移せない"; fi; done; python3 -I "$T" check "$N"; } || stop "5 役の場所の写しが v0.8.2 と同じにならない"
[ "$(sum "$H")" = $HS82 ] && [ "$(g rev-parse HEAD)" = "$V" ] && (cd "$A" && sh arh/hooks/pre-push origin none) || stop "戻した後の確かめが通らない"
echo "== v0.8.2 に戻した：上の行を P 統括に"
}
main </dev/null
ARH328
```
`python3 -I "$A/tools/ops/team.py" off` は使わない（動いている 5 役の場所ごと退ける）。

## 版に残る限り
- どちらの文も、古い作業の場所（`$HOME/work`）の環境の印 `.arh-env` が無いと止まる（`arh_env.py doctor` は止まらず、環境の印の行が外れになる）。古い作業の場所を片づける時は、この印を残す（移すのは、読む側を直す後の版から）。
- 5 役の場所の `.claude` に、控えでも書きかけでもない版に無い物（`.claude/agents` の知らないファイル、`settings.local.json`）が在ると、どちらの文も何も替えずに止まる。消さず、人が見る。
- 共有の写しの checkout が途中で切られ、写しに手の変更が残った形では、どちらの文も止まる（人が見る）。
- 動いている remote-control の処理が無いと、どちらの文も止まる（戻す文も）。
- 入れ替えの数秒の間、道具のファイルの版がそろわない時がある。その間の始めの表示は「確かめられなかった」と出る事がある。
- 「読んだ版」は、始めの表示に出た版。役が規則の字を読み直した事は言わない。
- 次の版でも `.before-team` の控えは 1 つで、`team.py hook` は控えが在ると止まる。次の版の文にも、控えの名を替える段が要る。
- 本物のホストでは流していない。試したのは、偽の置き場と偽の GitHub の隔離した環境だけ。
