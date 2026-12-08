# 研究のホストの共有の道具の写しと pin を、承認済みの版 d2c88bb に一緒に替える（ai-research-harness #1 B 7505081018）

**人の操作は 1 回です。時刻の条件はありません（いつ行ってもよい）。** 研究は止めません。
1. **今の研究のホスト**の root の端末に、下の文を 1 回貼る。

終わったら、最後に出た行（`== 替えた：…` か `== 既に …`）を、そのまま B に伝えてください。止まった時は、`=== 止めた …` の行と、その上の行を、そのまま B に伝えてください。

## 何をするか
- 共有の道具の写し `/opt/arh-tool` と、push の前の門が照らす固定の版の印 `/opt/arh-tool-local/pin` を、**同じ 1 つの文で一緒に**、版 `d2c88bb`（#223 で承認済みの版）に替える。
- #223 の文は写しだけを替え、pin を替えなかった。そのため全ての役割の push が門で止まった（#1 F 7500981008、G の 6.1a #223 7501025067）。この文は、そのやり直し。

## 通る状態と止まる状態
| 貼る前の状態 | すること |
| --- | --- |
| 写し `d2c88bb`・pin `6373b66`（#223 の後のまま） | pin を替える |
| 写し `6373b66`・pin `6373b66`（先に戻した後） | 写しを替え、pin を替える |
| 写し `d2c88bb`・pin `d2c88bb` | 何も替えない（既に済み） |
| 写しに手の変更が在る | 何も替えずに止まる |
| それ以外（思っていない版） | 何も替えずに止まる |

## 貼る文で起きる事
- **最初に、このホストが今の研究のホストかを確かめる**（#223 の文と同じ 9 つの条件）。1 つでも当たらなければ、何も変えずに止まる。
- 替える前の写しと pin の版を、画面に出す。
- 写しを替える（要る時だけ）：`fetch` と `checkout`。git が版を照らす。
- pin を替える：同じ場所の一時のファイルに書き、権限を 644 にして、`mv` で差し替える（半分だけ書かれた pin を、門が読まない）。
- **替えた後に、門と同じ物を読む**：pin ＝ 写しの版 ＝ `d2c88bb`、写しに手の変更が無い。さらに**門の本体**（写しの中の `arh/hooks/pre-push`。各クローンの門と同じ中身）を、空の push の入力で流して、終了 0 を見る。これで、漏えいの検査が新しい版で、禁止の値の一覧を読んで動く事まで見る。
- **どれかが通らなければ、替える前の写しと pin に戻して止まる**（戻した事も読んで確かめる）。
- 替えないもの：hook の本体（`/opt/arh-hooks`）・各クローンの門（`.git/hooks/`）・禁止の値の一覧（`leak-local.toml`）・認証・許可の設定・端末の設定。安全の仕組みを切る段・回り道の段は無い。

## この写し・この pin を読んでいる物（研究のホストの実物を読んだ。2026-12-08）
| 使い手 | 読む物 | 数 | 版に依る所 |
| --- | --- | --- | --- |
| 各役割のクローンの pre-push の門（`arh/hooks/pre-push` と同じ中身。`6373b66` と `d2c88bb` で同じ） | pin・写しの版・写しの変更・写しの漏えいの検査 | 9 | **pin ＝ 写しの版でないと、全ての push が止まる** |
| G の研究のリポジトリのクローンの pre-push | 写しの中の門の本体を直に流す（実行の印が要る：`d2c88bb` で 755） | 1 | 門の本体の中身（両方の版で同じ） |
| G の基盤のクローンの pre-commit | 写しの漏えいの検査 | 1 | 漏えいの検査（両方の版の差は 3 行） |
| F の投稿の包み | 写しの漏えいの検査 | 1 | 同上 |
| 各役割が手で流す漏えいの検査（規約・記憶の手順） | 写しの漏えいの検査 | 全ての役割 | 同上 |
- 読んでいない物（読んで確かめた）：`/opt/arh-hooks`・Claude の設定の hook・systemd・cron。
- 各役割の作業の場所に、写しの道を書いた台本が約 230 在る（C・E・G）。偽の世界の試験の文で、研究のホストの写しを読む物ではない。
- 門の無いクローン（2 つ）と参照のためのクローン（2 つ）は、写しを読まない。

