# 研究のホストの共通の指示の文書（`<作業>/CLAUDE.md`）の、研究のリポジトリの名を新しい名に替える（名称の変更の段 2。basilisk-cupy#145 F 7692740596 の 6）

**人の操作は 1 回です。** 研究のリポジトリの名の変更（段 1）の後の「最初の確かめ」が通り、F が段 2 を始めると言った時に、**今の研究のホスト**の root の端末に、下の「替える文」を 1 回貼る。終わったら、最後に出た行をそのまま B に伝えてください。

**戻す時**（B か F が言った時だけ）：下の「戻す文」を 1 回貼る。守りは同じで、向きだけが逆です。

## 何をするか
- 1 行目で、作業の場所 `W`・共有の写し `A`（v0.6.0 の文と同じ値）・文書 `C`・替える前と後の SHA-256 を決める。
- 最初に、今の研究のホストかを確かめる（v0.6.0・v0.6.3・v0.7.0 の文と同じ 9 つの条件。文字のまま）。外れれば何も変えない。
- 文書の SHA-256 が、替える前の値と全桁で同じ時だけ進む（替えた後の値なら「既に」、どちらでもなければ止まる：B などが文書を直した後なら、この文は使えない）。
- 替える所は 2 つだけ（それぞれ 1 回ずつ在る事を確かめる。無ければ止まる）：
  1. 1 節の正本の場所：`` `t0m0h1r0/basilisk-cupy` `` → `` `t0m0h1r0/ccd-two-phase` ``
  2. 2 節の公開のリポジトリの並び：`（` `` `basilisk-cupy` `` `・` `` `ai-research-harness` `` `）` → `（` `` `ccd-two-phase` `` `・` `` `ai-research-harness` `` `）`
- 新しい中身は同じ場所の一時のファイルに書き、SHA-256 が替えた後の値と全桁で同じ時だけ、権限を 644 にして `mv` で差し替える（半分だけ書かれた文書を、会話が読まない）。差し替えた後にも、もう 1 度 SHA-256 を読む。
- 替える前の SHA-256：`cc256b066c32f02eba8918a88c603e3fe81e94e72aac4bcf4720ca0a1ab4f23d`／替えた後：`0e55708c90f75f1704e76dc3049f65e2ba172d7fd075b0c34fe806f4577de9d0`。
- 替えないもの：文書のほかの文・記憶・設定・hook・認証・許可の設定。

## 今の研究のホストの root の端末に、次の「替える文」を 1 回貼る
```
W="$HOME/work"; A=/opt/arh-tool; C="$W/CLAUDE.md"; OS=cc256b066c32f02eba8918a88c603e3fe81e94e72aac4bcf4720ca0a1ab4f23d; NS=0e55708c90f75f1704e76dc3049f65e2ba172d7fd075b0c34fe806f4577de9d0
if [ ! -e /var/tmp/arh-bootstrap.sh ] && [ ! -e /var/tmp/arh-role.py ] && [ -f /opt/arh-tool-local/leak-local.toml ] && [ -f "$W/.arh-env" ] && [ -e "$W/CLAUDE.md" ] && [ ! -e /etc/arh-test-host ] && [ ! -e /etc/pve ] && ps -eo args | grep -qE '^([^ ]*/)?(claude|[0-9][0-9.]*) (rc|remote-control)( |$)' && [ "$(git -C "$A" remote get-url origin 2>/dev/null)" = https://github.com/t0m0h1r0/ai-research-harness.git ]; then
  S=$(sha256sum < "$C" 2>/dev/null | cut -d' ' -f1)
  if [ "$S" = "$NS" ]; then echo "== 既に新しい名（何も替えていない）"
  elif [ "$S" != "$OS" ]; then echo "=== 止めた：共通の指示の文書が思っていない中身（SHA-256 $S）。何も替えていない ==="
  else
    N=$(mktemp "$W/.CLAUDE.md.XXXXXX") && python3 -I -c 'import sys; t=open(sys.argv[1],encoding="utf-8").read(); R=[("`t0m0h1r0/basilisk-cupy`", "`t0m0h1r0/ccd-two-phase`"), ("（`basilisk-cupy`・`ai-research-harness`）", "（`ccd-two-phase`・`ai-research-harness`）")]; [sys.exit(3) for a,b in R if t.count(a)!=1]; [t:=t.replace(a,b) for a,b in R]; open(sys.argv[2],"w",encoding="utf-8").write(t)' "$C" "$N" && [ "$(sha256sum < "$N" | cut -d' ' -f1)" = "$NS" ] && chmod 644 "$N" && mv -f "$N" "$C" && [ "$(sha256sum < "$C" | cut -d' ' -f1)" = "$NS" ] && echo "== 替えた：共通の指示の文書を新しい名にした（SHA-256 $NS）" || { rm -f "$N"; echo "=== 止めた：替えられない・確かめが通らない。元の文書のまま（SHA-256 $(sha256sum < "$C" | cut -d' ' -f1)）。上の行を B に ==="; }
  fi
else echo "=== 止めた：このホストは今の研究のホストでない（何も変えていない） ==="; fi
```

