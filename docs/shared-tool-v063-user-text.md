# 研究のホストの共有の道具の写しと pin を v0.6.3 に上げ、始めの hook（`/opt/arh-hooks/session_start.py`）を同じ版の物に替える（ai-research-harness #1 F 7535810005・v0.6.3）

**人の操作は 1 回です。時刻の条件はありません（いつ行ってもよい）。** 研究は止めません。
1. **今の研究のホスト**の root の端末に、下の「替える文」を 1 回貼る。

終わったら、最後に出た行（`== 替えた：…` か `== 既に …`）を、そのまま B に伝えてください。止まった時は、`=== 止めた …` の行と、その上の行を、そのまま B に伝えてください。

**戻す時**（替えた後に、道具か hook の動きがおかしいと B か F が言った時だけ）：下の「戻す文」を 1 回貼る。守りは替える文と同じで、向きだけが逆（`cfc8452` → `ed5e2b0`、hook も前の物へ）です。

## 何をするか
- 共有の道具の写し `/opt/arh-tool` と、push の前の門が照らす固定の版の印 `/opt/arh-tool-local/pin` と、始めの hook の本体 `/opt/arh-hooks/session_start.py` を、**同じ 1 つの文で一緒に**、版 `cfc8452`（v0.6.3 のタグ。#1 F 7538060115）に替える。写しと pin の段は v0.6.0 の文（`docs/shared-tool-v060-user-text.md`。12-08 にユーザーが流して通った）と同じ型・同じ守りで、hook の段を足した。
- **一緒に替える理由**：新しい hook は、写しの `waits.py table` を呼ぶ。今の写し（`ed5e2b0`）には `table` が無いので、hook だけを替えると、全ての役割の立ち上がりに「確かめられなかった（終了 2）」が出る（#249 E 7530049052 の条件 1）。
- hook の本体は、写しの中の、その版の `tools/ops/hooks/session_start.py` を git から取り、**SHA-256 を照らしてから**、同じ場所の一時のファイルに書き、権限を 644 にして `mv` で差し替える（立ち上がる途中の会話が、半分だけ書かれた hook を読まない）。
- 替えないもの：`/opt/arh-hooks/no_wait.py`（`ed5e2b0` と v0.6.3 で同じ：SHA-256 `eff79ad9…` を確かめた）・Claude の設定（hook の登録と、上限 10 秒）・各クローンの門（`.git/hooks/`）・禁止の値の一覧（`leak-local.toml`）・認証・許可の設定・端末の設定。安全の仕組みを切る段・回り道の段は無い。

## 通る状態と止まる状態
| 貼る前の状態 | 替える文 | 戻す文 |
| --- | --- | --- |
| 写し `ed5e2b0`・pin `ed5e2b0`・hook `83e5a368…`（今） | 3 つを v0.6.3 に替える | 何も替えない（既に済み） |
| 写し `cfc8452`・pin `cfc8452`・hook `ad12310d…`（替えた後） | 何も替えない（既に済み） | 3 つを前に戻す |
| 写しに手の変更が在る | 何も替えずに止まる | 同じ |
| それ以外（思っていない版・写しと pin が違う・hook が思っていない中身） | 何も替えずに止まる | 同じ |

## 貼る文で起きる事
- **最初に、このホストが今の研究のホストかを確かめる**（v0.6.0 の文と同じ 9 つの条件。文字のまま）。1 つでも当たらなければ、何も変えずに止まる。
- 替える前の写し・pin の版と、hook の SHA-256 を、画面に出す。
- 写しを替える（`fetch` と `checkout`。git が版を照らす）→ pin を替える → hook を替える（上の照らしと差し替え）。
- **替えた後に読む物**：pin ＝ 写しの版、写しに手の変更が無い、**門の本体**（写しの中の `arh/hooks/pre-push`）が空の push の入力で終了 0、hook の SHA-256 が `ad12310d…`、hook を `{"cwd":"/"}` の入力で流して決まった文（「正本から立ち上がる」）を出す（役割の無い場所なので、GitHub は読まない）。
- **どれかが通らなければ、3 つとも替える前に戻して止まる**（hook は、替える前の写しの版の物を git から取り、替える前の SHA-256 と照らしてから戻す。戻した事も読んで確かめる）。