## 今の研究のホストの root の端末に、次の文を 1 回貼る
```
W="$HOME/work"; A=/opt/arh-tool; L=/opt/arh-tool-local; T=d2c88bb14459cfea40bc677d269e532a1b13ab0c; O=6373b66c81dfe06ddde0e65ff86a50cc02f8e61e
if [ ! -e /var/tmp/arh-bootstrap.sh ] && [ ! -e /var/tmp/arh-role.py ] && [ -f /opt/arh-tool-local/leak-local.toml ] && [ -f "$W/.arh-env" ] && [ -e "$W/CLAUDE.md" ] && [ ! -e /etc/arh-test-host ] && [ ! -e /etc/pve ] && ps -eo args | grep -qE '^([^ ]*/)?(claude|[0-9][0-9.]*) (rc|remote-control)( |$)' && [ "$(git -C "$A" remote get-url origin 2>/dev/null)" = https://github.com/t0m0h1r0/ai-research-harness.git ]; then
  H=$(git -C "$A" rev-parse HEAD 2>/dev/null); P=$(cat "$L/pin" 2>/dev/null)
  if [ -n "$(git -C "$A" status --porcelain 2>/dev/null)" ]; then echo "=== 止めた：写しに手の変更が在る（何も替えていない） ==="
  elif [ "$H" = "$T" ] && [ "$P" = "$T" ]; then echo "== 既に写しも pin も $T（何も替えていない）"
  elif [ "$P" != "$O" ] || { [ "$H" != "$O" ] && [ "$H" != "$T" ]; }; then echo "=== 止めた：思っていない状態（写し $H・pin $P。何も替えていない） ==="
  else
    echo "== 替える前：写し $H・pin $P"
    ok=1
    if [ "$H" != "$T" ]; then git -C "$A" fetch -q origin "$T" && git -C "$A" checkout -q "$T" || ok=0; fi
    if [ $ok = 1 ]; then N=$(mktemp "$L/.pin.XXXXXX") && printf '%s\n' "$T" > "$N" && chmod 644 "$N" && mv -f "$N" "$L/pin" || ok=0; fi
    if [ $ok = 1 ] && [ "$(cat "$L/pin")" = "$T" ] && [ "$(git -C "$A" rev-parse HEAD)" = "$T" ] && [ -z "$(git -C "$A" status --porcelain)" ] && (cd "$A" && ARH_TOOL="$A" ARH_TOOL_LOCAL="$L" sh "$A/arh/hooks/pre-push" origin none </dev/null >/dev/null 2>&1); then
      echo "== 替えた：写しも pin も $T。push の前の門（写しの版＝pin・写しに変更なし・漏えいの検査が動く）を、門の本体で流して通った"
    else
      git -C "$A" checkout -q "$H"; R=$(mktemp "$L/.pin.XXXXXX") && printf '%s\n' "$P" > "$R" && chmod 644 "$R" && mv -f "$R" "$L/pin"
      if [ "$(git -C "$A" rev-parse HEAD)" = "$H" ] && [ "$(cat "$L/pin")" = "$P" ]; then echo "=== 止めた：替えた後の確かめが通らないので、替える前（写し $H・pin $P）に戻した。上の行を B に ==="; else echo "=== 止めた：戻した事も確かめられない。上の行を全て B に ==="; fi
    fi
  fi
else echo "=== 止めた：このホストは今の研究のホストでない（何も変えていない） ==="; fi
```

## してはならないこと
- この文を、予備の LXC や試験用のホストで貼らない（最初の確かめで止まりますが、貼らないでください）。
- トークンやパスワードを、会話・GitHub・メモに書かない。

## 次に替える時
- 写しと pin は、**この型の 1 つの文で一緒に**替える（`T` と `O` を替える）。
- 版の上げに伴う使い手の一覧を、実物を読んで作り直す。範囲は、各クローンの `.git/hooks/`・役割の包み・hook の設定・systemd・cron。
- 文の試験（`tests/test_shared_tool_redo_text.py`）で、文の後に門が通る事を見る。