## 戻す時だけ：今の研究のホストの root の端末に、次の「戻す文」を 1 回貼る
```
W="$HOME/work"; A=/opt/arh-tool; C="$W/CLAUDE.md"; OS=0e55708c90f75f1704e76dc3049f65e2ba172d7fd075b0c34fe806f4577de9d0; NS=cc256b066c32f02eba8918a88c603e3fe81e94e72aac4bcf4720ca0a1ab4f23d
if [ ! -e /var/tmp/arh-bootstrap.sh ] && [ ! -e /var/tmp/arh-role.py ] && [ -f /opt/arh-tool-local/leak-local.toml ] && [ -f "$W/.arh-env" ] && [ -e "$W/CLAUDE.md" ] && [ ! -e /etc/arh-test-host ] && [ ! -e /etc/pve ] && ps -eo args | grep -qE '^([^ ]*/)?(claude|[0-9][0-9.]*) (rc|remote-control)( |$)' && [ "$(git -C "$A" remote get-url origin 2>/dev/null)" = https://github.com/t0m0h1r0/ai-research-harness.git ]; then
  S=$(sha256sum < "$C" 2>/dev/null | cut -d' ' -f1)
  if [ "$S" = "$NS" ]; then echo "== 既に旧い名（何も替えていない）"
  elif [ "$S" != "$OS" ]; then echo "=== 止めた：共通の指示の文書が思っていない中身（SHA-256 $S）。何も替えていない ==="
  else
    N=$(mktemp "$W/.CLAUDE.md.XXXXXX") && python3 -I -c 'import sys; t=open(sys.argv[1],encoding="utf-8").read(); R=[("`t0m0h1r0/ccd-two-phase`", "`t0m0h1r0/basilisk-cupy`"), ("（`ccd-two-phase`・`ai-research-harness`）", "（`basilisk-cupy`・`ai-research-harness`）")]; [sys.exit(3) for a,b in R if t.count(a)!=1]; [t:=t.replace(a,b) for a,b in R]; open(sys.argv[2],"w",encoding="utf-8").write(t)' "$C" "$N" && [ "$(sha256sum < "$N" | cut -d' ' -f1)" = "$NS" ] && chmod 644 "$N" && mv -f "$N" "$C" && [ "$(sha256sum < "$C" | cut -d' ' -f1)" = "$NS" ] && echo "== 替えた：共通の指示の文書を旧い名にした（SHA-256 $NS）" || { rm -f "$N"; echo "=== 止めた：替えられない・確かめが通らない。元の文書のまま（SHA-256 $(sha256sum < "$C" | cut -d' ' -f1)）。上の行を B に ==="; }
  fi
else echo "=== 止めた：このホストは今の研究のホストでない（何も変えていない） ==="; fi
```

## してはならないこと
- 段 1 の「最初の確かめ」が通る前に貼らない。予備の LXC や試験用のホストで貼らない（最初の確かめで止まりますが、貼らないでください）。
- トークンやパスワードを、会話・GitHub・メモに書かない。
