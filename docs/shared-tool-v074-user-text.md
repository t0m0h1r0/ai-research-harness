# 研究のホストの共有の道具の写しと pin を、v0.7.4 に一緒に替える（ai-research-harness #1 の F の v0.7.4 のリリースの承認。#266 の恒久の対策を含む）

**人の操作は 1 回です。時刻の条件はありません（いつ行ってもよい）。** 研究は止めません。
1. **今の研究のホスト**の root の端末に、下の「替える文」を 1 回貼る。

終わったら、最後に出た行（`== 替えた：…` か `== 既に …`）と、その上の行を、そのまま B に伝えてください。止まった時は、`=== 止めた …` の行と、その上の行を、そのまま B に伝えてください。

**戻す時**（替えた後に、道具の動きがおかしいと B か F が言った時だけ）：下の「戻す文」を 1 回貼る。守りは替える文と同じで、版だけが前の承認済みの版（v0.7.3）です。

## 何をするか
- 1 行目で、作業の場所 `W` と共有の写しの場所 `A` を決める（v0.6.0・v0.7.0・v0.7.3 の文の 1 行目と同じ値）。
- 最初に、このホストが今の研究のホストかを確かめる（v0.6.0・v0.6.3・v0.7.0・v0.7.3 の文と同じ 9 つの条件。文字のまま。`W`・`A` を使う）。1 つでも当たらなければ、何も変えずに止まる。
- 次に、研究のホストに在る道具 `arh_env.py update`（今の写し v0.7.3 に入っている）を、版 v0.7.4 を名指して 1 回流す。`update` がする事（守りは v0.7.3 の文と同じ）：リリース → タグの commit → #1 の F の固定の形の承認を照らす・読む物の一覧・門と pin の確かめ・写しと pin を一緒に替える・替えた後に門の本体まで読み、通らなければ替える前に戻す。
- 替えないもの：hook の本体（`/opt/arh-hooks`。v0.7.3 と v0.7.4 で同じ）・各クローンの門・**G の研究のクローンの push の前のフック**（版に入れた物と中身が同じ。置き直さない）・禁止の値の一覧・認証・許可の設定・端末の設定・共通の指示の文書・各役割のクローンの origin。

## 通る状態と止まる状態
| 貼る前の状態 | 替える文 | 戻す文 |
| --- | --- | --- |
| 写し・pin とも v0.7.3（`6047497`、今） | v0.7.4 に替える | 何も替えない（既に v0.7.3） |
| 写し・pin とも v0.7.4（替えた後） | 何も替えない（既に済み） | v0.7.3 に戻す |
| 写しに手の変更が在る・写しと pin が違う・承認が照らせない・門がそろわない | 何も替えずに止まる | 同じ |

## v0.7.3 から v0.7.4 で変わる物（`git diff` で確かめた）
- `tools/ops/arh_env.py`：`status --role g` が、G の研究のクローンの push の前のフックが版の物と同じかを出す（読むだけ。#266・#267）。
- `tools/ops/research_hooks/g_pre_push.sh`：G の研究のクローンのフックの版（中身は研究 #427 の物のまま）。
- 文書・試験：`docs/shared-tool-v073-user-text.md`・`tests/test_shared_tool_v073_text.py`・`tests/test_g_research_hook.py`。
- **門（`arh/`）と hook の本体（`tools/ops/hooks/session_start.py`・`no_wait.py`）は変わらない。**

## 替えた後（人の操作は要らない）
- G が、自分の会話で `arh_env.py status --role g` を 1 回流し、「G の研究のクローン：版と同じ・外れ 0」を #266 に書く（読むだけ）。

## 今の研究のホストの root の端末に、次の「替える文」を 1 回貼る
```
W="$HOME/work"; A=/opt/arh-tool
if [ ! -e /var/tmp/arh-bootstrap.sh ] && [ ! -e /var/tmp/arh-role.py ] && [ -f /opt/arh-tool-local/leak-local.toml ] && [ -f "$W/.arh-env" ] && [ -e "$W/CLAUDE.md" ] && [ ! -e /etc/arh-test-host ] && [ ! -e /etc/pve ] && ps -eo args | grep -qE '^([^ ]*/)?(claude|[0-9][0-9.]*) (rc|remote-control)( |$)' && [ "$(git -C "$A" remote get-url origin 2>/dev/null)" = https://github.com/t0m0h1r0/ai-research-harness.git ] && python3 -I "$A/tools/ops/arh_env.py" --work "$W" update --tag v0.7.4; then echo "== 上の最後の行を B に"; else echo "=== 止めた：上の行を B に（このホストが今の研究のホストでないか、update が止まった。update は止まる時に何も替えないか、替える前に戻す） ==="; fi
```

## 戻す時だけ：今の研究のホストの root の端末に、次の「戻す文」を 1 回貼る
```
W="$HOME/work"; A=/opt/arh-tool
if [ ! -e /var/tmp/arh-bootstrap.sh ] && [ ! -e /var/tmp/arh-role.py ] && [ -f /opt/arh-tool-local/leak-local.toml ] && [ -f "$W/.arh-env" ] && [ -e "$W/CLAUDE.md" ] && [ ! -e /etc/arh-test-host ] && [ ! -e /etc/pve ] && ps -eo args | grep -qE '^([^ ]*/)?(claude|[0-9][0-9.]*) (rc|remote-control)( |$)' && [ "$(git -C "$A" remote get-url origin 2>/dev/null)" = https://github.com/t0m0h1r0/ai-research-harness.git ] && python3 -I "$A/tools/ops/arh_env.py" --work "$W" update --tag v0.7.3; then echo "== 上の最後の行を B に"; else echo "=== 止めた：上の行を B に（このホストが今の研究のホストでないか、update が止まった。update は止まる時に何も替えないか、替える前に戻す） ==="; fi
```

## してはならないこと
- これらの文を、予備の LXC や試験用のホストで貼らない（最初の確かめで止まりますが、貼らないでください）。
- トークンやパスワードを、会話・GitHub・メモに書かない。
