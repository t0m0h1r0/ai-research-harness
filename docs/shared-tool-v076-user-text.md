# 研究のホストの共有の道具の写しと pin を、v0.7.6 に一緒に替える（ai-research-harness #1 の F の v0.7.6 のリリースの承認。v0.7.5 の中身〔#266 の E の判断 ②③④〕と #272 の P0〔待ちの確かめ〕・作業の単位の読み〔next・take・done〕を含む。v0.7.5 の貼る文〔#270〕の代わり）

**人の操作は 1 回です。時刻の条件はありません（いつ行ってもよい）。** 研究は止めません。
1. **今の研究のホスト**の root の端末に、下の「替える文」を 1 回貼る。

終わったら、最後に出た行（`== 替えた：…` か `== 既に …`）と、その上の行を、そのまま B に伝えてください。止まった時は、`=== 止めた …` の行と、その上の行を、そのまま B に伝えてください。

**戻す時**（替えた後に、道具の動きがおかしいと B か F が言った時だけ）：下の「戻す文」を 1 回貼る。守りは替える文と同じで、版だけが今の承認済みの版（v0.7.4）です。

## 何をするか
- 1 行目で、作業の場所 `W` と共有の写しの場所 `A` を決める（v0.6.0・v0.7.0・v0.7.3・v0.7.4・v0.7.5 の文の 1 行目と同じ値）。
- 最初に、このホストが今の研究のホストかを確かめる（v0.6.0・v0.6.3・v0.7.0・v0.7.3・v0.7.4・v0.7.5 の文と同じ 9 つの条件。文字のまま。`W`・`A` を使う）。1 つでも当たらなければ、何も変えずに止まる。
- 次に、研究のホストに在る道具 `arh_env.py update`（今の写し v0.7.4 に入っている）を、版 v0.7.6 を名指して 1 回流す。`update` がする事（守りは v0.7.4 の文と同じ）：リリース → タグの commit → #1 の F の固定の形の承認を照らす・読む物の一覧・門と pin の確かめ・写しと pin を一緒に替える・替えた後に門の本体まで読み、通らなければ替える前に戻す。
- 替えないもの：hook の本体の写し（`/opt/arh-hooks`。今は v0.7.4 の物のまま使う。リポジトリの hook の新しい本体〔#277・#279〕は、設定の替えと一緒に次の版の貼る文で置く）・各クローンの門・**G の研究のクローンの push の前のフック**（この文では替えない。替えた後に G が自分で置き直す：下の「替えた後」）・禁止の値の一覧・認証・許可の設定・端末の設定・共通の指示の文書・各役割のクローンの origin。

## 通る状態と止まる状態
| 貼る前の状態 | 替える文 | 戻す文 |
| --- | --- | --- |
| 写し・pin とも v0.7.4（`e571b54`、今） | v0.7.6 に替える | 何も替えない（既に v0.7.4） |
| 写し・pin とも v0.7.6（替えた後） | 何も替えない（既に済み） | v0.7.4 に戻す |
| 写しに手の変更が在る・写しと pin が違う・承認が照らせない・門がそろわない | 何も替えずに止まる | 同じ |

## v0.7.4 から v0.7.6 で変わる物（`git diff` で確かめた）
- v0.7.5 の中身（v0.7.5 の文〔#270〕の同じ節のとおり）：
  - `tools/ops/research_hooks/g_pre_push.sh`（G のフックの版）：門を環境の変数で替えられる入口を除く（#269）。
  - `tools/ops/restore.py`（`--check-gates`）：G の研究のクローンだけ、版の G のフックとも比べる。
  - 文書 `docs/g-research-clone-hook.md`。
- `tools/ops/waits.py`（#272 の P0：#273・#274）：
  - `set --after <依頼のコメントの ID>`（答えを依頼の後で読む）・`--decider`（判断者）・`--due-hours`（待っている間の期限）。
  - `check` が足した待ちも読む。相互待ち・循環待ちの行。
  - `--lines --record` は同じ状態の行を二度出さない。判断の段（判断がまだ・判断済み）と、期限（既定 2 時間）の超えの行。
  - 新しい欄の無い今の待ちの記録は、今まで通りに読む。