## この写し・この pin・この hook を読んでいる物（研究のホストの実物を読んだ。2026-12-09）
| 使い手 | 読む物 | 数 | 版に依る所 |
| --- | --- | --- | --- |
| Claude の設定の SessionStart の hook（startup・clear・compact、上限 10 秒） | `/opt/arh-hooks/session_start.py` → 写しの `tools/ops/waits.py table` | 全ての役割の会話の始め・/clear・圧縮の後 | **替わる**：決まった文に、その役割の待ちの表が足される（待ち 0 個は GitHub を読まない。1 個で約 1.4 秒・3 回、3 個で約 4 秒・8 回：#1 G 7535788169）。7 秒で打ち切り、「確かめられなかった」を出して立ち上がりは止めない |
| Claude の設定の PreToolUse の hook（Bash・Monitor、上限 10 秒） | `/opt/arh-hooks/no_wait.py` | 全ての役割 | 替わらない |
| 各クローンの pre-push の門（`arh/hooks/pre-push` と同じ中身） | pin・写しの版・写しの変更・写しの漏えいの検査 | 13 | **pin ＝ 写しの版でないと、全ての push が止まる**（`arh/` は `ed5e2b0` と v0.6.3 で同じ） |
| G の研究のリポジトリのクローンの pre-push | 写しの中の門の本体を直に流す | 1 | 門の本体（両方の版で同じ） |
| G の基盤のクローンの pre-commit | 写しの漏えいの検査 | 1 | 同上 |
| F の投稿の包み | 写しの漏えいの検査 | 1 | 同上 |
| 各役割が手で流す道具 | 写しの `tools/ops/waits.py`・`memo.py`・`check_merge_ready.py`・`queue_status.py` など | 全ての役割 | **替わる**：`waits.py`（複数の待ち `set --add`・`clear --on`・`table`・ask・assign・承認は今の head か全 64 桁の SHA-256 を名指す固定の形だけを数える）、`memo.py`（紙だけの待ちを止める：#252）、`check_merge_ready.py`・`queue_status.py`（小さい直し）。新しい道具：`arh_env.py`・`release_check.py`・`deploy_entry.sh`。漏えいの検査・復元・`bootstrap.sh` は同じ |
- 読んでいない物（読んで確かめた）：cron・systemd・役割の包み（F の投稿の包みのほか）。

