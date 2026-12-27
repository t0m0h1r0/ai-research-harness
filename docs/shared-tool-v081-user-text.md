# 共有の道具を v0.8.1 に替える（研究のホスト）

**状態：下書き。流していない（偽の環境でも）。まだ貼らないでください。** 渡すのは P 統括で、下の「渡す前にそろえる物」がそろってからです。

**人の操作は 2 つです**：①下の「用意の文」を、研究のホストの root の端末に 1 回貼る。②「確かめ」の試しの会話を 1 つ開く（中の手順は 3 つ）。時刻の条件はありません。動いている計算と 5 役の会話は止めません。

## 渡す前にそろえる物
- ai-research-harness の #310 が、V の判定の後にマージされている。
- タグ v0.8.1 と、ユーザーのリリースの承認の記録（harness の #1）が在る。
- 研究のホストの共有の写しの入れ替えを、ユーザーがこの文を見て承認している。
- この文が偽の環境で試され、V と P が同じ SHA-256 に OK を出している。

## 用意の文がする事（上から順。どれかが止まれば、後ろは流れない）
1. ここが研究のホストで、5 役の場所が在るかを確かめる。
2. 共有の道具の写しと版の印を v0.8.1 に替える（`arh_env.py update`。通らなければ自分で前に戻す）。
3. 始めの hook の古い控え（v0.6.3 の頃の `session_start.py.before-team`。中身が一致する時だけ）を `.before-team.v063` に名を変える。消さない。これが残ると 4 が止まる。
4. 始めの hook の写しを v0.8.1 に替える（今の物は `.before-team` に残る）。
5. 5 役の場所の設定を v0.8.1 に合わせる（`team.py fix`。替わる前の物は `.before-番号` に残る。替わるのは `.claude/settings.json` の「再開の後の表示」の登録）。

## 用意の文
```
A=/opt/arh-tool; N="$HOME/team"; W="$HOME/work"; T="$A/tools/ops/team.py"; H=/opt/arh-hooks/session_start.py
if [ -f /opt/arh-tool-local/leak-local.toml ] && [ -f "$W/.arh-env" ] && [ -f "$N/.arh-team" ] && [ ! -e /etc/arh-test-host ] && [ ! -e /etc/pve ] && ps -eo args | grep -qE '^([^ ]*/)?(claude|[0-9][0-9.]*) (rc|remote-control)( |$)' && [ "$(git -C "$A" remote get-url origin 2>/dev/null)" = https://github.com/t0m0h1r0/ai-research-harness.git ] && python3 -I "$A/tools/ops/arh_env.py" --work "$W" update --tag v0.8.1 && { [ "$(sha256sum "$H.before-team" 2>/dev/null | cut -c1-64)" != ad12310d1e1da99a4d8b00db7adc2da15966da9821f326ca34800f27fc53f99e ] || mv -n "$H.before-team" "$H.before-team.v063"; } && python3 -I "$T" hook && python3 -I "$T" fix "$N" && python3 -I "$T" check "$N"; then echo "== 用意できた：上の行を P 統括に"; else echo "=== 止めた：上の行を P 統括に（止まった所より後ろは流れていない）"; fi
```
止まった時は、直す前に P 統括に伝える。直した後に同じ文をもう 1 度貼ってよい（済んだ段は何もせずに通る）。

## 入れ替えの間に、古い写しと新しい写しが混ざるか
- 順は「道具 → hook → 場所の設定」。新しい道具に古い hook は動く。逆の組は作らない。
- 道具の写しは、その場で checkout して替える。数秒の間、ファイルごとに版がそろわない時がある。その間に GitHub へ送ると、押し出し前の検査は通らない側に倒れる。門の hook が命令を 1 回だけ拒む事があるかは、**確かめていない**。
- 場所の設定は、前の物の名を変えてから書く。その一瞬は設定が無い。影響は**確かめていない**。
- 動いている 5 役の会話は止まらない。次の始め・圧縮・再開の時から新しい表示になる。
- 動いている計算の台本が共有の写しを読むかは**確かめていない**（渡す直前に下で見る）。

## 渡す直前の確かめ（K が読むだけで）
- `git -C /opt/arh-tool status --porcelain` が空で、HEAD と `/opt/arh-tool-local/pin` が `a20a042bd9b9cd66d947731abcd7021def409bca`。
- `ps -eo pid,args` で、`/opt/arh-tool` の下の物を流している処理が無い。
- `.before-team` の SHA-256 が上の値のまま。

## 確かめ（遠隔の会話で。版を入れた後に 1 回）
`$HOME/team` の環境で、題が「【K 整備】試し」の会話を新しく 1 つ開く（5 役の会話は使わない）。最初に次を送る：
「読むだけ。何も書かない。始めの表示の『問題と、始める票』の節を、道具を使わずにそのまま出して」

| 手順 | する事 | 出れば良い物 |
| --- | --- | --- |
| 新しい会話 | 上の 1 文を送る | 見出し【役割 K の問題と、始める票（基盤の hook：plan.py --brief）】と、「問題」の行か「関わる「問題」の票は無い」 |
| 圧縮の後 | `/compact` を送り、もう 1 度同じ 1 文 | 同じ |
| 再開の後 | 会話を閉じて開き直し、もう 1 度同じ 1 文 | 同じ |

- 遠隔の画面で `/compact` と開き直しができるかは、**確かめていない**。できない手順は飛ばして、できなかったと伝える。
- `claude remote-control` の起動し直しは、5 役の会話が切れるので、この文ではしない。
- 出ない、または「確かめられなかった」：同じ 1 文をもう 1 度だけ送る。それでも同じなら P 統括に伝える。「確かめられなかった」は GitHub の読みの失敗でも出るので、戻すかは P 統括と決めてから。節そのものが出ないなら「戻す文」。
- 終わったら、試しの会話は閉じてよい。

## 戻す文（v0.8.0 に戻す。用意の文が途中で止まった後でも貼れる）
```
A=/opt/arh-tool; H=/opt/arh-hooks/session_start.py; S="$HOME/team/.claude/settings.json"; V=a20a042bd9b9cd66d947731abcd7021def409bca
{ [ "$(sha256sum "$H.before-team" 2>/dev/null | cut -c1-64)" != 16c85c919f57991d955f4e6721b05585de36a144215e660157c86e3b08711237 ] || { cp -p "$H.before-team" "$H.tmp" && mv "$H.tmp" "$H"; }; } && { B=$(ls -1 "$S".before-* 2>/dev/null | sort -V | tail -1); [ -z "$B" ] || { cp -p "$B" "$S.tmp" && mv "$S.tmp" "$S"; }; } && git -C "$A" checkout -q "$V" && printf '%s\n' "$V" > /opt/arh-tool-local/pin && (cd "$A" && sh arh/hooks/pre-push origin none </dev/null) && echo "== v0.8.0 に戻した" || echo "=== 戻せていない：上の行を P 統括に"
```
`python3 -I "$A/tools/ops/team.py" off` は使わない（動いている 5 役の場所ごと退ける）。

## 版に残る限り（リリースの文にも書く）
- 問題の票の表示の実物の確かめは、`claude -p` の形だけ。遠隔の会話は、入れた後に上の「確かめ」で見る。
- 圧縮を `claude -p --resume` で起こすと、同じ節が 2 回出る。遠隔の会話でどうかは、見ていない。
- 条件 3 の③（利用枠の当て）は「言えない（その夜の始めの使用率の記録が無い）」。

## してはならないこと
- 予備のホストや試験用のホストで貼らない。
- トークンやパスワードを、会話・GitHub・メモに書かない。