- `tools/ops/waits.py`・`tools/ops/work.py`（#272 の順 1・2：#276・#278）：
  - `next <役割>`：GitHub のコメントの `[作業]` の行から、役割の READY の作業を主・次・予備の順に出す（読むだけ）。
  - `take <役割> [id]`・`done <役割> <id>`：作業の取得と済みの 1 行をコメントに書く（書く前に漏えいの検査。使うのは役割が自分で流す時だけ）。
- `tools/ops/hooks/`（#272 の順 3・4：#277・#279）：`stop_check.py`（新しい）と `session_start.py` の新しい本体。**この文では使い始めない**：hook は `/opt/arh-hooks` の写しから走り、この文はそれを替えない。今の始めの hook（v0.7.4 の物）は、新しい `waits.py table` を呼んで今まで通りに表を出す（試験で確かめた）。
- 文書と試験：`docs/shared-tool-v074-user-text.md`・`docs/shared-tool-v075-user-text.md`・この文と、それぞれの試験。待ち・作業の試験。稽古の試験の照らし（#275）。
- **門（`arh/`）と、今の hook の写しが走らせる物（`/opt/arh-hooks` の `session_start.py`・`no_wait.py`）は変わらない。**

## 替えた後（人の操作は要らない。G の会話だけ）
- G が、`docs/g-research-clone-hook.md` の 2 節の 2 行で、G の研究のクローンのフックを、新しい版から置き直す。置くのは G のクローンの中だけ。
- 各役割は、この後から `waits.py set` の新しい欄（`--after`・`--decider`・`--due-hours`）と、`waits.py next`・`take`・`done` を使える。替える前に書いた待ちの記録は、そのまま読める（書き直さない）。
- 続けて `arh_env.py status --role g` で「版と同じ・外れ 0」を、`restore.py --check-gates` で `G のフック（版と同じ。最後に門を呼ぶ）` を確かめ、#1 に書く（読むだけ）。

## 今の研究のホストの root の端末に、次の「替える文」を 1 回貼る
```
W="$HOME/work"; A=/opt/arh-tool
if [ ! -e /var/tmp/arh-bootstrap.sh ] && [ ! -e /var/tmp/arh-role.py ] && [ -f /opt/arh-tool-local/leak-local.toml ] && [ -f "$W/.arh-env" ] && [ -e "$W/CLAUDE.md" ] && [ ! -e /etc/arh-test-host ] && [ ! -e /etc/pve ] && ps -eo args | grep -qE '^([^ ]*/)?(claude|[0-9][0-9.]*) (rc|remote-control)( |$)' && [ "$(git -C "$A" remote get-url origin 2>/dev/null)" = https://github.com/t0m0h1r0/ai-research-harness.git ] && python3 -I "$A/tools/ops/arh_env.py" --work "$W" update --tag v0.7.6; then echo "== 上の最後の行を B に"; else echo "=== 止めた：上の行を B に（このホストが今の研究のホストでないか、update が止まった。update は止まる時に何も替えないか、替える前に戻す） ==="; fi
```

## 戻す時だけ：今の研究のホストの root の端末に、次の「戻す文」を 1 回貼る
```
W="$HOME/work"; A=/opt/arh-tool
if [ ! -e /var/tmp/arh-bootstrap.sh ] && [ ! -e /var/tmp/arh-role.py ] && [ -f /opt/arh-tool-local/leak-local.toml ] && [ -f "$W/.arh-env" ] && [ -e "$W/CLAUDE.md" ] && [ ! -e /etc/arh-test-host ] && [ ! -e /etc/pve ] && ps -eo args | grep -qE '^([^ ]*/)?(claude|[0-9][0-9.]*) (rc|remote-control)( |$)' && [ "$(git -C "$A" remote get-url origin 2>/dev/null)" = https://github.com/t0m0h1r0/ai-research-harness.git ] && python3 -I "$A/tools/ops/arh_env.py" --work "$W" update --tag v0.7.4; then echo "== 上の最後の行を B に"; else echo "=== 止めた：上の行を B に（このホストが今の研究のホストでないか、update が止まった。update は止まる時に何も替えないか、替える前に戻す） ==="; fi
```

## してはならないこと
- これらの文を、予備の LXC や試験用のホストで貼らない（最初の確かめで止まりますが、貼らないでください）。
- トークンやパスワードを、会話・GitHub・メモに書かない。