## 今の研究のホストの root の端末に、次の「替える文」を 1 回貼る
```
W="$HOME/work"; A=/opt/arh-tool; L=/opt/arh-tool-local; K=/opt/arh-hooks; F=session_start.py; T=cfc845229b1c0fce6995562acc689939587fc684; O=ed5e2b0b91182febdc70884dbcc9ffc41ad0f712; HT=ad12310d1e1da99a4d8b00db7adc2da15966da9821f326ca34800f27fc53f99e; HO=83e5a36842c6f017391bb9b1b31e6b4f963209c798bbf7893553f949b2570e61
if [ ! -e /var/tmp/arh-bootstrap.sh ] && [ ! -e /var/tmp/arh-role.py ] && [ -f /opt/arh-tool-local/leak-local.toml ] && [ -f "$W/.arh-env" ] && [ -e "$W/CLAUDE.md" ] && [ ! -e /etc/arh-test-host ] && [ ! -e /etc/pve ] && ps -eo args | grep -qE '^([^ ]*/)?(claude|[0-9][0-9.]*) (rc|remote-control)( |$)' && [ "$(git -C "$A" remote get-url origin 2>/dev/null)" = https://github.com/t0m0h1r0/ai-research-harness.git ]; then
  H=$(git -C "$A" rev-parse HEAD 2>/dev/null); P=$(cat "$L/pin" 2>/dev/null); S=$(sha256sum < "$K/$F" 2>/dev/null | cut -d' ' -f1)
  if [ -n "$(git -C "$A" status --porcelain 2>/dev/null)" ]; then echo "=== 止めた：写しに手の変更が在る（何も替えていない） ==="
  elif [ "$H" = "$T" ] && [ "$P" = "$T" ] && [ "$S" = "$HT" ]; then echo "== 既に写しも pin も $T、hook も $HT（何も替えていない）"
  elif [ "$H" != "$O" ] || [ "$P" != "$O" ] || [ "$S" != "$HO" ]; then echo "=== 止めた：思っていない状態（写し $H・pin $P・hook $S。何も替えていない） ==="
  else
    echo "== 替える前：写し $H・pin $P・hook $S"
    ok=1
    git -C "$A" fetch -q origin "$T" && git -C "$A" checkout -q "$T" || ok=0
    if [ $ok = 1 ]; then N=$(mktemp "$L/.pin.XXXXXX") && printf '%s\n' "$T" > "$N" && chmod 644 "$N" && mv -f "$N" "$L/pin" || ok=0; fi
    if [ $ok = 1 ]; then N=$(mktemp "$K/.$F.XXXXXX") && git -C "$A" show "$T:tools/ops/hooks/$F" > "$N" && [ "$(sha256sum < "$N" | cut -d' ' -f1)" = "$HT" ] && chmod 644 "$N" && mv -f "$N" "$K/$F" || { ok=0; rm -f "$N"; }; fi
    if [ $ok = 1 ] && [ "$(cat "$L/pin")" = "$T" ] && [ "$(git -C "$A" rev-parse HEAD)" = "$T" ] && [ -z "$(git -C "$A" status --porcelain)" ] && (cd "$A" && ARH_TOOL="$A" ARH_TOOL_LOCAL="$L" sh "$A/arh/hooks/pre-push" origin none </dev/null >/dev/null 2>&1) && [ "$(sha256sum < "$K/$F" | cut -d' ' -f1)" = "$HT" ] && echo '{"cwd":"/"}' | (cd / && timeout 15 python3 -I "$K/$F") | grep -q '正本から立ち上がる'; then
      echo "== 替えた：写しも pin も $T、hook も $HT。push の前の門を門の本体で流して通り、hook は決まった文を出した"
    else
      git -C "$A" checkout -q "$H"; R=$(mktemp "$L/.pin.XXXXXX") && printf '%s\n' "$P" > "$R" && chmod 644 "$R" && mv -f "$R" "$L/pin"
      R=$(mktemp "$K/.$F.XXXXXX") && git -C "$A" show "$H:tools/ops/hooks/$F" > "$R" && [ "$(sha256sum < "$R" | cut -d' ' -f1)" = "$S" ] && chmod 644 "$R" && mv -f "$R" "$K/$F" || rm -f "$R"
      if [ "$(git -C "$A" rev-parse HEAD)" = "$H" ] && [ "$(cat "$L/pin")" = "$P" ] && [ "$(sha256sum < "$K/$F" | cut -d' ' -f1)" = "$S" ]; then echo "=== 止めた：替えた後の確かめが通らないので、替える前（写し $H・pin $P・hook $S）に戻した。上の行を B に ==="; else echo "=== 止めた：戻した事も確かめられない。上の行を全て B に ==="; fi
    fi
  fi
else echo "=== 止めた：このホストは今の研究のホストでない（何も変えていない） ==="; fi
```

