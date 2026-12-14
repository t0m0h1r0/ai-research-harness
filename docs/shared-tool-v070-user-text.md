# 研究のホストの共有の道具の写しと pin を、v0.7.0 に一緒に替える（U3。ai-research-harness #1 F 7686226828、ユーザーの判断その 132）

**人の操作は 1 回です。時刻の条件はありません（いつ行ってもよい）。** 研究は止めません。
1. **今の研究のホスト**の root の端末に、下の「替える文」を 1 回貼る。

終わったら、最後に出た行（`== 替えた：…` か `== 既に …`）と、その上の行を、そのまま B に伝えてください。止まった時は、`=== 止めた …` の行と、その上の行を、そのまま B に伝えてください。

**戻す時**（替えた後に、道具の動きがおかしいと B か F が言った時だけ）：下の「戻す文」を 1 回貼る。守りは替える文と同じで、版だけが前の承認済みの版（v0.6.3）です。

## 何をするか
- 1 行目で、作業の場所 `W` と共有の写しの場所 `A` を決める（v0.6.0 の文の 1 行目と同じ値）。
- 最初に、このホストが今の研究のホストかを確かめる（v0.6.0・v0.6.3 の文と同じ 9 つの条件。文字のまま。`W`・`A` を使う）。1 つでも当たらなければ、何も変えずに止まる。
- 次に、研究のホストに既に在る道具 `arh_env.py update`（v0.6.3 に入っている）を、版 v0.7.0 を名指して 1 回流す。`update` がする事（v0.6.0 の文の本体を関数にした物。守りは同じ）：
  - `release_check.py` で、GitHub のリリース v0.7.0 → タグの commit → #1 の F の固定の形の承認を照らす（承認が無ければ止まる）。
  - この写し・pin を読んでいる物の一覧を出す。push の前の門と pin がそろっている事を読む（そろわなければ止まる）。
  - 写しに手の変更が無く、写しと pin が同じ版の時だけ進み、写しと pin を一緒に v0.7.0（`ec2a74b`）に替える。
  - 替えた後に、pin ＝ 写しの版 ＝ 承認の版・写しに変更なし・門の本体が空の push で通る事を読み、どれかが通らなければ、替える前に戻して止まる（戻した事も読む）。
- 替えないもの：hook の本体（`/opt/arh-hooks`。v0.6.3 と v0.7.0 で同じ）・各クローンの門（`.git/hooks/`）・禁止の値の一覧・認証・許可の設定・端末の設定。

## 通る状態と止まる状態
| 貼る前の状態 | 替える文 | 戻す文 |
| --- | --- | --- |
| 写し・pin とも v0.6.3（`cfc8452`、今） | v0.7.0 に替える | 何も替えない（既に v0.6.3） |
| 写し・pin とも v0.7.0（替えた後） | 何も替えない（既に済み） | v0.6.3 に戻す |
| 写しに手の変更が在る・写しと pin が違う・承認が照らせない・門がそろわない | 何も替えずに止まる | 同じ |

## v0.6.3 から v0.7.0 で変わる物（`git diff` で確かめた）
- 新しい文書：`docs/v0.7-deploy-resume.md`。新しい稽古の本文：`tools/ops/rehearsal_v070b.sh`（試験用のホストの物）。
- `tools/ops/waits.py`：待ちの相手に `ccd-two-phase#番号` も受ける（今の名で読む）。`tools/ops/preserve.py`：保全の置き先の照らしに新しい名。`tools/m3/host_guard.sh` と貼る文 2 つ：新しい名のクローンも見る（試験用のホストの物）。
- **門（`arh/`）と hook の本体は変わらない。**

## 今の研究のホストの root の端末に、次の「替える文」を 1 回貼る
```
W="$HOME/work"; A=/opt/arh-tool
if [ ! -e /var/tmp/arh-bootstrap.sh ] && [ ! -e /var/tmp/arh-role.py ] && [ -f /opt/arh-tool-local/leak-local.toml ] && [ -f "$W/.arh-env" ] && [ -e "$W/CLAUDE.md" ] && [ ! -e /etc/arh-test-host ] && [ ! -e /etc/pve ] && ps -eo args | grep -qE '^([^ ]*/)?(claude|[0-9][0-9.]*) (rc|remote-control)( |$)' && [ "$(git -C "$A" remote get-url origin 2>/dev/null)" = https://github.com/t0m0h1r0/ai-research-harness.git ] && python3 -I "$A/tools/ops/arh_env.py" --work "$W" update --tag v0.7.0; then echo "== 上の最後の行を B に"; else echo "=== 止めた：上の行を B に（このホストが今の研究のホストでないか、update が止まった。update は止まる時に何も替えないか、替える前に戻す） ==="; fi
```

## 戻す時だけ：今の研究のホストの root の端末に、次の「戻す文」を 1 回貼る
```
W="$HOME/work"; A=/opt/arh-tool
if [ ! -e /var/tmp/arh-bootstrap.sh ] && [ ! -e /var/tmp/arh-role.py ] && [ -f /opt/arh-tool-local/leak-local.toml ] && [ -f "$W/.arh-env" ] && [ -e "$W/CLAUDE.md" ] && [ ! -e /etc/arh-test-host ] && [ ! -e /etc/pve ] && ps -eo args | grep -qE '^([^ ]*/)?(claude|[0-9][0-9.]*) (rc|remote-control)( |$)' && [ "$(git -C "$A" remote get-url origin 2>/dev/null)" = https://github.com/t0m0h1r0/ai-research-harness.git ] && python3 -I "$A/tools/ops/arh_env.py" --work "$W" update --tag v0.6.3; then echo "== 上の最後の行を B に"; else echo "=== 止めた：上の行を B に（このホストが今の研究のホストでないか、update が止まった。update は止まる時に何も替えないか、替える前に戻す） ==="; fi
```

## してはならないこと
- これらの文を、予備の LXC や試験用のホストで貼らない（最初の確かめで止まりますが、貼らないでください）。
- トークンやパスワードを、会話・GitHub・メモに書かない。