## 戻す時だけ：今の研究のホストの root の端末に、次の「戻す文」を 1 回貼る
```
W="$HOME/work"; A=/opt/arh-tool; L=/opt/arh-tool-local; K=/opt/arh-hooks; F=session_start.py; T=ed5e2b0b91182febdc70884dbcc9ffc41ad0f712; O=cfc845229b1c0fce6995562acc689939587fc684; HT=83e5a36842c6f017391bb9b1b31e6b4f963209c798bbf7893553f949b2570e61; HO=ad12310d1e1da99a4d8b00db7adc2da15966da9821f326ca34800f27fc53f99e
if [ ! -e /var/tmp/arh-bootstrap.sh ] && [ ! -e /var/tmp/arh-role.py ] && [ -f /opt/arh-tool-local/leak-local.toml ] && [ -f "$W/.arh-env" ] && [ -e "$W/CLAUDE.md" ] && [ ! -e /etc/arh-test-host ] && [ ! -e /etc/pve ] && ps -eo args | grep -qE '^([^ ]*/)?(claude|[0-9][0-9.]*) (rc|remote-control)( |$)' && [ "$(git -C "$A" remote get-url origin 2>/dev/null)" = https://github.com/t0m0h1r0/ai-research-harness.git ]; then
  H=$(git -C "$A" rev-parse HEAD 2>/dev/null); P=$(cat "$L/pin" 2>/dev/null); S=$(sha256sum < "$K/$F" 2>/dev/null | cut -d' ' -f1)
  if [ -n "$(git -C "$A" status --porcelain 2>/dev/null)" ]; then echo "=== 止めた：写しに手の変更が在る（何も替えていない） ==="
  elif [ "$H" = "$T" ] && [ "$P" = "$T" ] && [ "$S" = "$HT" ]; then echo "== 既に写しも pin も $T、hook も $HT（何も替えていない）"
  elif [ "$H" != "$O" ] || [ "$P" != "$O" ] || [ "$S" != "$HO" ]; then echo "=== 止めた：思っていない状態（写し $H・pin $P・hook $S。何も替えていない） ==="
  else
    echo "== 替える前：写し $H・pin $P・hook $S"
    ok=1
    git -C "$A" fetch -q origin "$T" && git -C "$A" checkout -q "$T" || ok=0
    if [ $ok = 1 ]; then N=$(mktemp "$L/.pin.XXXXXX") && printf '%s\n' "$T" > "$N" && chmod 644 "$N" && mv -f "$N" "$L/pin" || ok=0; fi
    if [ $ok = 1 ]; then N=$(mktemp "$K/.$F.XXXXXX") && git -C "$A" show "$T:tools/ops/hooks/$F" > "$N" && [ "$(sha256sum < "$N" | cut -d' ' -f1)" = "$HT" ] && chmod 644 "$N" && mv -f "$N" "$K/$F" || { ok=0; rm -f "$N"; }; fi
    if [ $ok = 1 ] && [ "$(cat "$L/pin")" = "$T" ] && [ "$(git -C "$A" rev-parse HEAD)" = "$T" ] && [ -z "$(git -C "$A" status --porcelain)" ] && (cd "$A" && ARH_TOOL="$A" ARH_TOOL_LOCAL="$L" sh "$A/arh/hooks/pre-push" origin none </dev/null >/dev/null 2>&1) && [ "$(sha256sum < "$K/$F" | cut -d' ' -f1)" = "$HT" ] && echo '{"cwd":"/"}' | (cd / && timeout 15 python3 -I "$K/$F") | grep -q '正本から立ち上がる'; then
      echo "== 替えた：写しも pin も $T、hook も $HT。push の前の門を門の本体で流して通り、hook は決まった文を出した"
    else
      git -C "$A" checkout -q "$H"; R=$(mktemp "$L/.pin.XXXXXX") && printf '%s\n' "$P" > "$R" && chmod 644 "$R" && mv -f "$R" "$L/pin"
      R=$(mktemp "$K/.$F.XXXXXX") && git -C "$A" show "$H:tools/ops/hooks/$F" > "$R" && [ "$(sha256sum < "$R" | cut -d' ' -f1)" = "$S" ] && chmod 644 "$R" && mv -f "$R" "$K/$F" || rm -f "$R"
      if [ "$(git -C "$A" rev-parse HEAD)" = "$H" ] && [ "$(cat "$L/pin")" = "$P" ] && [ "$(sha256sum < "$K/$F" | cut -d' ' -f1)" = "$S" ]; then echo "=== 止めた：替えた後の確かめが通らないので、替える前（写し $H・pin $P・hook $S）に戻した。上の行を B に ==="; else echo "=== 止めた：戻した事も確かめられない。上の行を全て B に ==="; fi
    fi
  fi
else echo "=== 止めた：このホストは今の研究のホストでない（何も変えていない） ==="; fi
```

## 替えた後に読む事（人の操作は無い。#1 F 7538060115）
- 替えた後の最初の立ち上がりで、**本物の Claude が、設定の上限 10 秒の内に、決まった文と待ちの表を文脈に入れる事**を読む。G が自分の会話の `/clear` の後に、文脈の頭の「【役割 G の待ちの今の状態（基盤の hook：waits.py table）】」の在り・無しと中身を #1 に書く（ほかの役割は、自分の立ち上がりで同じ所を読み、無ければ G に 1 行）。
- 無い・「確かめられなかった」が続く時：B か F が「戻す文」を求める。

## してはならないこと
- これらの文を、予備の LXC や試験用のホストで貼らない（最初の確かめで止まりますが、貼らないでください）。
- トークンやパスワードを、会話・GitHub・メモに書かない。

## 次に替える時
- 写し・pin・hook は、**この型の 1 つの文で一緒に**替える（1 行目の `T`・`O`・`HT`・`HO` を替える）。
- 版の上げに伴う使い手の一覧を、実物を読んで作り直す。範囲は、各クローンの `.git/hooks/`・役割の包み・Claude の設定の hook（上限の秒も）・systemd・cron。
- 文の試験（`tests/test_shared_tool_v063_text.py`）で、文の後に門が通り、hook が決まった文を出す事を見る。
